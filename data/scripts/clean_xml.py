"""Export wiki.gg XML pages to JSON in clean/XML.

Run from the repository root with:
    uv run --project backend --locked --group data python -m data.scripts.clean_xml
"""

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
from shutil import rmtree
from urllib.parse import parse_qsl, quote, unquote, urlsplit
from uuid import uuid4

from mwparserfromhell import parse
from mwparserfromhell.nodes import Heading, Text, Wikilink
from mwparserfromhell.wikicode import Wikicode
from tiktoken import get_encoding

from issac_backend.knowledge.query import WIKI_READ_LIMIT
from issac_backend.knowledge.text import WIKI_ARTICLE_BASE, wiki_markdown

from .wikitext import Renderer

data_dir = Path(__file__).resolve().parents[1]
site = data_dir / "bindingofisaacrebirth.wiki.gg"
workspace = data_dir.parent
raw = site / "raw"
clean = site / "clean" / "XML"
cargo = clean.parent / "cargo"


def key(value):
    return " ".join(unescape(str(value or "")).replace("_", " ").split()).casefold()


sources = sorted(
    path for path in (raw / "XML").rglob("*.xml") if not path.name.startswith("_")
)
files = [p.relative_to(raw / "XML").as_posix() for p in sources]
topics = {}
for file in files:
    parts = list(Path(file).with_suffix("").parts)
    parts = [part.replace(" ", "_").replace("-", "_") for part in parts]
    if len(parts) > 1 and parts[-1] == parts[-2]:
        parts.pop()
    topics[file] = ".".join(parts)
topics.update(
    {
        "A Strange Door.xml": "Mechanics.Unlocks",
        "Cargo_storage_pages.xml": "Achievements",
        "Deathmatch.xml": "Modes.Deathmatch",
        "Revival_items.xml": "Collectibles.Revival_items",
        "Bugs.xml": None,
    }
)
overrides = {
    "Bugs": "Bugs",
    "Achievements": "Achievements",
    "Bestiary": "Mechanics.Bestiary",
    "Bestiary (Repentance)": "Mechanics.Bestiary",
    "Custom Challenges": "Challenges",
    "Repentance Co-Op": "Modes.Co_op",
    "Debug Console": "Mechanics.Debug_Console",
    "Isaac's Last Will": "Mechanics",
    "Champions": "Monsters",
}
pages, memberships, input_counts = {}, defaultdict(set), Counter()
excluded_titles = 0
for path, filename in zip(sources, files, strict=True):
    for _, node in ET.iterparse(path, events=("end",)):
        if not node.tag.endswith("}page"):
            continue
        input_counts[filename] += 1
        title = node.findtext("{*}title") or ""
        if title.lstrip().startswith("_"):
            excluded_titles += 1
            node.clear()
            continue
        pid = int(node.findtext("{*}id"))
        revision = max(
            node.findall("{*}revision"),
            key=lambda r: (r.findtext("{*}timestamp"), int(r.findtext("{*}id"))),
        )
        stamp = (revision.findtext("{*}timestamp"), int(revision.findtext("{*}id")))
        redirect = node.find("{*}redirect")
        row = (
            stamp,
            title,
            int(node.findtext("{*}ns")),
            revision.findtext("{*}text") or "",
            redirect.get("title") if redirect is not None else None,
        )
        previous = pages.get(pid)
        if previous is not None and previous[0] == stamp and previous != row:
            raise ValueError(f"Revision content mismatch at page {pid}")
        if previous is None or stamp > previous[0]:
            pages[pid] = row
        memberships[pid].add(filename)
        node.clear()

versions = {
    "b": "Rebirth",
    "a": "Afterbirth",
    "a+": "Afterbirth+",
    "r": "Repentance",
    "r+": "Repentance+",
}
version_codes = Counter()
TABLE_ROW_LIMIT = 30
TABLE_BYTE_LIMIT = 4_096
SECTION_TOKEN_LIMIT = 2_048
# Leave room for Wiki links and inline footnotes expanded during database build.
SECTION_CHAR_LIMIT = 3_400
OVERLAP_TOKEN_LIMIT = 200
TOKEN_ENCODING = "o200k_base"
unknown = defaultdict(Counter)
fallback = Counter()
marker = "\ue000"
link_kinds = dict(
    zip(
        ["i", "t", "e", "a", "p", "floor", "s", "g", "c", "tf", "chal", "ip"],
        [
            "collectible",
            "trinket",
            "entity",
            "achievement",
            "pickup",
            "stage",
            "stage",
            "grid_entity",
            "player",
            "transformation",
            "challenge",
            "pool",
        ],
    )
)
link_kinds.update(
    {
        "entity row minimal": "entity",
        "entity row": "entity",
        "collectible row": "collectible",
        "stage image": "stage",
        "achievement image": "achievement",
    }
)
tables = {
    "collectible table": "collectible",
    "collectible rows": "collectible",
    "trinket table": "trinket",
    "pickup table": "pickup",
    "entity table": "entity",
    "achievement table": "achievement",
    "challenge table": "challenge",
    "transformation table": "transformation",
    "character tables": "player",
    "bugs table": "bug",
    "trinket rows": "trinket",
    "pickup rows": "pickup",
    "book of virtues synergy list": "bov_combination",
    "book of belial synergy list": "bob_combination",
}
omit = {
    "nav",
    "clear",
    "dlc clear",
    "cit",
    "reflist",
    "references",
    "storage page",
    "tracking category",
    "container category",
    "interwiki",
    "toc",
    "dlcmap slideshow",
    "item pool/header",
    "collectible table/header",
    "trinket table/header",
    "entity table/header",
}


DLC_RANGE = re.compile(r"(b|a\+?|r\+?)?(?:n(a\+?|r\+?))?")
DLC_CODES = tuple(versions)
DLC_NAMES = tuple(versions.values())
DLC_BITS = {code: 1 << i for i, code in enumerate(DLC_CODES)}


def version(value):
    if not value:
        return ""
    if value in versions:
        return versions[value]
    match = DLC_RANGE.fullmatch(value)
    if match and match[2]:
        start = DLC_CODES.index(match[1]) if match[1] else 0
        end = DLC_CODES.index(match[2])
        if start < end:
            return ", ".join(DLC_NAMES[start:end])
    version_codes[value] += 1
    return f"Wiki DLC code: {value}"


def dlc_marker(code, scope="point"):
    label = escape(version(code), quote=True)
    code = escape(code, quote=True)
    if scope == "start":
        return f'<dlc code="{code}" label="{label}">'
    return f'<dlc code="{code}" label="{label}" />'


def dlc_mask(code):
    if not code:
        return 0
    if code in DLC_BITS:
        return DLC_BITS[code]
    match = DLC_RANGE.fullmatch(code)
    if match and match[2]:
        start = DLC_BITS.get(match[1], 1)
        return DLC_BITS[match[2]] - start if start < DLC_BITS[match[2]] else None
    return None


def cargo_dlc(mask):
    if mask == DLC_BITS["r"] | DLC_BITS["r+"]:
        return ""
    codes = [code for code, bit in DLC_BITS.items() if mask & bit]
    return " ".join(dlc_marker(code) for code in codes)


TITLE_CONTROL = re.compile(r"(?im)^[ \t]*\{\{DISPLAYTITLE:[^\n]*\}\}[ \t]*$")
TABLE_DELIMITER = re.compile(r"(?m)^[ \t]*(?:\|\}|\{\|[^\n]*)[ \t]*$")
TABLE_RULE = re.compile(r"\|(?: *:?-{3,}:? *\|)+")
CELL_SEPARATOR = re.compile(r"(?<!\\)\|")
SECTION_LABELS = re.compile(r"</?dlc\b[^>]*>|</?entity\b[^>]*>")
TEMPLATE_ROW = re.compile(r"(?m)^[ \t]*(\{\{entity row minimal\|[^\n]*?\}\})([^\n]*)")


def plain(text):
    return re.sub(
        r"\s+", " ", re.sub(r"\[([^\]]+)\]\([^()\n]*\)", r"\1", text).replace("**", "")
    ).strip()


MEDIA_NAMESPACE = re.compile(r"^(?:[\w-]+:)*(?:File|Image|Media):", re.IGNORECASE)
MEDIA_SUFFIX = re.compile(
    r"\.(?:png|jpe?g|gif|svg|webp|avif|bmp|tiff?|ico|ogg|oga|mp3|wav|flac|webm|mp4|avi|mov)$",
    re.IGNORECASE,
)
IMAGE_OPTION = re.compile(
    r"(?:thumb(?:nail)?|frame(?:d|less)?|border|left|right|center|none|"
    r"baseline|sub|super|top|text-top|middle|bottom|text-bottom|\d*(?:x\d+)?px|"
    r"(?:alt|link|class|lang|page|upright|thumbtime|start|end)(?:=.*)?)",
    re.IGNORECASE | re.DOTALL,
)
ILLUSTRATION_CUE = re.compile(
    r"\b(?:here we (?:can )?see|indicated with|(?:image|diagram|screenshot|map) (?:above|below|shows)|"
    r"(?:in|on) (?:this|the) (?:image|diagram|screenshot|map))\b",
    re.IGNORECASE,
)
FOOTNOTE = re.compile(r"\[\^(\d+)\]")
MARKDOWN_LINK = re.compile(r"\[[^\]\n]+\]\([^()\n]*\)")
TAB_LABEL = re.compile(r"^[ \t]*\|-\|[ \t]*([^=\n]+)=[ \t]*", re.MULTILINE)
FIRST_TAB_LABEL = re.compile(r"\A\s*([^=\n]+)=[ \t]*")


def image_options(value):
    options = [""]
    for node in parse(str(value or "")).nodes:
        pieces = str(node).split("|") if isinstance(node, Text) else [str(node)]
        options[-1] += pieces[0]
        options.extend(pieces[1:])
    return [option.strip() for option in options if option.strip()]


def media_label(label):
    display = plain(label).strip()
    if (
        not display
        or MEDIA_NAMESPACE.match(display)
        or MEDIA_SUFFIX.search(display)
        or re.fullmatch(
            r"(?:(?:gameplay|embedded|related) )?(?:image|video|audio|thumbnail|gallery|screenshot)|"
            r".{0,100}\b(?:steam trading card|sprite sheet|official artwork|sprite|portrait|icon|concept art)[.!]?",
            display,
            re.IGNORECASE,
        )
    ):
        return ""
    return label


def compact(text):
    def bullets(match):
        marks = match[1].replace(marker, "")
        prefix = (
            "1. "
            if marks.endswith("#")
            else "- "
            if any(c in marks for c in "*#")
            else ""
        )
        return "    " * (len(marks) - 1) + prefix

    segments = re.split(
        r"(^[ \t]*\x60{3,}[^\n]*\n.*?^[ \t]*\x60{3,}[ \t]*(?:\n|$))",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    for i in range(0, len(segments), 2):
        segment = re.sub(
            r"^((?:\ue000[*#:;])+)[ \t]*", bullets, segments[i], flags=re.MULTILINE
        )
        segment = re.sub(
            r"^[ \t]*__(?:TOC|NOTOC|FORCETOC|NOEDITSECTION)__[ \t]*(?:\n|$)",
            "",
            segment,
            flags=re.MULTILINE,
        )
        segment = TITLE_CONTROL.sub("", segment)
        segment = TABLE_DELIMITER.sub("", segment)
        segment = re.sub(r"[ \t]+\n", "\n", segment.replace(marker, ""))
        segments[i] = re.sub(r"\n{3,}", "\n\n", segment)
    return "".join(segments).strip()


def gfm(head, rows):
    def cell(value):
        return (
            " ".join(str(value if value is not None else "").split())
            .replace(marker, "")
            .replace("|", r"\|")
        )

    return (
        "\n\n"
        + "\n".join(
            "| " + " | ".join(map(cell, row)) + " |"
            for row in [head, ["---"] * len(head), *rows]
        )
        + "\n\n"
        if rows
        else ""
    )


class Wiki(Renderer):
    def __init__(self, title, pid, kind, cargo_tables):
        self.title, self.pid, self.kind = title, pid, kind
        self.references, self.reference_numbers, self.reference_count = {}, {}, 0
        self.cargo_tables = cargo_tables
        self.cargo_refs = 0
        self.table_depth = 0
        self.media_removed = 0

    def inline(self, value):
        return self.render(parse(unescape(str(value)))).strip() if value else ""

    def _internal(self, label, target):
        article, mark, frag = unescape(target).strip().partition("#")
        if not article:
            article = self.title
        elif article.startswith("/"):
            article = self.title + article
        dest = quote(article.replace(" ", "_"), safe="/")
        if mark and frag:
            dest += "#" + quote(frag.replace(" ", "_"), safe="")
        label = plain(label).replace("[", r"\[").replace("]", r"\]")
        return f"[{label}]({dest})" if label else ""

    def _external(self, label, url):
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url) if url.startswith(("http://", "https://")) else None
        if parts:
            target_path = unquote(parts.path)
            wiki_asset = target_path.startswith("/wiki/") and MEDIA_NAMESPACE.match(
                target_path[6:]
            )
            video = (parts.hostname or "").removeprefix("www.") in {
                "youtube.com",
                "m.youtube.com",
                "youtu.be",
                "youtube-nocookie.com",
                "vimeo.com",
                "player.vimeo.com",
            }
            query_media = any(
                key.casefold() in {"file", "image"} and MEDIA_SUFFIX.search(value)
                for key, value in parse_qsl(parts.query)
            )
            if wiki_asset or video or query_media or MEDIA_SUFFIX.search(target_path):
                self.media_removed += 1
                label = (
                    label.lstrip("[").strip()
                    if label not in (url, unquote(url))
                    else ""
                )
                return media_label(label)
        if (
            parts
            and parts.hostname == "bindingofisaacrebirth.wiki.gg"
            and parts.path.startswith("/wiki/")
            and not parts.query
        ):
            target = unquote(parts.path[6:]) + (
                "#" + unquote(parts.fragment) if parts.fragment else ""
            )
            return self._internal(
                target.replace("_", " ") if label == url else label, target
            )
        return self._link(label, url) if parts else label

    def _node(self, node, following):
        if isinstance(node, Wikilink):
            return self._wikilink(node, following)
        return super()._node(node, following)

    def caption(self, options):
        for option in reversed(options):
            if not IMAGE_OPTION.fullmatch(option):
                return media_label(self.inline(option))
        return ""

    def _wikilink(self, node, following=None):
        original = self.render(node.title).strip()
        target = original.lstrip(":")
        prefix, sep, name = target.partition(":")
        prefix = prefix.casefold()
        if MEDIA_NAMESPACE.match(target) or MEDIA_SUFFIX.search(
            target.partition("#")[0]
        ):
            self.media_removed += 1
            options = image_options(node.text)
            caption = self.caption(options)
            target = next(
                (
                    option.split("=", 1)[1].strip()
                    for option in options
                    if option.casefold().startswith("link=")
                ),
                "",
            )
            if (
                target
                and not MEDIA_NAMESPACE.match(target.lstrip(":"))
                and not MEDIA_SUFFIX.search(target.partition("#")[0])
            ):
                if target.startswith(("https://", "http://", "//")):
                    return caption
                if isinstance(following, Wikilink) and key(
                    str(following.title).lstrip(":")
                ) == key(target):
                    visible = self.inline(following.text) if following.text else target
                    if not caption or key(plain(caption)) in {
                        key(plain(visible)),
                        key(target),
                    }:
                        return ""
                    return caption + " "
                label = caption or target.replace("_", " ").split("#")[-1]
                return self._internal(label, target)
            return f"\n\n{caption}\n\n" if caption else ""
        if sep and prefix == "category" and not original.startswith(":"):
            return ""
        label = (
            self.render(node.text).strip()
            if node.text is not None
            else target.replace("_", " ")
        )
        if sep and prefix in {
            "en",
            "ru",
            "fr",
            "de",
            "es",
            "pt",
            "zh",
            "ja",
            "ko",
            "it",
            "pl",
            "uk",
        }:
            return label if original.startswith(":") else ""
        if sep and prefix in {"zelda", "castlevania", "anti"}:
            return label if node.text is not None else name
        return self._internal(label, target)

    def _tag(self, node):
        kind = key(node.tag)
        if kind == "gallery":
            self.media_removed += 1
            captions = [
                self.caption(image_options(fields[1]))
                for line in str(node.contents).splitlines()
                if len(fields := line.split("|", 1)) == 2
            ]
            # A gallery caption made up of labels just identifies the removed media.
            notes = [
                caption
                for caption in captions
                if len(re.findall(r"\b\w+\b", MARKDOWN_LINK.sub("", caption))) >= 4
            ]
            return "\n\n" + "\n".join(f"- {note}" for note in notes) + "\n\n"
        if kind == "tabber":
            tabs = TAB_LABEL.split(str(node.contents))
            if first := FIRST_TAB_LABEL.match(tabs[0]):
                tabs = ["", first[1], tabs[0][first.end() :], *tabs[1:]]
            if len(tabs) == 1:
                return self.render(node.contents)
            visible = [self.inline(tabs[0])]
            for title, text in zip(tabs[1::2], tabs[2::2], strict=True):
                body = compact(self.inline(text))
                if body:
                    visible.append(f"**{plain(self.inline(title))}**\n\n{body}")
            return "\n\n" + "\n\n".join(filter(None, visible)) + "\n\n"
        if kind in {"audio", "img", "iframe", "source", "track", "video", "youtube"}:
            self.media_removed += 1
            return ""
        if kind in {"li", "dd", "dt"} and node.wiki_markup is not None:
            return marker + str(node.wiki_markup) + self.render(node.contents)
        if kind in {"b", "strong", "i", "em"}:
            tag = "**" if kind in {"b", "strong"} else "*"
            value = self.render(node.contents).strip()
            return f"{tag}{value}{tag}" if value else ""
        if kind == "br" and self.table_depth:
            return "<br>"
        if kind == "syntaxhighlight":
            fence = chr(96) * 3
            return (
                "\n\n"
                + fence
                + "\n"
                + str(node.contents).strip()
                + "\n"
                + fence
                + "\n\n"
            )
        if kind == "nowiki":
            return str(node.contents).replace("<", "&lt;").replace("[", r"\[")
        return super()._tag(node)

    def _table(self, node):
        # These templates supply the name and a dynamic ID cell before the literal cells.
        def expand_row(match):
            rest = match[2].lstrip()
            if rest.startswith("||"):
                rest = rest[1:]
            rest = ("\n" if rest.startswith("|") else " ") + rest
            return f"|-\n| {match[1]}\n| \u2014{rest}"

        source = str(node)
        if TEMPLATE_ROW.search(source):
            node = parse(TEMPLATE_ROW.sub(expand_row, source)).nodes[0]
        self.table_depth += 1
        try:
            rendered = super()._table(node).replace("| \u5217 ", "| Column ")
        finally:
            self.table_depth -= 1
        if self.table_depth or not rendered:
            return rendered

        lines = rendered.strip().splitlines()
        rule = next(
            (i for i, line in enumerate(lines) if TABLE_RULE.fullmatch(line)), 0
        )
        if not rule:
            return rendered
        caption = " ".join(lines[: rule - 1])

        def cells(line):
            return [
                cell.strip().replace(r"\|", "|")
                for cell in CELL_SEPARATOR.split(line)[1:-1]
            ]

        columns = cells(lines[rule - 1])
        rows = [row for line in lines[rule + 1 :] if any(row := cells(line))]
        voice_columns = [
            i for i, column in enumerate(columns) if key(column).startswith("voiceover")
        ]
        if voice_columns and not any(row[i] for row in rows for i in voice_columns):
            return ""
        if not rows:
            return f"\n\n{caption}\n\n" if caption else ""
        if len(columns) > 1 and columns[0] and len(set(columns)) == 1:
            # Keep the row relationships under a spanning title, as in D10's chains.
            caption = " - ".join(filter(None, (caption, columns[0])))
            columns = [f"Column {i + 1}" for i in range(len(columns))]
        keep = [i for i in range(len(columns)) if any(row[i] for row in rows)]
        columns = [columns[i] for i in keep]
        rows = [[row[i] for i in keep] for row in rows]
        if (
            not caption
            and len(columns) == 1
            and re.fullmatch(r"Column \d+", columns[0])
        ):
            entries = {row[0] for row in rows}
            if len(entries) == 1:
                return next(iter(entries))
        return self.table(columns, rows, caption)

    def table(self, columns, rows, caption=""):
        columns = [normalize_dlc(column) for column in columns]
        rows = [[normalize_dlc(str(cell)) for cell in row] for row in rows]
        markdown = gfm(columns, rows)
        return f"\n\n{caption}\n{markdown.lstrip()}" if caption and rows else markdown

    def entity(self, kind, name, label=None, qualifiers=None):
        attributes = f'type="{kind}"'
        if label and label != name:
            attributes += f' name="{escape(name, quote=True)}"'
        if qualifiers:
            parameters = json.dumps(
                qualifiers, ensure_ascii=False, separators=(",", ":")
            )
            attributes += f' args="{escape(parameters, quote=True)}"'
        return f"<entity {attributes}>{self.inline(label or name)}</entity>"

    def names_list(self, kind, value):
        return ", ".join(
            self.entity(kind, name)
            for part in value.split(",")
            if (name := part.strip())
        )

    def template_ref(self, node, table=None):
        name = escape(str(node.name).strip(), quote=True)
        args = "|".join(str(p).strip() for p in node.params)
        args = escape(args, quote=True).replace("\n", "&#10;")
        parameters = f' args="{args}"' if args else ""
        if table:
            self.cargo_refs += 1
            return f'<cargo table="{table}" template="{name}"{parameters} />'
        return f'<wiki-template name="{name}"{parameters} />'

    def cargo_summary(self, name, args):
        if name == "achievement table" and args == {"order by": "id"}:
            rows = sorted(self.cargo_tables["achievement"], key=lambda row: row["id"])
            return self.table(
                ["Achievement", "Requirements", "DLC (blank: both)"],
                [
                    (row["alias"], row.get("requirements", ""), cargo_dlc(row["dlc"]))
                    for row in rows
                ],
            )
        if name == "challenge table" and not args:
            rows = sorted(self.cargo_tables["challenge"], key=lambda row: row["number"])
            return self.table(
                ["Number", "Challenge", "Goal", "Unlocks", "DLC (blank: both)"],
                [
                    (
                        row["number"],
                        row["alias"],
                        row.get("goal", ""),
                        row.get("unlocks", ""),
                        cargo_dlc(row["dlc"]),
                    )
                    for row in rows
                ],
            )
        if name not in {"collectible table", "trinket table"} or not args.get("tag"):
            return ""
        kind = tables[name]
        active = args.get("type")
        if args.keys() - {"tag", "type"} or active not in {
            None,
            "activated",
            "passive",
        }:
            return ""
        rows = []
        for row in sorted(self.cargo_tables[kind], key=lambda row: key(row["alias"])):
            if active and (active == "activated") != bool(row.get("is activated")):
                continue
            mask = 0
            for version, tags in row.get("tag", {}).items():
                if args["tag"] in tags:
                    mask |= int(version)
            if mask:
                rows.append((row["alias"], cargo_dlc(mask)))
        return self.table([kind.capitalize(), "DLC (blank: both)"], rows)

    def _template(self, node, following):
        name = key(node.name)
        args = {key(p.name): str(p.value).strip() for p in node.params}
        first = args.get("1", "")
        pos = [value for k, value in args.items() if k.isdecimal() and value]
        if name in omit or name.startswith(
            ("header ", "nav/", "displaytitle:", "#invoke:")
        ):
            return ""
        if name in link_kinds or name in {"achievement", "r", "room"}:
            kind = link_kinds.get(
                name, "achievement" if name == "achievement" else "room"
            )
            qualifiers = {k: v for k, v in args.items() if k not in {"1", "text"}}
            return (
                self.entity(kind, first, args.get("text"), qualifiers) if first else ""
            )
        if name in tables or name == "item pool":
            if summary := self.cargo_summary(name, args):
                return summary
            table = tables.get(name, "pool")
            rows = self.cargo_tables.get(table, [])
            matched = bool(rows)
            if table == "pool":
                mask = dlc_mask(args.get("dlc"))
                mode = args.get("is greed", "").casefold()
                matched = mask is not None and any(
                    row["_pageID"] == self.pid
                    and row["dlc"] & mask == mask
                    and (not mode or (mode == "yes") == bool(row["is greed"]))
                    for row in rows
                )
            return f"\n\n{self.template_ref(node, table if matched else None)}\n\n"
        if name == "stage entities" and first:
            scope = dlc_marker(args["dlc"]) + " " if args.get("dlc") else ""
            return f"\n\n{scope}{self.names_list('entity', first)}\n\n"
        if name == "=":
            return "="
        if name == "tear delay down":
            return "Tear delay down" + (f" ({self.inline(first)})" if first else "")
        if name == "anchor":
            if not first:
                return ""
            fragment = escape(first.replace(" ", "_"), quote=True)
            return f'<a id="{fragment}"></a>' + self.inline(
                args.get("2") or (first if self.table_depth else "")
            )
        if name == "ghost":
            return self.inline(first)
        if name == "h":
            return self.inline(first)
        if name == "blindfolded":
            return "Blindfolded (unable to fire tears)"
        if name == "collection page":
            raw_entries = args.get("content", "")
            entries = [entry.strip() for entry in raw_entries.split(",")]
            if any(
                row["_pageID"] == self.pid
                and (not raw_entries or row["content"] == entries)
                for row in self.cargo_tables.get("collection", [])
            ):
                self.cargo_refs += 1
                return '\n\n<cargo table="collection" template="collection page" />\n\n'
            if not raw_entries:
                return f"\n\n{self.template_ref(node)}\n\n"
            rows = [
                [
                    index,
                    self.entity("collectible", entry) if entry else "",
                ]
                for index, entry in enumerate(entries, 1)
            ]
            return self.table(["Slot", "Collectible"], rows, "Collection slots")
        if name == "pool items":
            entries = self.names_list("collectible", first)
            scope = dlc_marker(args["dlc"]) if args.get("dlc") else ""
            weight = self.inline(args.get("weight"))
            details = " ".join(
                filter(None, (scope, ("Weight " + weight) if weight else ""))
            )
            return (
                "- " + entries + (f" ({details})" if details else "") + "\n"
                if entries
                else ""
            )
        if name in {"dlc", "dlc+", "page dlc"}:
            label = dlc_marker(first) if first else ""
            if name == "page dlc":
                return f"\n\n**DLC:** {label}\n\n" if label else ""
            if name == "dlc+" and first:
                label = dlc_marker(first, "start")
            rendered = self.inline(args.get("2"))
            return f"{label} {rendered}" if label else rendered
        if name == "dlc-":
            return f'<dlc-end code="{escape(first, quote=True)}" />'
        if name == "dlcalt":
            values = [f"Default: {self.inline(first)}"] if first else []
            values += [
                f"{dlc_marker(k)} {self.inline(v)}"
                for k, v in args.items()
                if k != "1" and v
            ]
            return " / ".join(values)
        if name.startswith(("#ev:", "#evt:", "#evu:")) or name in {
            "#ev",
            "#evt",
            "#evu",
            "slideshow",
            "video",
            "youtube",
        }:
            self.media_removed += 1
            return ""
        if name == "infobox achievement" and self.kind == "data":
            return ""
        if name.startswith("infobox "):
            if args.get("hidden", "").casefold() == "yes":
                return ""
            fields = []
            for k, v in args.items():
                if (
                    not v
                    or k.isdecimal()
                    or k
                    in {
                        "hidden",
                        "image",
                        "sprite",
                        "name",
                        "link",
                        "image name",
                        "files name",
                        "size",
                        "icon",
                    }
                    or k.startswith(("sprite ", "image ", "color "))
                ):
                    continue
                body = dlc_marker(v) if k == "dlc" else " ".join(self.inline(v).split())
                if body:
                    label = {"dlc": "DLC", "id": "Game ID", "base hp": "Base HP"}.get(
                        k, k.capitalize()
                    )
                    fields.append(f"- **{label}:** {body}")
            return "\n\n" + "\n".join(fields) + "\n\n" if fields else ""
        if name in {
            "bug",
            "book of virtues synergy",
            "book of belial synergy",
            "hatnote",
            "quote",
        }:
            text = self.inline(args.get("description") or args.get("text") or first)
            label = name.capitalize()
            scope = dlc_marker(args["dlc"]) if args.get("dlc") else ""
            if scope:
                text = f"({scope}) {text}"
            return (
                f"\n\n> **{label}** " + text.replace("\n", "\n> ") + "\n\n"
                if text
                else ""
            )
        if name in {
            "achievement text",
            "achievement unlock",
            "transformation contribution",
        }:
            is_achievement = name.startswith("achievement")
            return (
                f"\n\n**{name.capitalize()}:** {self.names_list('achievement' if is_achievement else 'transformation', first)}\n\n"
                if first
                else ""
            )
        if name in {
            "distinguish",
            "distinguish visual",
            "main",
            "see also",
            "disambig msg",
        }:
            labels = [self.inline(a) for a in pos]
            if name == "disambig msg":
                return "\n\n" + "; ".join(filter(None, labels)) + "\n\n"
            return (
                "\n\nSee also "
                + ", ".join(
                    self._internal(label, a)
                    for label, a in zip(labels, pos, strict=True)
                    if label
                )
                + ".\n\n"
                if labels
                else ""
            )
        if name in {
            "mode",
            "plat",
            "curse",
            "attribute",
            "tag",
            "unlockable",
            "no unlocks",
            "heart",
            "hearts",
            "pennies",
            "bombs",
            "keys",
            "bc",
            "cu",
        }:
            text = ", ".join(filter(None, map(self.inline, pos)))
            if not text:
                text = ", ".join(
                    f"{self.inline(v)} {k}"
                    for k, v in args.items()
                    if v and not k.isdecimal()
                )
            if name in {"hearts", "heart", "pennies", "bombs", "keys"}:
                resource = {
                    "heart": "Hearts",
                    "hearts": "Hearts",
                    "pennies": "Pennies",
                    "bombs": "Bombs",
                    "keys": "Keys",
                }[name]
                return (text + " " if text else "") + resource
            return f"({text or name.capitalize()})"
        if name in {"code", "kbd"}:
            text = plain(self.inline(first))
            return chr(96) + text + chr(96) if text else ""
        if name in {
            "column list",
            "ordered list",
            "unordered list",
            "small",
            "nowrap",
            "plainlist",
            "abbr",
        }:
            body = self.inline(args.get("content") or args.get("text") or first)
            return "\n\n" + body + "\n\n" if name.endswith("list") and body else body
        if name in {"room layout table row", "sound table row", "recipe"}:
            return "\n\n" + " · ".join(filter(None, map(self.inline, pos))) + "\n\n"
        if name in {"pagename", "fullpagename"}:
            return self.title
        if name == "cite" or name.startswith(("cite ", "citation")):
            url = args.get("url", "")
            title = self.inline(args.get("title") or args.get("work") or first) or url
            return self._external(title, url) if url else title
        unknown[name][self.pid] += 1
        value = (
            args.get("description")
            or args.get("text")
            or args.get("content")
            or args.get("caption")
        )
        reference = self.template_ref(node)
        if value:
            fallback[name] += 1
            return self.inline(value) + " " + reference
        return reference


def page_type(namespace, title, code):
    if namespace == 14:
        return "category"
    if re.search(r"/[a-z]{2}(?:-[a-z]+)?$", title):
        return "translation"
    candidates = {key(t.name) for t in code.filter_templates(recursive=False)}
    if "storage page" in candidates:
        return "data"
    if "header normal bosses" in candidates and re.fullmatch(
        r"Chapter \d+ \(Bosses\)", title
    ):
        return "navigation"
    return "article"


DLC_EVENT = re.compile(r'<dlc code="([^"]+)"[^>]*(?<!/)>|<dlc-end code="([^"]*)" />')
DLC_SCOPE = re.compile(r'<dlc code="[^"]+"[^>]*(?<!/)>|</dlc>')


def normalize_dlc(text):
    matches = list(DLC_EVENT.finditer(text))
    stack = []
    opened = set()
    closed = set()
    for i, event in enumerate(matches):
        if event[1]:
            stack.append(i)
        elif stack and (not event[2] or matches[stack[-1]][1] == event[2]):
            opened.add(stack.pop())
            closed.add(i)
    result = []
    start = 0
    for i, match in enumerate(matches):
        result.append(text[start : match.start()])
        if i in closed:
            result.append("</dlc>")
        elif match[1] and i not in opened:
            result.append(match[0][:-1] + ' scope="start" />')
        else:
            result.append(match[0])
        start = match.end()
    return "".join([*result, text[start:]])


def dlc_prefix(markdown, end):
    opened = []
    for match in DLC_SCOPE.finditer(markdown, 0, end):
        if match[0] != "</dlc>":
            opened.append(match[0][:-1] + ' scope="continued" />')
        elif opened:
            opened.pop()
    return " ".join(opened) + "\n\n" if opened else ""


TABLE_BLOCK = re.compile(
    r"(?m)^(?:(?P<caption>[^|\s][^\n]*\n))?"
    r"(?P<header>\|[^\n]*\|\n\|(?: *:?-{3,}:? *\|)+\n)"
    r"(?P<rows>(?:\|[^\n]*\|(?:\n|$))+)"
)
FENCED_BLOCK = re.compile(
    r"(?ms)^[ \t]*(?P<fence>\x60{3,}|~{3,})[^\n]*\n.*?^[ \t]*(?P=fence)[ \t]*(?=\n|$)"
)
SUBHEADING = re.compile(r"(?m)^#{3,6} [^\n]+")
TRAILING_HEADINGS = re.compile(r"(?m)^(?:#{1,6} [^\n]+\n[ \t\n]*)+\Z")
PARAGRAPH_END = re.compile(r"\n[ \t]*\n+|(?m:^) *(?=#{3,6} )")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=\S)|\n")
INLINE_ATOM = re.compile(
    r"<entity\b[^>]*>[^\n]*?</entity>|<(?:cargo|wiki-template)\b[^>]* />|"
    + MARKDOWN_LINK.pattern
)


@lru_cache(maxsize=1)
def tokenizer():
    return get_encoding(TOKEN_ENCODING)


def token_count(text):
    return len(tokenizer().encode_ordinary(text))


def token_end(text, limit):
    ids = tokenizer().encode_ordinary(text)
    if len(ids) <= limit:
        return len(text)
    end = len(tokenizer().decode(ids[:limit], errors="ignore"))
    while token_count(text[:end]) > limit:
        end -= 1
    return end


def overlap_text(text):
    paragraph = re.split(r"\n[ \t]*\n+", text.strip())[-1]
    if paragraph and token_count(paragraph) <= OVERLAP_TOKEN_LIMIT:
        return paragraph
    spans = [m.span() for m in INLINE_ATOM.finditer(paragraph)]
    ends = [
        m.end()
        for m in SENTENCE_END.finditer(paragraph)
        if not any(a < m.end() < b for a, b in spans)
    ]
    for start in ends[-2:]:
        tail = paragraph[start:].strip()
        if tail and token_count(tail) <= OVERLAP_TOKEN_LIMIT:
            return tail
    return ""


def prose_chunks(markdown, budget):
    markdown = markdown.strip()
    protected = sorted(
        [m.span() for m in FENCED_BLOCK.finditer(markdown)]
        + [m.span() for m in TABLE_BLOCK.finditer(markdown)]
    )
    atoms = [m.span() for m in INLINE_ATOM.finditer(markdown)]
    spans = protected + atoms
    start = 0
    overlap = ""
    while start < len(markdown):
        scope = dlc_prefix(markdown, start)
        prefix = scope + overlap
        end = start + token_end(
            markdown[start : start + SECTION_CHAR_LIMIT - len(prefix)],
            budget - token_count(prefix),
        )
        if end < len(markdown):
            if block := next(((a, b) for a, b in protected if a < end < b), None):
                left, right = block
                if start < left:
                    end = left
                elif (
                    len(scope) + right - start <= SECTION_CHAR_LIMIT
                    and token_count(scope + markdown[start:right]) <= budget
                ):
                    prefix = scope
                    end = right
            else:
                for boundary in (PARAGRAPH_END, SENTENCE_END):
                    cuts = [
                        start + m.end()
                        for m in boundary.finditer(markdown[start:end])
                        if m.end() >= (end - start) // 2
                        and not any(a < start + m.end() < b for a, b in spans)
                    ]
                    if cuts:
                        end = cuts[-1]
                        break
                else:
                    if atom := next(((a, b) for a, b in atoms if a < end < b), None):
                        left, right = atom
                        if start < left:
                            end = left
                        elif (
                            len(scope) + right - start <= SECTION_CHAR_LIMIT
                            and token_count(scope + markdown[start:right]) <= budget
                        ):
                            prefix = scope
                            end = right
        body = markdown[start:end].strip()
        if body:
            yield prefix + body, len(prefix)
        start = end
        while start < len(markdown) and markdown[start].isspace():
            start += 1
        if start < len(markdown):
            # Table and code blocks stay intact in a continuation.
            previous = (
                "" if any(a < end <= b for a, b in protected) else overlap_text(body)
            )
            overlap = previous + "\n\n" if previous else ""


def table_chunks(match, budget, intro, context, references):
    header = intro + (match["caption"] or "") + match["header"]
    rows = match["rows"].rstrip("\n").splitlines()
    start = 0
    while start < len(rows):
        overlap = rows[start - 1] + "\n" if start else ""
        if overlap and token_count(overlap) > OVERLAP_TOKEN_LIMIT:
            overlap = ""
        prefix = context + header + overlap
        if (
            len(prefix) + len(rows[start]) > SECTION_CHAR_LIMIT
            or token_count(prefix + rows[start]) > budget
        ):
            overlap = ""
            prefix = context + header
        remaining = "\n".join(rows[start:])
        stop = token_end((prefix + remaining)[:SECTION_CHAR_LIMIT], budget) - len(
            prefix
        )
        if stop < len(remaining):
            stop = remaining.rfind("\n", 0, max(0, stop) + 1)
        while (
            stop > 0
            and len(wiki_markdown(prefix + remaining[:stop], references, keep_dlc=True))
            > WIKI_READ_LIMIT
        ):
            stop = remaining.rfind("\n", 0, stop)
        if stop <= 0:
            # A single oversized row still has searchable column/value pairs.
            columns = CELL_SEPARATOR.split(match["header"].splitlines()[0])[1:-1]
            values = CELL_SEPARATOR.split(rows[start])[1:-1]
            body = "\n\n".join(
                f"**{column.strip()}:** {value.strip()}"
                for column, value in zip(columns, values)
                if value.strip()
            )
            yield from prose_chunks(context + intro + body, budget)
            start += 1
            continue
        repeated = context + (header + overlap if start else "")
        body = remaining[:stop]
        yield prefix + body, len(repeated)
        start += body.count("\n") + 1


def section_chunks(page_title, title, markdown, counts, references):
    budget = SECTION_TOKEN_LIMIT - token_count(f"{page_title}\n\n{title}\n\n") - 2
    start = 0
    table_number = 0
    fences = [m.span() for m in FENCED_BLOCK.finditer(markdown)]
    for table in TABLE_BLOCK.finditer(markdown):
        if any(a <= table.start() < b for a, b in fences):
            continue
        lines = table["rows"].count("\n") + (not table["rows"].endswith("\n"))
        if (
            lines <= TABLE_ROW_LIMIT
            and len(table[0].encode()) <= TABLE_BYTE_LIMIT
            and len(table[0]) <= SECTION_CHAR_LIMIT
            and token_count(table[0]) <= budget
        ):
            continue
        headings = TRAILING_HEADINGS.search(markdown, start, table.start())
        before = headings.start() if headings else table.start()
        intro = headings[0] if headings else ""
        for body, prefix in prose_chunks(markdown[start:before], budget):
            yield title, body, prefix
        table_number += 1
        label = f"{title}.table{table_number}"
        table_budget = (
            SECTION_TOKEN_LIMIT - token_count(f"{page_title}\n\n{label}\n\n") - 2
        )
        subheading = list(SUBHEADING.finditer(markdown, 0, before))
        context = dlc_prefix(markdown, before)
        if subheading and not SUBHEADING.search(intro):
            context += subheading[-1][0] + "\n\n"
        counts["inline_long_tables"] += 1
        counts["inline_long_table_rows"] += lines
        for body, prefix in table_chunks(
            table, table_budget, intro, context, references
        ):
            yield label, body, prefix
        start = table.end()
    for body, prefix in prose_chunks(markdown[start:], budget):
        yield title, body, prefix


def sections(code, renderer, counts):
    chunks = []
    title = renderer.title
    nodes = []

    def finish():
        media_before = renderer.media_removed
        body = normalize_dlc(compact(renderer.render(Wikicode(nodes))))
        nodes.clear()
        if not body or re.fullmatch(r"#{1,6} [^\n]+", body):
            return
        if renderer.media_removed > media_before and ILLUSTRATION_CUE.search(body):
            target = renderer.title + (f"#{title}" if title != renderer.title else "")
            body += (
                "\n\nSee the " + renderer._internal("Wiki illustration", target) + "."
            )
        for name, markdown, prefix in section_chunks(
            renderer.title,
            title,
            body,
            counts,
            {str(number): value for number, value in renderer.references.items()},
        ):
            section = {"sectionid": len(chunks), "title": name, "markdown": markdown}
            if prefix:
                section["prefix_length"] = prefix
            chunks.append(section)

    for node in code.nodes:
        if not isinstance(node, Heading):
            nodes.append(node)
            continue
        if node.level <= 2:
            finish()
        label = renderer.render(node.title).replace("\n", " ").strip()
        if node.level <= 2:
            title = plain(SECTION_LABELS.sub("", label)) or renderer.title
        if label:
            nodes.append(Text("\n\n" + "#" * node.level + f" {label}\n\n"))
    finish()
    return chunks


def index_paths():
    paths = defaultdict(set)

    def visit(category, prefix=()):
        component = "_".join(category["category"].split()).replace(".", "_")
        path = (*prefix, component if prefix else component.casefold())
        for member in category.get("pages", []):
            paths[member["page_id"]].add(".".join(path))
        for child in category.get("subcategories", []):
            visit(child, path)

    for path in sorted((raw / "indexes").rglob("*.json")):
        visit(json.loads(path.read_bytes()))
    return {
        pid: sorted(
            p for p in membership if not any(q.startswith(p + ".") for q in membership)
        )
        for pid, membership in paths.items()
    }


def publish(payload):
    if not site.is_relative_to(workspace) or clean.resolve() != clean:
        raise RuntimeError("Unexpected XML output path")
    previous = {
        p.relative_to(clean).as_posix() for p in clean.rglob("*") if p.is_file()
    }
    if previous:
        path = clean / "manifest.json"
        if not path.is_file():
            raise RuntimeError(f"Cannot identify existing export files in {clean}")
        existing = json.loads(path.read_bytes())
        managed = {"manifest.json", "report.json"}
        for export in existing["exports"]:
            output = Path(export["json"])
            original = output.as_posix()
            marked = output.with_name("_" + output.name)
            if (
                original not in previous
                and output not in payload
                and marked.as_posix() in previous
                and (clean / marked).resolve().is_relative_to(clean)
                and sha256((clean / marked).read_bytes()).hexdigest()
                == export["sha256"]
            ):
                managed.add(marked.as_posix())
            else:
                managed.add(original)
        if existing.get("article_base_url") != WIKI_ARTICLE_BASE or previous != managed:
            raise RuntimeError(
                f"Clean directory contains files outside the previous export: {sorted(previous - managed)}"
            )

    temporary = clean.parent / f".xml-clean-{uuid4().hex}"
    if temporary.resolve().parent != clean.parent:
        raise RuntimeError(f"Unexpected staging path: {temporary}")
    temporary.mkdir()
    stage, backup = temporary / "next", temporary / "previous"
    stage.mkdir()
    restored = True
    try:
        for path, data in payload.items():
            destination = stage / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        if clean.exists():
            clean.rename(backup)
        try:
            stage.rename(clean)
        except BaseException:
            restored = False
            if backup.exists():
                backup.rename(clean)
            restored = True
            raise
    finally:
        if restored and temporary.resolve().parent == clean.parent:
            rmtree(temporary)


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def validate(page):
    for index, section in enumerate(page["sections"]):
        body = section["markdown"]
        title = section["title"]
        if (
            section["sectionid"] != index
            or not 0 <= section.get("prefix_length", 0) < len(body)
            or token_count(f"{page['title']}\n\n{title}\n\n{body}")
            > SECTION_TOKEN_LIMIT
        ):
            raise ValueError(
                f"Invalid section at page {page['pageid']}: {index} ({title})"
            )


def build():
    version_codes.clear()
    unknown.clear()
    fallback.clear()
    groups = {file: [] for file in files}
    classifications = index_paths()
    cargo_tables = {
        name: json.loads(path.read_bytes())
        for name in sorted(set(tables.values()) | {"collection", "pool"})
        if (path := cargo / f"{name}.json").is_file()
    }
    counts = Counter()
    page_types = Counter()
    internal = re.compile(r"\]\((?![a-z][a-z0-9+.-]*:|//)[^)\s]+\)", re.IGNORECASE)

    def rank(file):
        topic = topics[file]
        return (
            topic is None,
            -topic.count(".") if topic else 0,
            input_counts[file],
            file,
        )

    for pid, (_, title, namespace, source, redirect) in sorted(pages.items()):
        code = parse(source)
        kind = page_type(namespace, title, code)
        renderer = Wiki(title, pid, kind, cargo_tables)
        parts = sections(code, renderer, counts)
        if redirect and not parts:
            parts = [
                {
                    "sectionid": 0,
                    "title": title,
                    "markdown": renderer._internal(redirect, redirect),
                }
            ]
        topic_paths = {topics[file] for file in memberships[pid] if topics[file]}
        if title in overrides:
            topic_paths.add(overrides[title])
        category_names = list(
            dict.fromkeys(
                unescape(str(link.title).partition(":")[2].strip())
                for link in code.filter_wikilinks()
                if key(str(link.title).partition(":")[0]) == "category"
                and str(link.title).partition(":")[2].strip()
            )
        )
        entry = {
            "pageid": pid,
            "title": title,
            "page_type": kind,
            "topics": sorted(
                p
                for p in topic_paths
                if not any(q.startswith(p + ".") for q in topic_paths)
            ),
            "wiki_categories": category_names,
            "subcategory": classifications.get(pid, []),
            "sections": parts,
        }
        if renderer.references:
            entry["references"] = renderer.references
        validate(entry)
        groups[min(memberships[pid], key=rank)].append(entry)
        page_types[kind] += 1
        counts["sections"] += len(parts)
        counts["sections_with_repeated_prefix"] += sum(
            "prefix_length" in part for part in parts
        )
        counts["relative_links"] += sum(
            len(internal.findall(p["markdown"])) for p in parts
        )
        counts["pages_without_markdown"] += not any(p["markdown"] for p in parts)
        counts["pages_with_subcategory"] += bool(entry["subcategory"])
        counts["cargo_template_refs"] += renderer.cargo_refs

    payload = {
        Path(file).with_suffix(".json"): encode(batch) for file, batch in groups.items()
    }
    manifest = {
        "schema_version": 4,
        "article_base_url": WIKI_ARTICLE_BASE,
        "internal_link_format": "relative_to_article_base_url",
        "section_token_encoding": TOKEN_ENCODING,
        "section_token_limit": SECTION_TOKEN_LIMIT,
        "section_char_limit": SECTION_CHAR_LIMIT,
        "section_overlap_token_limit": OVERLAP_TOKEN_LIMIT,
        "prefix_length_unit": "unicode_code_points",
        "pages": len(pages),
        "exports": [
            {
                "xml": file,
                "pages_in_xml": input_counts[file],
                "json": Path(file).with_suffix(".json").as_posix(),
                "pages_in_json": len(groups[file]),
                "sha256": sha256(payload[Path(file).with_suffix(".json")]).hexdigest(),
            }
            for file in files
        ],
    }
    report = {
        "xml_page_records": sum(input_counts.values()),
        "unique_pages": len(pages),
        "cross_export_duplicates": sum(input_counts.values())
        - excluded_titles
        - len(pages),
        "pages_by_type": dict(sorted(page_types.items())),
        **counts,
        "unexpanded_templates": [
            {
                "name": name,
                "occurrences": sum(hits.values()),
                "fallback_text_occurrences": fallback[name],
                "pages": len(hits),
                "example_pageids": sorted(hits)[:5],
            }
            for name, hits in sorted(
                unknown.items(), key=lambda item: (-sum(item[1].values()), item[0])
            )
        ],
        "uninterpreted_dlc_codes": dict(sorted(version_codes.items())),
    }
    payload[Path("manifest.json")] = encode(manifest)
    payload[Path("report.json")] = encode(report)
    return payload, report


def main():
    payload, report = build()
    publish(payload)
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "unexpanded_templates"}, indent=2
        )
    )


if __name__ == "__main__":
    main()
