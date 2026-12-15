from asyncio import sleep
from collections.abc import AsyncGenerator
from json import dumps

from pydantic_ai.messages import ModelMessage, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall

from ..instructions import ENGLISH_PROMPT


async def local_model(
    messages: list[ModelMessage], info: AgentInfo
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
    english = ENGLISH_PROMPT in (info.instructions or "")
    await sleep(0.35)
    yield (
        f"You asked “{excerpt}”\n\n"
        if english
        else f"我收到了你的问题「{excerpt}」。\n\n"
    )
    await sleep(0.55)
    yield (
        "This reply comes from the local demo model."
        if english
        else "这轮由本地受控模型运行。"
    )
    await sleep(0.55)
    heading = "Game state" if english else "游戏状态"
    yield f"\n\n{heading}\n\n```json\n{dumps(tool_result.content, ensure_ascii=False, indent=2)}\n```"
    await sleep(0.55)
    yield (
        "\n\nTry tool calls, streamed replies and chat recovery."
        if english
        else "\n\n当前可以体验工具调用、流式回复和对话恢复。"
    )
