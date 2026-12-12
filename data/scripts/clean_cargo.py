"""Clean the wiki.gg Cargo snapshot into one JSON file per source table.

_pageID identifies the source page. A page can contain several Cargo rows,
which retain their individual _ID values.
"""

import json
import re
from html import unescape
from itertools import groupby, islice
from math import isfinite
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

from mwparserfromhell import parse
from mwparserfromhell.nodes import ExternalLink, Tag, Wikilink

SITE = Path(__file__).resolve().parents[1] / "bindingofisaacrebirth.wiki.gg"
RAW = SITE / "raw" / "cargo"
CLEAN = SITE / "clean" / "cargo"
COLLECTION_LAYOUT = {"nb columns", "nb lines"}
STAGE_LISTS = {
    "bosses 1",
    "bosses 2",
    "degraded bosses",
    "double trouble 1",
    "double trouble 2",
}
STAGE_MODE_IDS = {"id", "level id", "type id"}
DLC_FIELDS = {
    "collectible": {"quote", "devil price", "quality", "recharge", "shop price", "tag"},
    "pickup": {"quote", "card recharge", "rune recharge"},
    "player": {"damage", "tears", "range base", "speed"},
    "pool": {"collectible", "weight"},
    "stage": STAGE_MODE_IDS | {"entity"},
    "trinket": {"quote", "tag"},
}
DLC_LIST_FIELDS = {"tag", "collectible", "weight", "entity"}
DLC_MASK = 0b11111
IMAGE_SIZE = re.compile(r"\d+(?:x\d+)?px", re.IGNORECASE)


def image_part(asset, options):
    attributes = {}
    captions = []
    for part in options.split("|"):
        part = part.strip()
        key, sep, value = part.partition("=")
        if sep and key in {"link", "alt", "class"}:
            attributes[key] = value
        elif part and not IMAGE_SIZE.fullmatch(part):
            captions.append(part)

    target = attributes.get("link", "")
    label = captions[-1] if captions else attributes.get("alt") or target
    asset = asset.lower()
    if asset.startswith("dlc "):
        scope = attributes.get("alt") or label
        return "condition", scope.removeprefix("(").removesuffix(")"), ""
    if asset == "unlockable.png":
        return "condition", "Requires unlock", ""
    if asset.startswith("hud heart "):
        heart = label.removeprefix("Full ").title()
        if heart.startswith("Empty "):
            heart += " Container"
        return "heart", heart, ""
    if label and target.startswith(f"{label} ("):
        label = target
    return "icon", label, target


def inline_parts(code):
    for node in code.nodes:
        if isinstance(node, Wikilink):
            title = str(node.title).strip()
            namespace, _, name = title.partition(":")
            if namespace.lower() in {"file", "image", "media"}:
                yield image_part(name, str(node.text or ""))
            elif namespace.lower() != "category":
                target = title.removeprefix(":")
                label = render_inline(node.text) if node.text is not None else target
                yield "link", label, target
        elif isinstance(node, Tag):
            if str(node.tag).lower() == "br":
                yield "text", "\n", ""
            elif node.contents:
                yield from inline_parts(node.contents)
        elif isinstance(node, ExternalLink):
            url = str(node.url)
            label = render_inline(node.title) if node.title else ""
            yield "text", f"{label} {url}" if label else url, ""
        else:
            yield "text", str(node), ""


def paired_link(parts, index, target):
    # The same linked entity is often emitted as an icon followed by a text link.
    target = target.replace("_", " ").casefold()
    for kind, label, link in islice(parts, index + 1, None):
        if kind == "text" and not label.strip() and "\n" not in label:
            continue
        return kind == "link" and link.replace("_", " ").casefold() == target
    return False


def render_inline(code):
    parts = list(inline_parts(code))
    # A line break between heart icons only wraps the HUD display.
    parts = [
        part
        for index, part in enumerate(parts)
        if not (
            part[0] == "text"
            and not part[1].strip()
            and 0 < index < len(parts) - 1
            and parts[index - 1][0] == parts[index + 1][0] == "heart"
        )
    ]
    chunks = []
    for hearts, group in groupby(
        enumerate(parts), key=lambda item: item[1][0] == "heart"
    ):
        if hearts:
            counts = []
            for heart, run in groupby(group, key=lambda item: item[1][1]):
                count = sum(1 for _ in run)
                counts.append(f"{count} {heart}{'s' if count > 1 else ''}")
            chunks.append(", ".join(counts))
            continue
        for index, (kind, label, target) in group:
            if kind == "icon" and target and paired_link(parts, index, target):
                continue
            chunks.append(f" [{label}] " if kind == "condition" else label)
    return "".join(chunks)


def clean_value(value):
    if isinstance(value, dict):
        return {key: clean_value(entry) for key, entry in value.items()}
    if isinstance(value, list):
        # Empty entries can carry position in parallel Cargo arrays.
        return [clean_value(entry) for entry in value]
    if not isinstance(value, str):
        return value
    while (decoded := unescape(value)) != value:
        value = decoded
    if any(marker in value for marker in ("[[", "<", "[http", "''")):
        value = render_inline(parse(value.replace("\u200d", "")))
        value = "\n".join(" ".join(line.split()) for line in value.splitlines())
        return re.sub(r"(?<=\() (?=\[)|(?<=\]) (?=[,.;:!?)])", "", value).strip()
    return value.strip()


def clean_dlc_value(table, row, field, value):
    location = f"{table} Cargo row {row['_ID']}, field {field!r}"
    row_dlc = row.get("dlc")
    if not isinstance(value, dict) or type(row_dlc) is not int or row_dlc <= 0:
        raise ValueError(f"{location}: expected a DLC dictionary with a row DLC mask")

    result = {}
    for key, entry in value.items():
        if not re.fullmatch(r"[1-9][0-9]*", key) or int(key) & ~row_dlc:
            raise ValueError(
                f"{location}: invalid DLC mask {key!r} for row mask {row_dlc}"
            )
        entry = clean_value(entry)
        if field == "quote" and type(entry) in {int, float}:
            # CargoExport serializes even text fields as numbers when possible.
            entry = str(entry)
        if field in DLC_LIST_FIELDS:
            if not isinstance(entry, list):
                raise ValueError(f"{location}: DLC mask {key} must contain a list")
            # Tag lists contain independent memberships, with no parallel array.
            if field == "tag":
                entry = [tag for tag in entry if tag is not None and tag != ""]
                if not entry:
                    continue
        else:
            if table == "stage" and field in STAGE_MODE_IDS:
                if (
                    not isinstance(entry, dict)
                    or entry.keys() - {"normal", "greed"}
                    or any(v is not None and type(v) is not int for v in entry.values())
                ):
                    raise ValueError(f"{location}: invalid mode IDs for DLC mask {key}")
            elif entry is not None and type(entry) not in {int, float, str}:
                raise ValueError(f"{location}: DLC mask {key} must contain a scalar")
            if any(
                int(key) & int(other) and entry != previous
                for other, previous in result.items()
            ):
                raise ValueError(f"{location}: conflicting values for DLC mask {key}")
        result[key] = entry
    return result


def clean_row(table, row):
    dlc_fields = DLC_FIELDS.get(table, ())
    result = {}
    for field, value in row.items():
        if field.endswith(" dlc") and field.removesuffix(" dlc") in dlc_fields:
            continue
        if (
            table == "stage"
            and field.endswith(" is greed")
            and field.removesuffix(" is greed") in STAGE_MODE_IDS
        ):
            continue
        if table == "collection":
            if field in COLLECTION_LAYOUT:
                continue
            if field == "content" and isinstance(value, str):
                value = value.split(",")
        if (
            table == "stage"
            and field in STAGE_LISTS
            and isinstance(value, str)
            and not value.strip(" ,")
        ):
            continue
        value = (
            clean_dlc_value(table, row, field, value)
            if field in dlc_fields
            else clean_value(value)
        )
        if value is not None and value != "" and value != [] and value != {}:
            result[field] = value
    if table == "pool":
        entries, weights = result.get("collectible", {}), result.get("weight", {})
        if entries.keys() != weights.keys() or any(
            len(items) != len(weights[mask]) for mask, items in entries.items()
        ):
            raise ValueError(
                f"pool Cargo row {row['_ID']}: items and weights differ by DLC"
            )
        for mask, items in entries.items():
            if any(not isinstance(item, str) or not item for item in items) or any(
                type(weight) not in {int, float} or not isfinite(weight) or weight < 0
                for weight in weights[mask]
            ):
                raise ValueError(
                    f"pool Cargo row {row['_ID']}: invalid item or weight for DLC {mask}"
                )
    return result


def clean_table(table, rows):
    if not isinstance(rows, list):
        raise ValueError(f"{table}: expected a list of Cargo rows")
    row_ids = set()
    page_names = {}
    result = []
    for row in rows:
        if not isinstance(row, dict) or any(
            type(row.get(field)) is not int or row[field] <= 0
            for field in ("_ID", "_pageID")
        ):
            raise ValueError(f"{table}: expected positive Cargo row and page IDs")
        row_id, page_id = row["_ID"], row["_pageID"]
        if row_id in row_ids:
            raise ValueError(f"{table}: duplicate Cargo row ID {row_id}")
        row_ids.add(row_id)
        if "dlc" in row:
            mask = row["dlc"]
            if type(mask) is not int or not 0 < mask <= DLC_MASK:
                raise ValueError(
                    f"{table} Cargo row {row_id}: invalid DLC mask {mask!r}"
                )
        if "_pageName" in row:
            title = row["_pageName"]
            if not isinstance(title, str) or not title.strip():
                raise ValueError(
                    f"{table} Cargo row {row_id}: invalid source page name"
                )
            if page_names.setdefault(page_id, title) != title:
                raise ValueError(
                    f"{table}: conflicting source names for page {page_id}"
                )
        result.append(clean_row(table, row))
    return result


def export(tables):
    if CLEAN.resolve() != CLEAN:
        raise RuntimeError(f"Unexpected Cargo output path: {CLEAN}")
    CLEAN.mkdir(parents=True, exist_ok=True)
    for path in CLEAN.iterdir():
        if path.name == "xml_tables" and path.is_dir() and path.resolve() == path:
            continue
        if not path.is_file() or path.name not in tables or path.resolve() != path:
            raise RuntimeError(f"Unexpected file in Cargo output: {path}")

    staging = CLEAN.parent / f".cargo-clean-{uuid4().hex}"
    if staging.resolve().parent != CLEAN.parent:
        raise RuntimeError(f"Unexpected Cargo staging path: {staging}")
    staging.mkdir()
    backup = staging / "previous"
    backup.mkdir()
    changed = []
    restored = True
    try:
        for name, rows in tables.items():
            existing = CLEAN / name
            if existing.is_file():
                previous = existing.read_bytes()
                try:
                    previous_rows = json.loads(previous)
                except ValueError:
                    previous_rows = None
                if previous_rows == rows:
                    continue
                (backup / name).write_bytes(previous)
            (staging / name).write_text(
                json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        try:
            for pending in staging.glob("*.json"):
                pending.replace(CLEAN / pending.name)
                changed.append(pending.name)
        except BaseException:
            restored = False
            for name in reversed(changed):
                previous = backup / name
                if previous.exists():
                    previous.replace(CLEAN / name)
                else:
                    (CLEAN / name).unlink()
            restored = True
            raise
    finally:
        if restored and staging.resolve().parent == CLEAN.parent:
            rmtree(staging)


def main():
    tables = {}
    for path in sorted(RAW.glob("*.json")):
        rows = json.loads(path.read_bytes())
        tables[path.name] = clean_table(path.stem, rows)
    if not tables:
        raise RuntimeError(f"No Cargo tables found in {RAW}")
    export(tables)
    print(
        f"Exported {len(tables)} Cargo tables, {sum(map(len, tables.values()))} rows."
    )


if __name__ == "__main__":
    main()
