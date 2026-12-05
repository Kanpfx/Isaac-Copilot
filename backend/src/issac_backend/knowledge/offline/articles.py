import re
from collections import defaultdict
from pathlib import PurePosixPath

import mwparserfromhell as mw
from mwparserfromhell.nodes import Heading
from mwparserfromhell.wikicode import Wikicode

from .sources import Page, title_key, wiki_url
from .wikitext import (
    FENCED_CODE,
    Catalog,
    Renderer,
    compact_markdown,
    heading_text,
)

FOOTNOTE = re.compile(r"\[\^(\d+)\]")


def _render_page(
    code: Wikicode, renderer: Renderer
) -> tuple[str, list[dict], list[int]]:
    blocks = []
    nodes = []
    unresolved = []
    headings: list[tuple[int, str]] = []

    def flush() -> None:
        if text := compact_markdown(renderer.render(Wikicode(nodes))):
            blocks.append(text)
        nodes.clear()
        if renderer.unhandled:
            unresolved.append(
                {
                    "heading_path": [title for _, title in headings],
                    "templates": sorted(renderer.unhandled),
                }
            )
            renderer.unhandled.clear()

    for node in code.nodes:
        if not isinstance(node, Heading):
            nodes.append(node)
            continue
        flush()
        text = " ".join(renderer.render(node.title).split()) or str(node.title).strip()
        headings = [(level, title) for level, title in headings if level < node.level]
        headings.append((node.level, heading_text(text)))
        blocks.append(f"{'#' * node.level} {text}")
    flush()

    markdown = "\n\n".join(blocks)
    references = dict.fromkeys(
        int(index)
        for block in FENCED_CODE.split(markdown)[::2]
        for index in FOOTNOTE.findall(block)
    )
    missing = []
    notes = []
    for index in references:
        if index in renderer.references:
            notes.append(f"[^{index}]: {renderer.references[index]}")
        else:
            missing.append(index)
    if notes:
        markdown += "\n\n" + "\n".join(notes)
    return markdown, unresolved, missing


def clean_articles(pages: list[Page], catalog: Catalog) -> tuple[list[dict], dict]:
    articles = []
    skipped = []
    redirects = []
    unresolved: dict[str, set[tuple[int, tuple[str, ...]]]] = defaultdict(set)
    for page in pages:
        if page.namespace != 0 or page.model != "wikitext":
            skipped.append(
                {
                    "page_id": page.page_id,
                    "title": page.title,
                    "namespace": page.namespace,
                    "model": page.model,
                }
            )
            continue
        renderer = Renderer(catalog, page.title)
        article = {
            "page_id": page.page_id,
            "title": page.title,
            "display_title": renderer.display_title,
            "revision_id": page.revision_id,
            "revision_timestamp": page.timestamp,
            "source_url": wiki_url(catalog.site, page.title),
            "source_file": page.source_file,
            "markdown": "",
        }
        if renderer.records:
            article["entity_keys"] = list(
                dict.fromkeys(row["key"] for row in renderer.records)
            )
        articles.append(article)
        if page.redirect:
            article["redirect_title"] = page.redirect
            if title_key(page.redirect.partition("#")[0]) not in catalog.page_titles:
                redirects.append({"title": page.title, "target": page.redirect})
            continue

        code = mw.parse(page.text)
        categories = list(
            dict.fromkeys(
                name.partition(":")[2].strip()
                for link in code.filter_wikilinks()
                if (name := link.title.strip_code().strip())
                .partition(":")[0]
                .casefold()
                in {"category", "分类"}
            )
        )
        if categories:
            article["categories"] = categories
        article["markdown"], locations, missing = _render_page(code, renderer)
        if locations:
            article["unresolved_templates"] = locations
            for location in locations:
                for name in location["templates"]:
                    unresolved[name].add(
                        (page.page_id, tuple(location["heading_path"]))
                    )
        if missing:
            article["unresolved_references"] = missing

    return (
        articles,
        {
            "articles": len(articles),
            "pages_with_markdown": sum(bool(row["markdown"]) for row in articles),
            "skipped_pages": skipped,
            "missing_redirect_targets": redirects,
            "unresolved_templates": [
                {
                    "name": name,
                    "page_count": len({page_id for page_id, _ in locations}),
                    "examples": [
                        {"page_id": page_id, "heading_path": heading_path}
                        for page_id, heading_path in sorted(locations)[:3]
                    ],
                }
                for name, locations in sorted(
                    unresolved.items(), key=lambda item: (-len(item[1]), item[0])
                )
            ],
        },
    )


def split_exports(
    source_entries: list[dict], articles: list[dict]
) -> tuple[dict[str, list[dict]], list[dict]]:
    articles_by_source = defaultdict(list)
    for article in articles:
        articles_by_source[article["source_file"]].append(article)

    batches = {}
    files = []
    for entry in source_entries:
        source_path = PurePosixPath(entry["file"])
        relative = source_path.relative_to("XML")
        jsonl = f"wiki/{relative.with_suffix('.jsonl').as_posix()}"
        pages = articles_by_source[entry["file"]]
        batches[jsonl] = pages
        files.append(
            {
                "source_file": entry["file"],
                "jsonl": jsonl,
                "page_count": len(pages),
            }
        )
    return batches, files


def render_item_fields(
    items: list[dict], achievements: list[dict], records: list[dict], catalog: Catalog
) -> None:
    unlocks = {row["id"]: row for row in achievements if row.get("unlockreq")}
    for item, record in zip(items, records, strict=True):
        effect = item.get("effect")
        if isinstance(effect, str) and any(
            mark in effect for mark in ("{{", "[[", "<", "''")
        ):
            renderer = Renderer(catalog, item["page"])
            item["effect"] = compact_markdown(renderer.render(mw.parse(effect)))
            record["effect"] = item["effect"]
        if item.get("unlock") and (achievement := unlocks.get(item["unlock"])):
            renderer = Renderer(catalog, achievement["page"])
            requirement = compact_markdown(
                renderer.render(mw.parse(achievement["unlockreq"]))
            )
            if requirement and not renderer.unhandled:
                item["unlock_requirement"] = requirement
