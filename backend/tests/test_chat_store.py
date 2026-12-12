from contextlib import closing
from sqlite3 import connect

import pytest
from pydantic_ai.messages import (
    AgentInstructionSource,
    InstructionDeltaPart,
    InstructionId,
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


def test_store_preserves_saved_data_and_recovers_running_turn(tmp_path):
    store = ChatStore(tmp_path)
    store.start_run("saved-run", "thread-a", "Saved question")
    store.finish_run("saved-run", "completed", "Saved answer")
    store.start_run("new-run", "thread-a", "Next question")

    reopened = ChatStore(tmp_path)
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


def test_model_history_keeps_recent_dialogue_and_compacts_tool_results(
    tmp_path, monkeypatch
):
    store = ChatStore(tmp_path)
    monkeypatch.setattr(chat_store, "HISTORY_TURNS", 2)
    monkeypatch.setattr(chat_store, "HISTORY_BYTES", 4000)
    for index in range(3):
        question = f"Question {index}"
        answer = f"Reply {index}"
        run_id = str(index)
        tool = "wiki_read" if index == 2 else "get_game_state"
        result = {"markdown": "条" * 2000} if index == 2 else {"seed": "old"}
        store.start_run(run_id, "thread", question)
        parts: list[UserPromptPart | InstructionDeltaPart] = [UserPromptPart(question)]
        if index == 2:
            parts.append(
                InstructionDeltaPart(
                    id=InstructionId(
                        AgentInstructionSource(), name="application_status"
                    ),
                    content="Connection changed.",
                )
            )
        messages = [
            ModelRequest(parts=parts),
            ModelResponse(parts=[ToolCallPart(tool, {}, run_id)]),
            ModelRequest(parts=[ToolReturnPart(tool, result, run_id)]),
            ModelResponse(parts=[TextPart(answer)]),
        ]
        store.finish_run(
            run_id, "completed", answer, ModelMessagesTypeAdapter.dump_json(messages)
        )

    history = store.model_history("thread")
    assert [
        part.content
        for message in history
        for part in message.parts
        if isinstance(part, UserPromptPart | TextPart)
    ] == [
        "Question 1",
        "Reply 1",
        "Question 2",
        "Reply 2",
    ]
    [returned] = [
        part
        for message in history
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    assert returned.tool_name == "get_game_state"
    assert returned.content == {"status": "historical", "snapshot": None}
    assert [
        part.content
        for message in history
        for part in message.parts
        if isinstance(part, InstructionDeltaPart)
    ] == ["Connection changed."]
    assert len(store.thread("thread").messages) == 6
    assert len(ModelMessagesTypeAdapter.dump_json(history)) <= chat_store.HISTORY_BYTES
