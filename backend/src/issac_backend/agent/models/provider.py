import logging
from asyncio import timeout
from time import monotonic

from openai import APIError, DefaultAsyncHttpxClient
from pydantic import AnyHttpUrl
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.tools import ToolDefinition

from ...config import (
    ModelConfig,
    Provider,
    is_official_deepseek,
    validate_model_base_url,
)
from ...diagnostics import error_details, model_details
from ...settings import (
    DEFAULT_WEB_SEARCH,
    ModelConnectionResult,
    ModelInfo,
    ReasoningMode,
)
from .deepseek_search import DeepSeekModelSettings, DeepSeekSearchModel

logger = logging.getLogger(__name__)
DEEPSEEK_MODELS = {"deepseek-flash", "deepseek-v4-pro"}


def model_info(model: Model | None) -> ModelInfo:
    if model is None:
        return ModelInfo(name="本地演示", reasoning_modes=["fast"])
    if (
        isinstance(model, OpenAIChatModel)
        and model.system == "deepseek"
        and model.model_name in DEEPSEEK_MODELS
    ):
        limit = 1_000_000 if is_official_deepseek(model.base_url) else None
        return ModelInfo(
            name=model.model_name,
            reasoning_modes=["fast", "standard", "deep"],
            context_limit=limit,
            web_search_available=isinstance(model, DeepSeekSearchModel),
        )
    return ModelInfo(name=model.model_name, reasoning_modes=["fast"])


def thinking_settings(mode: ReasoningMode) -> DeepSeekModelSettings:
    if mode == "fast":
        return {"thinking": False, "extra_body": {"thinking": {"type": "disabled"}}}
    return {
        "thinking": True,
        "openai_reasoning_effort": "low" if mode == "standard" else "high",
        "extra_body": {"thinking": {"type": "enabled"}},
    }


def chat_completion_model(
    provider: Provider,
    model: str,
    base_url: str | None,
    api_key: str,
    web_search: bool = DEFAULT_WEB_SEARCH,
) -> OpenAIChatModel:
    if provider == "openrouter":
        return OpenRouterModel(
            model,
            provider=OpenRouterProvider(
                api_key=api_key,
                http_client=DefaultAsyncHttpxClient(follow_redirects=False),
            ),
        )
    if base_url is None:
        base_url = (
            "https://api.openai.com/v1"
            if provider == "openai"
            else "https://api.deepseek.com"
        )
    url = validate_model_base_url(AnyHttpUrl(base_url))
    # Bypass system proxies for loopback HTTP to keep its traffic local.
    http_client = DefaultAsyncHttpxClient(
        follow_redirects=False, trust_env=url.scheme == "https"
    )
    if provider == "openai":
        return OpenAIChatModel(
            model,
            provider=OpenAIProvider(
                api_key=api_key, base_url=str(url), http_client=http_client
            ),
        )
    settings = thinking_settings("fast")
    model_type = OpenAIChatModel
    if model == "deepseek-flash" and is_official_deepseek(str(url)):
        settings["deepseek_web_search"] = web_search
        model_type = DeepSeekSearchModel
    return model_type(
        model,
        provider=DeepSeekProvider(
            api_key=api_key, base_url=str(url), http_client=http_client
        ),
        settings=settings,
    )


def configured_model(config: ModelConfig | None = None) -> Model | None:
    config = config or ModelConfig.from_env()
    if not config.api_key:
        return None
    if not config.model and config.provider != "deepseek":
        raise ValueError("请设置 OpenAI 兼容接口的模型 ID。")
    return chat_completion_model(
        config.provider,
        config.model or "deepseek-flash",
        config.base_url,
        config.api_key,
        DEFAULT_WEB_SEARCH if config.web_search is None else config.web_search,
    )


def turn_model_settings(
    model: Model | None, reasoning: ReasoningMode, web_search: bool
) -> DeepSeekModelSettings | None:
    if not isinstance(model, OpenAIChatModel) or model.system != "deepseek":
        return None
    settings = thinking_settings(reasoning)
    if isinstance(model, DeepSeekSearchModel):
        settings["deepseek_web_search"] = web_search
    return settings


async def test_model_connection(model: OpenAIChatModel) -> ModelConnectionResult:
    started = monotonic()

    def result(ok: bool, message: str, detail: str) -> ModelConnectionResult:
        logger.log(
            logging.INFO if ok else logging.WARNING,
            "Model probe %s %s elapsed_ms=%d %s",
            "succeeded" if ok else "failed",
            model_details(model),
            (monotonic() - started) * 1000,
            detail,
        )
        return ModelConnectionResult(ok=ok, message=message)

    settings: DeepSeekModelSettings = {"tool_choice": "auto", "max_tokens": 256}
    if model.system == "deepseek":
        settings.update(thinking_settings("fast"))
        settings["deepseek_web_search"] = False
    tool = ToolDefinition(
        name="connection_check",
        description="Confirm that tool calling works by calling this function with no arguments.",
        parameters_json_schema={"type": "object", "properties": {}},
    )
    try:
        async with timeout(10):
            async with model.request_stream(
                [
                    ModelRequest(
                        parts=[
                            UserPromptPart(
                                content="Call the connection_check tool now."
                            )
                        ]
                    )
                ],
                settings,
                ModelRequestParameters(function_tools=[tool]),
            ) as stream:
                async for _ in stream:
                    pass
                if not any(
                    isinstance(part, ToolCallPart) and part.tool_name == tool.name
                    for part in stream.get().parts
                ):
                    return result(
                        False,
                        "接口已响应，但模型未返回工具调用。请检查模型的工具支持。",
                        "reason=no_tool_call",
                    )
    except TimeoutError as error:
        return result(False, "连接超时，请检查网络和 Base URL。", error_details(error))
    except ModelHTTPError as error:
        if error.status_code in (401, 403):
            message = "鉴权失败，请检查 API Key 和模型权限。"
        elif error.status_code == 429:
            message = "请求被限流，请检查服务额度后重试。"
        else:
            message = f"服务返回 HTTP {error.status_code}，请检查 Model 和 Base URL。"
        return result(False, message, error_details(error))
    except (APIError, ModelAPIError, UnexpectedModelBehavior) as error:
        return result(False, "连接失败，请检查网络和服务配置。", error_details(error))
    return result(True, "模型连接成功，支持流式工具调用。", "tool_call=true")
