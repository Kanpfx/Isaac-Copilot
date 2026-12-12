import json
import sqlite3
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from issac_backend.knowledge.database import KNOWLEDGE_VERSION, knowledge_status
from issac_backend.knowledge.dlc import DLC_LABELS, DLC_MASKS, SHARED_DLC
from issac_backend.knowledge.text import (
    link_labels,
    name_key,
    search_text,
    wiki_markdown,
)

from .catalog import build_catalog

DATA_DIR = Path(__file__).resolve().parents[1]
SOURCE = DATA_DIR / "bindingofisaacrebirth.wiki.gg" / "clean"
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
    FOREIGN KEY (pageid, sectionid) REFERENCES sections (pageid, sectionid)
);
CREATE TABLE names (
    name TEXT NOT NULL,
    entry_id INTEGER NOT NULL REFERENCES entries,
    PRIMARY KEY (name, entry_id)
) WITHOUT ROWID;
CREATE VIRTUAL TABLE wiki_fts USING fts5(
    title, heading, body, tokenize='porter unicode61 remove_diacritics 2'
);
"""


def _load_pages(source: Path) -> dict[int, dict]:
    directory = source / "XML"
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["schema_version"] != 4:
        raise ValueError("Expected wiki.gg clean XML schema 4")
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


def _extra_sections(source: Path) -> dict[int, dict[str, list[tuple[str, str]]]]:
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
            notes[row["_pageID"]][heading].append((description, line))
    return notes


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
            # Table headers and DLC scope stay in Read; repeated prefixes add no search hits.
            sections.append(
                [
                    link_labels(wiki_markdown(section["title"])),
                    wiki_markdown(markdown, references),
                    wiki_markdown(
                        markdown[section.get("prefix_length", 0) :], references
                    ),
                ]
            )
        page_text = " ".join(search_text(section[1]).casefold() for section in sections)
        for heading, additions in notes.get(pageid, {}).items():
            lines = [
                line
                for description, line in additions
                if search_text(description).casefold() not in page_text
            ]
            if not lines:
                continue
            body = "\n".join(f"- {line}" for line in dict.fromkeys(lines))
            section = next(
                (s for s in sections if name_key(s[0]) == name_key(heading)), None
            )
            if section is None:
                sections.append([heading, f"## {heading}\n\n{body}", body])
            else:
                section[1] = "\n\n".join(part for part in (section[1], body) if part)
                section[2] = "\n\n".join(part for part in (section[2], body) if part)
        if pageid in pool_sections:
            body = pool_sections[pageid]
            sections.append(["Pool members", body, body])
        for sectionid, (heading, markdown, indexed) in enumerate(sections):
            cursor = db.execute(
                "INSERT INTO sections (pageid, sectionid, title, markdown) VALUES (?, ?, ?, ?)",
                (pageid, sectionid, heading, markdown),
            )
            if page["page_type"] == "article" and indexed:
                db.execute(
                    "INSERT INTO wiki_fts (rowid, title, heading, body) VALUES (?, ?, ?, ?)",
                    (cursor.lastrowid, title, heading, search_text(indexed)),
                )


def build_knowledge(source_dir: Path, output: Path) -> int:
    pages = _load_pages(source_dir)
    entries, names, pools = build_catalog(source_dir, pages)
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
                "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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


def main() -> None:
    parser = ArgumentParser(
        description="Build the local English Wiki knowledge database."
    )
    parser.add_argument("--source-dir", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    count = build_knowledge(args.source_dir, args.output)
    print(f"Built {args.output} with {count} Wiki pages.")


if __name__ == "__main__":
    main()
