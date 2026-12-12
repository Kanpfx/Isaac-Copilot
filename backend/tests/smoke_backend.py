import asyncio
import json
import os
import secrets
import subprocess
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

BACKEND = Path(__file__).resolve().parents[1]
FROZEN_BACKEND = BACKEND / "dist/issac-backend/issac-backend.exe"


async def smoke(executable: Path) -> None:
    token = secrets.token_urlsafe(24)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ISSAC_", "DEEPSEEK_", "OPENAI_", "PYTHON"))
    }
    windows = Path(os.environ["SystemRoot"])
    env["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    env["ISSAC_BACKEND_TOKEN"] = token

    work = BACKEND.parent / ".dev"
    work.mkdir(exist_ok=True)
    with (
        TemporaryDirectory(dir=work, prefix="frozen-backend-") as directory,
        (Path(directory) / "startup.log").open("w+b") as log,
    ):
        process = await asyncio.create_subprocess_exec(
            str(executable),
            "--data-dir",
            directory,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=log,
            env=env,
            cwd=directory,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert process.stdout is not None and process.stdin is not None
        try:
            port = (await asyncio.wait_for(process.stdout.readline(), 20)).strip()
            if not port.isdigit():
                log.seek(0)
                raise RuntimeError(log.read().decode("utf-8", "replace"))
            origin = f"http://127.0.0.1:{port.decode()}"
            opener = build_opener(ProxyHandler({}))

            def request(path: str, body: dict[str, str] | None = None) -> bytes:
                with opener.open(
                    Request(
                        origin + path,
                        data=json.dumps(body).encode() if body is not None else None,
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Content-Type": "application/json",
                        },
                    ),
                    timeout=15,
                ) as response:
                    return response.read()

            for attempt in range(30):
                try:
                    assert json.loads(request("/api/healthz"))["status"] == "ok"
                    break
                except URLError:
                    if attempt == 29:
                        raise
                    await asyncio.sleep(0.1)

            question = "Frozen backend smoke test."
            events = request(
                "/api/agent/runs",
                {"thread_id": "smoke", "run_id": "run", "message": question},
            )
            assert b'"type":"finish"' in events
            reply = json.loads(request("/api/agent/runs/run"))["reply"]
            assert question in reply["text"]
        finally:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 6)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise
        assert process.returncode == 0
    print("Frozen backend passed: startup, chat and shutdown.")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--backend", type=Path, default=FROZEN_BACKEND)
    options = parser.parse_args()
    asyncio.run(smoke(options.backend.resolve(strict=True)))
