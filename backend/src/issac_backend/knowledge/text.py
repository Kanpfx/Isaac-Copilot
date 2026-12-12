import re
from html import unescape
from unicodedata import normalize
from urllib.parse import quote

LINK = re.compile(
    r"(?P<image>!?)\[(?P<label>(?:\\[^\n]|[^\]\\\n])*)\]"
    r"\(<?(?P<target>(?:[^()\s<>]|\([^()\n]*\))+)>?\)"
)
URL = re.compile(r"(?:https?://|www\.)[^\s<>\])]+", re.IGNORECASE)
WIKI_REF_PATTERN = r"^/wiki/[^?#\s\\]+(?:#[^\s\\]+)?$"
WIKI_ARTICLE_BASE = "https://bindingofisaacrebirth.wiki.gg/wiki/"
DLC = re.compile(r'<dlc\b[^>]*?\blabel="([^"]*)"[^>]*?(/?)>')
INLINE_TAG = re.compile(r"</?(?:entity|a)\b[^>]*>|<(?:cargo|wiki-template)\b[^>]*>")
FOOTNOTE = re.compile(r"\[\^(\d+)\]")
WORD = re.compile(r"[^\W_]+")
GAME_SHORT_KEY = re.compile(r"(?:(?:c|t|k|p|ch|r)[0-9]+|pl[0-9]+(?:\+[0-9]+)?)")
ENTITY_KEY = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def name_key(text: str) -> str:
    text = normalize("NFKC", text).replace("’", "'").replace("‘", "'")
    return " ".join(text.casefold().split())


def wiki_ref(title: str) -> str:
    return "/wiki/" + quote(title.replace(" ", "_"), safe="/")


def wiki_links(markdown: str) -> set[str]:
    return {
        match["target"]
        for match in LINK.finditer(markdown)
        if not match["image"] and re.fullmatch(WIKI_REF_PATTERN, match["target"])
    }


def link_labels(text: str) -> str:
    return LINK.sub(r"\g<label>", text)


def _short_link(match: re.Match[str]) -> str:
    label, target = match["label"], unescape(match["target"])
    if match["image"]:
        return label
    if target.startswith(WIKI_ARTICLE_BASE):
        target = target.removeprefix(WIKI_ARTICLE_BASE)
    elif target.startswith("/wiki/"):
        target = target.removeprefix("/wiki/")
    elif target.startswith(("/", "#")) or ":" in target.partition("#")[0]:
        return label
    ref = "/wiki/" + target
    if not re.fullmatch(WIKI_REF_PATTERN, ref):
        return label
    return f"[{label}]({ref})"


def wiki_markdown(
    text: str, references: dict[str, str] | None = None, *, keep_dlc: bool = False
) -> str:
    if not keep_dlc:
        text = DLC.sub(
            lambda match: f"[{match[1]}]" if match[2] else f"[{match[1]} begins]", text
        )
        text = re.sub(r"</dlc>|<dlc-end\b[^>]*>", "[End version note]", text)
    text = re.sub(r"<br\s*/?>", " / ", text, flags=re.IGNORECASE)
    text = INLINE_TAG.sub("", text)
    text = URL.sub("", LINK.sub(_short_link, text))
    if references:

        def footnote(match: re.Match[str]) -> str:
            note = wiki_markdown(references.get(match[1], ""), keep_dlc=keep_dlc)
            return " (Note: " + " ".join(note.split()) + ")" if note else ""

        text = FOOTNOTE.sub(footnote, text)
    else:
        text = FOOTNOTE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", unescape(text)).strip()


def search_text(text: str) -> str:
    return " ".join(WORD.findall(link_labels(text)))
