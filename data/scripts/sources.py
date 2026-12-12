import re
from urllib.parse import quote

from issac_backend.knowledge.text import name_key

_WIKI_TARGET_ESCAPE = re.compile(r"[\s%:?#()\[\]<>\\\x60|]")


def title_key(title: str) -> str:
    return name_key(title.replace("_", " "))


def wiki_target(title: str) -> str:
    article, separator, fragment = title.partition("#")
    path = _WIKI_TARGET_ESCAPE.sub(
        lambda match: quote(match[0], safe=""), article.replace(" ", "_")
    )
    anchor = _WIKI_TARGET_ESCAPE.sub(
        lambda match: quote(match[0], safe=""), fragment.replace(" ", "_")
    )
    return path + separator + anchor if anchor else path
