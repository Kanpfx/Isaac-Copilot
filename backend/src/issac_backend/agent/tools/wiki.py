from pathlib import Path

from pydantic_ai import RunContext, Tool

from ...game.models import GameVariant
from ...knowledge.query import lookup_item, read_wiki
from ...knowledge.search import search_wiki
from ..context import TurnGameState


def wiki_tools(database: Path | None) -> list[Tool[TurnGameState]]:
    if database is None:
        return []

    def wiki_lookup(
        ctx: RunContext[TurnGameState], key: str, version: GameVariant | None = None
    ) -> dict | None:
        """按短 Key 或中英文名称精确查询，返回 _pageid、章节目录、版本属性及引用用的 ref。

        Args:
            key: 英文名、中文别名，或数字短 Key。c 为道具，t 为饰品，k 为卡牌、符文或魂石，
                p 为已识别的胶囊效果，ch 为挑战。名称有歧义时返回 candidates。
            version: 可选。repentance 为忏悔（DLC 8），repentance_plus 为忏悔+（DLC 16）。
                DLC 24 表示两个版本均适用。省略时用本轮游戏版本。
        """
        return lookup_item(database, key, version or ctx.deps.game_variant)

    def wiki_search(query: str, pageid: int | None = None) -> list[dict]:
        """用英文关键词检索 Wiki，返回最多五条摘要、页和章节 ID，以及引用用的 ref。

        Args:
            query: 简短英文关键词，例如 technology synergy 或 devil room red heart damage。
            pageid: 可选。已知页面时传入 Lookup 或 Search 返回的 _pageid。
        """
        return search_wiki(database, query, pageid)

    def wiki_read(pageid: int, sectionid: int | None = None, offset: int = 0) -> dict:
        """读取 Wiki 正文和引用用的 ref，每次最多 4000 个字符。

        Args:
            pageid: Lookup 或 Search 返回的 _pageid。
            sectionid: 可选。指定该页内的章节编号，省略时顺序读取整页。
            offset: 可选。续读时使用上次返回的 next_offset，保持页面和章节参数一致。
        """
        return read_wiki(database, pageid, sectionid, offset)

    return [Tool(wiki_lookup), Tool(wiki_search), Tool(wiki_read)]
