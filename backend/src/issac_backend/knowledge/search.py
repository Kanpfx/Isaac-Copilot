import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from .database import WikiPageSource, open_knowledge, page_source
from .text import (
    BLOCK_MARKER,
    FENCED_CODE,
    HEADING,
    name_key,
    normalize_key,
    search_tokens,
    visible_text,
)

HIT_LIMIT = 5
CANDIDATE_LIMIT = 48
TOTAL_CANDIDATE_LIMIT = 192
EXCERPT_LIMIT = 360
STOP_WORDS = frozenset(("的", "和", "与", "了", "吗", "如何", "怎么", "什么", "是否"))
SYNERGY = re.compile(r"联动|协同效应|协同")
ENTERING = re.compile(r"怎么进|如何进|如何到|怎么去|如何去|进入")
CLAUSE_PREFIX = re.compile(r"^(?:\([^)]*版本[^)]*\)\s*)*")
CONDITIONS = re.compile(r"怎么|如何|进入|开启|生成|概率|条件")
MAIN_SECTIONS = re.compile(r"效果|机制|说明|条件|概率|生成|协同")
DECORATIVE_SECTIONS = re.compile(r"画廊|轶事|导航")
VERSION_MARKER = re.compile(r"[（(]忏悔\+?版本(?:特性|移除)[）)]")
CLAUSE_END = re.compile(r"[。；！？;|]")

SECTION_SQL = """
    SELECT p.page_id, p.display_title, p.source_url, s.row_id, s.section_id,
           s.title AS section_title, s.level,
           substr(p.markdown, s.start_offset + 1, s.end_offset - s.start_offset) AS markdown
    FROM wiki_sections AS s JOIN wiki_pages AS p USING (page_id)
"""


class WikiSearchHit(WikiPageSource):
    section_id: int
    section_title: NotRequired[str]
    excerpt: str


class WikiSearchResult(TypedDict):
    status: Literal["found", "not_found", "unavailable"]
    results: list[WikiSearchHit]


@dataclass
class Label:
    name: str
    pages: set[int] = field(default_factory=set)
    anchors: set[tuple[int, int]] = field(default_factory=set)
    names: set[str] = field(default_factory=set)


@dataclass
class Match:
    row: sqlite3.Row
    score: int
    excerpt: str


def _word_pattern(value: str) -> str:
    # ASCII aliases such as D6 and Tech X should match as words; CJK uses substrings.
    start = r"(?<![a-z0-9])" if value[0].isascii() and value[0].isalnum() else ""
    end = r"(?![a-z0-9])" if value[-1].isascii() and value[-1].isalnum() else ""
    return start + re.escape(value) + end


def _query_labels(db: sqlite3.Connection, query: str) -> list[Label]:
    rows = db.execute(
        """SELECT n.name, n.page_id, n.section_id, p.display_title
           FROM wiki_names AS n JOIN wiki_pages AS p USING (page_id)
           WHERE n.name = ? OR (length(n.name) > 1 AND instr(?, n.name) > 0)""",
        (query, query),
    )
    labels: dict[str, Label] = {}
    keywords = set(query.split())
    for name, page_id, section_id, title in rows:
        if len(name) <= 2 and not name.isascii() and name not in keywords:
            continue
        label = labels.setdefault(name, Label(name, names={name}))
        label.pages.add(page_id)
        if section_id >= 0:
            label.anchors.add((page_id, section_id))
        label.names.add(name_key(title))

    matches = []
    for name, label in labels.items():
        if found := re.search(_word_pattern(name), query):
            matches.append((found.start(), found.end(), label))
    selected = []
    end = 0
    for start, stop, label in sorted(matches, key=lambda match: (match[0], -match[1])):
        if start >= end:
            selected.append(label)
            end = stop
    return selected[:8]


def _candidates(
    db: sqlite3.Connection, terms: list[str], labels: list[Label], page_id: int | None
) -> list[sqlite3.Row]:
    row_ids: dict[int, None] = {}
    if terms:
        quoted = [f'"{term}"' for term in terms]
        where = " AND s.page_id = ?" if page_id is not None else ""
        args = (page_id,) if page_id is not None else ()
        sql = (
            "SELECT s.row_id FROM wiki_fts JOIN wiki_sections AS s ON s.row_id = wiki_fts.rowid"
            " WHERE wiki_fts MATCH ?"
            + where
            + " ORDER BY bm25(wiki_fts, 2.0, 3.0, 1.0), s.row_id LIMIT ?"
        )
        for joiner in (" AND ", " OR ") if len(quoted) > 1 else (" OR ",):
            for (row_id,) in db.execute(
                sql, (joiner.join(quoted), *args, CANDIDATE_LIMIT)
            ):
                row_ids[row_id] = None

    anchors = sorted(
        {
            anchor
            for label in labels
            for anchor in label.anchors
            if page_id is None or anchor[0] == page_id
        }
    )[:TOTAL_CANDIDATE_LIMIT]
    if anchors:
        placeholders = ", ".join("(?, ?)" for _ in anchors)
        for (row_id,) in db.execute(
            f"""WITH anchors(page_id, section_id) AS (VALUES {placeholders})
                SELECT s.row_id FROM anchors JOIN wiki_sections AS s USING (page_id, section_id)
                ORDER BY s.row_id LIMIT ?""",
            (
                *[value for anchor in anchors for value in anchor],
                TOTAL_CANDIDATE_LIMIT - len(row_ids),
            ),
        ):
            row_ids[row_id] = None

    pages = {page for label in labels for page in label.pages}
    if page_id is not None:
        pages.intersection_update({page_id})
    for page in sorted(pages)[:12]:
        if len(row_ids) >= TOTAL_CANDIDATE_LIMIT:
            break
        for (row_id,) in db.execute(
            "SELECT row_id FROM wiki_sections WHERE page_id = ? ORDER BY start_offset LIMIT ?",
            (page, CANDIDATE_LIMIT),
        ):
            row_ids[row_id] = None
            if len(row_ids) == TOTAL_CANDIDATE_LIMIT:
                break

    if not row_ids:
        return []
    placeholders = ", ".join("?" for _ in row_ids)
    rows = {
        row["row_id"]: row
        for row in db.execute(
            SECTION_SQL + f" WHERE s.row_id IN ({placeholders})", tuple(row_ids)
        )
    }
    return [rows[row_id] for row_id in row_ids if row_id in rows]


def _clip(text: str, position: int) -> str:
    if len(text) <= EXCERPT_LIMIT:
        return text
    start = max(0, position - EXCERPT_LIMIT // 4)
    # Retain the inline version label if clipping starts inside its clause.
    marker_prefix = ""
    markers = list(VERSION_MARKER.finditer(text))
    for marker in markers:
        if marker.start() >= start:
            break
        if not CLAUSE_END.search(text, marker.end(), start):
            marker_prefix = f"{marker[0]}…"
            start = max(start, marker.end())
    end = start + EXCERPT_LIMIT - len(marker_prefix)
    for marker in markers:
        if marker.start() < end < marker.end():
            end = marker.start()
            break
    return (
        f"{'…' if start else ''}{marker_prefix}{text[start:end].strip()}"
        f"{'…' if end < len(text) else ''}"
    )


def _passages(markdown: str) -> Iterator[str]:
    body = HEADING.sub("", FENCED_CODE.sub("", markdown))
    lines = [
        " ".join(BLOCK_MARKER.sub("", visible_text(line)).split())
        for line in body.splitlines()
    ]
    lines = [line for line in lines if any(character.isalnum() for character in line)]
    for index, line in enumerate(lines):
        if line.endswith(("：", ":")) and index + 1 < len(lines):
            yield line + " " + lines[index + 1]
        else:
            yield line


def _rank(
    rows: list[sqlite3.Row],
    query: str,
    terms: list[str],
    labels: list[Label],
) -> list[Match]:
    synergy = bool(SYNERGY.search(query))
    conditions = bool(CONDITIONS.search(query))
    entering = bool(ENTERING.search(query))
    title_only = len(labels) == 1 and labels[0].name == query
    phrases = {
        term
        for term in re.split(r"[\s,，、。？！?]+", query)
        if len(term) > 1 and term not in STOP_WORDS and not SYNERGY.fullmatch(term)
    }
    phrase_patterns = [re.compile(_word_pattern(term)) for term in sorted(phrases)]
    all_short_terms = all(len(word) == 1 for word in terms)
    term_patterns = [
        re.compile(_word_pattern(term if term != "repp" else "忏悔+"))
        for term in terms
        if len(term) > 1 or all_short_terms
    ]
    label_patterns = [
        re.compile(
            "|".join(
                _word_pattern(name)
                for name in sorted(label.names, key=lambda name: (-len(name), name))
                if name
            )
        )
        for label in labels
    ]
    ranked = []
    for row in rows:
        page_id = row["page_id"]
        heading = row["section_title"] or ""
        own_labels = [label for label in labels if page_id in label.pages]
        heading_key = name_key(heading)
        leaf = heading.rsplit(" › ", 1)[-1]
        anchor = (page_id, row["section_id"])
        anchor_hit = any(anchor in label.anchors for label in own_labels)
        base = 7 * len(own_labels) + 45 * anchor_hit
        base += 7 * bool(synergy and SYNERGY.search(heading))
        base += 5 * bool(conditions and CONDITIONS.search(heading))
        base += 2 * bool(MAIN_SECTIONS.search(heading))
        if own_labels and title_only:
            base += 12 * (leaf in {"效果", "机制", "说明", "生成条件"})
            base += 3 * (row["level"] == 0)
        if own_labels and entering:
            base += 15 * ("条件" in leaf) + 5 * ("例外" in leaf)
        base -= 6 * bool(DECORATIVE_SECTIONS.search(heading))
        base += min(
            6, 2 * sum(bool(pattern.search(heading_key)) for pattern in term_patterns)
        )
        best: tuple[int, str, list[str]] | None = None
        for excerpt in _passages(row["markdown"]):
            # Normalize spelling for matching while keeping the source text in the snippet.
            normalized = name_key(excerpt)
            phrases_found = [pattern.search(normalized) for pattern in phrase_patterns]
            terms_found = [pattern.search(normalized) for pattern in term_patterns]
            score = base + 3 * sum(match is not None for match in phrases_found)
            score += 2 * sum(match is not None for match in terms_found)
            focus: list[str] = []
            for label, pattern in zip(labels, label_patterns, strict=True):
                if found := pattern.search(normalized):
                    score += 5
                    focus.append(found[0])
                    if page_id not in label.pages and own_labels:
                        score += 9
                        prefix = CLAUSE_PREFIX.match(normalized)
                        if (
                            synergy
                            and prefix is not None
                            and found.start() == prefix.end()
                            and normalized[found.end() :].lstrip().startswith(":")
                        ):
                            score += 15
                            score += 2 * (prefix.end() == 0)
            focus.extend(
                match[0]
                for match in (*phrases_found, *terms_found)
                if match is not None
            )
            if not (focus or own_labels or base > 2):
                continue
            if best is None or score > best[0]:
                best = (score, excerpt, focus)
        if best is not None:
            score, excerpt, focus = best
            folded = normalize_key(excerpt)
            position = 0
            for word in sorted(focus, key=len, reverse=True):
                if (position := folded.find(word)) >= 0:
                    break
            ranked.append(Match(row, score, _clip(excerpt, max(0, position))))
    return sorted(ranked, key=lambda hit: -hit.score)


def search_wiki(
    database: Path | None, query: str, page_id: int | None = None
) -> WikiSearchResult:
    query = name_key(query)
    if (
        not query
        or len(query) > 256
        or (page_id is not None and not 0 < page_id < 2**63)
    ):
        return {"status": "not_found", "results": []}
    if database is None:
        return {"status": "unavailable", "results": []}

    try:
        with open_knowledge(database) as db:
            labels = _query_labels(db, query)
            keywords = SYNERGY.sub(" ", query).strip() or query
            terms = [
                word
                for word in dict.fromkeys(search_tokens(keywords))
                if word not in STOP_WORDS
            ][:16]
            candidates = _candidates(db, terms, labels, page_id)
    except (OSError, sqlite3.Error):
        return {"status": "unavailable", "results": []}

    hits: list[WikiSearchHit] = []
    page_hits: Counter[int] = Counter()
    seen: set[tuple[int, str]] = set()
    for match in _rank(candidates, query, terms, labels):
        row = match.row
        signature = (row["page_id"], match.excerpt)
        if signature in seen or (page_id is None and page_hits[row["page_id"]] >= 2):
            continue
        seen.add(signature)
        page_hits[row["page_id"]] += 1
        hit: WikiSearchHit = {
            **page_source(row),
            "section_id": row["section_id"],
            "excerpt": match.excerpt,
        }
        if row["section_title"]:
            hit["section_title"] = row["section_title"]
        hits.append(hit)
        if len(hits) == HIT_LIMIT:
            break
    return {"status": "found" if hits else "not_found", "results": hits}
