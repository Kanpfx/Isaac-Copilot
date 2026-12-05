from io import BytesIO
from wave import open as open_wave

import httpx2
from fastapi.testclient import TestClient

from issac_backend.api import voice
from issac_backend.config import ModelConfig
from issac_backend.main import create_app


def test_voice_api_validates_and_transcribes_wav(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ISSAC_MODEL_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/beta")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key")
    audio = BytesIO()
    with open_wave(audio, "wb") as wav:
        wav.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(3200))

    requests = []

    async def asr(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert str(request.url) == voice.ASR_URL
        assert request.headers["Authorization"] == "Bearer fake-key"
        assert b'filename="speech.wav"' in await request.aread()
        assert audio.getvalue() in request.content
        return httpx2.Response(200, json={"text": " 现在是什么楼层？ "})

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        voice.httpx2,
        "AsyncClient",
        lambda **options: async_client(transport=httpx2.MockTransport(asr), **options),
    )
    with TestClient(
        create_app("local-token", tmp_path), base_url="http://127.0.0.1"
    ) as client:
        headers = {"Authorization": "Bearer local-token"}
        path = "/api/voice/transcribe"
        assert client.post(path, content=audio.getvalue()).status_code == 401
        assert "error" in client.post(path, content=b"bad wav", headers=headers).json()
        assert client.post(path, content=audio.getvalue(), headers=headers).json() == {
            "text": "现在是什么楼层？"
        }
        assert client.get("/api/settings", headers=headers).json()["voice_available"]
    assert len(requests) == 1

    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://relay.example.test")
    assert ModelConfig.from_env().speech_key() == ""
    monkeypatch.setenv("ISSAC_MODEL_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "official-key")
    assert ModelConfig.from_env().speech_key() == "official-key"
