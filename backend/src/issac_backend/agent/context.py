from asyncio import Lock
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic_ai.messages import ModelMessage

from ..game.models import DEFAULT_GAME_VARIANT, GameState, GameVariant
from ..settings import Preferences, ReasoningMode

GameConnection = Literal[
    "available", "unbound_thread", "different_game_run", "unavailable"
]


@dataclass
class TurnGameState:
    request: Callable[[], Awaitable[GameState]]
    detected_variant: GameVariant | None
    baseline: GameState | None = None
    connection: GameConnection = "unavailable"
    captured: GameState | None = field(default=None, init=False)
    _lock: Lock = field(default_factory=Lock, init=False)

    @property
    def game_variant(self) -> GameVariant:
        return self.detected_variant or DEFAULT_GAME_VARIANT

    async def capture(self) -> GameState:
        async with self._lock:
            if self.captured is None:
                self.captured = await self.request()
            return self.captured


@dataclass(frozen=True)
class TurnContext:
    question: str
    message_history: list[ModelMessage]
    game_state: TurnGameState
    preferences: Preferences
    reasoning: ReasoningMode
    web_search: bool
