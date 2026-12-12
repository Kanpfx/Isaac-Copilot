import json
import re
import sqlite3
from pathlib import Path

from ..game.models import DEFAULT_GAME_VARIANT, GameVariant
from .database import open_knowledge
from .dlc import DLC_BY_GAME
from .text import name_key, wiki_ref

WIKI_READ_LIMIT = 4_000
MARKDOWN_TABLE = re.compile(
    r"(?m)^(?P<header>\|[^\n]+\|\n\|[ :|\-]+\|\n)(?:\|[^\n]*\|(?:\n|$))+"
)


def _identity(row: sqlite3.Row) -> dict:
    return {"name": row["name"], "key": row["key"], "fields": row["kind"]}


def lookup_item(
    database: Path, key: str, version: GameVariant = DEFAULT_GAME_VARIANT
) -> dict | None:
    key = name_key(key)
    if not key:
        return None
    with open_knowledge(database) as db:
        rows = db.execute(
            """SELECT e.*, p.title FROM names AS n
            JOIN entries AS e ON e.rowid = n.entry_id JOIN pages AS p USING (pageid)
            WHERE n.name = ? ORDER BY e.kind, e.name, e.key, e.pageid, e.rowid""",
            (key,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            return {
                "candidates": [
                    {"_pageid": row["pageid"], **_identity(row)} for row in rows
                ]
            }
        row = rows[0]
        sections = [
            dict(section)
            for section in db.execute(
                "SELECT sectionid, title FROM sections WHERE pageid = ? ORDER BY sectionid",
                (row["pageid"],),
            )
        ]
    result = {
        "_pageid": row["pageid"],
        "sections": sections,
        **_identity(row),
        "ref": wiki_ref(row["title"]),
    }
    if row["sectionid"] is not None:
        result["sectionid"] = row["sectionid"]
    dlc = row["dlc"]
    bit = DLC_BY_GAME[version]
    if dlc is not None:
        result["dlc"] = dlc
        if not dlc & bit:
            return result
    for group, attributes in json.loads(row["attributes"]).items():
        if int(group) & bit:
            result.update(attributes)
    return result


def _read_slice(markdown: str, offset: int) -> dict:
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
        earliest = offset + budget // 2
        for boundary in ("\n\n", "\n", " "):
            position = markdown.rfind(boundary, earliest, end + 1)
            if position >= earliest:
                end = min(position + len(boundary), end)
                break
    return {
        "markdown": prefix + markdown[offset:end],
        "next_offset": end if end < len(markdown) else None,
    }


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
        if sectionid is None:
            markdown = "\n\n".join(
                row["markdown"]
                for row in db.execute(
                    "SELECT markdown FROM sections WHERE pageid = ? ORDER BY sectionid",
                    (pageid,),
                )
            )
        else:
            section = db.execute(
                "SELECT markdown FROM sections WHERE pageid = ? AND sectionid = ?",
                (pageid, sectionid),
            ).fetchone()
            if section is None:
                return {"error": "section_not_found"}
            markdown = section["markdown"]
    return {
        **_read_slice(markdown, offset),
        "title": page["title"],
        "ref": wiki_ref(page["title"]),
    }
