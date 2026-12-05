from fastapi import APIRouter
from pydantic_ai.models import Model

from ..agent.models.provider import chat_completion_model, test_model_connection
from ..chat.store import ChatStore
from ..settings import (
    DesktopSettings,
    ModelConnectionResult,
    ModelInfo,
    ModelProbe,
    Preferences,
)


def settings_router(
    store: ChatStore, model: Model | None, info: ModelInfo, *, voice_available: bool
) -> APIRouter:
    router = APIRouter(prefix="/api/settings")

    @router.get("", response_model_exclude_none=True)
    def settings() -> DesktopSettings:
        return DesktopSettings(
            preferences=store.preferences(), model=info, voice_available=voice_available
        )

    @router.put("", response_model_exclude_none=True)
    def save_settings(preferences: Preferences) -> DesktopSettings:
        store.save_preferences(preferences)
        return DesktopSettings(
            preferences=preferences, model=info, voice_available=voice_available
        )

    @router.post("/test-model")
    async def check_model(target: ModelProbe | None = None) -> ModelConnectionResult:
        if target is None:
            return await test_model_connection(model)
        candidate = chat_completion_model(
            target.provider,
            target.model,
            str(target.base_url),
            target.api_key.get_secret_value(),
        )
        async with candidate.client:
            return await test_model_connection(candidate)

    return router
