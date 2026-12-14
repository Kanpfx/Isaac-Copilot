import logging
from asyncio import Lock, sleep
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from os import fstat
from os.path import normcase
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .models import MAILBOX_SNAPSHOT_SCHEMA, GameState, GameVariant, Snapshot

PING_INTERVAL = 5.0
REPLY_TIMEOUT = 1.5
STALE_AFTER = 2 * PING_INTERVAL + REPLY_TIMEOUT
MAX_MESSAGE_BYTES = 262_144
Command = Literal["ping", "snapshot"]
logger = logging.getLogger(__name__)


class Message(BaseModel):
    model_config = ConfigDict(strict=True)
    protocol_version: Literal[1]
    type: Literal["ready", "closed", "request", "reply"]
    run_id: Annotated[str, Field(min_length=1, max_length=64)]
    game_run_id: Annotated[
        str, Field(pattern=r"^[1-9][0-9]{0,14}-[0-9]{1,10}-[0-9]{1,10}$")
    ]
    game_variant: GameVariant | None = None
    generation: Annotated[str, Field(pattern=r"^[0-9]{1,20}$")] | None = None
    request_id: str | None = None
    command: Command | None = None
    status: Literal["ok", "error"] | None = None
    seq: Annotated[int, Field(ge=1)] | None = None
    snapshot: dict[str, object] | None = None
    snapshot_schema: int | None = None


@dataclass(frozen=True)
class Slot:
    path: Path
    generation: int
    raw: bytes
    message: Message

    @property
    def run(self) -> tuple[Path, int, str]:
        return self.path, self.generation, self.message.run_id


def _read_slot(path: Path) -> Slot | None:
    try:
        with path.open("rb") as file:
            modified = fstat(file.fileno()).st_mtime_ns
            raw = file.read(MAX_MESSAGE_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("Oversized mailbox message")
    message = Message.model_validate_json(raw)
    if message.type in ("ready", "closed"):
        generation = modified
    elif message.generation is not None:
        # Keep the original ready timestamp so replies cannot reactivate an older slot.
        generation = int(message.generation)
    else:
        raise ValueError("Missing mailbox generation")
    return Slot(path, generation, raw, message)


def _latest_slot(paths: list[Path]) -> tuple[Slot | None, str | None]:
    latest = None
    issue = None
    for path in paths:
        try:
            slot = _read_slot(path)
        except OSError:
            issue = "read_error"
            continue
        except ValueError:
            issue = "invalid_message"
            continue
        if slot is not None and (latest is None or slot.generation > latest.generation):
            latest = slot
    return latest, issue


def _write_request(slot: Slot, message: Message) -> bool:
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            dir=slot.path.parent, prefix=".request-", delete=False
        ) as file:
            temporary = Path(file.name)
            file.write(message.model_dump_json(exclude_none=True).encode())
        latest = _read_slot(slot.path)
        if latest is None or latest.run != slot.run or latest.raw != slot.raw:
            return False
        temporary.replace(slot.path)
        return True
    except (OSError, ValueError):
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _validate_snapshot(payload: dict[str, object] | None) -> Snapshot:
    try:
        return Snapshot.model_validate(payload)
    except ValidationError as error:
        if payload is None:
            raise
        optional = {
            ("run", "map"),
            ("run", "room", "pickups"),
            ("run", "room", "enemies"),
            ("run", "room", "doors"),
            ("run", "room", "tinted_rocks"),
            ("run", "item_pool"),
            ("run", "stats"),
        }
        invalid = set()
        for failure in error.errors(include_input=False):
            location = failure["loc"]
            if location[:2] in optional:
                invalid.add(location[:2])
            elif location[:3] in optional or (
                len(location) >= 3
                and location[0] == "players"
                and isinstance(location[1], int)
                and location[2] in {"inventory", "stats", "resources", "health"}
            ):
                invalid.add(location[:3])
            else:
                raise
        sanitized = deepcopy(payload)
        for location in invalid:
            parent = sanitized
            for key in location[:-1]:
                parent = parent[key]
            parent[location[-1]] = None
        logger.warning(
            "Game bridge snapshot fields unavailable: %s",
            sorted(".".join(map(str, path)) for path in invalid),
        )
        return Snapshot.model_validate(sanitized)


class GameMailbox:
    def __init__(self, directory: Path) -> None:
        self._paths = [directory / f"save{index}.dat" for index in (1, 2, 3)]
        self._directory_key = normcase(str(directory.resolve()))
        self._lock = Lock()
        self._run: tuple[Path, int, str] | None = None
        self._variant: GameVariant | None = None
        self._game_run_id: str | None = None
        self._last_seen: float | None = None
        self._connection_epoch = 0
        self._last_snapshot: GameState | None = None
        self._captured_at = 0.0
        self._issue: str | None = None

    def state(self) -> GameState:
        if self._last_seen is None:
            return GameState(status="waiting", game_variant=self._variant)
        now = monotonic()
        if now - self._last_seen >= STALE_AFTER:
            return GameState(status="stale", game_variant=self._variant)
        if self._last_snapshot is not None and now - self._captured_at < 15:
            return self._last_snapshot
        return GameState(
            status="live", game_variant=self._variant, game_run_id=self._game_run_id
        )

    def _report(self, issue: str | None) -> None:
        if issue != self._issue:
            if issue is not None:
                logger.warning("Game bridge issue=%s", issue)
            else:
                logger.info("Game bridge issue cleared previous=%s", self._issue)
            self._issue = issue

    async def _select(self) -> Slot | None:
        slot, issue = await run_in_threadpool(_latest_slot, self._paths)
        if slot is None and issue is not None:
            self._report(issue)
            return None
        run = slot.run if slot is not None and slot.message.type != "closed" else None
        if run != self._run:
            if self._last_seen is not None:
                logger.info("Game bridge disconnected")
            self._run = run
            self._game_run_id = None
            self._last_seen = None
            self._last_snapshot = None
        self._variant = slot.message.game_variant if slot is not None else None
        if run is None:
            self._report(None)
        return slot if run is not None else None

    async def _exchange(self, command: Command) -> Message | None:
        slot = await self._select()
        if slot is None:
            return None
        request = Message(
            protocol_version=1,
            type="request",
            run_id=slot.message.run_id,
            game_run_id=slot.message.game_run_id,
            game_variant=slot.message.game_variant,
            generation=str(slot.generation),
            request_id=uuid4().hex,
            command=command,
        )
        for _ in range(3):
            if await run_in_threadpool(_write_request, slot, request):
                break
            await sleep(0.05)
            current = await self._select()
            if current is None or current.run != slot.run:
                return None
            slot = current
        else:
            self._report("write_failed")
            return None

        deadline = monotonic() + REPLY_TIMEOUT
        issue = "no_reply"
        while monotonic() < deadline:
            try:
                reply = await run_in_threadpool(_read_slot, slot.path)
            except OSError:
                issue = "read_error"
                reply = None
            except ValueError:
                issue = "invalid_message"
                reply = None
            if reply is not None:
                if reply.run != slot.run or reply.message.type == "closed":
                    await self._select()
                    return None
                message = reply.message
                if (
                    message.type == "reply"
                    and message.request_id == request.request_id
                    and message.command == command
                    and message.game_run_id == request.game_run_id
                    and message.status is not None
                ):
                    received = monotonic()
                    if (
                        self._last_seen is not None
                        and received - self._last_seen >= STALE_AFTER
                    ):
                        self._connection_epoch += 1
                        self._last_snapshot = None
                    if (
                        self._last_seen is None
                        or received - self._last_seen >= STALE_AFTER
                    ):
                        logger.info(
                            "Game bridge connected variant=%s", message.game_variant
                        )
                    self._last_seen = received
                    self._variant = message.game_variant
                    # Scope the saved ID to this installation and slot, and keep its seed private.
                    self._game_run_id = uuid5(
                        NAMESPACE_URL,
                        f"{self._directory_key}/{slot.path.name}/{message.game_run_id}",
                    ).hex
                    return message
            await sleep(0.05)
        self._report(issue)
        return None

    async def ping(self) -> GameState:
        async with self._lock:
            reply = await self._exchange("ping")
            if reply is None:
                return self._unanswered()
            if reply.status != "ok":
                self._report("ping_failed")
                return GameState(status="unavailable", game_variant=self._variant)
            if self._issue != "snapshot_failed":
                self._report(None)
            return self.state()

    async def capture(self) -> GameState:
        async with self._lock:
            reply = await self._exchange("snapshot")
            if reply is None:
                return self._unanswered()
            if reply.status != "ok" or reply.seq is None:
                self._report("snapshot_failed")
                return GameState(status="unavailable", game_variant=self._variant)
            if reply.snapshot_schema != MAILBOX_SNAPSHOT_SCHEMA:
                self._report("unsupported_snapshot")
                return GameState(status="unavailable", game_variant=self._variant)
            try:
                snapshot = _validate_snapshot(reply.snapshot)
            except ValidationError:
                self._report("snapshot_failed")
                return GameState(status="unavailable", game_variant=self._variant)
            self._report(None)
            self._captured_at = monotonic()
            self._last_snapshot = GameState(
                status="live",
                snapshot=snapshot,
                game_variant=snapshot.run.game_variant or self._variant,
                run_id=reply.run_id,
                game_run_id=self._game_run_id,
                seq=reply.seq,
                observed_at=datetime.now(UTC),
                bridge_session=f"{reply.generation}:{self._connection_epoch}",
            )
            return self._last_snapshot

    def _unanswered(self) -> GameState:
        return GameState(
            status="stale" if self._run is not None else "waiting",
            game_variant=self._variant,
        )

    async def follow(self) -> None:
        while True:
            delay = (self._last_seen or 0) + PING_INTERVAL - monotonic()
            if self._last_seen is not None and delay > 0:
                await sleep(delay)
                continue
            if not self._lock.locked():
                await self.ping()
            await sleep(PING_INTERVAL)
