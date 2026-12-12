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
    """读取当前会话关联的对局。同一轮工具调用复用一份快照。

    Args:
        sections: 可一次选多个，例如 ["room", "inventory"]。省略时返回 summary（HUD、模式和楼层）。
            player 看血量、资源和面板，心量单位为颗。inventory 看持有物品。enemies 看可见活跃敌人。
            room 看拾取物、代价、房门和 X 石头。map 看已揭示地图，当前能否通行以 room 为准。
        delta: 明确问变化时设为 true，与该会话上次采集的快照比较。默认返回完整分区。
            无可用基准时返回完整分区和原因。

    Returns:
        status 为 live 时返回观测时间、游戏版本和可用分区。其他状态表示当前无可用快照。
        unbound_thread 表示对话未关联对局，different_game_run 表示当前是另一局。
    """
    selected = tuple(dict.fromkeys(sections or ["summary"]))
    game = ctx.deps.game_state
    return state_view(await game.capture(), game.baseline, selected, delta=delta)
