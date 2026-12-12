import json
import re
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from math import isfinite
from pathlib import Path

from issac_backend.knowledge.dlc import (
    DLC_LABELS,
    DLC_MASKS,
    REPENTANCE_DLC,
    REPENTANCE_PLUS_DLC,
    SHARED_DLC,
)
from issac_backend.knowledge.text import link_labels, name_key, wiki_markdown

CARGO_FIELDS = {
    "collectible": (
        "description",
        "quality",
        "is activated",
        "recharge",
        "devil price",
        "shop price",
        "unlocked by",
        "quote",
    ),
    "trinket": ("description", "unlocked by", "quote"),
    "pickup": (
        "type",
        "description",
        "card recharge",
        "rune recharge",
        "unlocked by",
        "quote",
    ),
    "challenge": (
        "description",
        "goal",
        "used character",
        "health",
        "blindfolded",
        "has shops",
        "has treasure rooms",
        "item",
        "trinket",
        "pickup",
        "curse",
        "unlocks",
        "unlocked by",
    ),
    "player": (
        "id",
        "health",
        "damage",
        "tears",
        "range base",
        "speed",
        "shot speed",
        "luck",
        "collectibles",
        "pickups",
        "unlocked by",
    ),
    "entity": ("id", "variant", "subtype", "type", "behavior", "unlocked by"),
    "grid_entity": ("id", "variant", "unlocked by"),
    "stage": ("id", "level id", "type id", "chapter", "unlocked by"),
    "pool": ("is greed", "decrease", "price type", "member count"),
    "transformation": (
        "id",
        "description",
        "requirement",
        "items",
        "target",
        "appearance",
    ),
}
SHORT_KEYS = {
    "collectible": ("c", "id"),
    "trinket": ("t", "id"),
    "pickup": ("k", "id"),
    "challenge": ("ch", "number"),
}
BOOLEAN_FIELDS = {
    "is activated",
    "blindfolded",
    "has shops",
    "has treasure rooms",
    "is greed",
}
CARGO_REFERENCE = re.compile(r"\*\*Game ID:\*\*\s*(\d+)")
DESCRIPTION = re.compile(r"(?m)^- \*\*Description:\*\* (.+)$")
PILL_ROW = re.compile(r"^\|\s*(\d+)\s*\|")
TABLE_CELL = re.compile(r"(?<!\\)\|")
CARD_NUMBER = re.compile(r"^(?:0|[IVXLCDM]+)\s+-\s+")


@dataclass
class Entry:
    pageid: int
    name: str
    key: str
    kind: str
    dlc: int | None = None
    sectionid: int | None = None
    attributes: dict = dataclass_field(default_factory=dict)


def _clean_value(value, field: str):
    if isinstance(value, str):
        return wiki_markdown(value)
    if field in BOOLEAN_FIELDS:
        return bool(value)
    return value


def _attributes(kind: str, row: dict) -> dict:
    fields: dict[int, dict] = {mask: {} for mask in (SHARED_DLC, *DLC_LABELS)}
    for field in CARGO_FIELDS[kind]:
        value = row.get(field)
        if value is None:
            continue
        key = field.replace(" ", "_")
        if not isinstance(value, dict):
            fields[SHARED_DLC][key] = _clean_value(value, field)
            continue
        values = {}
        for mask, entry in value.items():
            bitmask = int(mask)
            if bitmask not in DLC_MASKS or bitmask & ~row["dlc"]:
                raise ValueError(
                    f"Invalid DLC mask for {kind} {row['alias']}: {field}={mask}"
                )
            if entry is None:
                continue
            entry = _clean_value(entry, field)
            if isinstance(entry, dict):
                entry = {mode: item for mode, item in entry.items() if item is not None}
                if not entry:
                    continue
            for bit in DLC_LABELS:
                if bitmask & bit:
                    if bit in values and values[bit] != entry:
                        raise ValueError(
                            f"Conflicting {field} for {kind} {row['alias']}"
                        )
                    values[bit] = entry
        if len(values) == 2 and values[REPENTANCE_DLC] == values[REPENTANCE_PLUS_DLC]:
            fields[SHARED_DLC][key] = values[REPENTANCE_DLC]
        else:
            for bit, entry in values.items():
                fields[bit][key] = entry
    return {mask: values for mask, values in fields.items() if values}


def _item_sections(page: dict, game_id: int) -> tuple[int | None, str | None]:
    for section in page["sections"]:
        markdown = section["markdown"]
        id_match = CARGO_REFERENCE.search(markdown)
        if id_match is None or int(id_match[1]) != game_id:
            continue
        description = DESCRIPTION.search(markdown)
        position = section["sectionid"] if section["title"] != page["title"] else None
        return position, description[1] if description else None
    return None, None


def _pill_entries(pages: dict[int, dict]) -> list[Entry]:
    entries = {}
    for page in pages.values():
        if page["title"] != "Pills":
            continue
        for section in page["sections"]:
            if not section["title"].startswith("Pill Effects"):
                continue
            for line in section["markdown"].splitlines():
                match = PILL_ROW.match(line)
                if not match:
                    continue
                cells = TABLE_CELL.split(line)[1:-1]
                pill_id = int(match[1])
                name = (
                    link_labels(wiki_markdown(cells[1].strip()))
                    .removeprefix("(Unlockable) ")
                    .strip()
                )
                # Repeated rows in table continuations retain the first locator.
                entry = Entry(
                    page["pageid"],
                    name,
                    f"p{pill_id}",
                    "pill",
                    sectionid=section["sectionid"],
                )
                entry.attributes[SHARED_DLC] = {
                    "description": wiki_markdown(cells[-2]),
                    "horse_pill_effect": wiki_markdown(cells[-1]),
                }
                entry.attributes[SHARED_DLC] = {
                    field: value
                    for field, value in entry.attributes[SHARED_DLC].items()
                    if value
                }
                existing = entries.setdefault(pill_id, entry)
                if (existing.name, existing.attributes) != (
                    entry.name,
                    entry.attributes,
                ):
                    raise ValueError(f"Conflicting pill effect rows for {pill_id}")
    return list(entries.values())


def _pool_members(row: dict, items: dict[str, set[str]]) -> dict[int, dict[str, float]]:
    members = {bit: {} for bit in DLC_LABELS if row["dlc"] & bit}
    if row["collectible"].keys() != row["weight"].keys():
        raise ValueError(f"Unpaired pool weights: {row['alias']}")
    for mask, names in row["collectible"].items():
        bitmask = int(mask)
        if bitmask not in DLC_MASKS or bitmask & ~row["dlc"]:
            raise ValueError(f"Invalid pool DLC: {row['alias']} ({mask})")
        for name, weight in zip(names, row["weight"][mask], strict=True):
            targets = items.get(name_key(name), set())
            if (
                len(targets) != 1
                or type(weight) not in (int, float)
                or not isfinite(weight)
                or weight < 0
            ):
                raise ValueError(f"Invalid pool member: {row['alias']} / {name}")
            item = next(iter(targets))
            for bit, entries in members.items():
                if bitmask & bit:
                    previous = entries.setdefault(item, weight)
                    if previous != weight:
                        raise ValueError(
                            f"Conflicting pool weight: {row['alias']} / {name}"
                        )
    return members


def _pool_section(members: dict[int, dict[str, float]]) -> str:
    blocks = ["## Pool members"]
    shared = (
        len(members) == 2 and members[REPENTANCE_DLC] == members[REPENTANCE_PLUS_DLC]
    )
    for bit, entries in members.items():
        if not shared:
            blocks.append(f"### {DLC_LABELS[bit]}")
        blocks.append(
            "\n".join(
                f"- {name} (weight {weight:g})" for name, weight in entries.items()
            )
        )
        if shared:
            break
    return "\n\n".join(blocks)


def build_catalog(
    source: Path, pages: dict[int, dict]
) -> tuple[list[Entry], dict[str, set[int]], dict[int, str]]:
    entries: list[Entry] = []
    names: dict[str, set[int]] = defaultdict(set)
    page_entries: dict[int, list[int]] = defaultdict(list)
    by_category: dict[tuple[str, int], list[int]] = defaultdict(list)
    pool_sections = {}
    collectibles: dict[str, set[str]] = defaultdict(set)

    def register(entry: Entry, *aliases: str) -> int:
        entry_id = len(entries)
        entries.append(entry)
        page_entries[entry.pageid].append(entry_id)
        by_category[entry.kind, entry.pageid].append(entry_id)
        for alias in (entry.key, entry.name, *aliases):
            if alias:
                names[name_key(alias)].add(entry_id)
        return entry_id

    for kind in CARGO_FIELDS:
        records = json.loads((source / "cargo" / f"{kind}.json").read_bytes())
        for row in records:
            pageid, name, dlc = row["_pageID"], row["alias"], row["dlc"]
            page = pages[pageid]
            if dlc not in DLC_MASKS:
                raise ValueError(f"Invalid DLC in {kind}: {name} ({dlc})")
            key = name
            sectionid = None
            link = row.get("link", "")
            if kind in SHORT_KEYS:
                prefix, field = SHORT_KEYS[kind]
                key = f"{prefix}{row[field]}"
                if kind != "challenge":
                    sectionid, description = _item_sections(page, row[field])
                    if description and "<dlc" not in description:
                        row["description"] = description
            if "#" in link:
                _, _, fragment = link.partition("#")
                sectionid = next(
                    (
                        s["sectionid"]
                        for s in page["sections"]
                        if name_key(s["title"]) == name_key(fragment)
                    ),
                    sectionid,
                )
            if kind == "collectible":
                for label in (name, link):
                    if label:
                        collectibles[name_key(label)].add(name)
            if kind == "pool":
                members = _pool_members(row, collectibles)
                row["member count"] = {
                    bit: len(items) for bit, items in members.items()
                }
                pool_sections[pageid] = _pool_section(members)
            register(
                Entry(pageid, name, key, kind, dlc, sectionid, _attributes(kind, row)),
                link if "#" not in link else "",
                CARD_NUMBER.sub("", name) if kind == "pickup" else "",
            )

    for entry in _pill_entries(pages):
        register(entry)

    alias_keys: list[tuple[int, str]] = []
    alias_path = source / "item_aliases.jsonl"
    alias_fields = {"key", "name_zh", "name_en", "category", "pageid"}
    for line_number, line in enumerate(
        alias_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or row.keys() != alias_fields:
            raise ValueError(f"Invalid alias fields at {alias_path.name}:{line_number}")
        kind, pageid, name = row["category"], row["pageid"], row["name_en"]
        category_entries = by_category[kind, pageid]
        matches = set(category_entries) & names[name_key(name)]
        if len(matches) == 1:
            entry_id = next(iter(matches))
        elif kind in ("collectible", "room", "mode") and not matches:
            page = pages[pageid]
            sectionid = None
            if name_key(page["title"]) != name_key(name):
                sectionid = next(
                    (
                        s["sectionid"]
                        for s in page["sections"]
                        if name_key(s["title"])
                        in (name_key(name), name_key(name + "s"))
                    ),
                    None,
                )
                if sectionid is None:
                    raise ValueError(f"Alias has no verified page or section: {row}")
            entry_id = register(Entry(pageid, name, name, kind, sectionid=sectionid))
        else:
            raise ValueError(f"Alias has no unique target: {row}")
        names[name_key(row["name_zh"])].add(entry_id)
        alias_keys.append((entry_id, row["key"]))

    for pageid, page in pages.items():
        title = page["title"]
        title_entries = names[name_key(title)]
        targets = page_entries[pageid]
        if title_entries.intersection(targets):
            continue
        if len(targets) == 1:
            title_entries.add(targets[0])
        else:
            register(Entry(pageid, title, title, "page"))

    for entry_id, entry in enumerate(entries):
        if len(names[name_key(entry.key)]) == 1:
            continue
        title = pages[entry.pageid]["title"]
        if names[name_key(title)] == {entry_id}:
            entry.key = title
        else:
            key = f"{entry.key} ({entry.kind.replace('_', ' ')})"
            targets = names[name_key(key)]
            if targets and targets != {entry_id}:
                raise ValueError(f"Cannot assign a unique key for {entry.name}")
            entry.key = key
            targets.add(entry_id)

    for entry_id, key in alias_keys:
        expected = entries[entry_id].key
        if key != expected:
            raise ValueError(
                f"Invalid alias key {key!r} in {alias_path.name}, expected {expected!r}"
            )
    return entries, names, pool_sections
