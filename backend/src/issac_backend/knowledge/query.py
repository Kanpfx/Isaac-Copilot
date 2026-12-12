import json
import re
import sqlite3
from collections.abc import Iterable
from itertools import accumulate
from pathlib import Path

from ..game.models import DEFAULT_GAME_VARIANT, GameVariant
from .database import open_knowledge
from .dlc import DLC_BY_GAME, SHARED_DLC
from .text import name_key, wiki_ref

WIKI_READ_LIMIT = 4_000
MARKDOWN_TABLE = re.compile(
    r"(?m)^(?P<header>\|[^\n]+\|\n\|[ :|\-]+\|\n)(?:\|[^\n]*\|(?:\n|$))+"
)


def _identity(row: sqlite3.Row, query: str) -> dict:
    result = {
        "pageid": row["pageid"],
        "name": row["name"],
        "key": row["key"],
        "category": row["kind"],
    }
    if row["name_zh"]:
        result["name_zh"] = row["name_zh"]
    if row["aliases_zh"]:
        result["aliases_zh"] = json.loads(row["aliases_zh"])
    primary_names = (row["name"], row["name_zh"], row["key"])
    if name_key(query) not in (name_key(name) for name in primary_names if name):
        result["aliases"] = [query]
    if row["sectionid"] is not None:
        result["sectionid"] = row["sectionid"]
    return result


def lookup_item(
    database: Path, key: str, version: GameVariant = DEFAULT_GAME_VARIANT
) -> dict | None:
    key = key.strip()
    lookup_name = name_key(key)
    if not lookup_name:
        return None
    with open_knowledge(database) as db:
        rows = db.execute(
            """SELECT e.*, p.title FROM names AS n
            JOIN entries AS e USING (entry_id) JOIN pages AS p USING (pageid)
            WHERE n.name = ? ORDER BY e.kind, e.name, e.key, e.pageid, e.entry_id""",
            (lookup_name,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            return {"candidates": [_identity(row, key) for row in rows]}
        row = rows[0]
    dlc = row["dlc"]
    bit = DLC_BY_GAME[version]
    attributes = {}
    if dlc is None or dlc & bit:
        groups = json.loads(row["attributes"])
        attributes.update(groups.get(str(SHARED_DLC), {}))
        attributes.update(groups.get(str(bit), {}))
    result = {
        **_identity(row, key),
        "ref": wiki_ref(row["title"]),
        "version": version,
        "attributes": attributes,
    }
    if dlc is not None:
        result["versions"] = [game for game, mask in DLC_BY_GAME.items() if dlc & mask]
    return result


def _read_slice(
    markdown: str, offset: int, section_breaks: Iterable[int]
) -> tuple[str, int]:
    prefix = ""
    if offset and markdown[offset : offset + 1] == "|":
        for table in MARKDOWN_TABLE.finditer(markdown):
            header = table["header"]
            if (
                table.end("header") <= offset < table.end()
                and len(header) < WIKI_READ_LIMIT // 2
            ):
                prefix = header
                break
    budget = WIKI_READ_LIMIT - len(prefix)
    end = min(offset + budget, len(markdown))
    if end < len(markdown):
        section_end = max(
            (stop for stop in section_breaks if offset < stop <= end), default=0
        )
        if section_end:
            end = section_end
        else:
            earliest = offset + budget // 2
            for boundary in ("\n\n", "\n", " "):
                position = markdown.rfind(boundary, earliest, end)
                if position >= earliest:
                    end = position + len(boundary)
                    break
    return prefix + markdown[offset:end], end


def read_wiki(
    database: Path, pageid: int, sectionid: int | None = None, offset: int = 0
) -> dict:
    if offset < 0:
        return {"error": "invalid_offset"}
    with open_knowledge(database) as db:
        page = db.execute(
            "SELECT title FROM pages WHERE pageid = ?", (pageid,)
        ).fetchone()
        if page is None:
            return {"error": "page_not_found"}
        section_filter = "" if sectionid is None else "AND sectionid = ?"
        params = (pageid,) if sectionid is None else (pageid, sectionid)
        sections = db.execute(
            "SELECT sectionid, title, markdown FROM sections WHERE pageid = ? "
            f"{section_filter} ORDER BY sectionid",
            params,
        ).fetchall()
    if sectionid is not None and not sections:
        return {"error": "section_not_found"}
    markdown = "\n\n".join(section["markdown"] for section in sections)
    if offset and offset >= len(markdown):
        return {"error": "invalid_offset"}
    section_breaks = accumulate(len(section["markdown"]) + 2 for section in sections)
    content, end = _read_slice(markdown, offset, section_breaks)
    locator = {"pageid": pageid}
    if sectionid is not None:
        locator["sectionid"] = sectionid
    result = {
        **locator,
        "title": page["title"],
        "markdown": content,
        "ref": wiki_ref(page["title"]),
        "next": {**locator, "offset": end} if end < len(markdown) else None,
    }
    if sectionid is None and end < len(markdown) and offset == 0:
        result["sections"] = [
            {"sectionid": section["sectionid"], "title": section["title"]}
            for section in sections
        ]
    return result
