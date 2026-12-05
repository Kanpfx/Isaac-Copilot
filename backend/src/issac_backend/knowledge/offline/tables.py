from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

from ..text import ITEM_KEYS, normalize_key
from .sources import read_tabx, source_path, wiki_url

POOL_VERSIONS = {
    "Data_Itempool_ab": "afterbirth",
    "Data_Itempool_abp": "afterbirth_plus",
    "Data_Itempool_rb": "rebirth",
    "Data_Itempool_rep": "repentance",
    "Data_Itempool_repp": "repentance_plus",
}
CATALOG_ENTITIES = (
    ("Data_Character", "characters", "character", ("id",)),
    ("Data_Entity", "entities", "entity", ("type", "variant", "subtype")),
    ("Data_Challenge", "challenges", "challenge", ("id",)),
    ("Data_Achievement", "achievements", "achievement", ("id",)),
)


class _RoomIndex(HTMLParser):
    def __init__(self, source_url: str) -> None:
        super().__init__()
        self.source_url = source_url
        self.rows: dict[str, dict] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        href = dict(attrs).get("href") if tag == "a" else None
        if not href:
            return
        url = urljoin(self.source_url, href)
        parsed = urlsplit(url)
        if parsed.netloc != urlsplit(self.source_url).netloc:
            return
        path = unquote(parsed.path)
        _, marker, suffix = path.partition("Data:Rooms/")
        if marker:
            self.rows.setdefault(
                path,
                {
                    "path": marker + suffix,
                    "url": url,
                    "kind": "index"
                    if "索引/" in path or "PrefixIndex/" in path
                    else "page",
                    "source_url": self.source_url,
                },
            )


def clean_tables(
    root: Path, entries: list[dict], site: str
) -> tuple[dict[str, list[dict]], dict]:
    tables: dict[str, list[dict]] = {}
    files = []
    filtered = []
    for entry in entries:
        path = source_path(root, entry)
        name = path.stem
        if name in tables:
            raise ValueError(f"Data files would share the output name: {name}")
        title = f"Data:{path.name.removeprefix('Data_')}"
        if name == "Data_Rooms":
            title = "Data:Rooms"
        url = wiki_url(site, title)
        info = {
            "source_file": entry["file"],
            "source_url": url,
            "jsonl": f"tables/{name}.jsonl",
        }

        if path.suffix == ".tabx":
            rows = []
            for number, row in enumerate(read_tabx(path), 1):
                if row.get("page") == "test" and row.get("source") == "test":
                    filtered.append(
                        {
                            "file": entry["file"],
                            "row": number,
                            "page": "test",
                            "reason": "fixture",
                        }
                    )
                else:
                    rows.append(row)
            if name in POOL_VERSIONS:
                info["game_variant"] = POOL_VERSIONS[name]
        elif path.name == "Data_Itempool.xml":
            pools = ElementTree.parse(path).getroot()
            if pools.tag != "ItemPools":
                raise ValueError(f"Unexpected item pool XML root in {path.name}")
            rows = [
                {**pool.attrib, "items": [item.attrib for item in pool]}
                for pool in pools
            ]
            info["game_variant"] = None
            info["member_count"] = sum(len(pool["items"]) for pool in rows)
        elif path.name == "Data_Rooms.htm":
            index = _RoomIndex(url)
            index.feed(path.read_text(encoding="utf-8-sig"))
            rows = list(index.rows.values())
        else:
            raise ValueError(f"No cleaning rules for enabled data file {entry['file']}")

        tables[name] = rows
        files.append({**info, "row_count": len(rows)})
    return tables, {"files": files, "filtered_rows": filtered}


def _catalog_entity(row: dict, key: str) -> dict:
    return {
        "key": key,
        "wiki_title": row["page"],
        "name_zh": row.get("namezh"),
        "name_en": row.get("nameen"),
    }


def wiki_catalog_records(
    tables: dict[str, list[dict]], site: str
) -> dict[str, list[dict]]:
    """Build the temporary key and name mappings used to render Wiki links."""
    items = []
    key_set = set()
    source_url = wiki_url(site, "Data:Item.tabx")
    for row in tables["Data_Item"]:
        key = normalize_key(row["page"])
        match = ITEM_KEYS.fullmatch(key)
        if match is None or int(match[2]) != row["id"]:
            raise ValueError(f"Item key and ID disagree: {row['page']}")
        items.append(
            {
                **_catalog_entity(row, key),
                "effect": row.get("effect"),
                "source_url": source_url,
            }
        )
        key_set.add(key)

    aliases = []
    for name, field in (("Data_Item", "namelist"), ("Data_ItemKeywords", "name_alias")):
        for row in tables[name]:
            key = normalize_key(row["page"])
            if key in key_set:
                for label in (row[field] or "").split(";"):
                    if label := label.strip():
                        aliases.append(
                            {"entity_key": key, "kind": "alias", "text": label}
                        )

    catalog = {"items": items, "aliases": aliases}
    for name, collection, kind, identifiers in CATALOG_ENTITIES:
        entries = []
        for row in tables[name]:
            parts = [row[field] for field in identifiers]
            if any(type(part) is not int for part in parts):
                raise ValueError(f"Invalid {name} ID: {parts}")
            key = kind + ":" + ".".join(map(str, parts))
            entries.append(_catalog_entity(row, key))
        catalog[collection] = entries
    return catalog
