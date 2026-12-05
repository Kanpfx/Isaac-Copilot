import asyncio
import json
import os
import secrets
import subprocess
from argparse import ArgumentParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
FROZEN_BACKEND = ROOT / "backend/dist/issac-backend/issac-backend.exe"


class WikiModel(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        replies = [
            message for message in payload["messages"] if message["role"] == "tool"
        ]
        if replies:
            if json.loads(replies[-1]["content"])["status"] != "found":
                self.send_error(422, "Wiki query failed in the frozen backend")
                return
            delta = {"role": "assistant", "content": "Frozen Wiki query succeeded."}
            finish = "stop"
        else:
            delta = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_wiki",
                        "type": "function",
                        "function": {
                            "name": "wiki_search",
                            "arguments": '{"query":"硫磺火"}',
                        },
                    }
                ],
            }
            finish = "tool_calls"
        common = {
            "id": "chatcmpl-smoke",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "wiki-smoke",
        }
        response = (
            "".join(
                "data: " + json.dumps({**common, "choices": [choice]}) + "\n\n"
                for choice in (
                    {"index": 0, "delta": delta, "finish_reason": None},
                    {"index": 0, "delta": {}, "finish_reason": finish},
                )
            ).encode()
            + b"data: [DONE]\n\n"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, _format: str, *_args: object) -> None:
        pass


async def smoke(executable: Path, knowledge: Path | None) -> None:
    test_dir = ROOT / ".dev"
    test_dir.mkdir(exist_ok=True)
    token = secrets.token_urlsafe(24)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ISSAC_", "DEEPSEEK_", "OPENAI_"))
    }
    windows = Path(os.environ["SystemRoot"])
    env["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env["ISSAC_BACKEND_TOKEN"] = token
    model = None
    if knowledge is not None:
        model = ThreadingHTTPServer(("127.0.0.1", 0), WikiModel)
        Thread(target=model.serve_forever, daemon=True).start()
        env.update(
            ISSAC_MODEL_PROVIDER="openai",
            OPENAI_API_KEY="offline-smoke-fixture",
            OPENAI_MODEL="wiki-smoke",
            OPENAI_BASE_URL=f"http://127.0.0.1:{model.server_port}",
        )
    try:
        with TemporaryDirectory(dir=test_dir, prefix="frozen-backend-") as directory:
            args = [str(executable), "--data-dir", directory]
            if knowledge is not None:
                args += ["--knowledge-db", str(knowledge)]
            with (Path(directory) / "startup.log").open("w+b") as log:
                process = await asyncio.create_subprocess_exec(
                    *args,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=log,
                    env=env,
                    cwd=directory,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                assert process.stdout is not None and process.stdin is not None
                try:
                    port = (
                        await asyncio.wait_for(process.stdout.readline(), 20)
                    ).strip()
                    if not port.isdigit():
                        log.seek(0)
                        raise RuntimeError(log.read().decode("utf-8", "replace"))
                    origin = "http://127.0.0.1:" + port.decode()
                    opener = build_opener(ProxyHandler({}))

                    def request(path: str, payload: dict | None = None) -> bytes:
                        with opener.open(
                            Request(
                                origin + path,
                                data=json.dumps(payload).encode() if payload else None,
                                headers={
                                    "Authorization": "Bearer " + token,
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
                    events = request(
                        "/api/agent/runs",
                        {
                            "thread_id": "smoke",
                            "run_id": "run",
                            "message": "Ask the mounted assistant.",
                        },
                    ).decode()
                    assert '"type":"finish"' in events
                    saved = json.loads(request("/api/agent/runs/run"))["reply"]
                    expected = (
                        "Frozen Wiki query succeeded."
                        if model
                        else "Ask the mounted assistant."
                    )
                    assert expected in saved["text"]
                    assert (Path(directory) / "app.db").is_file()
                finally:
                    process.stdin.close()
                    try:
                        await asyncio.wait_for(process.wait(), 6)
                    except TimeoutError:
                        process.kill()
                        await process.wait()
                        raise
                assert process.returncode == 0
    finally:
        if model is not None:
            model.shutdown()
            model.server_close()
    print(
        "Frozen backend passed: startup, SQLite, streaming, result storage and shutdown."
    )
    if knowledge is not None:
        print("Frozen Wiki search passed using the bundled jieba dictionary.")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--backend", type=Path, default=FROZEN_BACKEND)
    parser.add_argument("--knowledge", type=Path)
    options = parser.parse_args()
    asyncio.run(
        smoke(
            options.backend.resolve(strict=True),
            options.knowledge.resolve(strict=True) if options.knowledge else None,
        )
    )
