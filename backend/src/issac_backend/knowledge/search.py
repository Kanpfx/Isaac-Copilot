from itertools import combinations
from pathlib import Path

from .database import open_knowledge
from .text import WORD, wiki_ref

SEARCH_LIMIT = 5

SEARCH = """
    SELECT s.pageid, s.sectionid, p.title, s.title AS section_title,
           snippet(wiki_fts, -1, '', '', ' … ', 30) AS snippet
    FROM wiki_fts
    JOIN sections AS s ON s.id = wiki_fts.rowid
    JOIN pages AS p USING (pageid)
    WHERE wiki_fts MATCH ?
    {page_filter}
    ORDER BY bm25(wiki_fts, 5.0, 3.0, 1.0, 0.5), s.pageid, s.sectionid
    LIMIT ?
"""


def search_wiki(database: Path, query: str, pageid: int | None = None) -> list[dict]:
    words = list(dict.fromkeys(WORD.findall(query.casefold())))[:16]
    if not words:
        return []
    terms = [f'"{word}"' for word in words]
    page_filter = ""
    section_match = ""
    if pageid is not None:
        page_filter = "AND s.pageid = ?"
        # Each section is indexed with its page title, which alone is not a section match.
        section_match = f" AND -title : ({' OR '.join(terms)})"
    params = () if pageid is None else (pageid,)
    sql = SEARCH.format(page_filter=page_filter)
    match = f"({' AND '.join(terms)}){section_match}"
    with open_knowledge(database) as db:
        rows = db.execute(sql, (match, *params, SEARCH_LIMIT)).fetchall()
        if not rows and len(terms) > 2:
            pairs = (
                f"({first} AND {second})" for first, second in combinations(terms, 2)
            )
            match = f"({' OR '.join(pairs)}){section_match}"
            rows = db.execute(sql, (match, *params, SEARCH_LIMIT)).fetchall()
    return [{**dict(row), "ref": wiki_ref(row["title"])} for row in rows]
