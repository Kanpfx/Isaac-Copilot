from pathlib import Path

from pydantic_ai import Agent
from pydantic_ai.models import Model

from .context import TurnGameState
from .instructions import SYSTEM_PROMPT
from .tools.game_state import get_game_state
from .tools.wiki import wiki_tools


def create_agent(
    model: Model,
    *,
    knowledge_db: Path | None = None,
) -> Agent[TurnGameState, str]:
    return Agent(
        model,
        name="issac_local_agent",
        deps_type=TurnGameState,
        instructions=SYSTEM_PROMPT,
        tools=[get_game_state, *wiki_tools(knowledge_db)],
    )
