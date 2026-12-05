from pathlib import Path

from pydantic_ai import RunContext, Tool

from ...knowledge.query import (
    WikiLookupResult,
    WikiReadResult,
    lookup_item,
    read_wiki,
    search_wiki,
)
from ...knowledge.search import WikiSearchResult
from ..context import TurnGameState


def wiki_tools(database: Path | None) -> list[Tool[TurnGameState]]:
    if database is None:
        return []

    def wiki_lookup(ctx: RunContext[TurnGameState], key: str) -> WikiLookupResult:
        """按名称或 ID 查道具、饰品、卡牌、符文或胶囊效果。核对身份、简介和已知物品属性。

        Args:
            key: 中英文名、别名、拼音或 ID。已知类别时，用 c（道具）、t（饰品）、
                k（卡牌或符文）、p（已识别的胶囊效果）加数字 ID。

        Returns:
            found 返回实体、当前版本的已知属性和来源。道具池为该版本的静态资料，版本差异可查正文。
            ambiguous 或 suggestions 返回待确认的候选。用关联 page_id 搜索或读取详细规则。
        """
        return lookup_item(database, key, ctx.deps.game_variant)

    def wiki_search(query: str, page_id: int | None = None) -> WikiSearchResult:
        """定位机制、联动和攻略的证据。优先使用具体实体名和关键条件。

        Args:
            query: 简短检索词，例如「硫磺火 科技X 联动」或「恶魔房 红心伤害」。
            page_id: 可选。只检索 Lookup 或 Search 已定位的 Wiki 页面。

        Returns:
            最多五条命中片段，每条附来源和可传给 Read 的页面、章节 ID。
        """
        return search_wiki(database, query, page_id)

    def wiki_read(page_id: int, section_id: int | None = None) -> WikiReadResult:
        """读取已定位的 Wiki 正文，核对机制、触发条件、版本和例外。

        Args:
            page_id: Lookup、Search 或 Read 返回的页面 ID。
            section_id: 可选。Search 命中或 Read 目录返回的章节 ID。

        Returns:
            指定章节时返回该段 Markdown 和来源。省略章节时，返回短页正文或长页导言与目录。
            sections 提供可展开的章节，next_section_id 用于续读同一章节。
        """
        return read_wiki(database, page_id, section_id)

    return [Tool(wiki_lookup), Tool(wiki_search), Tool(wiki_read)]
