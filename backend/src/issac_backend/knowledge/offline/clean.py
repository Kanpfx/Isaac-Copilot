import json
from argparse import ArgumentParser
from collections.abc import Iterable
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from .articles import clean_articles, render_item_fields, split_exports
from .sources import read_pages, title_key
from .tables import clean_tables, wiki_catalog_records
from .wikitext import Catalog


def _stage_output(target: Path, lines: Iterable[str], cleanup: ExitStack) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    # A sibling file inherits the destination ACL before the atomic move on Windows.
    staging = target.with_name(f".preprocess-{uuid4().hex}.tmp")
    with staging.open("x", encoding="utf-8", newline="\n") as stream:
        cleanup.callback(staging.unlink, missing_ok=True)
        stream.writelines(lines)
    return staging


def clean_knowledge(manifest_path: Path, output: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    root = manifest_path.resolve().parent
    site = manifest["source"].rstrip("/")
    data = manifest["data"]
    xml = manifest["xml"]
    if (
        data["file_count"] != len(data["enabled"]) + len(data["unenable"])
        or xml["file_count"] != len(xml["files"])
        or manifest["file_count"] != data["file_count"] + xml["file_count"]
    ):
        raise ValueError("Invalid file counts in the raw-data manifest")
    # Place shared pages in the more specific export, such as 种子 rather than 机制.
    pages, page_report = read_pages(
        root, sorted(xml["files"], key=lambda entry: entry["page_count"])
    )
    for key in ("page_count", "unique_page_count"):
        count_key = {"page_count": "page_records", "unique_page_count": "unique_pages"}[
            key
        ]
        if xml[key] != page_report[count_key]:
            raise ValueError(f"Invalid XML {key} in the raw-data manifest")

    page_titles = {
        title_key(page.title): page.title for page in pages if page.namespace == 0
    }
    tables, table_report = clean_tables(root, data["enabled"], site)
    catalog_records = wiki_catalog_records(tables, site)
    catalog = Catalog(site, page_titles, catalog_records)
    render_item_fields(
        tables["Data_Item"],
        tables["Data_Achievement"],
        catalog_records["items"],
        catalog,
    )
    articles, article_report = clean_articles(pages, catalog)
    wiki_batches, wiki_files = split_exports(xml["files"], articles)
    artifacts = {f"tables/{name}.jsonl": rows for name, rows in tables.items()}
    artifacts.update(wiki_batches)
    report = {
        "version": "0.1",
        "source": site,
        "raw_manifest_version": manifest["version"],
        "artifacts": {name: len(rows) for name, rows in artifacts.items()},
        "data": {
            "excluded_files": [entry["file"] for entry in data["unenable"]],
            **table_report,
        },
        "wiki": {
            **page_report,
            **article_report,
            "files": wiki_files,
        },
    }

    with ExitStack() as cleanup:
        staged_files: dict[Path, Path] = {}
        for name, rows in artifacts.items():
            target = output / name
            lines = (
                json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                for row in rows
            )
            staged_files[target] = _stage_output(target, lines, cleanup)
        target = output / "report.json"
        report_text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        staged_files[target] = _stage_output(target, (report_text,), cleanup)
        for target, staging in staged_files.items():
            staging.replace(target)
    return report


def main() -> None:
    parser = ArgumentParser(
        description="Clean local Huiji Wiki exports for the knowledge build."
    )
    parser.add_argument(
        "--manifest", type=Path, default=Path("data/raw/huiji/manifest.json")
    )
    parser.add_argument("--output", type=Path, default=Path("data/clean"))
    args = parser.parse_args()
    report = clean_knowledge(args.manifest, args.output)
    print(
        f"Wrote {args.output} with {len(report['data']['files'])} Data files "
        f"and {report['wiki']['articles']} Wiki page records."
    )


if __name__ == "__main__":
    main()
