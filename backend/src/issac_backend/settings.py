from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
)

from .config import Provider, validate_model_base_url

Proficiency = Literal["beginner", "experienced"]
InteractionStyle = Literal["professional", "guiding"]
ResponseDetail = Literal["concise", "balanced", "detailed"]
ReasoningMode = Literal["fast", "standard", "deep"]
DEFAULT_WEB_SEARCH = False
ShortName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
]


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ShortName = "以小撒"
    language: Literal["system", "zh-CN", "en"] = "system"
    theme: Literal["system", "light", "dark"] = "system"
    proficiency: Proficiency = "beginner"
    style: InteractionStyle = "professional"
    detail: ResponseDetail = "balanced"
    default_reasoning: ReasoningMode = "standard"
    default_web_search: bool = DEFAULT_WEB_SEARCH
    voice_key: Annotated[
        str, StringConstraints(pattern=r"^(?:[A-Z0-9]|F(?:[1-9]|1[0-2]))$")
    ] = "V"


class ModelInfo(BaseModel):
    name: str
    reasoning_modes: list[ReasoningMode]
    context_limit: int | None = None
    web_search_available: bool = False


class DesktopSettings(BaseModel):
    preferences: Preferences
    model: ModelInfo
    voice_available: bool = False


class ModelConnectionResult(BaseModel):
    ok: bool
    message: str


class ModelProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Provider
    base_url: Annotated[AnyHttpUrl, AfterValidator(validate_model_base_url)]
    model: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    api_key: Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class TurnOptions(BaseModel):
    language: Literal["zh-CN", "en"] | None = None
    reasoning: ReasoningMode | None = None
    web_search: bool | None = None
