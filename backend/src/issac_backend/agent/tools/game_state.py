from typing import Annotated

from pydantic import Field
from pydantic_ai import RunContext

from ...game.views import Section, state_view
from ..context import TurnContext


async def get_game_state(
    ctx: RunContext[TurnContext],
    sections: Annotated[list[Section], Field(min_length=1, max_length=6)] | None = None,
    delta: bool = False,
) -> dict[str, object]:
    """Read the run linked to this chat. All calls in a turn share one snapshot.

    Args:
        sections: Select one or more, e.g. ["room", "inventory"]. Defaults to summary (HUD, mode, floor).
            player includes health in hearts, resources and stats. inventory lists held items.
            enemies lists visible active enemies. room includes pickups, costs, doors and tinted rocks.
            map shows revealed rooms. Use room for current accessibility.
        delta: Set true only for changes since the previous snapshot in this chat.
            Without a baseline, returns full sections and a reason.

    Returns:
        live includes observation time, game version and available sections. Other statuses
        indicate no snapshot. unbound_thread means no linked run, different_game_run a different run.
    """
    selected = tuple(dict.fromkeys(sections or ["summary"]))
    game = ctx.deps.game_state
    return state_view(await game.capture(), game.baseline, selected, delta=delta)
