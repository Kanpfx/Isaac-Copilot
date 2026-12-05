from typing import Annotated

from pydantic import Field
from pydantic_ai import RunContext

from ...game.views import Section, state_view
from ..context import TurnGameState


async def get_game_state(
    ctx: RunContext[TurnGameState],
    sections: Annotated[list[Section], Field(min_length=1, max_length=6)] | None = None,
    delta: bool = False,
) -> dict[str, object]:
    """读取当前游戏状态。本轮首次调用采集快照，后续调用共用这份快照。

    Args:
        sections: 需要的分区，可一次选多个。省略时返回 summary（HUD 简报、模式及楼层）。
            player 读血量、资源和面板；inventory 读主动道具、口袋物品、饰品与被动道具；
            enemies 读可见活跃敌人的数量和分组；room 读拾取物、代价、实际房门和 X 石头；
            map 读已揭示的楼层地图。连接来自已观察的门，当前能否通行以 room 为准。心量单位为颗。
        delta: 默认 false，返回所选分区的完整内容。明确询问变化时用 true，
            与此会话上一轮取得的快照比较，返回 changed、added、removed。
            无可用基准时返回完整内容，并标明原因。

    Returns:
        状态、观测时间、游戏版本和所选分区。不可用或受遮挡的状态会注明原因。
        unbound_thread 表示对话未关联对局，different_game_run 表示当前是另一局。
    """
    selected = tuple(dict.fromkeys(sections or ["summary"]))
    state = await ctx.deps.capture()
    return state_view(state, ctx.deps.baseline, selected, delta=delta)
