import re
from collections import defaultdict
from itertools import chain, pairwise
from urllib.parse import unquote

import mwparserfromhell as mw
from mwparserfromhell.nodes import (
    ExternalLink,
    Heading,
    HTMLEntity,
    Tag,
    Template,
    Text,
    Wikilink,
)
from mwparserfromhell.wikicode import Wikicode

from .sources import title_key, wiki_target

EXPANSIONS = {"dlc": "胎衣", "dlc+": "胎衣†", "dlcr": "忏悔", "dlcr+": "忏悔+"}
VERSIONS = {code: f"{name}版本特性" for code, name in EXPANSIONS.items()} | {
    code + "-": f"{name}版本移除" for code, name in EXPANSIONS.items()
}
STATS = {"伤害", "射速", "射程", "弹速", "移速", "幸运", "血量", "道具品质"}
REPEATED_STAT = re.compile(r"(" + "|".join(sorted(STATS)) + r")\1")
ROOM_CHANCE_LABELS = {
    "实际恶魔房开启率": ("实际恶魔房开启率", "恶魔房开启率", "实际恶魔房房开启率"),
    "实际天使房开启率": ("实际天使房开启率", "天使房开启率", "天使房转换率"),
}
NAVIGATION_AND_LAYOUT = {
    "toc",
    "notoc",
    "clear",
    "reflist",
    "references",
    "#html:mathjax",
    "回到顶部",
    "itemnav",
    "trinketnav",
    "nav",
    "cpnav",
    "masternav",
    "characternav",
    "roomnav",
    "enemynav",
    "plotnav",
    "pickupnav",
    "statsnav",
    "mechanicnav",
    "obstaclenav",
    "slotnav",
    "消歧义",
    "需要扩展",
    "维基背景",
    "作者",
}
LINK_TEMPLATES = {
    "item": "items",
    "icon": "items",
    "chara": "characters",
    "entity": "entities",
    "成就": "achievements",
    "achi": "achievements",
    "挑战": "challenges",
    "room": "pages",
    "pool": "pages",
    "stage": "pages",
    "s": "pages",
    "curse": "pages",
    "minimap icon": "pages",
    "hud": "pages",
}
INFOBOX_TABLES = {
    "infobox item": "items",
    "infobox character": "characters",
    "infobox entity": "entities",
    "infobox challenge": "challenges",
    "infobox achievement": "achievements",
}
MARKDOWN_INLINE = re.compile(
    r"`+[^`\n]+`+|(?<!!)\[((?:\\.|[^\[\]\\\n])+)\]\(([^()\s]+)\)"
)
FENCED_CODE = re.compile(r"(^```[^\n]*\n[\s\S]*?^```[ \t]*$)", re.MULTILINE)


def heading_text(text: str) -> str:
    text = MARKDOWN_INLINE.sub(lambda match: match[1] if match[2] else match[0], text)
    return " ".join(re.sub(r"\\([\[\]])", r"\1", text).split())


def _visible_text(node) -> str:
    if isinstance(node, Wikilink):
        return str(node.text if node.text is not None else node.title).lstrip()
    return str(node).lstrip() if isinstance(node, Text) else ""


def _list_marker(match: re.Match) -> str:
    markers, body = match.groups()
    marker = {"*": "- ", "#": "1. ", ":": "", ";": ""}[markers[-1]]
    return "  " * (len(markers) - 1) + marker + body if body.strip() else ""


def compact_markdown(text: str) -> str:
    blocks = FENCED_CODE.split(text)
    for index in range(0, len(blocks), 2):
        body = re.sub(
            r"^([*#:;]+)[ \t]*(.*)$", _list_marker, blocks[index], flags=re.MULTILINE
        )
        body = re.sub(r"[ \t]+$", "", body, flags=re.MULTILINE)
        body = REPEATED_STAT.sub(r"\1", body).replace("射速射击延迟", "射击延迟")
        blocks[index] = re.sub(r"\n{3,}", "\n\n", body)
    return "".join(blocks).strip()


def _blockquote(text: str, attribution: str = "") -> str:
    quote_text = compact_markdown(text)
    if attribution:
        quote_text = f"{quote_text}\n\n—— {attribution}" if quote_text else attribution
    if not quote_text:
        return ""
    return (
        "\n\n"
        + "\n".join(f"> {line}" if line else ">" for line in quote_text.splitlines())
        + "\n\n"
    )


class Catalog:
    def __init__(
        self, site: str, page_titles: dict[str, str], tables: dict[str, list[dict]]
    ) -> None:
        self.site = site
        self.page_titles = page_titles
        self.names: dict[str, dict[str, set[tuple[str, str]]]] = defaultdict(
            lambda: defaultdict(set)
        )
        self.by_page: dict[str, list[dict]] = defaultdict(list)
        self.table_by_key: dict[str, str] = {}
        for table in ("items", "characters", "entities", "achievements", "challenges"):
            for record in tables[table]:
                title = record.get("wiki_title")
                if not title:
                    continue
                title = self.page_titles.get(title_key(title), title)
                label = record.get("name_zh") or record.get("name_en")
                self.by_page[title_key(title)].append(record)
                self.table_by_key[record["key"]] = table
                if not label:
                    continue
                for key in (
                    record["key"].partition(":")[2] or record["key"],
                    record.get("name_zh"),
                    record.get("name_en"),
                    title,
                ):
                    if key:
                        self.names[table][title_key(key)].add((label, title))

        for alias in tables["aliases"]:
            if alias["kind"] == "pinyin" or "entity_key" not in alias:
                continue
            target = self.names["items"].get(alias["entity_key"], set())
            self.names["items"][title_key(alias["text"])].update(target)

    def lookup(self, table: str, label: str) -> tuple[str, str] | None:
        candidates = self.names[table].get(title_key(label), set())
        if len(candidates) == 1:
            return next(iter(candidates))
        if title := self.page_titles.get(title_key(label)):
            return label, title
        return None


class Renderer:
    def __init__(self, catalog: Catalog, title: str) -> None:
        self.catalog = catalog
        self.title = title
        self.records = catalog.by_page.get(title_key(title), [])
        self.display_title = next(
            (r["name_zh"] for r in self.records if r.get("name_zh")), title
        )
        self.unhandled: set[str] = set()
        self.reference_numbers: dict[str, int] = {}
        self.references: dict[int, str] = {}
        self.reference_count = 0

    def render(self, code: Wikicode) -> str:
        return "".join(
            self._node(node, following)
            for node, following in pairwise(chain(code.nodes, (None,)))
        )

    def _node(self, node, following) -> str:
        if isinstance(node, Text):
            text = str(node)
            return (
                "" if text.strip() in {"__TOC__", "__NOTOC__", "__FORCETOC__"} else text
            )
        if isinstance(node, HTMLEntity):
            return node.normalize()
        if isinstance(node, Template):
            return self._template(node, following)
        if isinstance(node, Wikilink):
            return self._wikilink(node)
        if isinstance(node, ExternalLink):
            url = str(node.url).strip()
            label = self.render(node.title).strip() if node.title is not None else url
            return self._external(label, url)
        if isinstance(node, Tag):
            return self._tag(node)
        if isinstance(node, Heading):
            return self.render(node.title)
        return ""

    @staticmethod
    def _link(label: str, target: str) -> str:
        if not label or not target:
            return label
        label = heading_text(label).replace("[", r"\[").replace("]", r"\]")
        target = target.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
        return f"[{label}]({target})"

    def _external(self, label: str, url: str) -> str:
        if url.startswith("//"):
            url = "https:" + url
        if not url.casefold().startswith(("http://", "https://")):
            return label
        article_prefix = f"{self.catalog.site}/wiki/"
        if url.startswith(article_prefix):
            target = url.removeprefix(article_prefix)
            if target and "?" not in target.partition("#")[0]:
                title = unquote(target)
                return self._internal(
                    title.replace("_", " ") if label == url else label, title
                )
        return self._link(label, url)

    def _internal(self, label: str, target: str) -> str:
        article, separator, anchor = target.partition("#")
        if not article:
            article = self.title
        elif article.startswith("/"):
            article = self.title + article
        article = self.catalog.page_titles.get(title_key(article), article)
        return self._link(label, wiki_target(article + separator + anchor))

    def _wikilink(self, node: Wikilink) -> str:
        target = self.render(node.title).strip()
        namespace, _, name = target.partition(":")
        if namespace.casefold() in {"分类", "category"} and name:
            return ""
        if namespace.casefold() in {"file", "image", "文件", "图像"} and name:
            image = name.partition(".")[0].casefold()
            if image in VERSIONS:
                return f"（{VERSIONS[image]}）"
            options = [part.strip() for part in str(node.text or "").split("|")]
            options = [
                option
                for option in options
                if option
                and "=" not in option
                and not re.fullmatch(
                    r"\d*(?:x\d+)?px|thumb|thumbnail|frameless|frame|left|right|center|border|none|缩略图",
                    option,
                    re.IGNORECASE,
                )
            ]
            return self.render(mw.parse(options[-1])) if options else ""
        label = (
            self.render(node.text).strip()
            if node.text is not None
            else target.lstrip(":#").replace("_", " ")
        )
        return self._internal(label, target.lstrip(":")) if target else label

    def _template(self, node: Template, following) -> str:
        name = (
            title_key(node.name.strip_code())
            .removeprefix("模板:")
            .removeprefix("template:")
        )
        params = {title_key(p.name.strip_code()): p.value for p in node.params}

        def value(key: str = "1") -> str:
            return self.render(params[key]).strip() if key in params else ""

        if name in NAVIGATION_AND_LAYOUT or name.startswith("nav/"):
            return ""
        if name == "n" or name == "pagename":
            return self.display_title
        if name in VERSIONS:
            return f"（{VERSIONS[name]}）"
        if name in ROOM_CHANCE_LABELS:
            return (
                ""
                if _visible_text(following).startswith(ROOM_CHANCE_LABELS[name])
                else name
            )
        if name == "mode":
            modes = [text for key in params if key.isdecimal() and (text := value(key))]
            if len(modes) == 1:
                mode = modes[0]
                full_name = mode if mode.endswith("模式") else f"{mode}模式"
                if _visible_text(following).startswith(full_name):
                    return ""
                target = self.catalog.lookup("pages", mode)
                return self._internal(*target) if target else mode
            if modes:
                return f"（{'、'.join(modes)}）"
        if name == "需要解锁":
            requirement = value()
            if requirement.isascii() and requirement.isdecimal():
                target = f"成就/{requirement}"
                return f"（需解锁{self._internal(f'成就 {requirement}', target)}）"
            return f"（需解锁 {requirement}）" if requirement else "（需解锁）"
        if name == "dif":
            parts = []
            for key in params:
                if text := value(key):
                    label = (
                        f"（{VERSIONS[key]}）"
                        if key in VERSIONS and not text.startswith("（" + VERSIONS[key])
                        else ""
                    )
                    if not key.isdecimal() and key not in VERSIONS:
                        self.unhandled.add(f"dif:{key}")
                        label = f"（{key}）"
                    parts.append(label + text)
            return "；".join(parts)
        if name in {"math", "mathvar"}:
            body = value()
            return f"${body}$" if body else ""
        if name in STATS:
            return name
        if name in LINK_TEMPLATES:
            label = value("id") or value()
            if label:
                target = self.catalog.lookup(LINK_TEMPLATES[name], label)
                return self._internal(*target) if target is not None else label
            self.unhandled.add(name)
            return ""
        if name == "itemsummary":
            item = next(
                (
                    r
                    for r in self.records
                    if self.catalog.table_by_key[r["key"]] == "items"
                ),
                None,
            )
            if item and item.get("effect"):
                source = self._external("物品表", item["source_url"])
                return f"\n\n{item['effect']}（{source}）\n\n"
        if name == "道具查询" and "1" in params:
            query = str(params["1"]).strip()
            if query:
                price = re.fullmatch(r"ShopPrice::([0-9]+)", query)
                description = (
                    f"商店价格为 {price[1]} 的道具（`{query}`）"
                    if price
                    else f"道具列表筛选条件为 `{query}`"
                )
                return f"\n\n{description}。\n\n"
        if name == "entityindex":
            entity_type, variant = value(), value("2")
            if (
                entity_type.isascii()
                and entity_type.isdecimal()
                and (not variant or variant.isascii() and variant.isdecimal())
            ):
                caption = value("标题") or "实体"
                condition = f"实体类型为 {entity_type}"
                if variant:
                    condition += f"，变体为 {variant}"
                return f"\n\n{caption}列表的筛选条件为{condition}。\n\n"
        if name == "item table":
            items = []
            for text in re.split(r"[,，]", value("id") or value()):
                if label := text.strip():
                    target = self.catalog.lookup("items", label)
                    items.append("- " + (self._internal(*target) if target else label))
            if items:
                return "\n\n" + "\n".join(items) + "\n\n"
        if name in INFOBOX_TABLES and any(
            self.catalog.table_by_key[r["key"]] == INFOBOX_TABLES[name]
            for r in self.records
        ):
            for tpl in node.params:
                self.unhandled.update(
                    str(child.name).strip().casefold()
                    for child in tpl.value.filter_templates()
                    if str(child.name).strip().casefold().startswith("#invoke:")
                )
            return ""
        if name == "infobox":
            pairs = [
                (value(key), value("data" + key.removeprefix("label")))
                for key in params
                if key.startswith("label") and key.removeprefix("label").isdecimal()
            ]
            if facts := [
                f"{label}：\n\n{body}" if "\n" in body else f"- {label}：{body}"
                for label, body in pairs
                if label and body
            ]:
                return "\n\n" + "\n\n".join(facts) + "\n\n"
        if name in {"main", "see also"}:
            links = [
                self._internal(text, text)
                for key in params
                if key.isdecimal() and (text := value(key))
            ]
            return "\n\n另见：" + "、".join(links) + "\n\n" if links else ""
        if name == "dont confuse":
            return f"\n\n{value()}\n\n"
        if name in {"kbd", "code"}:
            text = value()
            return f"`{text}`" if text else ""
        if name in {"en", "plat"}:
            text = value()
            return f"（{text}）" if text else ""
        if name == "health":
            return "、".join(
                text for key in params if key.isdecimal() and (text := value(key))
            )
        if name == "sp":
            return " "
        if name in {"ttl", "small", "big"}:
            return value()
        if name == "不叠加":
            return "该效果不叠加。"
        if name == "quote":
            return _blockquote(value(), value("2"))
        if name == "bug":
            return (
                "\n\n漏洞："
                + "；".join(text for key in params if (text := value(key)))
                + "\n\n"
            )
        if name.startswith(("cite ", "citation")) or name == "cite":
            url = value("url")
            label = value("title") or value() or url
            return self._external(label, url) if url else label
        self.unhandled.add(name)
        return ""

    def _tag(self, tag: Tag) -> str:
        name = str(tag.tag).strip().casefold()
        css = str(tag.get("class").value or "").split() if tag.has("class") else []
        style = str(tag.get("style").value or "") if tag.has("style") else ""
        if "kb-ignore" in css or re.search(
            r"\bdisplay\s*:\s*none\b", style, re.IGNORECASE
        ):
            return ""
        if name in {
            "gallery",
            "img",
            "script",
            "style",
            "noinclude",
            "templatestyles",
            "hr",
            "rt",
        }:
            return ""
        if name in {"li", "dd", "dt"} and tag.wiki_markup is not None:
            return tag.wiki_markup
        if name == "br":
            return "\n"
        if name == "table":
            return self._table(tag)
        if name == "ref":
            return self._reference(tag)
        if name == "pre":
            text = str(tag.contents).strip("\n")
            return "\n\n```\n" + text + "\n```\n\n"
        body = self.render(tag.contents)
        if name == "references":
            return ""
        if name == "blockquote":
            cite = str(tag.get("cite").value or "").strip() if tag.has("cite") else ""
            return _blockquote(body, self._external("来源", cite) if cite else "")
        if name in {"code", "kbd"}:
            return f"`{body.strip()}`"
        if name == "math":
            return f"${body.strip()}$"
        if name == "li":
            return f"\n- {body.strip()}\n"
        return body

    def _reference(self, tag: Tag) -> str:
        name = str(tag.get("name").value or "") if tag.has("name") else ""
        if not name or name not in self.reference_numbers:
            self.reference_count += 1
            if name:
                self.reference_numbers[name] = self.reference_count
        index = self.reference_numbers.get(name, self.reference_count)
        if body := " ".join(self.render(tag.contents).split()):
            self.references[index] = body
        return f"[^{index}]"

    def _table(self, table: Tag) -> str:
        rows: list[list[Tag]] = []
        pending: list[Tag] = []
        captions = []
        for node in self._table_nodes(table.contents):
            tag = str(node.tag).casefold()
            if tag == "tr":
                if pending:
                    rows.append(pending)
                    pending = []
                rows.append(
                    [
                        cell
                        for cell in node.contents.nodes
                        if isinstance(cell, Tag)
                        and str(cell.tag).casefold() in {"th", "td"}
                    ]
                )
            elif tag in {"td", "th"}:
                pending.append(node)
            elif tag == "caption":
                captions.append(self.render(node.contents).strip())
        if pending:
            rows.append(pending)
        rows = [row for row in rows if row]
        if not rows:
            return ""

        grid = []
        carried: dict[int, tuple[int, str]] = {}
        for row in rows:
            values = {position: value for position, (_, value) in carried.items()}
            carried = {
                position: (span - 1, value)
                for position, (span, value) in carried.items()
                if span > 1
            }
            position = 0
            for cell in row:
                colspan = self._span(cell, "colspan")
                rowspan = self._span(cell, "rowspan")
                while any(col in values for col in range(position, position + colspan)):
                    position += 1
                text = " ".join(self.render(cell.contents).split()).replace("|", r"\|")
                for col in range(position, position + colspan):
                    values[col] = text
                    if rowspan > 1:
                        carried[col] = (rowspan - 1, text)
                position += colspan
            grid.append(
                [values.get(col, "") for col in range(max(values, default=-1) + 1)]
            )

        width = max(map(len, grid))
        header = (
            grid.pop(0)
            if all(str(cell.tag).casefold() == "th" for cell in rows[0])
            else [f"列 {i + 1}" for i in range(width)]
        )
        separator = ["---"] * width
        lines = [
            "| " + " | ".join(row + [""] * (width - len(row))) + " |"
            for row in [header, separator, *grid]
        ]
        return "\n\n" + "\n".join([*filter(None, captions), *lines]) + "\n\n"

    @classmethod
    def _table_nodes(cls, content: Wikicode):
        for node in content.nodes:
            if isinstance(node, Tag):
                if str(node.tag).casefold() in {"thead", "tbody", "tfoot"}:
                    yield from cls._table_nodes(node.contents)
                else:
                    yield node

    @staticmethod
    def _span(cell: Tag, name: str) -> int:
        value = str(cell.get(name).value or "").strip() if cell.has(name) else ""
        return min(int(value), 100) if value.isdecimal() and 0 < int(value) else 1
