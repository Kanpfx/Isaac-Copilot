import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

from ..text import normalize_key

_WIKI_TARGET_ESCAPE = re.compile(r"[\s%:?#()\[\]<>\\`|]")


def title_key(title: str) -> str:
    return normalize_key(title.replace("_", " "))


def wiki_target(title: str) -> str:
    article, separator, fragment = title.partition("#")
    path = _WIKI_TARGET_ESCAPE.sub(
        lambda match: quote(match[0], safe=""), article.replace(" ", "_")
    )
    anchor = _WIKI_TARGET_ESCAPE.sub(
        lambda match: quote(match[0], safe=""), fragment.replace(" ", "_")
    )
    return path + separator + anchor if anchor else path


def wiki_url(site: str, title: str) -> str:
    article, _, fragment = title.partition("#")
    url = f"{site}/wiki/{quote(article.replace(' ', '_'), safe=':/')}"
    return f"{url}#{quote(fragment.replace(' ', '_'))}" if fragment else url


def source_path(root: Path, entry: dict) -> Path:
    path = (root / entry["file"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Invalid or missing manifest input: {entry['file']}")
    return path


def read_tabx(path: Path) -> list[dict]:
    table = json.loads(path.read_text(encoding="utf-8-sig"))
    fields = [field["name"] for field in table["schema"]["fields"]]
    if len(set(fields)) != len(fields):
        raise ValueError(f"Duplicate TABX column in {path.name}")
    rows = []
    for number, values in enumerate(table["data"], 1):
        if not isinstance(values, list) or len(values) != len(fields):
            raise ValueError(f"Invalid column count in {path.name}, row {number}")
        rows.append(dict(zip(fields, values, strict=True)))
    return rows


@dataclass(frozen=True, slots=True)
class Page:
    page_id: int
    title: str
    namespace: int
    revision_id: int
    timestamp: str
    model: str
    text: str
    redirect: str | None
    source_file: str


def read_pages(root: Path, entries: list[dict]) -> tuple[list[Page], dict]:
    pages: dict[int, Page] = {}
    records = 0
    superseded = 0
    for entry in entries:
        path = source_path(root, entry)
        file_records = 0
        for _, node in ElementTree.iterparse(path, events=("end",)):
            if not node.tag.endswith("}page"):
                continue
            file_records += 1
            revisions = node.findall("{*}revision")
            if not revisions:
                raise ValueError(f"Page without revision in {entry['file']}")
            revision = max(
                revisions,
                key=lambda rev: (
                    rev.findtext("{*}timestamp", ""),
                    int(rev.findtext("{*}id", "0")),
                ),
            )
            redirect = node.find("{*}redirect")
            page = Page(
                page_id=int(node.findtext("{*}id", "0")),
                title=node.findtext("{*}title", ""),
                namespace=int(node.findtext("{*}ns", "0")),
                revision_id=int(revision.findtext("{*}id", "0")),
                timestamp=revision.findtext("{*}timestamp", ""),
                model=revision.findtext("{*}model", "wikitext"),
                text=revision.findtext("{*}text", ""),
                redirect=redirect.get("title") if redirect is not None else None,
                source_file=entry["file"],
            )
            if not page.page_id or not page.revision_id or not page.title:
                raise ValueError(
                    f"Missing page or revision identity in {entry['file']}"
                )
            previous = pages.get(page.page_id)
            if previous is None:
                pages[page.page_id] = page
            elif previous.revision_id == page.revision_id:
                if (previous.title, previous.text) != (page.title, page.text):
                    raise ValueError(
                        f"Conflicting export for revision {page.revision_id}"
                    )
            else:
                superseded += 1
                if (page.timestamp, page.revision_id) > (
                    previous.timestamp,
                    previous.revision_id,
                ):
                    pages[page.page_id] = page
            node.clear()
        if file_records != entry["page_count"]:
            raise ValueError(
                f"Page count differs from the manifest for {entry['file']}"
            )
        records += file_records
    return sorted(pages.values(), key=lambda page: page.page_id), {
        "page_records": records,
        "unique_pages": len(pages),
        "duplicate_records": records - len(pages) - superseded,
        "superseded_records": superseded,
    }
