from typing import Any, cast

from openai.types import chat
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.openai import (
    OpenAIChatModel,
    OpenAIChatModelSettings,
    OpenAIStreamedResponse,
)

from ...settings import DEFAULT_WEB_SEARCH

SERVER_TOOL_CALLS = "server_tool_calls"


class DeepSeekModelSettings(OpenAIChatModelSettings, total=False):
    deepseek_web_search: bool


def _search_details(
    details: dict[str, Any] | None, message: object
) -> dict[str, Any] | None:
    calls = getattr(message, SERVER_TOOL_CALLS, None)
    if isinstance(calls, list) and calls:
        return {**(details or {}), SERVER_TOOL_CALLS: calls}
    return details


class _DeepSeekSearchResponse(OpenAIStreamedResponse):
    def _map_provider_details(
        self, chunk: chat.ChatCompletionChunk
    ) -> dict[str, Any] | None:
        return _search_details(
            super()._map_provider_details(chunk), chunk.choices[0].delta
        )


class DeepSeekSearchModel(OpenAIChatModel):
    @property
    def _streamed_response_cls(self) -> type[OpenAIStreamedResponse]:
        return _DeepSeekSearchResponse

    def _get_tool_choice(
        self,
        model_settings: OpenAIChatModelSettings,
        model_request_parameters: ModelRequestParameters,
    ) -> tuple[
        list[chat.ChatCompletionToolParam],
        chat.ChatCompletionToolChoiceOptionParam | None,
    ]:
        tools, choice = super()._get_tool_choice(
            model_settings, model_request_parameters
        )
        if (
            cast(DeepSeekModelSettings, model_settings).get(
                "deepseek_web_search", DEFAULT_WEB_SEARCH
            )
            and (choice is None or choice == "auto")
            and model_settings.get("tool_choice") != "none"
        ):
            search = cast(chat.ChatCompletionToolParam, {"type": "deepseek_web_search"})
            return [*tools, search], "auto"
        return tools, choice

    def _process_provider_details(
        self, response: chat.ChatCompletion
    ) -> dict[str, Any] | None:
        return _search_details(
            super()._process_provider_details(response), response.choices[0].message
        )

    def _map_model_response(
        self, message: ModelResponse
    ) -> chat.ChatCompletionAssistantMessageParam | None:
        assistant = super()._map_model_response(message)
        calls = (message.provider_details or {}).get(SERVER_TOOL_CALLS)
        if assistant is not None and message.provider_name == self.system and calls:
            return cast(
                chat.ChatCompletionAssistantMessageParam,
                {**assistant, SERVER_TOOL_CALLS: calls},
            )
        return assistant
