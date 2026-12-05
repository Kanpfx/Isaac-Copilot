import json
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models.function import DeltaThinkingPart, DeltaToolCall, FunctionModel

from issac_backend.api import chat
from issac_backend.main import create_app


def test_agent_stream_and_persisted_history(tmp_path: Path) -> None:
    question = "What is the status?"
    body = {"thread_id": "thread-a", "run_id": "run-a", "message": question}
    run_path = "/api/agent/runs"
    thread_path = "/api/threads/thread-a"

    with TestClient(create_app(data_dir=tmp_path)) as client:
        stream = client.post(run_path, json=body)
        assert stream.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in stream.text.splitlines()
            if line.startswith("data: ")
        ]
        assert (events[0]["type"], events[-1]["type"]) == ("start", "finish")
        assert any(event["type"] == "tool" for event in events)
        text = "".join(event["delta"] for event in events if event["type"] == "text")
        assert question in text

        retry = client.post(run_path, json=body)
        assert retry.status_code == 409
        assert retry.json()["detail"] == {"status": "completed"}

    with TestClient(create_app(data_dir=tmp_path)) as reopened:
        [summary] = reopened.get("/api/threads").json()
        user, reply = reopened.get(thread_path).json()["messages"]
        assert user["text"] == summary["preview"] == question
        assert reply["text"] == text
        assert reopened.get(f"{run_path}/run-a").json() == {
            "thread": summary,
            "reply": reply,
        }

        assert reopened.get("/api/threads", params={"q": "what IS"}).json() == [summary]
        assert reopened.get("/api/threads", params={"q": "本地受控"}).json() == [
            summary
        ]
        assert reopened.get("/api/threads", params={"q": "%"}).json() == []
        archived = reopened.patch(
            thread_path, json={"title": "Saved run", "pinned": True, "archived": True}
        ).json()
        assert archived["pinned"] and archived["archived"]
        assert reopened.get("/api/threads", params={"q": "Saved run"}).json() == []
        restored = reopened.patch(thread_path, json={"archived": False}).json()
        assert restored["title"] == "Saved run" and "archived" not in restored

        assert reopened.delete(thread_path).status_code == 204
        assert reopened.get(thread_path).status_code == 404


def test_provider_error_does_not_disclose_response_body(tmp_path, caplog):
    async def model(_messages, _info):
        yield "Partial reply."
        raise ModelHTTPError(429, "test", body={"private": "provider-only-detail"})

    app = create_app(data_dir=tmp_path, model=FunctionModel(stream_function=model))
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={"thread_id": "thread", "run_id": "failed-run", "message": "test"},
        )
        assert '"code":"rate_limit"' in response.text
        assert "provider-only-detail" not in response.text
        reply = client.get("/api/agent/runs/failed-run").json()["reply"]
        assert reply["status"] == "failed"
        assert reply["execution"]["error"] == {
            "code": "rate_limit",
            "message": "模型服务达到请求限制，请稍后重试。",
        }

    assert "run_id=failed-run code=rate_limit" in caplog.text
    assert "provider-only-detail" not in caplog.text


def test_model_timeout_preserves_partial_reply(tmp_path: Path) -> None:
    async def model(_messages, _info):
        yield {0: DeltaThinkingPart(content="Check ")}
        yield {0: DeltaThinkingPart(content="the run.")}
        yield "Partial reply."
        raise TimeoutError

    app = create_app(data_dir=tmp_path, model=FunctionModel(stream_function=model))
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={"thread_id": "thread", "run_id": "expired-run", "message": "test"},
        )
        assert '"code":"timeout"' in response.text
        reply = client.get("/api/agent/runs/expired-run").json()["reply"]
        assert reply["status"] == "failed"
        assert reply["text"] == "Partial reply."
        assert reply["execution"]["steps"] == [
            {"type": "reasoning", "text": "Check the run."}
        ]
        assert reply["execution"]["error"]["code"] == "timeout"


def test_agent_enforces_the_tool_call_budget(tmp_path: Path) -> None:
    requests = 0

    async def model(_messages, _info):
        nonlocal requests
        requests += 1
        if requests > 1:
            yield "Unexpected follow-up request."
            return
        yield {
            index: DeltaToolCall(name="get_game_state", json_args="{}")
            for index in range(chat.MAX_TOOL_CALLS + 1)
        }

    app = create_app(data_dir=tmp_path, model=FunctionModel(stream_function=model))
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={"thread_id": "thread", "run_id": "over-budget", "message": "test"},
        )
        assert '"code":"run_budget"' in response.text
        reply = client.get("/api/agent/runs/over-budget").json()["reply"]
        assert reply["status"] == "failed"
        assert reply["execution"]["error"]["code"] == "run_budget"
    assert requests == 1
