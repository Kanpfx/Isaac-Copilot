import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal

KNOWLEDGE_VERSION = 5
KnowledgeStatus = Literal["ready", "missing", "unsupported", "invalid"]


class UnsupportedKnowledgeVersion(sqlite3.DatabaseError):
    pass


@contextmanager
def open_knowledge(database: Path) -> Iterator[sqlite3.Connection]:
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1.5)) as connection:
        if connection.execute("PRAGMA user_version").fetchone()[0] != KNOWLEDGE_VERSION:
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
            connection.execute("SELECT title FROM pages LIMIT 0")
            connection.execute("SELECT id, markdown FROM sections LIMIT 0")
            connection.execute(
                "SELECT entry_id, attributes, name_zh, aliases_zh FROM entries LIMIT 0"
            )
            connection.execute("SELECT name FROM names LIMIT 0")
            orphan = connection.execute(
                """
                SELECT 1 FROM wiki_fts
                LEFT JOIN sections ON sections.id = wiki_fts.rowid
                WHERE sections.id IS NULL
                LIMIT 1
                """
            ).fetchone()
            if orphan is not None:
                return "invalid"
            return "ready"
    except FileNotFoundError:
        return "missing"
    except UnsupportedKnowledgeVersion:
        return "unsupported"
    except (OSError, sqlite3.Error):
        return "invalid"
