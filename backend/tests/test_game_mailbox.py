import asyncio
import json
from pathlib import Path
from typing import Literal

from issac_backend.agent.context import TurnGameState
from issac_backend.game import mailbox as bridge
from issac_backend.game.mailbox import GameMailbox, Message
from issac_backend.game.models import MAILBOX_SNAPSHOT_SCHEMA, GameState


def test_serial_requests_use_the_current_slot_and_freeze_one_capture(
    tmp_path: Path,
) -> None:
    first = tmp_path / "save1.dat"
    second = tmp_path / "save2.dat"
    fixture = Path(__file__).parent / "fixtures/game-bridge/snapshot.json"
    snapshot = json.loads(fixture.read_text(encoding="utf-8"))
    mailbox = GameMailbox(tmp_path)

    def mark(path: Path, run_id: str, kind: Literal["ready", "closed"]) -> None:
        path.write_text(
            Message(
                protocol_version=1, type=kind, run_id=run_id, game_run_id="1-123-456"
            ).model_dump_json()
        )

    async def answer(path: Path, command: str) -> None:
        while True:
            request = Message.model_validate_json(path.read_bytes())
            if request.type == "request":
                assert request.command == command
                break
            await asyncio.sleep(0.01)
        reply = request.model_copy(
            update={"type": "reply", "status": "ok", "game_variant": "repentance_plus"}
        )
        # An unrelated reply must not settle this request.
        path.write_text(
            reply.model_copy(update={"request_id": "late"}).model_dump_json()
        )
        await asyncio.sleep(0.08)
        if command == "snapshot":
            reply = reply.model_copy(
                update={
                    "seq": 1,
                    "snapshot": snapshot,
                    "snapshot_schema": MAILBOX_SNAPSHOT_SCHEMA,
                }
            )
        path.write_text(reply.model_dump_json())

    async def check() -> None:
        mark(first, "old-run", "ready")
        _, connected = await asyncio.gather(answer(first, "ping"), mailbox.ping())
        assert connected.status == "live" and connected.snapshot is None
        assert connected.game_variant == "repentance_plus"

        mark(second, "new-run", "ready")
        # Updating the old file does not give it a newer run generation.
        first.write_bytes(first.read_bytes())

        calls = 0

        async def capture() -> GameState:
            nonlocal calls
            calls += 1
            return await mailbox.capture()

        turn = TurnGameState(capture, None)
        assert calls == 0
        _, state, reused = await asyncio.gather(
            answer(second, "snapshot"), turn.capture(), turn.capture()
        )
        assert calls == 1
        assert state is reused and state.snapshot is not None
        assert state.run_id == "new-run"
        assert not list(tmp_path.glob(".request-*"))

        mark(second, "new-run", "closed")
        assert (await mailbox.ping()).status == "waiting"
        assert mailbox.state().snapshot is None

    asyncio.run(asyncio.wait_for(check(), timeout=5))


def test_mailbox_recovers_from_read_error_and_timeout(tmp_path, monkeypatch, caplog):
    path = tmp_path / "save1.dat"
    ready = Message(
        protocol_version=1, type="ready", run_id="active", game_run_id="1-123-456"
    )
    path.write_text(ready.model_dump_json())
    mailbox = GameMailbox(tmp_path)
    read_slot = bridge._read_slot
    blocked = True

    def read(candidate: Path):
        if blocked and candidate == path:
            raise PermissionError
        return read_slot(candidate)

    async def answer():
        while True:
            request = Message.model_validate_json(path.read_bytes())
            if request.type == "request":
                reply = request.model_copy(update={"type": "reply", "status": "ok"})
                path.write_text(reply.model_dump_json())
                return
            await asyncio.sleep(0.005)

    async def check():
        nonlocal blocked
        assert (await mailbox.ping()).status == "waiting"
        assert "issue=read_error" in caplog.text
        blocked = False
        monkeypatch.setattr(bridge, "REPLY_TIMEOUT", 0.06)
        assert (await mailbox.ping()).status == "stale"
        assert "issue=no_reply" in caplog.text
        path.write_text(ready.model_dump_json())
        monkeypatch.setattr(bridge, "REPLY_TIMEOUT", 1.0)
        _, state = await asyncio.gather(answer(), mailbox.ping())
        assert state.status == "live"

    monkeypatch.setattr(bridge, "_read_slot", read)
    asyncio.run(asyncio.wait_for(check(), timeout=5))
