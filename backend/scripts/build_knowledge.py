"""Build and package the Wiki database from local preprocessed data.

Run from the repository root with:
    uv run --project backend --locked python -m backend.scripts.build_knowledge --archive data/knowledge/knowledge.zip
"""

import json
import sqlite3
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from issac_backend.knowledge.database import KNOWLEDGE_VERSION, knowledge_status
from issac_backend.knowledge.dlc import DLC_LABELS, DLC_MASKS, SHARED_DLC
from issac_backend.knowledge.query import MARKDOWN_TABLE, WIKI_READ_LIMIT
from issac_backend.knowledge.text import (
    WIKI_ARTICLE_BASE,
    link_labels,
    name_key,
    search_text,
    wiki_markdown,
)

from .catalog import build_catalog

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
WIKI_DIR = DATA_DIR / "bindingofisaacrebirth.wiki.gg"
SOURCE = WIKI_DIR / "clean"
ALIASES = WIKI_DIR / "lookup.jsonl"
OUTPUT = DATA_DIR / "knowledge" / "knowledge.db"

SCHEMA = f"""
CREATE TABLE pages (
    pageid INTEGER PRIMARY KEY,
    title TEXT NOT NULL
);
CREATE TABLE sections (
    id INTEGER PRIMARY KEY,
    pageid INTEGER NOT NULL REFERENCES pages,
    sectionid INTEGER NOT NULL,
    title TEXT NOT NULL,
    markdown TEXT NOT NULL,
    UNIQUE (pageid, sectionid)
);
CREATE TABLE entries (
    entry_id INTEGER PRIMARY KEY,
    pageid INTEGER NOT NULL REFERENCES pages,
    name TEXT NOT NULL,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    dlc INTEGER CHECK (dlc IN ({", ".join(map(str, DLC_MASKS))})),
    sectionid INTEGER,
    attributes TEXT NOT NULL,
    name_zh TEXT,
    aliases_zh TEXT,
    FOREIGN KEY (pageid, sectionid) REFERENCES sections (pageid, sectionid)
);
CREATE TABLE names (
    name TEXT NOT NULL,
    entry_id INTEGER NOT NULL REFERENCES entries,
    PRIMARY KEY (name, entry_id)
) WITHOUT ROWID;
CREATE VIRTUAL TABLE wiki_fts USING fts5(
    title, heading, body, table_body, tokenize='porter unicode61 remove_diacritics 2'
);
"""


def _load_pages(source: Path) -> dict[int, dict]:
    directory = source / "XML"
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["schema_version"] != 4:
        raise ValueError("Expected wiki.gg clean XML schema 4")
    if manifest.get("article_base_url") != WIKI_ARTICLE_BASE:
        raise ValueError("Expected English The Binding of Isaac Wiki data")
    pages = {}
    for export in manifest["exports"]:
        batch = (directory / export["json"]).read_bytes()
        if sha256(batch).hexdigest() != export["sha256"]:
            raise ValueError(f"Invalid checksum for {export['json']}")
        records = json.loads(batch)
        if len(records) != export["pages_in_json"]:
            raise ValueError(f"Invalid page count for {export['json']}")
        for page in records:
            pageid = page["pageid"]
            if pageid in pages:
                raise ValueError(f"Duplicate page ID: {pageid}")
            sections = page["sections"]
            if [section["sectionid"] for section in sections] != list(
                range(len(sections))
            ):
                raise ValueError(f"Invalid section order on page {pageid}")
            for section in sections:
                if not 0 <= section.get("prefix_length", 0) <= len(section["markdown"]):
                    raise ValueError(f"Invalid repeated prefix on page {pageid}")
            pages[pageid] = page
    if not pages or len(pages) != manifest["pages"]:
        raise ValueError("Invalid Wiki page count")
    return pages


def _extra_sections(source: Path) -> dict[int, dict[str, list[str]]]:
    notes = defaultdict(lambda: defaultdict(list))
    for table, heading, label in (
        ("bug", "Bugs", ""),
        ("bob_combination", "Synergies", "Book of Belial"),
        ("bov_combination", "Synergies", "Book of Virtues"),
    ):
        records = json.loads((source / "cargo" / f"{table}.json").read_bytes())
        for row in records:
            description = wiki_markdown(row["description"])
            if not description:
                continue
            detail = label
            if table == "bug":
                parts = (
                    DLC_LABELS.get(row.get("dlc", SHARED_DLC)),
                    row.get("platform"),
                )
                detail = ", ".join(part for part in parts if part)
            line = f"**{detail}:** {description}" if detail else description
            notes[row["_pageID"]][heading].append(line)
    return notes


def _search_columns(
    markdown: str, start: int, references: dict[str, str] | None
) -> tuple[str, str]:
    prose = []
    tables = []
    for table in MARKDOWN_TABLE.finditer(markdown):
        if table.end() <= start:
            continue
        if start < table.start():
            prose.append(markdown[start : table.start()])
        tables.append(markdown[max(start, table.start()) : table.end()])
        start = table.end()
    prose.append(markdown[start:])
    return (
        search_text(wiki_markdown("\n\n".join(prose), references)),
        search_text(wiki_markdown("\n\n".join(tables), references)),
    )


def _pool_chunks(markdown: str) -> list[str]:
    if len(markdown) <= WIKI_READ_LIMIT:
        return [markdown]
    heading, *blocks = markdown.split("\n\n")
    prefix = heading
    chunks = []
    for block in blocks:
        if block.startswith("### "):
            prefix = f"{heading}\n\n{block}"
            continue
        chunk = prefix + "\n\n"
        for row in block.splitlines():
            if len(chunk) + len(row) + 1 > WIKI_READ_LIMIT:
                chunks.append(chunk.rstrip())
                chunk = prefix + "\n\n"
            chunk += row + "\n"
        chunks.append(chunk.rstrip())
    return chunks


def _insert_pages(
    db: sqlite3.Connection,
    pages: dict[int, dict],
    pool_sections: dict[int, str],
    notes: dict[int, dict[str, list[tuple[str, str]]]],
) -> None:
    for pageid, page in sorted(pages.items()):
        title = page["title"]
        db.execute("INSERT INTO pages VALUES (?, ?)", (pageid, title))
        sections = []
        references = page.get("references")
        for section in page["sections"]:
            markdown = section["markdown"]
            prose, table = _search_columns(
                markdown, section.get("prefix_length", 0), references
            )
            sections.append(
                [
                    link_labels(wiki_markdown(section["title"])),
                    wiki_markdown(markdown, references, keep_dlc=True),
                    prose,
                    table,
                ]
            )
        page_text = (
            " "
            + " ".join(f"{prose} {table}".casefold() for _, _, prose, table in sections)
            + " "
        )
        for heading, additions in notes.get(pageid, {}).items():
            lines = [
                line
                for line in additions
                if f" {search_text(line).casefold()} " not in page_text
            ]
            if not lines:
                continue
            body = "\n".join(f"- {line}" for line in dict.fromkeys(lines))
            section = next(
                (s for s in sections if name_key(s[0]) == name_key(heading)), None
            )
            indexed = search_text(body)
            if section is None or len(section[1]) + len(body) + 2 > WIKI_READ_LIMIT:
                sections.append([heading, f"## {heading}\n\n{body}", indexed, ""])
            else:
                section[1] = "\n\n".join(part for part in (section[1], body) if part)
                section[2] = " ".join(part for part in (section[2], indexed) if part)
        if pageid in pool_sections:
            for body in _pool_chunks(pool_sections[pageid]):
                sections.append(["Pool members", body, "", search_text(body)])
        for sectionid, (heading, markdown, prose, table) in enumerate(sections):
            cursor = db.execute(
                "INSERT INTO sections (pageid, sectionid, title, markdown) VALUES (?, ?, ?, ?)",
                (pageid, sectionid, heading, markdown),
            )
            if page["page_type"] == "article" and (
                table or (prose and prose.casefold() != search_text(heading).casefold())
            ):
                db.execute(
                    "INSERT INTO wiki_fts (rowid, title, heading, body, table_body) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (cursor.lastrowid, title, heading, prose, table),
                )


def build_knowledge(
    source_dir: Path, output: Path, *, alias_path: Path = ALIASES
) -> int:
    pages = _load_pages(source_dir)
    entries, names, pools = build_catalog(source_dir, pages, alias_path)
    notes = _extra_sections(source_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Create the final file beside the output so it inherits the output directory's ACL.
    compact = output.with_name(f".knowledge-{uuid4().hex}.tmp")
    try:
        with (
            TemporaryDirectory(dir=output.parent, prefix=".knowledge-") as staging,
            closing(sqlite3.connect(Path(staging) / "build.db")) as db,
        ):
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(SCHEMA)
            _insert_pages(db, pages, pools, notes)
            db.executemany(
                "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        entry_id,
                        e.pageid,
                        e.name,
                        e.key,
                        e.kind,
                        e.dlc,
                        e.sectionid,
                        json.dumps(
                            e.attributes, ensure_ascii=False, separators=(",", ":")
                        ),
                        e.name_zh,
                        json.dumps(e.aliases_zh, ensure_ascii=False)
                        if e.aliases_zh
                        else None,
                    )
                    for entry_id, e in enumerate(entries)
                ),
            )
            db.executemany(
                "INSERT INTO names VALUES (?, ?)",
                (
                    (name, entry_id)
                    for name in sorted(names)
                    for entry_id in sorted(names[name])
                ),
            )
            db.execute("INSERT INTO wiki_fts(wiki_fts) VALUES ('optimize')")
            db.execute("INSERT INTO wiki_fts(wiki_fts) VALUES ('integrity-check')")
            db.execute(f"PRAGMA user_version = {KNOWLEDGE_VERSION}")
            db.commit()
            db.execute("VACUUM INTO ?", (str(compact),))
        if knowledge_status(compact) != "ready":
            raise ValueError("Knowledge database failed SQLite integrity validation")
        compact.replace(output)
    finally:
        compact.unlink(missing_ok=True)
    return len(pages)


def export_knowledge(database: Path, output: Path) -> None:
    notice = OUTPUT.with_name("DATA.txt")
    if output.resolve() in {database.resolve(), notice.resolve()}:
        raise ValueError("Archive must be separate from the database and notice")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".knowledge-{uuid4().hex}.tmp")
    try:
        with ZipFile(staging, "x") as archive:
            for path, name in ((database, "knowledge.db"), (notice, "DATA.txt")):
                entry = ZipInfo(name)
                entry.compress_type = ZIP_DEFLATED
                with path.open("rb") as reader, archive.open(entry, "w") as writer:
                    copyfileobj(reader, writer)
        staging.replace(output)
    finally:
        staging.unlink(missing_ok=True)


def main() -> None:
    parser = ArgumentParser(
        description="Build the local English Wiki knowledge database."
    )
    parser.add_argument("--source-dir", type=Path, default=SOURCE)
    parser.add_argument("--aliases", type=Path, default=ALIASES)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--archive", type=Path, help="Export an installable ZIP archive."
    )
    args = parser.parse_args()
    if args.archive is not None and args.archive.resolve() == args.output.resolve():
        parser.error("--archive must differ from --output")
    count = build_knowledge(args.source_dir, args.output, alias_path=args.aliases)
    print(f"Built {args.output} with {count} Wiki pages.")
    if args.archive is not None:
        export_knowledge(args.output, args.archive)
        print(f"Exported {args.archive}.")


if __name__ == "__main__":
    main()
