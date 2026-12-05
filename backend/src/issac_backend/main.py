import logging
from asyncio import CancelledError, create_task
from contextlib import asynccontextmanager, suppress
from importlib.metadata import version
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal, cast

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel
from pydantic_ai.models import Model
from pydantic_ai.models.function import FunctionModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent.factory import create_agent
from .agent.models.deepseek_search import DeepSeekModelSettings, DeepSeekSearchModel
from .agent.models.local_model import local_model
from .agent.models.provider import model_info
from .api.chat import chat_router
from .api.settings import settings_router
from .api.threads import threads_router
from .api.voice import voice_router
from .chat.runs import ChatRuns
from .chat.store import APP_DB_NAME, ChatStore
from .config import ModelConfig
from .game.mailbox import GameMailbox
from .game.models import GameState, GameVariant
from .knowledge.database import knowledge_status

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str


def create_app(
    token: str | None = None,
    data_dir: Path | None = None,
    *,
    game_bridge: Path | None = None,
    game_variant: GameVariant | None = None,
    model: Model | None = None,
    knowledge_db: Path | None = None,
    model_config: ModelConfig | None = None,
) -> FastAPI:
    mailbox = GameMailbox(game_bridge) if game_bridge is not None else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = create_task(mailbox.follow()) if mailbox is not None else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(CancelledError):
                    await task

    app = FastAPI(
        title="Issac Backend", version=version("issac-backend"), lifespan=lifespan
    )
    expected = f"Bearer {token}".encode() if token is not None else None
    if expected is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    def check_token(authorization: Annotated[str, Header()] = "") -> None:
        if expected is not None and not compare_digest(
            authorization.encode(), expected
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid backend token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/api/healthz", dependencies=[Depends(check_token)])
    def healthz() -> HealthResponse:
        return HealthResponse(version=app.version)

    def read_game_state() -> GameState:
        return (
            mailbox.state() if mailbox is not None else GameState(status="unavailable")
        )

    async def request_game_state() -> GameState:
        return await mailbox.capture() if mailbox is not None else read_game_state()

    @app.get("/api/game-state", dependencies=[Depends(check_token)])
    async def game_state() -> GameState:
        return read_game_state()

    @app.post("/api/game-bridge/ping", dependencies=[Depends(check_token)])
    async def ping_game_bridge() -> GameState:
        return (
            await mailbox.ping()
            if mailbox is not None
            else GameState(status="unavailable")
        )

    if data_dir is not None:
        if knowledge_db is not None:
            user_db = data_dir / APP_DB_NAME
            same_file = user_db.resolve() == knowledge_db.resolve()
            with suppress(OSError):
                same_file = same_file or user_db.samefile(knowledge_db)
            if same_file:
                raise ValueError("User and knowledge databases must be separate files")
        status = knowledge_status(knowledge_db)
        logger.log(
            logging.INFO if status == "ready" else logging.WARNING,
            "Knowledge database status=%s",
            status,
        )
        config = model_config or ModelConfig.from_env()
        speech_key = config.speech_key()
        default_search = config.web_search
        if default_search is None and isinstance(model, DeepSeekSearchModel):
            settings = cast(DeepSeekModelSettings, model.settings or {})
            default_search = settings.get("deepseek_web_search")
        store = ChatStore(data_dir, default_web_search=default_search)
        agent = create_agent(
            model if model is not None else FunctionModel(stream_function=local_model),
            knowledge_db=knowledge_db if status == "ready" else None,
        )
        info = model_info(model)
        runs = ChatRuns(
            store,
            read_game_state,
            request_game_state,
            info,
            directory_variant=game_variant,
            refresh_game_state=mailbox.ping if mailbox is not None else None,
        )
        for router in (
            chat_router(agent, store, runs, info),
            threads_router(store, runs),
            settings_router(store, model, info, voice_available=bool(speech_key)),
            voice_router(speech_key),
        ):
            app.include_router(router, dependencies=[Depends(check_token)])

    return app


app = create_app()
