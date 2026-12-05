from contextlib import closing
from pathlib import Path
from sqlite3 import connect

import pytest
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from issac_backend.chat import store as chat_store
from issac_backend.chat.store import ChatStore
from issac_backend.settings import Preferences


def test_store_preserves_saved_data_and_recovers_running_turn(tmp_path):
    store = ChatStore(tmp_path, default_web_search=True)
    assert store.preferences().default_web_search is True
    store.save_preferences(Preferences(name="本地玩家", default_web_search=True))
    store.start_run("saved-run", "thread-a", "Saved question")
    store.finish_run("saved-run", "completed", "Saved answer")
    store.start_run("new-run", "thread-a", "Next question")

    reopened = ChatStore(tmp_path)
    assert reopened.preferences().name == "本地玩家"
    assert reopened.preferences().default_web_search is True
    thread = reopened.thread("thread-a")
    assert [message.id for message in thread.messages] == [
        "saved-run",
        "saved-run-reply",
        "new-run",
        "new-run-reply",
    ]
    assert thread.messages[-1].status == "failed"
    assert [
        part.content
        for turn in reopened.model_history("thread-a")
        for part in turn.parts
    ] == ["Saved question", "Saved answer"]
    reopened.start_run("other-run", "thread-b", "Keep this thread")
    reopened.delete_thread("thread-a")
    reopened.delete_thread("thread-a")

    reopened = ChatStore(tmp_path)
    assert [thread.id for thread in reopened.list_threads()] == ["thread-b"]
    assert reopened.status("saved-run") is None
    assert reopened.status("new-run") is None


def test_failed_initialization_rolls_back_and_can_retry(tmp_path, monkeypatch) -> None:
    metadata = chat_store.database.metadata
    create_all = metadata.create_all

    def interrupted_initialization(connection):
        create_all(connection)
        raise RuntimeError("Interrupted initialization")

    with monkeypatch.context() as patch:
        patch.setattr(metadata, "create_all", interrupted_initialization)
        with pytest.raises(RuntimeError, match="Interrupted initialization"):
            ChatStore(tmp_path)

    with closing(connect(tmp_path / "app.db")) as db:
        assert (
            db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
            == []
        )
    with ChatStore(tmp_path).engine.connect() as db:
        assert db.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


def test_model_history_limits_complete_turns_and_replaces_old_snapshots(
    tmp_path, monkeypatch
):
    store = ChatStore(tmp_path)
    monkeypatch.setattr(chat_store, "HISTORY_TURNS", 2)
    for index in range(3):
        question = f"Question {index}"
        run_id = str(index)
        store.start_run(run_id, "thread", question)
        messages = [
            ModelRequest(parts=[UserPromptPart(question)]),
            ModelResponse(parts=[ToolCallPart("get_game_state", {}, "snapshot")]),
            ModelRequest(
                parts=[ToolReturnPart("get_game_state", {"seed": "old"}, "snapshot")]
            ),
            ModelResponse(parts=[TextPart(f"Reply {index}")]),
        ]
        store.finish_run(
            run_id,
            "completed",
            f"Reply {index}",
            ModelMessagesTypeAdapter.dump_json(messages),
        )

    history = store.model_history("thread")
    assert [
        part.content
        for message in history
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ] == [
        "Question 1",
        "Question 2",
    ]
    for turn in (history[:4], history[4:]):
        call, returned = turn[1].parts[0], turn[2].parts[0]
        assert call.tool_call_id == returned.tool_call_id
        assert returned.content == {"status": "historical", "snapshot": None}
    assert len(store.thread("thread").messages) == 6

    monkeypatch.setattr(chat_store, "HISTORY_BYTES", 1)
    assert store.model_history("thread") == []


def test_model_history_prioritizes_dialogue_over_large_tool_results(
    tmp_path: Path,
) -> None:
    store = ChatStore(tmp_path)
    dialogue = [
        ("恶魔房何时出现？", "常规开启率受楼层和受伤情况影响。"),
        ("具体是哪些条件？", "楼层和伤害类型都会影响判断。"),
    ]
    for index, (question, answer) in enumerate(dialogue):
        run_id = f"wiki-{index}"
        store.start_run(run_id, "thread", question)
        messages = [
            ModelRequest(parts=[UserPromptPart(question)]),
            ModelResponse(parts=[ToolCallPart("wiki_read", {"page_id": 1}, run_id)]),
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        "wiki_read",
                        {"markdown": "条" * (chat_store.HISTORY_BYTES // 3)},
                        run_id,
                    )
                ]
            ),
            ModelResponse(parts=[TextPart(answer)]),
        ]
        store.finish_run(
            run_id, "completed", answer, ModelMessagesTypeAdapter.dump_json(messages)
        )

    history = store.model_history("thread")
    assert [part.content for message in history for part in message.parts] == [
        text for turn in dialogue for text in turn
    ]
    assert len(ModelMessagesTypeAdapter.dump_json(history)) <= chat_store.HISTORY_BYTES
