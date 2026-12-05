import asyncio
import json
from pathlib import Path

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

from issac_backend.agent.models.deepseek_search import DeepSeekSearchModel
from issac_backend.agent.models.provider import configured_model
from issac_backend.config import ModelConfig
from issac_backend.main import create_app


def test_deepseek_search_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSAC_MODEL_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-flash")
    monkeypatch.delenv("DEEPSEEK_WEB_SEARCH", raising=False)
    model = configured_model()
    assert isinstance(model, DeepSeekSearchModel)
    assert model.settings["deepseek_web_search"] is False

    monkeypatch.setenv("DEEPSEEK_WEB_SEARCH", "true")
    model = configured_model()
    assert isinstance(model, DeepSeekSearchModel)
    assert model.settings["deepseek_web_search"] is True
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://relay.example.test")
    assert type(configured_model()) is OpenAIChatModel


def test_configures_openai_compatible_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSAC_MODEL_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "configured-test-key")
    monkeypatch.setenv("OPENAI_MODEL", "custom/example")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("DEEPSEEK_WEB_SEARCH", "true")

    model = configured_model()
    assert type(model) is OpenAIChatModel
    assert model.system == "openai"
    assert model.model_name == "custom/example"
    assert str(model.base_url).rstrip("/") == "https://example.test/v1"

    monkeypatch.setenv("OPENAI_BASE_URL", "http://relay.example.test/v1")
    with pytest.raises(ValueError, match="HTTPS"):
        configured_model()

    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unused-deepseek-key")
    assert configured_model() is None


def test_connection_probe_checks_draft_model_without_activating_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "base_url": "https://api.deepseek.com",
        "api_key": "test-key",
    }
    path = "/chat/completions"
    status_code = 200
    returns_tool = True
    requests: list[httpx2.URL] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url)
        assert request.url == httpx2.URL(target["base_url"]).copy_with(path=path)
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == target["model"]
        assert body["stream"] is True
        assert [tool["function"]["name"] for tool in body["tools"]] == [
            "connection_check"
        ]
        if target["provider"] == "deepseek":
            assert body["thinking"] == {"type": "disabled"}
        else:
            assert "thinking" not in body and "reasoning_effort" not in body
        if status_code == 307:
            return httpx2.Response(307, headers={"Location": "http://redirect.test"})
        if status_code != 200:
            return httpx2.Response(
                status_code, json={"error": {"message": "private body"}}
            )
        delta = (
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "probe-call",
                        "type": "function",
                        "function": {"name": "connection_check", "arguments": "{}"},
                    }
                ]
            }
            if returns_tool
            else {"content": "OK"}
        )
        chunk = {
            "id": "connection-test",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": target["model"],
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": "tool_calls" if returns_tool else "stop",
                }
            ],
        }
        return httpx2.Response(
            200,
            text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
            headers={"content-type": "text/event-stream"},
        )

    def model_client(*, follow_redirects: bool, trust_env: bool) -> httpx2.AsyncClient:
        assert not follow_redirects
        assert trust_env == target["base_url"].startswith("https://")
        return httpx2.AsyncClient(
            transport=httpx2.MockTransport(respond), follow_redirects=follow_redirects
        )

    monkeypatch.setattr(
        "issac_backend.agent.models.provider.DefaultAsyncHttpxClient", model_client
    )
    with TestClient(create_app(data_dir=tmp_path)) as client:
        success = client.post("/api/settings/test-model", json=target)
        assert success.json() == {
            "ok": True,
            "message": "模型连接成功，支持流式工具调用。",
        }
        target = {
            **target,
            "provider": "openai",
            "model": "vendor/local",
            "base_url": "http://[::1]:1234/v1",
        }
        path = "/v1/chat/completions"
        assert client.post("/api/settings/test-model", json=target).json()["ok"]

        status_code = 307
        request_count = len(requests)
        redirect = client.post("/api/settings/test-model", json=target)
        assert not redirect.json()["ok"]
        assert len(requests) == request_count + 1
        status_code = 200
        returns_tool = False
        text_only = client.post("/api/settings/test-model", json=target)
        assert not text_only.json()["ok"]
        status_code = 401
        failure = client.post("/api/settings/test-model", json=target)
        assert failure.json() == {
            "ok": False,
            "message": "鉴权失败，请检查 API Key 和模型权限。",
        }
        blocked = client.post(
            "/api/settings/test-model",
            json={**target, "base_url": "http://relay.example.test/v1"},
        )
        assert blocked.status_code == 422
        assert client.get("/api/settings").json()["model"]["name"] == "本地演示"


def test_native_search_and_local_tools_share_the_conversation(tmp_path: Path) -> None:
    source = {"url": "https://example.test/wiki", "title": "Wiki source"}
    answer = "Checked the Wiki."
    preamble = "Let me check the room."
    search_calls = [
        {
            "index": 0,
            "calls": [
                {
                    "index": 0,
                    "id": "srvtoolu_test",
                    "type": "deepseek_web_search",
                    "kind": "search",
                    "action": {"type": "search", "queries": ["Wiki"]},
                    "status": "completed",
                    "sources": [{"type": "url", **source}],
                }
            ],
        }
    ]

    requests: list[dict] = []

    def stream_response(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.path == "/chat/completions"
        assert body["stream"] is True
        assert [tool["type"] for tool in body["tools"]] == ["function"] + (
            ["deepseek_web_search"] if len(requests) <= 2 else []
        )
        assert {
            tool["function"]["name"]
            for tool in body["tools"]
            if tool["type"] == "function"
        } == {
            "get_game_state",
        }
        assert body["tool_choice"] == "auto"
        if len(requests) <= 2:
            assert body["thinking"] == {"type": "enabled"}
            assert body["reasoning_effort"] == "high"
            instructions = " ".join(
                message["content"]
                for message in body["messages"]
                if message["role"] == "system"
            )
            assert "复杂规划" in instructions
        else:
            assert body["thinking"] == {"type": "disabled"}

        if len(requests) == 1:
            deltas = [
                ({"reasoning_content": "Check the run "}, None),
                ({"reasoning_content": "before answering."}, None),
                ({"content": preamble}, None),
                (
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_state",
                                "type": "function",
                                "function": {
                                    "name": "get_game_state",
                                    "arguments": "{}",
                                },
                            }
                        ]
                    },
                    None,
                ),
                ({"server_tool_calls": search_calls}, "tool_calls"),
            ]
        else:
            [previous] = [
                message
                for message in body["messages"]
                if "server_tool_calls" in message
            ]
            assert previous["server_tool_calls"] == search_calls
            assert previous["reasoning_content"] == "Check the run before answering."
            assert previous["tool_calls"][0]["function"]["name"] == "get_game_state"
            [tool_result] = [
                message
                for message in body["messages"]
                if message["role"] == "tool"
                and message["tool_call_id"] == previous["tool_calls"][0]["id"]
            ]
            assert json.loads(tool_result["content"]) == {
                "status": "unavailable",
                "reason": "unbound_thread",
            }
            annotations = [
                {
                    "type": "url_citation",
                    "url_citation": {
                        **source,
                        "start_index": 0,
                        "end_index": len(answer),
                    },
                }
            ]
            deltas = [
                ({"content": answer}, None),
                ({"annotations": annotations} if len(requests) == 2 else {}, "stop"),
            ]
            if len(requests) == 2:
                deltas.insert(0, ({"reasoning_content": "Use the tool result."}, None))

        chunks = []
        for delta, finish_reason in deltas:
            chunk = {
                "id": f"mock-{len(requests)}",
                "model": "deepseek-flash",
                "created": 1,
                "object": "chat.completion.chunk",
                "choices": [
                    {"index": 0, "delta": delta, "finish_reason": finish_reason}
                ],
            }
            if finish_reason:
                chunk["usage"] = {
                    "prompt_tokens": 250,
                    "completion_tokens": 10,
                    "total_tokens": 260,
                    **(
                        {"prompt_cache_hit_tokens": 0 if len(requests) == 1 else 180}
                        if len(requests) <= 2
                        else {}
                    ),
                }
            chunks.append(f"data: {json.dumps(chunk)}\n\n")
        return httpx2.Response(
            200,
            text="".join(chunks) + "data: [DONE]\n\n",
            headers={"content-type": "text/event-stream"},
        )

    async def check_chat() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(stream_response)
        ) as sdk:
            model = DeepSeekSearchModel(
                "deepseek-flash",
                provider=DeepSeekProvider(
                    api_key="test-key", base_url="https://example.test", http_client=sdk
                ),
            )
            for run_id in ("first", "follow-up"):
                app = create_app(
                    data_dir=tmp_path,
                    model=model,
                    knowledge_db=tmp_path / "missing-knowledge.db",
                    model_config=ModelConfig("deepseek", "", None, ""),
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    current = (await client.get("/api/settings")).json()
                    if run_id == "first":
                        preferences = current["preferences"]
                        assert preferences["default_web_search"] is False
                        preferences.update(
                            name="Isaac",
                            proficiency="experienced",
                            default_reasoning="deep",
                            default_web_search=True,
                        )
                        assert (
                            await client.put("/api/settings", json=preferences)
                        ).status_code == 200
                    else:
                        assert current["preferences"]["name"] == "Isaac"
                        assert current["preferences"]["default_reasoning"] == "deep"
                        assert current["preferences"]["default_web_search"] is True
                    response = await client.post(
                        "/api/agent/runs",
                        json={
                            "thread_id": "search",
                            "run_id": run_id,
                            "reasoning": "deep" if run_id == "first" else "fast",
                            **({"web_search": False} if run_id == "follow-up" else {}),
                            "message": run_id,
                        },
                    )
                    assert response.status_code == 200
                    assert '"type":"finish"' in response.text
                    assert answer in response.text
                    events = [
                        json.loads(line.removeprefix("data: "))
                        for line in response.text.splitlines()
                        if line.startswith("data: ")
                    ]
                    text_events = [
                        event
                        for event in events
                        if event["type"] in ("text", "text-reset")
                    ]
                    expected = (
                        [{"type": "text", "delta": preamble}, {"type": "text-reset"}]
                        if run_id == "first"
                        else []
                    )
                    assert text_events == [*expected, {"type": "text", "delta": answer}]
                    if run_id == "first":
                        assert [
                            event["delta"]
                            for event in events
                            if event["type"] == "reasoning"
                        ] == [
                            "Check the run ",
                            "before answering.",
                            "Use the tool result.",
                        ]
                    thread = (await client.get("/api/threads/search")).json()
                    assert thread["messages"][-1]["text"] == answer
                    assert thread["messages"][1]["sources"] == [source]
                    execution = thread["messages"][1]["execution"]
                    assert execution["steps"] == [
                        {
                            "type": "reasoning",
                            "text": "Check the run before answering.",
                        },
                        {"type": "tool", "name": "get_game_state", "arguments": "{}"},
                        {"type": "reasoning", "text": "Use the tool result."},
                    ]
                    if run_id == "first":
                        reply = (await client.get("/api/agent/runs/first")).json()[
                            "reply"
                        ]
                        assert reply == thread["messages"][1]
                    assert thread["messages"][1]["usage"] == {
                        "model": "deepseek-flash",
                        "reasoning": "deep",
                        "input_tokens": 500,
                        "output_tokens": 20,
                        "cached_input_tokens": 180,
                        "last_request_tokens": 260,
                        "requests": 2,
                    }

            assert len(requests) == 3
            assert "sources" not in thread["messages"][-1]
            assert "cached_input_tokens" not in thread["messages"][-1]["usage"]
            assert thread["messages"][-1]["execution"]["steps"] == []
            assert thread["messages"][-1]["execution"]["duration_ms"] >= 0

    asyncio.run(check_chat())
