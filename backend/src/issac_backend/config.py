from argparse import ArgumentParser
from dataclasses import dataclass, field
from os import getenv
from pathlib import Path
from typing import Literal, get_args
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl

from .game.models import GameVariant

Provider = Literal["deepseek", "openrouter", "openai"]


def validate_model_base_url(url: AnyHttpUrl) -> AnyHttpUrl:
    if (
        url.username
        or url.password
        or url.query is not None
        or url.fragment is not None
    ):
        raise ValueError(
            "Base URL cannot contain credentials, query parameters or a fragment"
        )
    if url.scheme == "http" and url.host not in {"localhost", "127.0.0.1", "[::1]"}:
        raise ValueError("远程模型服务必须使用 HTTPS，本机回环地址可使用 HTTP。")
    return url


def is_official_deepseek(base_url: str) -> bool:
    try:
        url = urlsplit(base_url)
        return url.scheme == "https" and url.netloc.lower() in {
            "api.deepseek.com",
            "api.deepseek.com:443",
        }
    except ValueError:
        return False


@dataclass(frozen=True)
class ModelConfig:
    provider: Provider
    model: str
    base_url: str | None
    api_key: str = field(repr=False)
    web_search: bool | None = None

    @classmethod
    def from_env(cls) -> "ModelConfig":
        name = getenv("ISSAC_MODEL_PROVIDER")
        provider: Provider = "deepseek"
        if name == "openai" or name == "openrouter":
            provider = name
        prefix = provider.upper()
        search = getenv("DEEPSEEK_WEB_SEARCH")
        return cls(
            provider=provider,
            model=getenv(f"{prefix}_MODEL", "").strip(),
            base_url=getenv(f"{prefix}_BASE_URL", "").strip() or None,
            api_key=getenv(f"{prefix}_API_KEY", "").strip(),
            web_search=None
            if search is None
            else search.strip().lower() in {"true", "1"},
        )

    def speech_key(self) -> str:
        official = (
            self.provider == "deepseek"
            if self.base_url is None
            else is_official_deepseek(self.base_url)
        )
        return self.api_key if official else ""


@dataclass(frozen=True)
class LaunchConfig:
    token: str = field(repr=False)
    data_dir: Path
    game_bridge: Path | None
    game_variant: GameVariant | None
    knowledge_db: Path | None
    managed_knowledge_db: Path | None
    model: ModelConfig

    @classmethod
    def from_cli(cls) -> "LaunchConfig":
        parser = ArgumentParser()
        parser.add_argument("--data-dir", type=Path, required=True)
        parser.add_argument("--game-bridge", type=Path)
        parser.add_argument("--game-variant", choices=get_args(GameVariant))
        parser.add_argument("--knowledge-db", type=Path)
        parser.add_argument("--managed-knowledge-db", type=Path)
        args = parser.parse_args()
        token = getenv("ISSAC_BACKEND_TOKEN")
        if not token:
            parser.error("ISSAC_BACKEND_TOKEN is required")
        return cls(token=token, model=ModelConfig.from_env(), **vars(args))
