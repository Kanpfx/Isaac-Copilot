from importlib.metadata import version

from fastapi.testclient import TestClient

from issac_backend.config import ModelConfig
from issac_backend.main import create_app


def test_desktop_routes_require_valid_token_and_host(tmp_path) -> None:
    app = create_app("startup-token", tmp_path)
    auth = {"Authorization": "Bearer startup-token"}
    question = {"thread_id": "thread-a", "run_id": "run-a", "message": "hello"}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/healthz").status_code == 401
        assert (
            client.get(
                "/api/healthz", headers={"Authorization": "Bearer wrong-token"}
            ).status_code
            == 401
        )
        assert client.post("/api/agent/runs", json=question).status_code == 401
        assert client.delete("/api/threads/thread-a").status_code == 401
        assert (
            client.get(
                "/api/healthz", headers={**auth, "Host": "example.test"}
            ).status_code
            == 400
        )
        response = client.get("/api/healthz", headers=auth)
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": version("issac-backend")}


def test_saved_preferences_take_precedence_after_restart(tmp_path) -> None:
    with TestClient(
        create_app(
            data_dir=tmp_path, model_config=ModelConfig("deepseek", "", None, "")
        )
    ) as client:
        settings = client.get("/api/settings").json()
        assert settings["model"]["name"] == "本地演示"
        assert settings["voice_available"] is False
        assert settings["preferences"]["default_web_search"] is False
        assert settings["preferences"]["language"] == "system"
        saved = {
            **settings["preferences"],
            "name": "Isaac",
            "theme": "light",
            "language": "en",
            "voice_key": "F8",
        }
        assert client.put("/api/settings", json=saved).status_code == 200

    with TestClient(
        create_app(
            data_dir=tmp_path, model_config=ModelConfig("deepseek", "", None, "", True)
        )
    ) as client:
        assert client.get("/api/settings").json()["preferences"] == saved
