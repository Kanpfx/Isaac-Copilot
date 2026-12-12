import json
import sqlite3
from collections.abc import AsyncGenerator
from hashlib import sha256
from pathlib import Path

import pytest
from data.scripts.build import build_knowledge
from data.scripts.catalog import CARGO_FIELDS
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from issac_backend.chat.runs import _reply_sources
from issac_backend.game.mailbox import GameMailbox
from issac_backend.game.models import GameState, GameVariant
from issac_backend.knowledge.database import knowledge_status
from issac_backend.knowledge.query import WIKI_READ_LIMIT, lookup_item, read_wiki
from issac_backend.knowledge.search import search_wiki
from issac_backend.main import create_app

LONG_SECTION = "## Notes\n\n" + "\n".join(
    f"- Apple note {index}." for index in range(450)
)


@pytest.fixture(scope="module")
def wiki_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    source = tmp_path_factory.mktemp("wiki-exports")
    cargo = source / "cargo"
    articles = source / "XML"
    cargo.mkdir()
    articles.mkdir()
    by_table = {
        "collectible": [
            {
                "_pageID": 10,
                "id": 1,
                "alias": "Red Apple",
                "dlc": 24,
                "description": "Duplicate icon text",
                "is activated": 0,
                "quality": {"8": 2, "16": 3},
                "devil price": {"16": 0},
            },
            {"_pageID": 11, "id": 301, "alias": "Cancer", "dlc": 24},
        ],
        "trinket": [{"_pageID": 12, "id": 39, "alias": "Cancer", "dlc": 24}],
        "pool": [
            {
                "_pageID": 13,
                "alias": "Angel Room",
                "dlc": 24,
                "is greed": 0,
                "collectible": {"24": ["Red Apple"], "16": ["Cancer"]},
                "weight": {"24": [1], "16": [0.5]},
            }
        ],
        "bug": [
            {"_pageID": 10, "dlc": 16, "description": "Apple bug on entering the room."}
        ],
    }
    for table in (*CARGO_FIELDS, "bug", "bob_combination", "bov_combination"):
        (cargo / f"{table}.json").write_text(
            json.dumps(by_table.get(table, [])), encoding="utf-8"
        )
    (source / "item_aliases.jsonl").write_text(
        json.dumps(
            {
                "key": "c1",
                "name_zh": "红色苹果",
                "name_en": "Red Apple",
                "category": "collectible",
                "pageid": 10,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    def page(
        pid: int, title: str, sections: list[tuple[str, str]], kind: str = "article"
    ) -> dict:
        return {
            "pageid": pid,
            "title": title,
            "page_type": kind,
            "sections": [
                {"sectionid": index, "title": heading, "markdown": markdown}
                for index, (heading, markdown) in enumerate(sections)
            ],
        }

    pages = [
        page(
            10,
            "Red Apple",
            [
                (
                    "Red Apple",
                    "- **Game ID:** 1\n- **Description:** Increases [damage](Damage).",
                ),
                (
                    "Effects",
                    (
                        "The apple adds [1 Damage](Damage) after entering a "
                        "[Devil Room](https://bindingofisaacrebirth.wiki.gg/wiki/Devil_Room#Effects). "
                        "[Source](https://example.org/details)"
                    ),
                ),
                ("Notes", LONG_SECTION),
            ],
        ),
        page(11, "Cancer", [("Cancer", "Cancer item.")]),
        page(12, "Cancer (Trinket)", [("Cancer (Trinket)", "Cancer trinket.")]),
        page(
            13,
            "Angel Room (Item Pool)",
            [("Angel Room (Item Pool)", "The ordinary pool.")],
        ),
        page(14, "Angel Room", [("Angel Room", "Room mechanics.")]),
        page(
            15,
            "Pills",
            [
                ("Pills", "Pill mechanics."),
                (
                    "Pill Effects.table1",
                    '| 0 | <a id="Bad_Gas"></a>Bad Gas | + | 0 | Farts. | Larger fart. |',
                ),
            ],
        ),
        page(
            16,
            "Category:Apple",
            [("Navigation", "apple devil room damage")],
            "category",
        ),
    ]
    batch = json.dumps(pages).encode()
    (articles / "fixture.json").write_bytes(batch)
    (articles / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 4,
                "pages": len(pages),
                "exports": [
                    {
                        "json": "fixture.json",
                        "pages_in_json": len(pages),
                        "sha256": sha256(batch).hexdigest(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return source


@pytest.fixture(scope="module")
def knowledge_db(wiki_source: Path) -> Path:
    output = wiki_source / "knowledge.db"
    aliases = wiki_source / "item_aliases.jsonl"
    original = aliases.read_bytes()
    assert build_knowledge(wiki_source, output) == 7
    assert aliases.read_bytes() == original
    return output


def test_exact_lookup_and_disambiguation(knowledge_db: Path) -> None:
    assert knowledge_status(knowledge_db) == "ready"
    result = lookup_item(knowledge_db, "红色苹果", "repentance_plus")
    assert result == {
        "_pageid": 10,
        "sections": [
            {"sectionid": 0, "title": "Red Apple"},
            {"sectionid": 1, "title": "Effects"},
            {"sectionid": 2, "title": "Notes"},
            {"sectionid": 3, "title": "Bugs"},
        ],
        "name": "Red Apple",
        "key": "c1",
        "fields": "collectible",
        "ref": "/wiki/Red_Apple",
        "dlc": 24,
        "description": "Increases [damage](/wiki/Damage).",
        "quality": 3,
        "is_activated": False,
        "devil_price": 0,
    }
    assert lookup_item(knowledge_db, " C1 ")["quality"] == 2
    assert "devil_price" not in lookup_item(knowledge_db, "c1")
    candidates = lookup_item(knowledge_db, "cancer")["candidates"]
    assert [(row["key"], row["_pageid"]) for row in candidates] == [
        ("c301", 11),
        ("t39", 12),
    ]
    for candidate in lookup_item(knowledge_db, "Angel Room")["candidates"]:
        assert (
            lookup_item(knowledge_db, candidate["key"])["_pageid"]
            == candidate["_pageid"]
        )
    assert lookup_item(knowledge_db, "Angel Room (Item Pool)")["member_count"] == 1
    assert (
        lookup_item(knowledge_db, "Angel Room (Item Pool)", "repentance_plus")[
            "member_count"
        ]
        == 2
    )
    assert lookup_item(knowledge_db, "p0")["sectionid"] == 1
    assert lookup_item(knowledge_db, "no match") is None


def test_bm25_and_pagination(knowledge_db: Path) -> None:
    hits = search_wiki(knowledge_db, "devil room damage")
    assert hits[0]["_pageid"] == 10
    assert all(hit["_pageid"] != 16 for hit in hits)
    hit = search_wiki(knowledge_db, 'devil room "damage"', pageid=10)[0]
    assert (hit["_pageid"], hit["sectionid"]) == (10, 1)
    assert hit["ref"] == "/wiki/Red_Apple"
    assert "/wiki/" not in hit["snippet"]
    found = read_wiki(knowledge_db, hit["_pageid"], hit["sectionid"])
    assert found == {
        "markdown": "The apple adds [1 Damage](/wiki/Damage) after entering a "
        "[Devil Room](/wiki/Devil_Room#Effects). Source",
        "next_offset": None,
        "title": "Red Apple",
        "ref": "/wiki/Red_Apple",
    }
    assert search_wiki(knowledge_db, "apple", pageid=12) == []
    assert read_wiki(knowledge_db, 12, 1) == {"error": "section_not_found"}
    assert read_wiki(knowledge_db, 999, 0) == {"error": "page_not_found"}
    assert "Repentance+" in read_wiki(knowledge_db, 10, 3)["markdown"]
    assert "Cancer (weight 0.5)" in read_wiki(knowledge_db, 13, 1)["markdown"]

    chunks = []
    offset = 0
    while offset is not None:
        read = read_wiki(knowledge_db, 10, 2, offset)
        assert 0 < len(read["markdown"]) <= WIKI_READ_LIMIT
        chunks.append(read["markdown"])
        offset = read["next_offset"]
    assert "".join(chunks) == LONG_SECTION
    assert len(chunks) > 1


def test_old_knowledge_version_is_rejected(tmp_path: Path) -> None:
    db = tmp_path / "knowledge.db"
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA user_version = 2")
    assert knowledge_status(db) == "unsupported"


def test_wiki_sources_include_used_links_and_deduplicate(knowledge_db: Path) -> None:
    lookup = lookup_item(knowledge_db, "c1")
    read = read_wiki(knowledge_db, 10, 1)
    hits = search_wiki(knowledge_db, "cancer")
    messages = [
        ModelRequest(
            parts=[
                ToolReturnPart(tool_name="wiki_lookup", content=lookup),
                ToolReturnPart(tool_name="wiki_read", content=read),
                ToolReturnPart(tool_name="wiki_search", content=hits),
            ]
        )
    ]
    answer = (
        "[Wiki](/wiki/Red_Apple) [恶魔房](/wiki/Devil_Room#Effects) "
        "[Cancer](/wiki/Cancer) [未查阅](/wiki/Unrelated)"
    )
    sources = _reply_sources(messages, answer)
    assert [source.model_dump(mode="json") for source in sources] == [
        {"title": "Red Apple", "url": "/wiki/Red_Apple"},
        {"title": "Devil Room", "url": "/wiki/Devil_Room#Effects"},
        {"title": "Cancer", "url": "/wiki/Cancer"},
    ]


@pytest.mark.parametrize(
    ("explicit_version", "expected_quality"), [(None, 3), ("repentance", 2)]
)
def test_wiki_tool_uses_turn_version_unless_explicit(
    knowledge_db: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    explicit_version: GameVariant | None,
    expected_quality: int,
) -> None:
    bridge = GameState(status="live", game_variant="repentance_plus")

    async def ping(_mailbox: GameMailbox) -> GameState:
        return bridge

    monkeypatch.setattr(GameMailbox, "state", lambda _mailbox: bridge)
    monkeypatch.setattr(GameMailbox, "ping", ping)

    async def model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncGenerator[str | dict[int, DeltaToolCall], None]:
        assert "当前游戏版本：忏悔+" in (info.instructions or "").splitlines()
        result = next(
            (
                part.content
                for part in messages[-1].parts
                if isinstance(part, ToolReturnPart)
            ),
            None,
        )
        if result is None:
            args = {"key": "红色苹果"}
            if explicit_version is not None:
                args["version"] = explicit_version
            yield {0: DeltaToolCall(name="wiki_lookup", json_args=json.dumps(args))}
            return
        assert result["key"] == "c1"
        assert result["quality"] == expected_quality
        yield "Wiki checked. [Wiki](/wiki/Red_Apple)"

    app = create_app(
        data_dir=tmp_path / "user-data",
        game_bridge=tmp_path / "game" / "data" / "isaac-agent-bridge",
        game_variant="repentance",
        model=FunctionModel(stream_function=model),
        knowledge_db=knowledge_db,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/agent/runs",
            json={"thread_id": "wiki", "run_id": "first", "message": "红色苹果？"},
        )
        assert response.status_code == 200
        assert '"type":"finish"' in response.text
        reply = client.get("/api/agent/runs/first").json()["reply"]
        assert "[Wiki](/wiki/Red_Apple)" in reply["text"]
        assert reply["sources"] == [{"title": "Red Apple", "url": "/wiki/Red_Apple"}]
