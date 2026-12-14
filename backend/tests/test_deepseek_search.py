import asyncio
import json
from itertools import pairwise
from pathlib import Path

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

from issac_backend.agent.models.deepseek_search import DeepSeekSearchModel
from issac_backend.agent.models.provider import configured_model
from issac_backend.config import ModelConfig
from issac_backend.main import create_app


def completion(*choices: tuple[dict, str | None]) -> httpx2.Response:
    chunks = [
        {
            "id": "test-completion",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "deepseek-flash",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        for delta, finish in choices
    ]
    return httpx2.Response(
        200,
        text="".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
        + "data: [DONE]\n\n",
        headers={"content-type": "text/event-stream"},
    )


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


def test_openrouter_uses_native_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSAC_MODEL_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4o")
    model = configured_model()
    assert isinstance(model, OpenRouterModel)
    assert model.system == "openrouter"
    assert model.base_url.rstrip("/") == "https://openrouter.ai/api/v1"


def test_connection_probe_checks_draft_model_without_activating_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    target = {
        "provider": "openai",
        "model": "vendor/local",
        "base_url": "http://[::1]:1234/v1",
        "api_key": "test-key",
    }
    requests: list[httpx2.Request] = []
    chunk = {
        "tool_calls": [
            {
                "index": 0,
                "id": "probe-call",
                "type": "function",
                "function": {"name": "connection_check", "arguments": "{}"},
            }
        ]
    }
    response = completion((chunk, "tool_calls"))

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert request.url == httpx2.URL("http://[::1]:1234/v1/chat/completions")
        assert request.headers["Authorization"] == "Bearer test-key"
        assert json.loads(request.content)["model"] == target["model"]
        return response

    def model_client(**options) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(respond), **options)

    monkeypatch.setattr(
        "issac_backend.agent.models.provider.DefaultAsyncHttpxClient", model_client
    )
    demo = ModelConfig("deepseek", "", None, "")
    with TestClient(create_app(data_dir=tmp_path, model_config=demo)) as client:
        path = "/api/settings/test-model"
        assert client.post(path).status_code == 422
        assert (
            client.post(
                path, json={**target, "base_url": "http://relay.example.test/v1"}
            ).status_code
            == 422
        )
        assert not requests
        assert client.post(path, json=target).json()["ok"]

        response = completion(({"content": "OK"}, "stop"))
        assert not client.post(path, json=target).json()["ok"]
        assert "reason=no_tool_call" in caplog.text
        response = httpx2.Response(401, json={"error": {"message": "private-detail"}})
        assert not client.post(path, json=target).json()["ok"]
        assert "http_status=401" in caplog.text
        assert "model=vendor/local" in caplog.text
        assert "test-key" not in caplog.text
        assert "private-detail" not in caplog.text
        response = httpx2.Response(307, headers={"Location": "http://redirect.test"})
        assert not client.post(path, json=target).json()["ok"]
        assert len(requests) == 4
        assert client.get("/api/settings").json()["model"]["name"] == "本地演示"


def test_native_search_and_local_tools_share_the_conversation(tmp_path: Path) -> None:
    source = {"url": "https://example.test/wiki", "title": "Wiki source"}
    answer = "Checked the Wiki."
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
    tool_call = {
        "index": 0,
        "id": "call_state",
        "type": "function",
        "function": {"name": "get_game_state", "arguments": "{}"},
    }
    requests: list[dict] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert [tool["type"] for tool in body["tools"]] == [
            "function",
            "deepseek_web_search",
        ]
        assert body["thinking"] == {"type": "enabled"}
        if len(requests) == 1:
            return completion(
                ({"reasoning_content": "Check the run."}, None),
                ({"content": "Let me check the room."}, None),
                ({"tool_calls": [tool_call]}, None),
                ({"server_tool_calls": search_calls}, "tool_calls"),
            )

        [previous] = [
            message for message in body["messages"] if "server_tool_calls" in message
        ]
        assert previous["server_tool_calls"] == search_calls
        assert previous["reasoning_content"] == "Check the run."
        [result] = [
            message for message in body["messages"] if message["role"] == "tool"
        ]
        assert result["tool_call_id"] == "call_state"
        assert json.loads(result["content"])["reason"] == "unbound_thread"
        citation = {
            "type": "url_citation",
            "url_citation": {**source, "start_index": 0, "end_index": len(answer)},
        }
        return completion(
            ({"content": answer}, None), ({"annotations": [citation]}, "stop")
        )

    async def check() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as sdk:
            model = DeepSeekSearchModel(
                "deepseek-flash",
                provider=DeepSeekProvider(
                    api_key="test-key", base_url="https://example.test", http_client=sdk
                ),
            )
            app = create_app(
                data_dir=tmp_path,
                model=model,
                knowledge_db=tmp_path / "missing-knowledge.db",
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/api/agent/runs",
                    json={
                        "thread_id": "search",
                        "run_id": "run",
                        "reasoning": "deep",
                        "web_search": True,
                        "message": "Check the run.",
                    },
                )
                assert response.status_code == 200
                assert '"type":"text-reset"' in response.text
                assert '"type":"finish"' in response.text
                reply = (await client.get("/api/agent/runs/run")).json()["reply"]
                assert reply["text"] == answer
                assert reply["sources"] == [source]
                assert [step["type"] for step in reply["execution"]["steps"]] == [
                    "reasoning",
                    "tool",
                ]

    asyncio.run(check())
    assert len(requests) == 2


def test_prompt_updates_keep_the_request_prefix(tmp_path: Path) -> None:
    requests: list[dict] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(json.loads(request.content))
        return completion(({"content": "Checked."}, "stop"))

    async def check() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as sdk:
            model = DeepSeekSearchModel(
                "deepseek-flash",
                provider=DeepSeekProvider(
                    api_key="test-key", base_url="https://example.test", http_client=sdk
                ),
            )
            app = create_app(data_dir=tmp_path, model=model)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                for turn in range(1, 5):
                    if turn == 3:
                        saved = await client.put(
                            "/api/settings", json={"style": "guiding"}
                        )
                        assert saved.status_code == 200
                    response = await client.post(
                        "/api/agent/runs",
                        json={
                            "thread_id": "prompt",
                            "run_id": str(turn),
                            "reasoning": "fast",
                            "message": f"Question {turn}",
                        },
                    )
                    assert '"type":"finish"' in response.text

    asyncio.run(check())
    first, second, changed, unchanged = requests
    assert first["tools"] == second["tools"] == changed["tools"] == unchanged["tools"]
    baseline = first["messages"]
    assert any("## 应用状态" in message["content"] for message in baseline)
    assert any("## 用户偏好" in message["content"] for message in baseline)
    for previous, following in pairwise(requests):
        prior = previous["messages"]
        assert following["messages"][: len(prior)] == prior

    followup = second["messages"][len(baseline) :]
    assert followup[-1] == {"role": "user", "content": "Question 2"}
    assert len(followup) == 2
    update = changed["messages"][len(second["messages"]) :]
    assert {"role": "user", "content": "Question 3"} in update
    assert sum("交流口吻：热心指导" in message["content"] for message in update) == 1
    assert all("## 应用状态" not in message["content"] for message in update)
    again = unchanged["messages"][len(changed["messages"]) :]
    assert again[-1] == {"role": "user", "content": "Question 4"}
    assert len(again) == 2
