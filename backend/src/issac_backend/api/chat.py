import logging
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing
from time import monotonic
from typing import Annotated
from uuid import uuid4

from anyio import CancelScope
from fastapi import APIRouter, Depends, HTTPException
from fastapi.sse import EventSourceResponse
from openai import APITimeoutError
from pydantic import Field, StringConstraints
from pydantic_ai import Agent, AgentRunResultEvent, RunCancelled
from pydantic_ai.exceptions import (
    ModelHTTPError,
    RunTimedOut,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import (
    AgentStreamEvent,
    FunctionToolCallEvent,
    NativeToolCallPart,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
)
from pydantic_ai.usage import UsageLimits
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from ..agent.context import TurnContext
from ..agent.models.provider import turn_model_settings
from ..chat.runs import ChatRun, ChatRuns, DuplicateRun, RunInProgress
from ..chat.schemas import ChatRunResult, ReplyError
from ..chat.store import ChatStore
from ..diagnostics import error_details, model_details
from ..settings import ModelInfo, TurnOptions

MESSAGE_LIMIT = 4000
RUN_TIMEOUT = 180
MAX_MODEL_REQUESTS = 12
MAX_TOOL_CALLS = 18
logger = logging.getLogger(__name__)


class ChatInput(TurnOptions):
    thread_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    message: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MESSAGE_LIMIT
        ),
    ]


def _reply_error(run_id: str, error: Exception, details: str) -> ReplyError:
    code = "model_error"
    message = "模型请求失败，请检查模型配置和网络连接。"
    http_status = error.status_code if isinstance(error, ModelHTTPError) else None
    if http_status in (401, 403):
        code, message = "authentication", "模型鉴权失败，请检查 API Key 和模型权限。"
    elif http_status == 429:
        code, message = "rate_limit", "模型服务达到请求限制，请稍后重试。"
    elif isinstance(error, RunTimedOut):
        code, message = "timeout", "生成超时，请重试。"
    elif isinstance(error, (TimeoutError, APITimeoutError)):
        code, message = "timeout", "模型请求超时，请重试。"
    elif isinstance(error, UnexpectedModelBehavior):
        code, message = "protocol", "模型响应格式异常，请检查接口兼容性。"
    elif isinstance(error, UsageLimitExceeded):
        code, message = "run_budget", "本轮达到调用上限，请缩小问题范围。"
    elif isinstance(error, SQLAlchemyError):
        code, message = "storage", "无法保存回复，请检查本地会话数据库。"
    logger.warning(
        "Chat run failed run_id=%s code=%s %s %s",
        run_id,
        code,
        error_details(error),
        details,
    )
    return ReplyError(code=code, message=message)


def _display_events(
    run: ChatRun, event: AgentStreamEvent, part_ids: dict[int, str]
) -> Iterator[dict[str, str]]:
    if isinstance(event, FunctionToolCallEvent) and run.chunks:
        # A local tool continues the turn with another model response.
        run.chunks.clear()
        yield {"type": "text-reset"}
    elif isinstance(event, PartStartEvent):
        part = event.part
        if isinstance(part, TextPart) and part.content:
            run.chunks.append(part.content)
            yield {"type": "text", "delta": part.content}
        elif isinstance(part, ThinkingPart):
            message_id = part_ids[event.index] = uuid4().hex
            if part.content:
                run.append_reasoning(message_id, part.content)
                yield {
                    "type": "reasoning",
                    "messageId": message_id,
                    "delta": part.content,
                }
        elif isinstance(part, (ToolCallPart, NativeToolCallPart)):
            call_id = part_ids[event.index] = part.tool_call_id
            run.start_tool(call_id, part.tool_name)
            yield {"type": "tool", "callId": call_id, "name": part.tool_name}
            if isinstance(part.args, str) and part.args:
                run.tools[call_id].arguments = part.args
                yield {"type": "tool-args", "callId": call_id, "delta": part.args}
    elif isinstance(event, PartDeltaEvent):
        delta = event.delta
        if isinstance(delta, TextPartDelta) and delta.content_delta:
            run.chunks.append(delta.content_delta)
            yield {"type": "text", "delta": delta.content_delta}
        elif isinstance(delta, ThinkingPartDelta) and delta.content_delta:
            message_id = part_ids[event.index]
            run.append_reasoning(message_id, delta.content_delta)
            yield {
                "type": "reasoning",
                "messageId": message_id,
                "delta": delta.content_delta,
            }
        elif isinstance(delta, ToolCallPartDelta) and isinstance(delta.args_delta, str):
            call_id = part_ids[event.index]
            tool = run.tools[call_id]
            tool.arguments = (tool.arguments or "") + delta.args_delta
            yield {"type": "tool-args", "callId": call_id, "delta": delta.args_delta}
    elif isinstance(event, PartEndEvent):
        part = event.part
        if isinstance(part, (ToolCallPart, NativeToolCallPart)) and isinstance(
            part.args, dict
        ):
            # Pydantic AI merges dictionary deltas into the completed part.
            call_id = part_ids[event.index]
            args = part.args_as_json_str()
            run.tools[call_id].arguments = args
            yield {"type": "tool-args", "callId": call_id, "delta": args}


async def _stream_run(
    agent: Agent[TurnContext, str], runs: ChatRuns, run: ChatRun
) -> AsyncGenerator[dict[str, str]]:
    context = run.context
    started = monotonic()
    part_ids: dict[int, str] = {}
    try:
        async with agent.run_stream_events(
            context.question,
            message_history=context.message_history,
            deps=context,
            model_settings=turn_model_settings(
                agent.model, context.reasoning, context.web_search
            ),
            cancellation_token=run.cancellation_token,
            timeout=RUN_TIMEOUT,
            usage_limits=UsageLimits(
                request_limit=MAX_MODEL_REQUESTS, tool_calls_limit=MAX_TOOL_CALLS
            ),
        ) as events:
            yield {"type": "start"}
            async for event in events:
                if isinstance(event, AgentRunResultEvent):
                    await runs.complete(run, event.result)
                    yield {"type": "finish"}
                    continue
                for output in _display_events(run, event, part_ids):
                    yield output
    except Exception as error:  # noqa: BLE001 - sanitize provider errors at the stream boundary
        if isinstance(error, RunCancelled) and not isinstance(error, RunTimedOut):
            await runs.interrupt(run, "stopped")
            yield {"type": "finish"}
        else:
            elapsed = int((monotonic() - started) * 1000)
            failure = _reply_error(
                run.id, error, f"{model_details(agent.model)} elapsed_ms={elapsed}"
            )
            await runs.interrupt(run, "failed", error=failure)
            yield {"type": "error", **failure.model_dump()}


def chat_router(
    agent: Agent[TurnContext, str],
    store: ChatStore,
    runs: ChatRuns,
    model: ModelInfo,
) -> APIRouter:
    router = APIRouter(prefix="/api/agent/runs")

    @router.get("/{run_id}", response_model_exclude_none=True)
    def result(run_id: str) -> ChatRunResult:
        saved = store.run_result(run_id)
        if saved is None:
            raise HTTPException(404, "Run not found")
        if saved == "running":
            raise HTTPException(409, "Run is still active")
        return saved

    @router.post("/{run_id}/cancel")
    async def cancel(run_id: str) -> dict[str, str]:
        status = await runs.cancel(run_id)
        if status is None:
            raise HTTPException(404, "Run not found")
        return {"status": status}

    async def admit(payload: ChatInput) -> AsyncGenerator[ChatRun]:
        preferences = await run_in_threadpool(store.preferences)
        if preferences.language == "system" and payload.language:
            preferences = preferences.model_copy(update={"language": payload.language})
        reasoning = payload.reasoning or preferences.default_reasoning
        if reasoning not in model.reasoning_modes:
            if payload.reasoning is not None:
                raise HTTPException(422, "Reasoning mode is unavailable for this model")
            reasoning = "fast"
        web_search = (
            preferences.default_web_search
            if payload.web_search is None
            else payload.web_search
        )
        try:
            turn = await runs.start(
                payload.run_id,
                payload.thread_id,
                payload.message,
                preferences,
                reasoning,
                web_search,
            )
        except DuplicateRun as error:
            raise HTTPException(409, {"status": error.status}) from error
        except RunInProgress as error:
            raise HTTPException(409, "An agent run is already active") from error
        try:
            yield turn
        finally:
            with CancelScope(shield=True):
                await runs.close(turn)

    @router.post("", response_class=EventSourceResponse)
    async def run(
        turn: Annotated[ChatRun, Depends(admit)],
    ) -> AsyncGenerator[dict[str, str]]:
        async with aclosing(_stream_run(agent, runs, turn)) as events:
            async for event in events:
                yield event

    return router
