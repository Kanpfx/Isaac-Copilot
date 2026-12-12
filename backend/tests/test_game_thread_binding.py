import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ToolReturnPart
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
    current = first
    result: dict[str, object] = {}
    version_instruction = ""

    async def ping(_mailbox: GameMailbox) -> GameState:
        return current

    async def capture(_mailbox: GameMailbox) -> GameState:
        return current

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
                    if line.startswith("- Wiki 默认查询版本")
                )
                yield "Checked."
                return
        yield {
            0: DeltaToolCall(
                name="get_game_state",
                json_args='{"sections":["inventory"],"delta":true}',
            )
        }

    def app_client() -> TestClient:
        return TestClient(
            create_app(
                data_dir=tmp_path,
                game_bridge=tmp_path / "data" / "isaac-agent-bridge",
                model=FunctionModel(stream_function=model),
            )
        )

    def ask(client: TestClient, run: int) -> None:
        response = client.post(
            "/api/agent/runs",
            json={
                "thread_id": "first-chat",
                "run_id": str(run),
                "message": "What do I have?",
            },
        )
        assert response.status_code == 200 and "Checked." in response.text

    with app_client() as client:
        ask(client, 1)
        assert result["mode"] == "full"
        ask(client, 2)
        assert result["mode"] == "delta"

        current = next_game
        ask(client, 3)
        assert result == {"status": "unavailable", "reason": "different_game_run"}
        assert version_instruction == "- Wiki 默认查询版本：忏悔+"

    current = resumed
    with app_client() as reopened:
        ask(reopened, 4)
        assert (
            reopened.get("/api/threads/first-chat").json()["game_run_id"]
            == "first-game"
        )
        assert result["mode"] == "full" and result["reason"] == "no_baseline"
