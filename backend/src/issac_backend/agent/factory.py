from pathlib import Path

from pydantic_ai import Agent, RunContext
from pydantic_ai.models import Model

from .context import TurnContext
from .instructions import (
    ENGLISH_PROMPT,
    SYSTEM_PROMPT,
    build_agent_status,
    build_preferences,
)
from .tools.game_state import get_game_state
from .tools.wiki import wiki_tools


def create_agent(
    model: Model,
    *,
    knowledge_db: Path | None = None,
) -> Agent[TurnContext, str]:
    agent = Agent(
        model,
        name="issac_local_agent",
        deps_type=TurnContext,
        model_settings={"framing_announcement": "always"},
        tools=[get_game_state, *wiki_tools(knowledge_db)],
    )

    @agent.instructions
    def system_prompt(ctx: RunContext[TurnContext]) -> str:
        return (
            ENGLISH_PROMPT if ctx.deps.preferences.language == "en" else SYSTEM_PROMPT
        )

    @agent.instructions(name="application_status", on_change="append")
    def application_status(ctx: RunContext[TurnContext]) -> str:
        return build_agent_status(ctx.deps, wiki_available=knowledge_db is not None)

    @agent.instructions(name="response_preferences", on_change="append")
    def response_preferences(ctx: RunContext[TurnContext]) -> str:
        return build_preferences(ctx.deps.preferences)

    return agent
