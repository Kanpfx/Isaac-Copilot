from asyncio import sleep
from collections.abc import AsyncGenerator
from json import dumps

from pydantic_ai.messages import ModelMessage, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall


async def local_model(
    messages: list[ModelMessage], _info: AgentInfo
) -> AsyncGenerator[str | dict[int, DeltaToolCall], None]:
    tool_result = next(
        (part for part in messages[-1].parts if isinstance(part, ToolReturnPart)), None
    )
    if tool_result is None:
        yield {0: DeltaToolCall(name="get_game_state", json_args="{}")}
        return

    latest_prompt = next(
        part.content
        for message in reversed(messages)
        for part in reversed(message.parts)
        if isinstance(part, UserPromptPart) and isinstance(part.content, str)
    )
    excerpt = latest_prompt[:80] + ("…" if len(latest_prompt) > 80 else "")
    await sleep(0.35)
    yield f"我收到了你的问题「{excerpt}」。\n\n"
    await sleep(0.55)
    yield "这轮由本地受控模型运行。"
    await sleep(0.55)
    yield f"\n\n游戏状态\n\n```json\n{dumps(tool_result.content, ensure_ascii=False, indent=2)}\n```"
    await sleep(0.55)
    yield "\n\n当前可以体验工具调用、流式回复和对话恢复。"
