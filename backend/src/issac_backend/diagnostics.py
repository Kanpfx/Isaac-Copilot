import re
from traceback import walk_tb
from urllib.parse import urlsplit

from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel


def model_details(model: Model) -> str:
    if not isinstance(model, OpenAIChatModel):
        return f"provider={type(model).__name__}"
    host = urlsplit(str(model.base_url)).hostname
    name = model.model_name
    if not re.fullmatch(r"[\w./:@+-]{1,128}", name) or name.startswith("sk-"):
        name = "[redacted]"
    return f"provider={model.system} host={host} model={name}"


def error_details(error: BaseException) -> str:
    # SDK messages and exception arguments may contain credentials or request bodies.
    fields = [f"error={type(error).__name__}"]
    location = None
    for frame, line in walk_tb(error.__traceback__):
        module = frame.f_globals.get("__name__", "")
        if module.startswith("issac_backend."):
            location = f"{module}.{frame.f_code.co_name}:{line}"
    if location:
        fields.append(f"at={location}")
    response = getattr(error, "response", None)
    status = getattr(error, "status_code", None) or getattr(
        response, "status_code", None
    )
    if isinstance(status, int):
        fields.append(f"http_status={status}")
        if status == 429 or (
            status == 403
            and response is not None
            and response.headers.get("x-ratelimit-remaining") == "0"
        ):
            fields.append("reason=rate_limit")
    for _ in range(5):
        if isinstance(error, OSError):
            if error.errno is not None:
                fields.append(f"errno={error.errno}")
            if getattr(error, "winerror", None) is not None:
                fields.append(f"winerror={error.winerror}")
        cause = error.__cause__ or error.__context__
        if cause is None or cause is error:
            break
        fields.append(f"cause={type(cause).__name__}")
        error = cause
    return " ".join(fields)
