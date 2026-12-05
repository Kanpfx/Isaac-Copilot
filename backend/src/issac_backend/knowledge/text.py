import re
from unicodedata import normalize

ITEM_KEYS = re.compile(r"([ctkp])([0-9]+)")
WIKI_READ_LIMIT = 4_000
NAME_PUNCTUATION = str.maketrans(
    {"’": "", "'": "", "‐": " ", "‑": " ", "-": " ", "_": " "}
)
PINYIN_TONES = str.maketrans("", "", "\u0300\u0301\u0304\u030c")
FENCED_CODE = re.compile(
    r"(^\x60\x60\x60[^\n]*\n[\s\S]*?^\x60\x60\x60[ \t]*$)", re.MULTILINE
)
MARKDOWN_LINK = re.compile(r"!?\[((?:\\.|[^\[\]\\\n])+)\]\([^()\s]*\)")
FOOTNOTE_DEF = re.compile(r"^\[\^(\d+)\]:[ \t]*(.*)$", re.MULTILINE)
FOOTNOTE_REF = re.compile(r"\[\^(\d+)\](?!:)")
HEADING = re.compile(r"^(\#{1,6})[ \t]+(.+)$", re.MULTILINE)
BLOCK_MARKER = re.compile(r"^\s*(?:#{1,6}\s+|[-*]\s+|\d+\.\s+|>\s*)")


def normalize_key(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


def name_key(text: str) -> str:
    return normalize_key(normalize_key(text).translate(NAME_PUNCTUATION))


def pinyin_key(text: str) -> str:
    text = normalize(
        "NFC", normalize("NFD", normalize_key(text)).translate(PINYIN_TONES)
    )
    text = text.replace("ü", "v").replace("u:", "v")
    return "".join(character for character in text if character.isalnum())


def search_tokens(text: str) -> list[str]:
    import jieba

    # jieba treats the plus sign as punctuation. Keep the edition as a distinct term.
    text = normalize_key(text).replace("忏悔+", " 忏悔 repp ")
    return [word for word in jieba.cut_for_search(text, HMM=False) if word.isalnum()]


def visible_text(markdown: str) -> str:
    text = MARKDOWN_LINK.sub(r"\1", markdown)
    return FOOTNOTE_REF.sub("", text).replace(r"\[", "[").replace(r"\]", "]")
