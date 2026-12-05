import json
import sqlite3
from difflib import get_close_matches
from itertools import takewhile
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from ..game.models import DEFAULT_GAME_VARIANT, GameVariant
from .database import open_knowledge, page_source
from .search import search_wiki
from .text import (
    FOOTNOTE_REF,
    ITEM_KEYS,
    WIKI_READ_LIMIT,
    name_key,
    normalize_key,
    pinyin_key,
)

__all__ = ["lookup_item", "read_wiki", "search_wiki"]

CANDIDATE_LIMIT = 5


class WikiLookupResult(TypedDict):
    status: Literal["found", "ambiguous", "suggestions", "not_found", "unavailable"]
    entity: NotRequired[dict[str, object]]
    candidates: NotRequired[list[dict[str, object]]]
    total: NotRequired[int]


def lookup_item(
    database: Path | None, key: str, game_variant: GameVariant | None = None
) -> WikiLookupResult:
    key = normalize_key(key)
    if not key or len(key) > 128:
        return {"status": "not_found"}
    if database is None:
        return {"status": "unavailable"}

    try:
        with open_knowledge(database) as db:
            return _lookup(db, key, game_variant or DEFAULT_GAME_VARIANT)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        return {"status": "unavailable"}


def _lookup(
    db: sqlite3.Connection, key: str, game_variant: GameVariant
) -> WikiLookupResult:
    if typed_key := ITEM_KEYS.fullmatch(key):
        canonical_key = f"{typed_key[1]}{int(typed_key[2])}"
        rows = db.execute(
            "SELECT payload FROM items WHERE key = ? ORDER BY record_id",
            (canonical_key,),
        ).fetchall()
        return _matches(rows, game_variant)

    if key.isascii() and key.isdecimal():
        game_id = int(key)
        if game_id >= 2**63:
            return {"status": "not_found"}
        rows = db.execute(
            "SELECT payload FROM items WHERE game_id = ? ORDER BY key, record_id",
            (game_id,),
        ).fetchall()
        return _matches(rows, game_variant)

    if rows := _find_name(db, key, pinyin=False):
        return _matches(rows, game_variant)
    equivalent = name_key(key)
    if equivalent != key and (rows := _find_name(db, equivalent, pinyin=False)):
        return _matches(rows, game_variant)
    pinyin = pinyin_key(key)
    if pinyin.isascii() and (rows := _find_name(db, pinyin, pinyin=True)):
        return _matches(rows, game_variant)
    if len(key) < 3:
        return {"status": "not_found"}

    names = [
        name
        for (name,) in db.execute(
            "SELECT DISTINCT name FROM item_names WHERE is_pinyin = 0 ORDER BY name"
        )
    ]
    nearest = get_close_matches(
        equivalent or key, names, n=CANDIDATE_LIMIT, cutoff=0.75
    )
    candidates = list(
        dict.fromkeys(
            row for name in nearest for row in _find_name(db, name, pinyin=False)
        )
    )
    return _matches(candidates, game_variant, approximate=True)


def _find_name(db: sqlite3.Connection, name: str, *, pinyin: bool) -> list[sqlite3.Row]:
    return db.execute(
        """SELECT items.payload
           FROM item_names JOIN items USING (record_id)
           WHERE item_names.name = ? AND item_names.is_pinyin = ?
           ORDER BY items.key, items.record_id""",
        (name, pinyin),
    ).fetchall()


def _matches(
    rows: list[sqlite3.Row],
    game_variant: GameVariant,
    *,
    approximate: bool = False,
) -> WikiLookupResult:
    if not rows:
        return {"status": "not_found"}
    if len(rows) == 1 and not approximate:
        entity = json.loads(rows[0][0])
        for field in ("game_id", "introduced_in", "revision_id"):
            entity.pop(field, None)
        fields = entity.pop("variants")[game_variant]
        entity["game_variant"] = game_variant
        entity.update(_variant_fields(fields))
        return {"status": "found", "entity": entity}

    candidates = []
    for (payload,) in rows[:CANDIDATE_LIMIT]:
        entity = json.loads(payload)
        candidates.append({k: entity[k] for k in ("key", "type", "name_zh", "name_en")})
    result: WikiLookupResult = {
        "status": "suggestions" if approximate else "ambiguous",
        "candidates": candidates,
    }
    if len(rows) > len(candidates):
        result["total"] = len(rows)
    return result


def _variant_fields(fields: dict[str, object]) -> dict[str, object]:
    result = {
        name: value
        for name, value in fields.items()
        if value is not None and name != "charge_config"
    }
    config = fields.get("charge_config")
    if isinstance(config, str):
        options = dict(part.split("=", 1) for part in config.split(",") if "=" in part)
        mode = options.get("chargetype", "normal")
        amount = options.get("maxcharges", "")
        if mode in {"normal", "timed", "special"} and amount.isdecimal():
            result["charge"] = {
                "type": "bars" if mode == "normal" else mode,
                "max_charge": int(amount),
            }
    return result


class WikiSection(TypedDict):
    section_id: int
    section_title: str


class WikiReadResult(TypedDict):
    status: Literal["found", "redirect", "not_found", "unavailable"]
    page_id: NotRequired[int]
    title: NotRequired[str]
    source_url: NotRequired[str]
    section_id: NotRequired[int]
    section_title: NotRequired[str]
    markdown: NotRequired[str]
    sections: NotRequired[list[WikiSection]]
    next_section_id: NotRequired[int]
    redirect_title: NotRequired[str]


def _section_link(section: sqlite3.Row) -> WikiSection:
    return {
        "section_id": section["section_id"],
        "section_title": section["title"] or "导言",
    }


def _directory(sections: list[sqlite3.Row]) -> list[WikiSection]:
    entries = []
    level = 7
    for section in sections:
        if section["part"] == 1 and 0 < section["level"] <= level:
            entries.append(_section_link(section))
            level = section["level"]
    return entries


def _read_markdown(
    db: sqlite3.Connection,
    page_id: int,
    start: int,
    end: int,
    *,
    prefix: str = "",
) -> str:
    (body,) = db.execute(
        "SELECT substr(markdown, ?, ?) FROM wiki_pages WHERE page_id = ?",
        (start + 1, end - start, page_id),
    ).fetchone()
    markdown = (prefix + body).strip()
    numbers = list(
        dict.fromkeys(int(number) for number in FOOTNOTE_REF.findall(markdown))
    )
    if numbers:
        placeholders = ", ".join("?" for _ in numbers)
        notes = db.execute(
            f"""SELECT markdown FROM wiki_footnotes
                WHERE page_id = ? AND number IN ({placeholders}) ORDER BY number""",
            (page_id, *numbers),
        )
        for (note,) in notes:
            if len(markdown) + len(note) + 2 <= WIKI_READ_LIMIT:
                markdown += "\n\n" + note
    return markdown


def read_wiki(
    database: Path | None, page_id: int, section_id: int | None = None
) -> WikiReadResult:
    if not 0 < page_id < 2**63 or (
        section_id is not None and not 0 <= section_id < 2**63
    ):
        return {"status": "not_found"}
    if database is None:
        return {"status": "unavailable"}

    try:
        with open_knowledge(database) as db:
            return _read_page(db, page_id, section_id)
    except (OSError, sqlite3.Error):
        return {"status": "unavailable"}


def _read_page(
    db: sqlite3.Connection, page_id: int, section_id: int | None
) -> WikiReadResult:
    page = db.execute(
        """SELECT page_id, display_title, source_url, redirect_title,
                  length(markdown) AS markdown_length
           FROM wiki_pages WHERE page_id = ?""",
        (page_id,),
    ).fetchone()
    if page is None:
        return {"status": "not_found"}
    result: WikiReadResult = {"status": "found", **page_source(page)}
    if page["redirect_title"]:
        return {
            **result,
            "status": "redirect",
            "redirect_title": page["redirect_title"],
        }

    if section_id is None and page["markdown_length"] <= WIKI_READ_LIMIT:
        result["markdown"] = _read_markdown(db, page_id, 0, page["markdown_length"])
        return result

    sections = db.execute(
        """SELECT section_id, title, level, part, start_offset, end_offset, read_prefix
            FROM wiki_sections WHERE page_id = ? ORDER BY start_offset""",
        (page_id,),
    ).fetchall()
    if section_id is None:
        start = end = 0
        if sections and sections[0]["level"] == 0:
            lead, *sections = sections
            start, end = lead["start_offset"], lead["end_offset"]
            if sections and sections[0]["part"] > 1:
                result["next_section_id"] = sections[0]["section_id"]
        if directory := _directory(sections):
            result["sections"] = directory
        result["markdown"] = _read_markdown(db, page_id, start, end)
        return result

    for index, section in enumerate(sections):
        if section["section_id"] == section_id:
            break
    else:
        return {"status": "not_found"}

    start, end = section["start_offset"], section["end_offset"]
    following = sections[index + 1 :]
    if following and following[0]["part"] > 1:
        result["next_section_id"] = following[0]["section_id"]
    elif section["level"]:
        children = list(
            takewhile(lambda row: row["level"] > section["level"], following)
        )
        if children:
            child_end = children[-1]["end_offset"]
            if child_end - start + len(section["read_prefix"]) <= WIKI_READ_LIMIT:
                end = child_end
            elif directory := _directory(children):
                result["sections"] = directory
    result.update(_section_link(section))
    result["markdown"] = _read_markdown(
        db, page_id, start, end, prefix=section["read_prefix"]
    )
    return result
