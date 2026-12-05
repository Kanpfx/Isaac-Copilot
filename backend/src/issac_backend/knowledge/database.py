import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal, TypedDict

KNOWLEDGE_VERSION = 2
KnowledgeStatus = Literal["ready", "missing", "unsupported", "invalid"]


class UnsupportedKnowledgeVersion(sqlite3.DatabaseError):
    pass


@contextmanager
def open_knowledge(database: Path) -> Iterator[sqlite3.Connection]:
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1.5)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version != KNOWLEDGE_VERSION:
            raise UnsupportedKnowledgeVersion()
        connection.row_factory = sqlite3.Row
        yield connection


def knowledge_status(database: Path | None) -> KnowledgeStatus:
    if database is None:
        return "missing"
    try:
        database.stat()
        with open_knowledge(database) as connection:
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                return "invalid"
            connection.execute("SELECT payload FROM items LIMIT 0")
            connection.execute("SELECT name FROM item_names LIMIT 0")
            connection.execute("SELECT markdown FROM wiki_pages LIMIT 0")
            connection.execute(
                "SELECT section_id, read_prefix FROM wiki_sections LIMIT 0"
            )
            connection.execute("SELECT rowid FROM wiki_fts LIMIT 0")
            connection.execute("SELECT name, section_id FROM wiki_names LIMIT 0")
            connection.execute("SELECT number FROM wiki_footnotes LIMIT 0")
            if (
                connection.execute("SELECT source FROM knowledge_metadata").fetchone()
                is None
            ):
                return "invalid"
            return "ready"
    except FileNotFoundError:
        return "missing"
    except UnsupportedKnowledgeVersion:
        return "unsupported"
    except (OSError, sqlite3.Error):
        return "invalid"


class WikiPageSource(TypedDict):
    page_id: int
    title: str
    source_url: str


def page_source(row: sqlite3.Row) -> WikiPageSource:
    return {
        "page_id": row["page_id"],
        "title": row["display_title"],
        "source_url": row["source_url"],
    }
