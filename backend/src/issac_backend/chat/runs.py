import logging
from asyncio import Lock
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from time import monotonic_ns
from typing import Literal
from urllib.parse import unquote

from pydantic import ValidationError
from pydantic_ai import AgentRunResult, CancellationToken
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    TextPart,
    ToolReturnPart,
    WebCitationSource,
)
from starlette.concurrency import run_in_threadpool

from ..agent.context import GameConnection, TurnContext, TurnGameState
from ..game.models import GameState, GameVariant
from ..knowledge.text import wiki_links
from ..settings import ModelInfo, Preferences, ReasoningMode
from .schemas import (
    ChatSource,
    ReplyError,
    ReplyExecution,
    ReplyReasoningStep,
    ReplyStep,
    ReplyToolStep,
    ReplyUsage,
    RunStatus,
)
from .store import ChatStore, replay_messages

logger = logging.getLogger(__name__)
STATE_BASELINE_LIMIT = 32


class DuplicateRun(Exception):
    def __init__(self, status: RunStatus) -> None:
        super().__init__(status)
        self.status = status


class RunInProgress(Exception):
    pass


def _reply_sources(messages: list[ModelMessage], answer: str) -> list[ChatSource]:
    sources: dict[str, ChatSource] = {}
    cited = wiki_links(answer)

    def add(url: object, title: object) -> None:
        if not isinstance(url, str) or url in sources:
            return
        try:
            sources[url] = ChatSource(
                title=title if isinstance(title, str) and title else url, url=url
            )
        except ValidationError:
            return

    for message in messages:
        for part in message.parts:
            if isinstance(part, TextPart) and part.citations:
                for citation in part.citations:
                    for source in citation.sources:
                        if isinstance(source, WebCitationSource):
                            add(source.url, source.title)
            elif isinstance(part, ToolReturnPart):
                if part.tool_name in ("wiki_lookup", "wiki_read") and isinstance(
                    part.content, dict
                ):
                    result = part.content
                    add(result.get("ref"), result.get("title") or result.get("name"))
                    values = list(result.values())
                    attributes = result.get("attributes")
                    if isinstance(attributes, dict):
                        values.extend(attributes.values())
                    for value in values:
                        if isinstance(value, str):
                            for ref in sorted(cited & wiki_links(value)):
                                title = unquote(
                                    ref.removeprefix("/wiki/").split("#", 1)[0]
                                ).replace("_", " ")
                                add(ref, title)
                elif part.tool_name == "wiki_search" and isinstance(part.content, list):
                    for hit in part.content:
                        if isinstance(hit, dict):
                            ref = hit.get("ref")
                            if isinstance(ref, str) and ref in cited:
                                add(ref, hit.get("title"))
    return list(sources.values())


@dataclass
class ChatRun:
    id: str
    thread_id: str
    context: TurnContext
    cancellation_token: CancellationToken = field(default_factory=CancellationToken)
    chunks: list[str] = field(default_factory=list)
    steps: list[ReplyStep] = field(default_factory=list)
    tools: dict[str, ReplyToolStep] = field(default_factory=dict)
    started_ns: int = field(default_factory=monotonic_ns)
    status: RunStatus = "running"
    stop_requested: bool = False
    _last_reasoning_id: str | None = field(default=None, init=False)

    def append_reasoning(self, message_id: str, delta: str) -> None:
        # Keep tool calls between reasoning segments in the saved timeline.
        latest = self.steps[-1] if self.steps else None
        if (
            isinstance(latest, ReplyReasoningStep)
            and message_id == self._last_reasoning_id
        ):
            latest.text += delta
        else:
            self.steps.append(ReplyReasoningStep(text=delta))
            self._last_reasoning_id = message_id

    def start_tool(self, call_id: str, name: str) -> None:
        step = ReplyToolStep(name=name)
        self.tools[call_id] = step
        self.steps.append(step)

    def execution(self, error: ReplyError | None = None) -> ReplyExecution:
        return ReplyExecution(
            duration_ms=(monotonic_ns() - self.started_ns) // 1_000_000,
            steps=self.steps,
            error=error,
        )


class ChatRuns:
    def __init__(
        self,
        store: ChatStore,
        read_game_state: Callable[[], GameState],
        request_game_state: Callable[[], Awaitable[GameState]],
        model: ModelInfo,
        *,
        directory_variant: GameVariant | None = None,
        refresh_game_state: Callable[[], Awaitable[GameState]] | None = None,
    ) -> None:
        self._directory_variant = directory_variant
        self._store = store
        self._read_game_state = read_game_state
        self._request_game_state = request_game_state
        self._refresh_game_state = refresh_game_state
        self._model = model
        self._active: ChatRun | None = None
        self._state_baselines: OrderedDict[str, GameState] = OrderedDict()
        self._changes = Lock()

    async def _capture_game_state(self, game_run_id: str | None) -> GameState:
        if game_run_id is None:
            return GameState(status="unavailable", reason="unbound_thread")
        state = await self._request_game_state()
        if state.status == "live" and state.game_run_id != game_run_id:
            return GameState(status="unavailable", reason="different_game_run")
        return state

    async def start(
        self,
        run_id: str,
        thread_id: str,
        question: str,
        preferences: Preferences,
        reasoning: ReasoningMode,
        web_search: bool,
    ) -> ChatRun:
        async with self._changes:
            if self._active is not None:
                if self._active.id == run_id:
                    raise DuplicateRun(self._active.status)
                raise RunInProgress
            if (
                status := await run_in_threadpool(self._store.status, run_id)
            ) is not None:
                raise DuplicateRun(status)
            bridge_state = self._read_game_state()
            if self._refresh_game_state is not None and not await run_in_threadpool(
                self._store.has_thread, thread_id
            ):
                bridge_state = await self._refresh_game_state()
            active_run = (
                bridge_state.game_run_id if bridge_state.status == "live" else None
            )
            live_variant = (
                bridge_state.game_variant if bridge_state.status == "live" else None
            )

            history = await run_in_threadpool(self._store.model_history, thread_id)
            game_run_id, game_variant = await run_in_threadpool(
                self._store.start_run,
                run_id,
                thread_id,
                question,
                game_run_id=active_run,
                game_variant=live_variant or self._directory_variant,
            )
            # A thread bound to another run keeps the version recorded for that run.
            if game_run_id is None or game_run_id == active_run:
                game_variant = live_variant or game_variant or self._directory_variant
            connection: GameConnection
            if game_run_id is None:
                connection = "unbound_thread"
            elif active_run == game_run_id:
                connection = "available"
            elif active_run is not None:
                connection = "different_game_run"
            else:
                connection = "unavailable"
            game_state = TurnGameState(
                partial(self._capture_game_state, game_run_id),
                game_variant,
                baseline=self._state_baselines.get(thread_id),
                connection=connection,
            )
            context = TurnContext(
                question,
                history,
                game_state,
                preferences,
                reasoning,
                web_search and self._model.web_search_available,
            )
            run = ChatRun(run_id, thread_id, context)
            self._active = run
            return run

    async def cancel(self, run_id: str) -> RunStatus | Literal["stopping"] | None:
        async with self._changes:
            run = self._active
            if run is not None and run.id == run_id:
                if run.status != "running":
                    return run.status
                run.stop_requested = True
                run.cancellation_token.cancel()
                return "stopping"
            return await run_in_threadpool(self._store.status, run_id)

    async def delete_thread(self, thread_id: str) -> None:
        async with self._changes:
            if self._active is not None and self._active.thread_id == thread_id:
                raise RunInProgress
            await run_in_threadpool(self._store.delete_thread, thread_id)
            self._state_baselines.pop(thread_id, None)

    async def complete(self, run: ChatRun, result: AgentRunResult[str]) -> None:
        if run.status != "running":
            return
        new_messages = result.new_messages()
        await run_in_threadpool(
            self._store.finish_run,
            run.id,
            "completed",
            result.output,
            ModelMessagesTypeAdapter.dump_json(replay_messages(new_messages)),
            _reply_sources(new_messages, result.output),
            self._reply_usage(run, result, new_messages),
            execution=run.execution(),
        )
        run.status = "completed"
        state = run.context.game_state.captured
        if state is not None:
            self._state_baselines.pop(run.thread_id, None)
            if state.status == "live" and state.snapshot is not None:
                self._state_baselines[run.thread_id] = state
                if len(self._state_baselines) > STATE_BASELINE_LIMIT:
                    self._state_baselines.popitem(last=False)

    def _reply_usage(
        self, run: ChatRun, result: AgentRunResult[str], messages: list[ModelMessage]
    ) -> ReplyUsage | None:
        responses = [
            message for message in messages if isinstance(message, ModelResponse)
        ]
        if not responses or any(
            response.provider_name is None
            or response.usage.unmeasured_requests
            or response.usage.total_tokens == 0
            for response in responses
        ):
            return None
        total = result.usage
        last = result.response
        hits = [
            response.usage.details.get(
                "prompt_cache_hit_tokens", response.usage.cache_read_tokens or None
            )
            for response in responses
        ]
        return ReplyUsage(
            model=last.model_name or self._model.name,
            reasoning=run.context.reasoning,
            input_tokens=total.input_tokens,
            output_tokens=total.output_tokens,
            cached_input_tokens=sum(hit for hit in hits if hit is not None)
            if all(hit is not None for hit in hits)
            else None,
            last_request_tokens=last.usage.total_tokens,
            context_limit=self._model.context_limit,
            requests=total.requests,
        )

    async def interrupt(
        self,
        run: ChatRun,
        status: Literal["stopped", "failed"],
        *,
        error: ReplyError | None = None,
    ) -> None:
        if run.status != "running":
            return
        await run_in_threadpool(
            self._store.finish_run,
            run.id,
            status,
            "".join(run.chunks),
            execution=run.execution(error),
        )
        run.status = status

    async def close(self, run: ChatRun) -> None:
        if self._active is not run:
            return
        try:
            if run.status == "running":
                if not run.stop_requested:
                    logger.warning(
                        "Chat stream closed before completion run_id=%s", run.id
                    )
                await self.interrupt(run, "stopped" if run.stop_requested else "failed")
        except Exception as error:
            logger.error(
                "Could not save chat result run_id=%s error=%s",
                run.id,
                type(error).__name__,
            )
            raise
        finally:
            self._active = None
