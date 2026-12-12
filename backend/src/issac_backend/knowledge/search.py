from pathlib import Path

from .database import open_knowledge
from .text import WORD, wiki_ref

SEARCH_LIMIT = 5

SEARCH = """
    SELECT s.pageid AS _pageid, s.sectionid, p.title, s.title AS section_title,
           snippet(wiki_fts, -1, '', '', ' … ', 30) AS snippet
    FROM wiki_fts
    JOIN sections AS s ON s.id = wiki_fts.rowid
    JOIN pages AS p USING (pageid)
    WHERE wiki_fts MATCH ?
    {page_filter}
    ORDER BY bm25(wiki_fts, 5.0, 3.0, 1.0), s.pageid, s.sectionid
    LIMIT ?
"""


def search_wiki(database: Path, query: str, pageid: int | None = None) -> list[dict]:
    words = list(dict.fromkeys(WORD.findall(query.casefold())))[:16]
    if not words:
        return []
    terms = [f'"{word}"' for word in words]
    page_filter = "" if pageid is None else "AND s.pageid = ?"
    params = () if pageid is None else (pageid,)
    sql = SEARCH.format(page_filter=page_filter)
    with open_knowledge(database) as db:
        rows = db.execute(sql, (" AND ".join(terms), *params, SEARCH_LIMIT)).fetchall()
        if len(rows) < SEARCH_LIMIT and len(terms) > 1:
            seen = {(row["_pageid"], row["sectionid"]) for row in rows}
            for row in db.execute(sql, (" OR ".join(terms), *params, SEARCH_LIMIT)):
                if (row["_pageid"], row["sectionid"]) not in seen:
                    rows.append(row)
                    if len(rows) == SEARCH_LIMIT:
                        break
    return [{**dict(row), "ref": wiki_ref(row["title"])} for row in rows]
