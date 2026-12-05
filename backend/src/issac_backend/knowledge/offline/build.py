import json
import re
import sqlite3
from argparse import ArgumentParser
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from hashlib import blake2b
from itertools import pairwise
from pathlib import Path
from uuid import uuid4

from ..database import KNOWLEDGE_VERSION
from ..text import (
    FENCED_CODE,
    FOOTNOTE_DEF,
    HEADING,
    ITEM_KEYS,
    WIKI_READ_LIMIT,
    name_key,
    normalize_key,
    pinyin_key,
    search_tokens,
    visible_text,
)
from .sources import read_tabx, source_path, title_key

ITEM_TYPES = {"c": "item", "t": "trinket", "k": "card", "p": "pill_effect"}
ITEM_SOURCE = "https://isaac.huijiwiki.com/wiki/Data:Item.tabx"
POOL_FILES = {
    "repentance": "Data_Itempool_rep.jsonl",
    "repentance_plus": "Data_Itempool_repp.jsonl",
}
CHUNK_TARGET = 2_200
SENTENCE_BOUNDARY = re.compile(r"[。！？]|[.!?][ \t]")
HEADING_VERSION_PREFIX = re.compile(r"^(?:\([^)]*版本[^)]*\)\s*)+")
TABLE_HEADER = re.compile(r"^\|[^\n]+\n\|[ \t:|\-]+\|[ \t]*\n", re.MULTILINE)

SCHEMA = """
CREATE TABLE items (
    record_id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    game_id INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX items_key ON items (key);
CREATE INDEX items_game_id ON items (game_id);
CREATE TABLE item_names (
    name TEXT NOT NULL,
    is_pinyin INTEGER NOT NULL,
    record_id INTEGER NOT NULL REFERENCES items (record_id),
    PRIMARY KEY (name, is_pinyin, record_id)
) WITHOUT ROWID;
CREATE TABLE wiki_pages (
    page_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    display_title TEXT NOT NULL,
    revision_id INTEGER NOT NULL,
    revision_timestamp TEXT NOT NULL,
    source_url TEXT NOT NULL,
    markdown TEXT NOT NULL,
    redirect_title TEXT
);
CREATE TABLE wiki_sections (
    row_id INTEGER PRIMARY KEY,
    page_id INTEGER NOT NULL REFERENCES wiki_pages (page_id),
    section_id INTEGER NOT NULL,
    title TEXT,
    level INTEGER NOT NULL,
    part INTEGER NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    read_prefix TEXT NOT NULL,
    UNIQUE (page_id, section_id)
);
CREATE INDEX wiki_sections_order ON wiki_sections (page_id, start_offset);
CREATE TABLE wiki_names (
    name TEXT NOT NULL,
    page_id INTEGER NOT NULL REFERENCES wiki_pages (page_id),
    section_id INTEGER NOT NULL,
    PRIMARY KEY (name, page_id, section_id)
) WITHOUT ROWID;
CREATE TABLE wiki_footnotes (
    page_id INTEGER NOT NULL REFERENCES wiki_pages (page_id),
    number INTEGER NOT NULL,
    markdown TEXT NOT NULL,
    PRIMARY KEY (page_id, number)
) WITHOUT ROWID;
CREATE VIRTUAL TABLE wiki_fts USING fts5(title, heading, body, content='');
CREATE TABLE knowledge_metadata (
    source TEXT NOT NULL,
    source_manifest_version TEXT,
    latest_wiki_revision TEXT
);
"""


def _jsonl(path: Path, expected: int | None) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    if expected is not None and len(rows) != expected:
        raise ValueError(
            f"Expected {expected} records in {path.name}, found {len(rows)}"
        )
    return rows


def _item_pages(pages: list[dict]) -> dict[str, dict]:
    found = {}
    for page in pages:
        if page["markdown"]:
            for key in page.get("entity_keys", []):
                found.setdefault(key, page)
    for page in pages:
        title = normalize_key(page["title"])
        if ITEM_KEYS.fullmatch(title) and page["markdown"]:
            found[title] = page
    return found


def _split_names(value: str | None) -> list[str]:
    return (value or "").split(";")


def _quality(value: int | None) -> int | None:
    return value if value in (0, 1, 2, 3, 4) else None


def _insert_items(
    db: sqlite3.Connection,
    items: list[dict],
    keywords: dict[str, dict],
    pages: dict[str, dict],
    pools: dict[str, dict[int, set[str]]],
) -> tuple[int, dict[int, set[str]]]:
    records: dict[str, int] = {}
    page_aliases: dict[int, set[str]] = defaultdict(set)
    for item in items:
        key = item["page"]
        parsed_key = ITEM_KEYS.fullmatch(key)
        if not parsed_key or int(parsed_key[2]) != item["id"]:
            raise ValueError(f"Invalid item key or ID: {key}")

        subtype = item.get("subtype") or ""
        item_type = ITEM_TYPES[parsed_key[1]]
        if item_type == "card" and subtype.startswith("符文"):
            item_type = "rune"
        rep: dict[str, object] = {"quality": _quality(item.get("quality"))}
        repp: dict[str, object] = {
            "quality": _quality(item.get("QualityRepp", item.get("quality")))
        }
        if item_type == "item" and subtype == "主动道具":
            rep["charge_config"] = item.get("charge")
            repp["charge_config"] = item.get("ChargeRepp", item.get("charge"))

        variants = {"repentance": rep, "repentance_plus": repp}
        if item_type == "item":
            for variant, members in pools.items():
                variants[variant]["pools"] = sorted(members.get(item["id"], ()))

        page = pages.get(key)
        entry = {
            "key": key,
            "game_id": item["id"],
            "type": item_type,
            "name_zh": item["namezh"],
            "name_en": item["nameen"],
            "effect": item["effect"],
            "source_url": ITEM_SOURCE,
            "variants": variants,
        }
        if requirement := item.get("unlock_requirement"):
            entry["unlock"] = requirement
        if page is not None:
            entry.update(
                page_id=page["page_id"],
                source_url=page["source_url"],
            )
        payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        if payload not in records:
            cursor = db.execute(
                "INSERT INTO items (key, game_id, payload) VALUES (?, ?, ?)",
                (key, item["id"], payload),
            )
            records[payload] = cursor.lastrowid

        aliases = keywords.get(key, {})
        names = [
            item["namezh"],
            item["nameen"],
            *_split_names(item.get("namelist")),
            *_split_names(aliases.get("name_alias")),
        ]
        pinyin = _split_names(aliases.get("PinyinIndex"))
        indexed_names = {
            (normalized, False)
            for value in names
            for clean in (normalize_key, name_key)
            if value and (normalized := clean(value))
        }
        indexed_names.update(
            (normalized, True) for value in pinyin if (normalized := pinyin_key(value))
        )
        db.executemany(
            "INSERT OR IGNORE INTO item_names VALUES (?, ?, ?)",
            ((name, is_pinyin, records[payload]) for name, is_pinyin in indexed_names),
        )
        if page is not None:
            page_aliases[page["page_id"]].update(name for name, _ in indexed_names)
    return len(records), page_aliases


def _chunk_end(
    markdown: str, start: int, end: int, fences: list[tuple[int, int]]
) -> int:
    if end - start <= CHUNK_TARGET:
        return end
    target = start + CHUNK_TARGET
    limit = min(start + WIKI_READ_LIMIT, end)
    for separator in ("\n\n", "\n"):
        stop = markdown.rfind(separator, start + CHUNK_TARGET // 2, target)
        while stop >= 0:
            boundary = stop + len(separator)
            if not any(left < boundary < right for left, right in fences):
                return boundary
            stop = markdown.rfind(separator, start + CHUNK_TARGET // 2, stop)
    for left, right in fences:
        if left < target < right <= limit:
            return right
        if start < left < target < right:
            return left
    for boundary in reversed(
        list(SENTENCE_BOUNDARY.finditer(markdown, start + CHUNK_TARGET // 2, target))
    ):
        if not any(left < boundary.end() < right for left, right in fences):
            return boundary.end()
    return limit


def _table_prefix(markdown: str, section_start: int, start: int) -> str:
    if start == section_start or not markdown.startswith("|", start):
        return ""
    table_start = start
    while table_start > section_start:
        previous = max(
            section_start, markdown.rfind("\n", section_start, table_start - 1) + 1
        )
        if not markdown.startswith("|", previous):
            break
        table_start = previous
    header = TABLE_HEADER.match(markdown, table_start, start)
    return header[0] if header else ""


def _section_ranges(
    markdown: str,
) -> Iterator[tuple[str | None, int, int, int, int, str]]:
    fences = [(match.start(), match.end()) for match in FENCED_CODE.finditer(markdown)]
    boundaries = [(0, 0, None)]
    path: list[tuple[int, str]] = []
    for match in HEADING.finditer(markdown):
        if any(left <= match.start() < right for left, right in fences):
            continue
        level = len(match[1])
        path = [(depth, title) for depth, title in path if depth < level]
        path.append((level, visible_text(match[2]).strip()))
        boundaries.append(
            (match.start(), level, " › ".join(title for _, title in path))
        )
    boundaries.append((len(markdown), 0, None))

    for (start, level, title), (end, _, _) in pairwise(boundaries):
        section_start = start
        end = start + len(markdown[start:end].rstrip())
        part = 1
        while start < end:
            stop = _chunk_end(markdown, start, end, fences)
            prefix = _table_prefix(markdown, section_start, start)
            if stop - start + len(prefix) > WIKI_READ_LIMIT:
                # A very long single row can exhaust the hard read limit alone.
                prefix = ""
            yield title, level, part, start, stop, prefix
            start = stop
            while start < end and markdown[start] == "\n":
                start += 1
            part += 1


def _separate_footnotes(markdown: str) -> tuple[str, list[tuple[int, str]]]:
    body, separator, definitions = markdown.rpartition("\n\n")
    if separator:
        notes = [FOOTNOTE_DEF.fullmatch(line) for line in definitions.splitlines()]
        if notes and all(notes):
            return body, [(int(note[1]), note[0]) for note in notes if note is not None]
    return markdown, []


def _article_aliases(
    pages: list[dict], keywords: dict[str, dict], item_aliases: dict[int, set[str]]
) -> tuple[dict[int, set[str]], dict[int, dict[str, str]]]:
    page_titles = {
        title_key(page["title"]): page["page_id"] for page in pages if page["markdown"]
    }
    aliases: dict[int, set[str]] = defaultdict(set, item_aliases)
    anchored: dict[int, dict[str, str]] = defaultdict(dict)
    for key, row in keywords.items():
        if ITEM_KEYS.fullmatch(key):
            continue
        title, _, anchor = key.partition("#")
        if page_id := page_titles.get(title_key(title)):
            for value in _split_names(row.get("name_alias")) + _split_names(
                row.get("PinyinIndex")
            ):
                if name := name_key(value):
                    if anchor:
                        anchored[page_id][name] = title_key(anchor)
                    else:
                        aliases[page_id].add(name)
    for page in pages:
        target = (page.get("redirect_title") or "").partition("#")[0]
        if page_id := page_titles.get(title_key(target)):
            aliases[page_id].add(name_key(page["title"]))
    return aliases, anchored


def _insert_pages(
    db: sqlite3.Connection,
    pages: list[dict],
    item_aliases: dict[int, set[str]],
    keywords: dict[str, dict],
) -> None:
    aliases, anchored = _article_aliases(pages, keywords, item_aliases)
    for page in pages:
        page_id = page["page_id"]
        title = page["title"]
        display_title = page.get("display_title") or title
        markdown, footnotes = _separate_footnotes(page["markdown"])
        db.execute(
            "INSERT INTO wiki_pages VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                page_id,
                title,
                display_title,
                page["revision_id"],
                page["revision_timestamp"],
                page["source_url"],
                markdown,
                page.get("redirect_title"),
            ),
        )
        if not markdown:
            continue
        db.executemany(
            "INSERT INTO wiki_footnotes VALUES (?, ?, ?)",
            ((page_id, number, note) for number, note in footnotes),
        )
        labels = {name_key(title), name_key(display_title), *aliases[page_id]} - {""}
        db.executemany(
            "INSERT INTO wiki_names VALUES (?, ?, -1)",
            ((name, page_id) for name in sorted(labels)),
        )
        title_tokens = " ".join(dict.fromkeys(search_tokens(" ".join(sorted(labels)))))
        # A previous conversation may contain a section ID from an older database.
        revision = blake2b(markdown.encode(), digest_size=16)
        for heading, level, part, start, end, prefix in _section_ranges(markdown):
            locator = revision.copy()
            locator.update(f"{page_id}:{page['revision_id']}:{start}:{end}".encode())
            section_id = (1 << 48) | int.from_bytes(locator.digest()[:6], "big")
            cursor = db.execute(
                """INSERT INTO wiki_sections
                   (page_id, section_id, title, level, part, start_offset, end_offset, read_prefix)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (page_id, section_id, heading, level, part, start, end, prefix),
            )
            body = HEADING.sub("", FENCED_CODE.sub("", markdown[start:end]))
            body_tokens = search_tokens(visible_text(body))
            if not body_tokens:
                continue
            scoped = [
                name
                for name, anchor in anchored.get(page_id, {}).items()
                if heading
                and HEADING_VERSION_PREFIX.sub(
                    "", title_key(heading.rsplit(" › ", 1)[-1])
                )
                == anchor
            ]
            if part == 1:
                db.executemany(
                    "INSERT INTO wiki_names VALUES (?, ?, ?)",
                    ((name, page_id, section_id) for name in scoped),
                )
            db.execute(
                "INSERT INTO wiki_fts(rowid, title, heading, body) VALUES (?, ?, ?, ?)",
                (
                    cursor.lastrowid,
                    title_tokens,
                    " ".join(search_tokens(" ".join([heading or "", *sorted(scoped)]))),
                    " ".join(body_tokens),
                ),
            )


def _cleaned_inputs(
    source_dir: Path, artifacts: dict[str, int] | None
) -> tuple[list[dict], list[dict], list[dict], dict[str, dict[int, set[str]]]]:
    if artifacts is None:
        files = dict.fromkeys(
            path.relative_to(source_dir).as_posix()
            for path in (
                *(source_dir / "tables").glob("*.jsonl"),
                *(source_dir / "data").glob("*.jsonl"),
                *(source_dir / "wiki").rglob("*.jsonl"),
            )
        )
        if (source_dir / "Data_Item.tabx").is_file() and not any(
            f"{directory}/Data_Item.jsonl" in files for directory in ("tables", "data")
        ):
            return (
                read_tabx(source_dir / "Data_Item.tabx"),
                read_tabx(source_dir / "Data_ItemKeywords.tabx"),
                [],
                {},
            )
    else:
        files = artifacts
        for name, count in files.items():
            if type(count) is not int or count < 0:
                raise ValueError(f"Invalid record count for {name}")
            source_path(source_dir, {"file": name})

    def read(name: str) -> list[dict]:
        if name not in files:
            raise ValueError(f"Missing knowledge input {name}")
        return _jsonl(source_path(source_dir, {"file": name}), files[name])

    tables = (
        "data"
        if "data/Data_Item.jsonl" in files and "tables/Data_Item.jsonl" not in files
        else "tables"
    )
    items = read(f"{tables}/Data_Item.jsonl")
    keywords = read(f"{tables}/Data_ItemKeywords.jsonl")
    pages = [
        page
        for name in sorted(files)
        if name.startswith("wiki/") and name.endswith(".jsonl")
        for page in read(name)
    ]
    if not pages:
        raise ValueError(f"No Wiki page records in {source_dir / 'wiki'}")
    pools = {}
    for variant, filename in POOL_FILES.items():
        name = f"{tables}/{filename}"
        if name in files:
            members: dict[int, set[str]] = defaultdict(set)
            for row in read(name):
                members[row["id"]].add(row["name"])
            pools[variant] = members
    return items, keywords, pages, pools


def _validate_knowledge(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise ValueError("Knowledge database failed SQLite integrity validation")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Knowledge database has invalid foreign keys")
    db.execute("INSERT INTO wiki_fts(wiki_fts) VALUES ('integrity-check')")
    if (
        db.execute(
            """SELECT 1 FROM wiki_fts AS f LEFT JOIN wiki_sections AS s ON f.rowid = s.row_id
           WHERE s.row_id IS NULL
           UNION ALL
           SELECT 1 FROM wiki_names AS n LEFT JOIN wiki_sections AS s USING (page_id, section_id)
           WHERE n.section_id >= 0 AND s.row_id IS NULL
           LIMIT 1"""
        ).fetchone()
        is not None
    ):
        raise ValueError("Knowledge database has invalid section references")


def build_knowledge(source_dir: Path, output: Path) -> int:
    source_dir = source_dir.resolve()
    report_path = source_dir / "report.json"
    report = (
        json.loads(report_path.read_text(encoding="utf-8"))
        if report_path.is_file()
        else {}
    )
    items, keyword_rows, pages, pools = _cleaned_inputs(
        source_dir, report.get("artifacts")
    )
    if not items:
        raise ValueError(f"No item records in {source_dir}")
    keywords = {row["page"]: row for row in keyword_rows}

    output.parent.mkdir(parents=True, exist_ok=True)
    # SQLite creates this sibling with the destination directory's ACL on Windows.
    temporary = output.with_name(f".knowledge-{uuid4().hex}.db")
    try:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.executescript(SCHEMA)
            count, aliases = _insert_items(
                db, items, keywords, _item_pages(pages), pools
            )
            _insert_pages(db, pages, aliases, keywords)
            db.execute(
                "INSERT INTO knowledge_metadata VALUES (?, ?, ?)",
                (
                    report.get("source") or "https://isaac.huijiwiki.com",
                    report.get("raw_manifest_version"),
                    max((page["revision_timestamp"] for page in pages), default=None),
                ),
            )
            db.execute(f"PRAGMA user_version = {KNOWLEDGE_VERSION}")
            _validate_knowledge(db)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return count


def main() -> None:
    parser = ArgumentParser(description="Build the local Wiki knowledge database.")
    parser.add_argument("--source-dir", type=Path, default=Path("data/clean"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/knowledge/knowledge.db")
    )
    args = parser.parse_args()
    count = build_knowledge(args.source_dir, args.output)
    print(f"Built {args.output} with {count} items.")


if __name__ == "__main__":
    main()
