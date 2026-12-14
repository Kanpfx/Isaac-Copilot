import sqlite3
from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx2
from backend.scripts.build_knowledge import SCHEMA
from fastapi.testclient import TestClient

from issac_backend.api import knowledge
from issac_backend.knowledge.database import KNOWLEDGE_VERSION, knowledge_status
from issac_backend.main import create_app

TAG = f"v{version('issac-backend')}"
REPOSITORY = "Kanpfx/Isaac-Copilot"
RELEASE = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download/{TAG}/knowledge.zip"
NOTICE_NAME = "DATA.txt"
LICENSE = f"https://github.com/{REPOSITORY}/blob/{TAG}/data/knowledge/{NOTICE_NAME}"
NOTICE = b"Wiki attribution and license notice"


def write_database(path: Path, title: str) -> bytes:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(SCHEMA)
        connection.execute(f"PRAGMA user_version = {KNOWLEDGE_VERSION}")
        connection.execute("INSERT INTO pages VALUES (?, ?)", (1, title))
    return path.read_bytes()


def zip_database(database: bytes, license_name: str = NOTICE_NAME) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("knowledge.db", database)
        archive.writestr(license_name, NOTICE)
    return output.getvalue()


def test_release_not_available_and_authentication(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    status = 404

    def serve(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == RELEASE
        return httpx2.Response(
            status, headers={"x-ratelimit-remaining": "0"}, text="private-body"
        )

    monkeypatch.setattr(
        knowledge,
        "_client",
        lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(serve)),
    )
    target = tmp_path / "local" / "knowledge.db"
    app = create_app(
        "token", tmp_path / "user", knowledge_db=target, managed_knowledge_db=target
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/knowledge").status_code == 401
        client.headers["Authorization"] = "Bearer token"
        assert client.get("/api/knowledge").json() == {
            "status": "missing",
            "downloadAvailable": True,
        }
        assert client.get("/api/knowledge/release").json()["ok"] is False
        assert (
            client.post("/api/knowledge/install", json={"revision": "0" * 64}).json()[
                "ok"
            ]
            is False
        )
        status = 403
        assert client.get("/api/knowledge/release").json()["ok"] is False
        assert "http_status=403 reason=rate_limit" in caplog.text
        assert "private-body" not in caplog.text
    assert not target.parent.exists()


def test_install_checks_release_archive_and_sqlite(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "local" / "knowledge.db"
    target.parent.mkdir()
    original = write_database(target, "Old")
    old_notice = target.with_name(NOTICE_NAME)
    old_notice.write_bytes(b"Previous notice")
    database = write_database(tmp_path / "download.db", "New")
    archive = zip_database(database)
    payload = archive
    asset = {"name": "knowledge.zip", "state": "uploaded"}
    file_requests = 0

    def publish(content: bytes) -> None:
        nonlocal payload
        payload = content
        asset.update(size=len(content), digest=f"sha256:{sha256(content).hexdigest()}")

    def serve(request: httpx2.Request) -> httpx2.Response:
        nonlocal file_requests
        if str(request.url) == RELEASE:
            return httpx2.Response(200, json={"assets": [{"name": "setup.exe"}, asset]})
        assert str(request.url) == DOWNLOAD
        file_requests += 1
        return httpx2.Response(200, content=payload)

    monkeypatch.setattr(
        knowledge,
        "_client",
        lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(serve)),
    )

    app = create_app(
        data_dir=tmp_path / "user", knowledge_db=target, managed_knowledge_db=target
    )
    with TestClient(app) as client:

        def review() -> dict:
            return client.get("/api/knowledge/release").json()

        def install(release: dict) -> dict:
            return client.post(
                "/api/knowledge/install", json={"revision": release["revision"]}
            ).json()

        def assert_previous_install() -> None:
            assert target.read_bytes() == original
            assert old_notice.read_bytes() == b"Previous notice"
            assert set(target.parent.iterdir()) == {target, old_notice}

        publish(archive)
        release = review()
        assert release["licenseUrl"] == LICENSE
        assert release["version"] == TAG
        assert release["size"] == len(archive)
        asset["digest"] = "sha256:" + "0" * 64
        assert install(release)["ok"] is False
        assert file_requests == 0
        assert install(review())["ok"] is False
        assert_previous_install()

        publish(archive)
        asset["size"] = len(archive) + 1
        assert install(review())["ok"] is False
        assert_previous_install()

        for invalid in (
            zip_database(database, f"../{NOTICE_NAME}"),
            zip_database(b"invalid SQLite database"),
        ):
            publish(invalid)
            assert install(review())["ok"] is False
            assert_previous_install()

        publish(archive)
        replace = Path.replace

        def locked_database(path: Path, destination: Path) -> Path:
            if destination == target:
                raise PermissionError
            return replace(path, destination)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "replace", locked_database)
            assert install(review())["ok"] is False
        assert_previous_install()

        assert install(review()) == {"ok": True, "version": TAG}
        assert target.read_bytes() == database
        assert old_notice.read_bytes() == NOTICE
        assert knowledge_status(target) == "ready"
        assert set(target.parent.iterdir()) == {target, old_notice}
