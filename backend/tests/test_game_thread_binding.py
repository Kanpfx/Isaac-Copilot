import asyncio
from collections.abc import AsyncGenerator
from contextlib import closing
from pathlib import Path
from sqlite3 import connect

import httpx
import pytest
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from issac_backend.game.mailbox import GameMailbox, Message
from issac_backend.game.models import GameState, Snapshot
from issac_backend.main import create_app


def test_mailbox_scopes_saved_id_and_keeps_it_on_continue(tmp_path: Path) -> None:
    raw_id = "1-123-456"

    async def open_run(mailbox: GameMailbox, slot: int, transport_id: str) -> str:
        path = tmp_path / f"save{slot}.dat"
        ready = Message(
            protocol_version=1, type="ready", run_id=transport_id, game_run_id=raw_id
        )
        path.write_text(ready.model_dump_json(), encoding="utf-8")

        async def respond() -> None:
            while True:
                request = Message.model_validate_json(path.read_bytes())
                if request.type == "request":
                    assert request.game_run_id == raw_id
                    reply = request.model_copy(update={"type": "reply", "status": "ok"})
                    path.write_text(reply.model_dump_json(), encoding="utf-8")
                    return
                await asyncio.sleep(0.01)

        _, state = await asyncio.gather(respond(), mailbox.ping())
        assert state.status == "live"
        assert state.snapshot is None and state.game_run_id is not None
        assert raw_id not in state.game_run_id
        return state.game_run_id

    async def check() -> None:
        first = await open_run(GameMailbox(tmp_path), 1, "entry-a")
        continued = await open_run(GameMailbox(tmp_path), 1, "entry-b")
        other_slot = await open_run(GameMailbox(tmp_path), 2, "entry-c")
        assert first == continued
        assert first != other_slot

    asyncio.run(asyncio.wait_for(check(), timeout=5))


def test_conversations_keep_their_run_when_the_game_switches_or_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = Path(__file__).parent / "fixtures/game-bridge/snapshot.json"
    snapshot = Snapshot.model_validate_json(fixture.read_bytes())
    first = GameState(
        status="live",
        game_run_id="first-game",
        run_id="first-entry",
        bridge_session="first-session",
        game_variant="repentance_plus",
        snapshot=snapshot,
    )
    next_game = first.model_copy(
        update={
            "game_run_id": "next-game",
            "run_id": "second-entry",
            "game_variant": "repentance",
        }
    )
    resumed = first.model_copy(
        update={"run_id": "third-entry", "bridge_session": "third-session"}
    )
    current = GameState(status="waiting")
    capture_override: GameState | None = None
    result: dict[str, object] = {}
    version_instruction = ""
    captures = 0

    async def ping(_mailbox: GameMailbox) -> GameState:
        return current

    async def capture(_mailbox: GameMailbox) -> GameState:
        nonlocal captures
        captures += 1
        return capture_override or current

    monkeypatch.setattr(GameMailbox, "state", lambda _mailbox: current)
    monkeypatch.setattr(GameMailbox, "ping", ping)
    monkeypatch.setattr(GameMailbox, "capture", capture)

    async def model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncGenerator[str | dict[int, DeltaToolCall], None]:
        nonlocal result, version_instruction
        for part in messages[-1].parts:
            if isinstance(part, ToolReturnPart):
                result = part.content
                version_instruction = next(
                    line
                    for line in (info.instructions or "").splitlines()
                    if line.startswith("当前游戏版本")
                )
                yield "Checked."
                return
        yield {
            0: DeltaToolCall(
                name="get_game_state",
                json_args='{"sections":["inventory"],"delta":true}',
            )
        }

    def app_client() -> httpx.AsyncClient:
        app = create_app(
            data_dir=tmp_path,
            game_bridge=tmp_path / "data" / "isaac-agent-bridge",
            model=FunctionModel(stream_function=model),
        )
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )

    async def ask(client: httpx.AsyncClient, thread: str, run: int) -> None:
        response = await client.post(
            "/api/agent/runs",
            json={
                "thread_id": thread,
                "run_id": str(run),
                "message": "What do I have?",
            },
        )
        assert response.status_code == 200 and "Checked." in response.text

    async def check() -> None:
        nonlocal current, capture_override
        async with app_client() as client:
            await ask(client, "general", 1)
            current = first
            await ask(client, "first-chat", 2)
            assert result["mode"] == "full"
            await ask(client, "another-chat", 3)
            assert result["reason"] == "no_baseline"
            await ask(client, "first-chat", 4)
            assert result["mode"] == "delta"

            await ask(client, "general", 5)
            assert result == {"status": "unavailable", "reason": "unbound_thread"}
            assert captures == 3

            capture_override = next_game
            await ask(client, "first-chat", 6)
            assert result == {"status": "unavailable", "reason": "different_game_run"}
            capture_override = None
            current = next_game
            await ask(client, "first-chat", 7)
            assert result == {"status": "unavailable", "reason": "different_game_run"}
            assert version_instruction == "当前游戏版本：忏悔+"

            current = resumed
            await ask(client, "another-chat", 8)
            assert result["mode"] == "full" and result["reason"] == "game_changed"

        async with app_client() as reopened:
            await ask(reopened, "first-chat", 9)
            thread = (await reopened.get("/api/threads/first-chat")).json()
            assert thread["game_run_id"] == "first-game"
            assert result["mode"] == "full" and result["reason"] == "no_baseline"

    asyncio.run(check())
    with closing(connect(tmp_path / "app.db")) as db:
        (saved_messages,) = db.execute(
            "SELECT model_messages FROM runs WHERE id = ?", ("2",)
        ).fetchone()
    assert [
        part.content
        for message in ModelMessagesTypeAdapter.validate_json(saved_messages)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ] == [{"status": "historical", "snapshot": None}]
