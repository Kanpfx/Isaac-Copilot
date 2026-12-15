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
        """Find an exact Wiki entry by name or game key. Returns pageid, version attributes and ref.

        A unique match includes Cargo attributes and optional sectionid. name_zh and aliases_zh
        provide Chinese names when available. aliases records the matched alias only.
        For multiple candidates, retry with the chosen key. No match returns null.

        Args:
            key: One English or Chinese name, alias or game key, e.g. Golden Battery, 金电池, 5.90.4, k8, pl21 or r102.
            version: Defaults to the current game version. Override with repentance or repentance_plus.
        """
        return lookup_item(database, key, version or ctx.deps.game_state.game_variant)

    def wiki_search(query: str, pageid: int | None = None) -> list[dict]:
        """Search Wiki text for up to five section excerpts with pageid and sectionid.

        Args:
            query: English phrase or short sentence, e.g. golden battery pickup damage.
            pageid: Optional page restriction. Omit to search the entire Wiki.
        """
        return search_wiki(database, query, pageid)

    def wiki_read(pageid: int, sectionid: int | None = None, offset: int = 0) -> dict:
        """Read Wiki text and ref. Long pages start with a section index.

        Args:
            pageid: Page ID from lookup or search, e.g. 5090.
            sectionid: Optional section number, e.g. 1 for Notes on page 5090. Omit for the whole page.
            offset: To continue, pass the previous next value unchanged. A null next means the end.
        """
        return read_wiki(database, pageid, sectionid, offset)

    return [Tool(wiki_lookup), Tool(wiki_search), Tool(wiki_read)]
