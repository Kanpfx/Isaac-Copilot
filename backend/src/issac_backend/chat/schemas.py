from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from ..knowledge.text import WIKI_REF_PATTERN
from ..settings import ReasoningMode

ThreadTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class ReplyUsage(BaseModel):
    model: str
    reasoning: ReasoningMode
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int | None = None
    last_request_tokens: int
    context_limit: int | None = None
    requests: int


class ThreadUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ThreadTitle | None = None
    pinned: bool | None = None
    archived: bool | None = None


RunStatus = Literal["running", "completed", "stopped", "failed"]


class ChatSource(BaseModel):
    title: str
    url: AnyHttpUrl | Annotated[str, StringConstraints(pattern=WIKI_REF_PATTERN)]


class ReplyToolStep(BaseModel):
    type: Literal["tool"] = "tool"
    name: str
    arguments: str | None = None


class ReplyReasoningStep(BaseModel):
    type: Literal["reasoning"] = "reasoning"
    text: str


ReplyStep = ReplyToolStep | ReplyReasoningStep


class ReplyError(BaseModel):
    code: str
    message: str


class ReplyExecution(BaseModel):
    duration_ms: int
    steps: list[ReplyStep] = Field(default_factory=list)
    error: ReplyError | None = None


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    status: Literal["stopped", "failed"] | None = None
    sources: list[ChatSource] | None = None
    usage: ReplyUsage | None = None
    execution: ReplyExecution | None = None


class ThreadSummary(BaseModel):
    id: str
    game_run_id: str | None = None
    preview: str | None = None
    title: str | None = None
    updated_at: int | None = None
    pinned: bool | None = None
    archived: bool | None = None


class ChatThread(ThreadSummary):
    messages: list[ChatMessage]


class ChatRunResult(BaseModel):
    thread: ThreadSummary
    reply: ChatMessage
