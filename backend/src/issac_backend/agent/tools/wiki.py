from pathlib import Path

from pydantic_ai import RunContext, Tool

from ...game.models import GameVariant
from ...knowledge.query import lookup_item, read_wiki
from ...knowledge.search import search_wiki
from ..context import TurnContext


def wiki_tools(database: Path | None) -> list[Tool[TurnContext]]:
    if database is None:
        return []

    def wiki_lookup(
        ctx: RunContext[TurnContext], key: str, version: GameVariant | None = None
    ) -> dict | None:
        """按一个名称或 Key 精确定位 Wiki 条目，返回 pageid、版本属性和引用 ref。

        唯一命中时，attributes 提供所选版本的 Cargo 属性，sectionid 可定位到相关章节。
        有中文名或中文别名时分别返回 name_zh、aliases_zh。aliases 仅标明本次命中的别名。
        多个匹配返回 candidates，可用选定候选的 key 取属性。零命中返回 null。

        Args:
            key: 单个中英文名称、别名或游戏 Key，例如 金电池、5.90.4、k8、pl21 或 r102。
            version: 省略时用本轮游戏版本。明确指定时传 repentance（忏悔）或 repentance_plus（忏悔+）。
        """
        return lookup_item(database, key, version or ctx.deps.game_state.game_variant)

    def wiki_search(query: str, pageid: int | None = None) -> list[dict]:
        """按词项检索 Wiki 正文，最多返回五条章节摘要和对应的 pageid、sectionid。

        Args:
            query: 英文短语或短句，例如 golden battery pickup damage。
            pageid: 可选。传入时只检索该页，省略时检索整个知识库。
        """
        return search_wiki(database, query, pageid)

    def wiki_read(pageid: int, sectionid: int | None = None, offset: int = 0) -> dict:
        """读取 Wiki 原文和引用 ref。长页首批带章节目录，可指定章节或用 next 续读。

        Args:
            pageid: 查询或搜索返回的页 ID，例如 5090。
            sectionid: 可选。页内章节编号，例如 5090 页的 1 是 Notes。省略时从整页开头读。
            offset: 仅续读时使用。将上次返回的 next 原样作为调用参数，next 为 null 表示已读完本次范围。
        """
        return read_wiki(database, pageid, sectionid, offset)

    return [Tool(wiki_lookup), Tool(wiki_search), Tool(wiki_read)]
