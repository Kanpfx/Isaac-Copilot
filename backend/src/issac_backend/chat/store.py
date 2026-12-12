import logging
from dataclasses import replace
from pathlib import Path
from sqlite3 import Connection
from time import time_ns
from typing import Literal

from pydantic import TypeAdapter, ValidationError
from pydantic_ai.messages import (
    InstructionBaselinePart,
    InstructionDeltaPart,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)
from sqlalchemy import (
    create_engine,
    event,
    func,
    insert,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL, RowMapping
from sqlalchemy.pool import NullPool

from ..game.models import GameVariant
from ..settings import Preferences
from . import database
from .schemas import (
    ChatMessage,
    ChatRunResult,
    ChatSource,
    ChatThread,
    ReplyExecution,
    ReplyUsage,
    RunStatus,
    ThreadSummary,
    ThreadUpdate,
)

_sources_adapter = TypeAdapter(list[ChatSource])
logger = logging.getLogger(__name__)
APP_DB_NAME = "app.db"
HISTORY_TURNS = 12
HISTORY_BYTES = 48_000
HISTORY_REPLY_CHARS = 4_000
SEARCH_LIMIT = 100


def replay_messages(messages: list[ModelMessage]) -> list[ModelMessage]:
    # Game state is read anew each turn. An unbound thread stays unbound.
    unbound = {"status": "unavailable", "reason": "unbound_thread"}
    replay = []
    for message in messages:
        if isinstance(message, ModelRequest):
            message = replace(
                message,
                parts=[
                    replace(part, content={"status": "historical", "snapshot": None})
                    if isinstance(part, ToolReturnPart)
                    and part.tool_name == "get_game_state"
                    and part.content != unbound
                    else part
                    for part in message.parts
                ],
            )
        replay.append(message)
    return replay


def _configure_connection(connection: Connection, _record: object) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.create_function("casefold", 1, str.casefold, deterministic=True)


def _summary(row: RowMapping) -> ThreadSummary:
    return ThreadSummary(
        id=row["thread_id"],
        game_run_id=row["game_run_id"],
        preview=row["preview"],
        title=row["title"],
        updated_at=row["updated_at"] // 1_000_000 if row["updated_at"] > 0 else None,
        pinned=True if row["pinned"] else None,
        archived=True if row["archived"] else None,
    )


def _reply(row: RowMapping) -> ChatMessage:
    return ChatMessage(
        id=f"{row['id']}-reply",
        role="assistant",
        text=row["response"],
        status=None if row["status"] == "completed" else row["status"],
        sources=_sources_adapter.validate_json(row["sources"])
        if row["sources"]
        else None,
        usage=ReplyUsage.model_validate_json(row["usage"]) if row["usage"] else None,
        execution=ReplyExecution.model_validate_json(row["execution"])
        if row["execution"]
        else None,
    )


class ChatStore:
    def __init__(
        self, data_dir: Path, *, default_web_search: bool | None = None
    ) -> None:
        self._default_web_search = default_web_search
        data_dir.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(data_dir / APP_DB_NAME)),
            poolclass=NullPool,
        )
        event.listen(self.engine, "connect", _configure_connection)
        self.threads = database.threads
        self.runs = database.runs
        self.settings = database.settings
        with self.engine.begin() as conn:
            # sqlite3's default transaction mode does not begin a transaction for DDL.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            database.metadata.create_all(conn)
            for table in database.metadata.sorted_tables:
                conn.execute(table.select().limit(0))
            conn.execute(
                update(self.runs)
                .where(self.runs.c.status == "running")
                .values(status="failed")
            )

    def _thread_summaries(self):
        preview = (
            select(func.substr(self.runs.c.question, 1, 120))
            .where(self.runs.c.thread_id == self.threads.c.id)
            .order_by(self.runs.c.created_at, self.runs.c.id)
            .limit(1)
            .correlate(self.threads)
            .scalar_subquery()
        )
        return select(
            self.threads.c.id.label("thread_id"),
            self.threads.c.game_run_id,
            self.threads.c.title,
            self.threads.c.updated_at,
            self.threads.c.pinned,
            self.threads.c.archived,
            preview.label("preview"),
        )

    def list_threads(self, query: str = "") -> list[ThreadSummary]:
        statement = self._thread_summaries().order_by(
            self.threads.c.updated_at.desc(), self.threads.c.id
        )
        if query:
            keyword = query.casefold()
            matches = (
                select(self.runs.c.id)
                .where(
                    self.runs.c.thread_id == self.threads.c.id,
                    or_(
                        func.instr(func.casefold(self.runs.c.question), keyword) > 0,
                        func.instr(func.casefold(self.runs.c.response), keyword) > 0,
                    ),
                )
                .exists()
            )
            statement = statement.where(
                self.threads.c.archived.is_(False),
                or_(
                    func.instr(
                        func.casefold(func.coalesce(self.threads.c.title, "")), keyword
                    )
                    > 0,
                    matches,
                ),
            ).limit(SEARCH_LIMIT)
        with self.engine.connect() as conn:
            return [_summary(row) for row in conn.execute(statement).mappings()]

    def thread(self, thread_id: str) -> ChatThread | None:
        with self.engine.connect() as conn:
            # SQLite's default driver mode does not start a transaction for SELECT.
            conn.exec_driver_sql("BEGIN")
            summary = (
                conn.execute(
                    self._thread_summaries().where(self.threads.c.id == thread_id)
                )
                .mappings()
                .first()
            )
            if summary is None:
                return None
            rows = (
                conn.execute(
                    select(
                        self.runs.c.id,
                        self.runs.c.question,
                        self.runs.c.response,
                        self.runs.c.status,
                        self.runs.c.sources,
                        self.runs.c.usage,
                        self.runs.c.execution,
                    )
                    .where(self.runs.c.thread_id == thread_id)
                    .order_by(self.runs.c.created_at, self.runs.c.id)
                )
                .mappings()
                .all()
            )
        messages: list[ChatMessage] = []
        for row in rows:
            messages.append(
                ChatMessage(id=row["id"], role="user", text=row["question"])
            )
            if row["status"] != "running":
                messages.append(_reply(row))
        return ChatThread(**_summary(summary).model_dump(), messages=messages)

    def run_result(self, run_id: str) -> ChatRunResult | Literal["running"] | None:
        with self.engine.connect() as conn:
            row = (
                conn.execute(
                    self._thread_summaries()
                    .add_columns(
                        self.runs.c.id,
                        self.runs.c.status,
                        self.runs.c.response,
                        self.runs.c.sources,
                        self.runs.c.usage,
                        self.runs.c.execution,
                    )
                    .join(self.runs, self.runs.c.thread_id == self.threads.c.id)
                    .where(self.runs.c.id == run_id)
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            if row["status"] == "running":
                return "running"
            return ChatRunResult(thread=_summary(row), reply=_reply(row))

    def update_thread(
        self, thread_id: str, changes: ThreadUpdate
    ) -> ThreadSummary | None:
        values = changes.model_dump(exclude_none=True)
        if not values:
            return None
        with self.engine.begin() as conn:
            result = conn.execute(
                update(self.threads)
                .where(self.threads.c.id == thread_id)
                .values(**values)
            )
            if not result.rowcount:
                return None
            row = (
                conn.execute(
                    self._thread_summaries().where(self.threads.c.id == thread_id)
                )
                .mappings()
                .one()
            )
            return _summary(row)

    def delete_thread(self, thread_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(self.runs.delete().where(self.runs.c.thread_id == thread_id))
            conn.execute(self.threads.delete().where(self.threads.c.id == thread_id))

    def preferences(self) -> Preferences:
        with self.engine.connect() as conn:
            value = conn.scalar(
                select(self.settings.c.preferences).where(self.settings.c.id == 1)
            )
        preferences = Preferences.model_validate_json(value) if value else Preferences()
        if (
            self._default_web_search is not None
            and "default_web_search" not in preferences.model_fields_set
        ):
            preferences.default_web_search = self._default_web_search
        return preferences

    def save_preferences(self, preferences: Preferences) -> None:
        if "default_web_search" not in preferences.model_fields_set:
            preferences.default_web_search = self.preferences().default_web_search
        value = preferences.model_dump_json().encode()
        with self.engine.begin() as conn:
            conn.execute(
                sqlite_insert(self.settings)
                .values(id=1, preferences=value)
                .on_conflict_do_update(
                    index_elements=["id"], set_={"preferences": value}
                )
            )

    def model_history(self, thread_id: str) -> list[ModelMessage]:
        dialogue: list[tuple[list[ModelMessage], list[ModelMessage], int]] = []
        remaining = HISTORY_BYTES
        with self.engine.connect() as conn:
            records = conn.execute(
                select(
                    self.runs.c.id,
                    self.runs.c.model_messages,
                    self.runs.c.question,
                    self.runs.c.response,
                )
                .where(
                    self.runs.c.thread_id == thread_id,
                    self.runs.c.status == "completed",
                )
                .order_by(self.runs.c.created_at.desc(), self.runs.c.id.desc())
                .limit(HISTORY_TURNS)
            )
            # Reserve room for recent dialogue before considering tool history.
            for run_id, record, question, response in records:
                full_turn = []
                if record is not None:
                    try:
                        full_turn = replay_messages(
                            ModelMessagesTypeAdapter.validate_json(record)
                        )
                    except ValidationError:
                        logger.warning(
                            "Cannot read stored model messages run_id=%s", run_id
                        )
                # Keep status statements even when only the dialogue fits.
                status_parts = [
                    part
                    for message in full_turn
                    if isinstance(message, ModelRequest)
                    for part in message.parts
                    if isinstance(part, InstructionBaselinePart | InstructionDeltaPart)
                ]
                messages: list[ModelMessage] = [
                    ModelRequest(parts=[UserPromptPart(question), *status_parts])
                ]
                if response:
                    excerpt = response[:HISTORY_REPLY_CHARS]
                    if len(excerpt) < len(response):
                        excerpt += "…"
                    messages.append(ModelResponse(parts=[TextPart(excerpt)]))
                size = len(ModelMessagesTypeAdapter.dump_json(messages))
                if size > remaining:
                    break
                dialogue.append((full_turn, messages, size))
                remaining -= size

        turns = []
        for full_turn, messages, size in dialogue:
            if full_turn:
                extra = len(ModelMessagesTypeAdapter.dump_json(full_turn)) - size
                if extra <= remaining:
                    messages = full_turn
                    remaining -= extra
            turns.append(messages)
        return [message for turn in reversed(turns) for message in turn]

    def status(self, run_id: str) -> RunStatus | None:
        with self.engine.connect() as conn:
            return conn.scalar(
                select(self.runs.c.status).where(self.runs.c.id == run_id)
            )

    def has_thread(self, thread_id: str) -> bool:
        with self.engine.connect() as conn:
            existing = conn.scalar(
                select(self.threads.c.id).where(self.threads.c.id == thread_id)
            )
            return existing is not None

    def start_run(
        self,
        run_id: str,
        thread_id: str,
        question: str,
        *,
        game_run_id: str | None = None,
        game_variant: GameVariant | None = None,
    ) -> tuple[str | None, GameVariant | None]:
        now = time_ns()
        with self.engine.begin() as conn:
            binding = conn.execute(
                sqlite_insert(self.threads)
                .values(
                    id=thread_id,
                    updated_at=now,
                    game_run_id=game_run_id,
                    game_variant=game_variant if game_run_id is not None else None,
                )
                .on_conflict_do_update(index_elements=["id"], set_={"updated_at": now})
                .returning(self.threads.c.game_run_id, self.threads.c.game_variant)
            ).one()
            conn.execute(
                insert(self.runs).values(
                    id=run_id,
                    thread_id=thread_id,
                    question=question,
                    response="",
                    status="running",
                    created_at=now,
                )
            )
            return binding.game_run_id, binding.game_variant

    def finish_run(
        self,
        run_id: str,
        status: RunStatus,
        response: str,
        model_messages: bytes | None = None,
        sources: list[ChatSource] | None = None,
        usage: ReplyUsage | None = None,
        execution: ReplyExecution | None = None,
    ) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(self.runs)
                .where(self.runs.c.id == run_id, self.runs.c.status == "running")
                .values(
                    status=status,
                    response=response,
                    model_messages=model_messages,
                    sources=_sources_adapter.dump_json(sources) if sources else None,
                    usage=usage.model_dump_json().encode() if usage else None,
                    execution=execution.model_dump_json(exclude_none=True).encode()
                    if execution
                    else None,
                )
            )
