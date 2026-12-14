import logging
import os
import platform
import socket
import sys
from logging.handlers import RotatingFileHandler
from sqlite3 import Error as SQLiteError
from threading import Thread

from sqlalchemy.exc import SQLAlchemyError
from uvicorn import Config, Server

from issac_backend.agent.models.provider import configured_model
from issac_backend.config import LaunchConfig
from issac_backend.diagnostics import error_details
from issac_backend.main import create_app


def stop_on_stdin_eof(server: Server) -> None:
    while os.read(sys.stdin.fileno(), 4096):
        pass
    server.should_exit = True


def main() -> None:
    config = LaunchConfig.from_cli()
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    logger = logging.getLogger("issac_backend")
    logger.setLevel(logging.INFO)
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            directory = config.data_dir / "logs"
            directory.mkdir(exist_ok=True)
            log = RotatingFileHandler(
                directory / "backend.log",
                maxBytes=512_000,
                backupCount=2,
                encoding="utf-8",
            )
        except OSError:
            log = logging.StreamHandler(sys.stderr)
        log.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        logger.addHandler(log)
        logger.info(
            "Starting backend platform=%s arch=%s",
            platform.system(),
            platform.machine(),
        )
        app = create_app(
            config.token,
            config.data_dir,
            game_bridge=config.game_bridge,
            game_variant=config.game_variant,
            model=configured_model(config.model),
            knowledge_db=config.knowledge_db,
            managed_knowledge_db=config.managed_knowledge_db,
            model_config=config.model,
        )
    except (OSError, ValueError, SQLAlchemyError, SQLiteError) as error:
        logger.error("Backend startup failed %s", error_details(error))
        raise SystemExit(f"Backend startup failed ({type(error).__name__})") from None

    server = Server(
        Config(
            app,
            loop="asyncio",
            http="h11",
            ws="none",
            lifespan="on",
            access_log=False,
            timeout_graceful_shutdown=2,
        )
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        logger.info("Backend listening version=%s", app.version)
        print(listener.getsockname()[1], flush=True)
        Thread(target=stop_on_stdin_eof, args=(server,), daemon=True).start()
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
