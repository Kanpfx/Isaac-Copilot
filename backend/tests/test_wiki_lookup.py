import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
from pydantic_ai.messages import ModelMessage, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from issac_backend.game.mailbox import GameMailbox
from issac_backend.game.models import GameState, GameVariant
from issac_backend.knowledge.database import knowledge_status
from issac_backend.knowledge.offline.build import build_knowledge
from issac_backend.knowledge.query import (
    WIKI_READ_LIMIT,
    lookup_item,
    read_wiki,
    search_wiki,
)
from issac_backend.main import create_app


@pytest.fixture(scope="module")
def knowledge_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("knowledge")

    def write_tabx(name: str, fields: str, rows: list[list]) -> None:
        table = {
            "schema": {"fields": [{"name": f} for f in fields.split()]},
            "data": rows,
        }
        (tmp_path / name).write_text(json.dumps(table), encoding="utf-8")

    write_tabx(
        "Data_Item.tabx",
        "page id namezh nameen effect quality QualityRepp charge subtype",
        [
            [
                "c1",
                1,
                "测试苹果",
                "Test Apple",
                "用于测试。",
                2,
                3,
                "maxcharges=6",
                "主动道具",
            ],
            ["t1", 1, "测试果核", "Test Seed", "用于测试。", 0, 0, None, None],
            [
                "p0",
                0,
                "测试胶囊",
                "Test Pill",
                "用于测试。",
                -1,
                -1,
                "maxcharges=0",
                None,
            ],
            [
                "p0",
                0,
                "测试胶囊",
                "Test Pill",
                "用于测试。",
                -1,
                -1,
                "maxcharges=1",
                None,
            ],
        ],
    )
    write_tabx(
        "Data_ItemKeywords.tabx",
        "page name_alias PinyinIndex",
        [["c1", "红色苹果;果实", "ceshipingguo"], ["t1", "果实", "ceshiguohe"]],
    )
    output = tmp_path / "knowledge.db"
    assert build_knowledge(tmp_path, output) == 3
    return output


def test_exact_lookup_and_candidates(knowledge_db: Path) -> None:
    assert knowledge_status(knowledge_db) == "ready"
    for key in (
        "C01",
        "测试苹果",
        "ＴＥＳＴ Apple",
        "Test-Apple",
        "红色苹果",
        "cèshì píngguǒ",
    ):
        result = lookup_item(knowledge_db, key, "repentance_plus")
        assert result["status"] == "found"
        assert "match" not in result
        assert result["entity"]["key"] == "c1"
        assert result["entity"]["quality"] == 3
        assert result["entity"]["charge"] == {"type": "bars", "max_charge": 6}
        assert result["entity"]["game_variant"] == "repentance_plus"
        assert "variants" not in result["entity"]

    default = lookup_item(knowledge_db, "c1")["entity"]
    assert default["game_variant"] == "repentance"
    assert default["quality"] == 2
    assert lookup_item(knowledge_db, "c1", None)["entity"] == default
    for key in ("1", "果实"):
        result = lookup_item(knowledge_db, key)
        assert result["status"] == "ambiguous"
        assert [item["key"] for item in result["candidates"]] == ["c1", "t1"]
    assert lookup_item(knowledge_db, "红色平果")["status"] == "suggestions"
    assert lookup_item(knowledge_db, "c11")["status"] == "not_found"
    assert lookup_item(knowledge_db, "p0")["entity"]["key"] == "p0"
    assert (
        lookup_item(knowledge_db.with_name("missing.db"), "c1")["status"]
        == "unavailable"
    )


def test_clean_wiki_search_and_read(tmp_path: Path) -> None:
    artifacts: dict[str, int] = {}

    def write_records(path: str, *rows: dict) -> None:
        target = tmp_path / path
        target.parent.mkdir(exist_ok=True)
        target.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        artifacts[path] = len(rows)

    write_records(
        "tables/Data_Item.jsonl",
        {
            "page": "c1",
            "id": 1,
            "namezh": "测试苹果",
            "nameen": "Test Apple",
            "effect": "用于测试。",
        },
    )
    write_records(
        "tables/Data_ItemKeywords.jsonl",
        {"page": "c1", "name_alias": "试验果"},
        {"page": "C1#例外", "name_alias": "特殊规则"},
    )
    write_records("tables/Data_Itempool_rep.jsonl", {"name": "treasure", "id": 1})
    write_records("tables/Data_Itempool_repp.jsonl", {"name": "boss", "id": 1})
    source_url = "https://isaac.huijiwiki.com/wiki/C1"
    versioned_line = (
        "（忏悔+版本特性）"
        + "详细计算过程，" * 45
        + "补货机出现率为88.46%；（忏悔版本特性）补货机出现率为88%。"
        + "其他参数说明，" * 45
    )
    markdown = (
        "简介。\n\n## 道具联动\n\n能够触发护盾充能。\n\n### 例外\n\n"
        "每日挑战中无效[^1]。\n\n## 详细数据\n\n"
        + ("普通记录。\n\n" * 550)
        + "overlapmarker。\n\n"
        + ("普通记录。\n\n" * 130)
        + f"特殊触发阈值。\n\n{versioned_line}\n\n[^1]: 仅在本测试的指定版本生效。"
    )
    write_records(
        "wiki/pages.jsonl",
        {
            "page_id": 101,
            "title": "C1",
            "display_title": "测试苹果",
            "entity_keys": ["c1"],
            "revision_id": 1234,
            "revision_timestamp": "2026-01-01T00:00:00Z",
            "source_url": source_url,
            "markdown": markdown,
        },
        {
            "page_id": 102,
            "title": "长导言",
            "revision_id": 1235,
            "revision_timestamp": "2026-01-01T00:00:00Z",
            "source_url": "https://isaac.huijiwiki.com/wiki/p/102",
            "markdown": ("导言说明。\n\n" * 680) + "最后的导言内容。",
        },
    )
    database = tmp_path / "knowledge.db"
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"artifacts": artifacts}), encoding="utf-8")
    (tmp_path / "wiki" / "obsolete.jsonl").write_text("obsolete", encoding="utf-8")
    assert build_knowledge(tmp_path, database) == 1

    entity = lookup_item(database, "试验果", "repentance_plus")["entity"]
    assert (entity["page_id"], entity["source_url"]) == (101, source_url)
    assert entity["pools"] == ["boss"]
    assert entity["game_variant"] == "repentance_plus"
    assert not {"game_id", "revision_id", "introduced_in", "variants"}.intersection(
        entity
    )
    default = lookup_item(database, "C1")["entity"]
    assert default["game_variant"] == "repentance"
    assert default["pools"] == ["treasure"]

    version_hit = search_wiki(database, "补货机出现率", 101)["results"][0]
    assert "（忏悔+版本特性）…" in version_hit["excerpt"]
    assert "88.46%；（忏悔版本特性）补货机出现率为88%" in version_hit["excerpt"]
    version_section = read_wiki(database, 101, version_hit["section_id"])
    assert versioned_line in version_section["markdown"]

    overview = read_wiki(database, 101)
    assert overview["markdown"] == "简介。"
    assert [section["section_title"] for section in overview["sections"]] == [
        "道具联动",
        "详细数据",
    ]
    hit = search_wiki(database, "试验果 护盾充能", 101)["results"][0]
    assert hit["section_title"] == "道具联动"
    assert hit["source_url"] == source_url
    assert "护盾充能" in hit["excerpt"]
    assert "revision_id" not in hit and "revision_timestamp" not in hit
    section = read_wiki(database, hit["page_id"], hit["section_id"])
    assert "### 例外\n\n每日挑战中无效[^1]。" in section["markdown"]
    child = search_wiki(database, "特殊规则")["results"][0]
    assert child["section_title"] == "道具联动 › 例外"
    leaf = read_wiki(database, child["page_id"], child["section_id"])
    assert leaf["markdown"].startswith("### 例外")
    assert "[^1]: 仅在本测试的指定版本生效。" in leaf["markdown"]
    assert "护盾充能" not in leaf["markdown"]
    assert section["source_url"] == source_url
    assert not {"revision_id", "revision_timestamp", "level", "part"}.intersection(
        section
    )

    details = read_wiki(database, 101, overview["sections"][1]["section_id"])
    parts = [details["markdown"]]
    while "next_section_id" in details:
        details = read_wiki(database, 101, details["next_section_id"])
        parts.append(details["markdown"])
    assert len(parts) > 1 and all(len(part) <= WIKI_READ_LIMIT for part in parts)
    assert sum("overlapmarker" in part for part in parts) == 1
    marker_hits = search_wiki(database, "overlapmarker", 101)["results"]
    assert len(marker_hits) == 1 and "overlapmarker" in marker_hits[0]["excerpt"]
    assert "特殊触发阈值" in parts[-1]

    lead = read_wiki(database, 102)
    assert "sections" not in lead
    while "next_section_id" in lead:
        lead = read_wiki(database, 102, lead["next_section_id"])
    assert "最后的导言内容" in lead["markdown"]
    assert search_wiki(database, "护盾充能", 999)["status"] == "not_found"
    assert search_wiki(database, "特殊规则", 102)["status"] == "not_found"
    assert read_wiki(database, 101, 999)["status"] == "not_found"
    assert (
        search_wiki(database.with_name("missing.db"), "护盾")["status"] == "unavailable"
    )
    published = database.read_bytes()
    artifacts["wiki/pages.jsonl"] += 1
    report.write_text(json.dumps({"artifacts": artifacts}), encoding="utf-8")
    with pytest.raises(ValueError, match="Expected 3 records"):
        build_knowledge(tmp_path, database)
    assert database.read_bytes() == published


@pytest.mark.parametrize(
    ("directory_variant", "bridge", "expected_variant", "version_label"),
    [
        (
            "repentance_plus",
            GameState(status="waiting"),
            "repentance_plus",
            "忏悔+",
        ),
        (
            "repentance",
            GameState(status="live", game_variant="repentance_plus"),
            "repentance_plus",
            "忏悔+",
        ),
        (
            "repentance_plus",
            GameState(status="live", game_variant="repentance"),
            "repentance",
            "忏悔",
        ),
        (
            None,
            GameState(status="stale", game_variant="repentance_plus"),
            "repentance",
            "忏悔（默认）",
        ),
    ],
)
def test_wiki_lookup_uses_the_version_in_the_turn_prompt(
    knowledge_db: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    directory_variant: GameVariant | None,
    bridge: GameState,
    expected_variant: GameVariant,
    version_label: str,
) -> None:
    async def ping(_mailbox: GameMailbox) -> GameState:
        return bridge

    monkeypatch.setattr(GameMailbox, "state", lambda _mailbox: bridge)
    monkeypatch.setattr(GameMailbox, "ping", ping)

    async def model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncGenerator[str | dict[int, DeltaToolCall], None]:
        instructions = info.instructions or ""
        assert f"当前游戏版本：{version_label}" in instructions.splitlines()
        result = next(
            (
                part.content
                for part in messages[-1].parts
                if isinstance(part, ToolReturnPart)
            ),
            None,
        )
        if result is None:
            yield {0: DeltaToolCall(name="wiki_lookup", json_args='{"key":"红色苹果"}')}
            return
        assert result["status"] == "found"
        assert result["entity"]["key"] == "c1"
        assert result["entity"]["game_variant"] == expected_variant
        assert result["entity"]["quality"] == (
            3 if expected_variant == "repentance_plus" else 2
        )
        yield "Wiki checked."

    async def check_chat() -> None:
        game_bridge = tmp_path / "game" / "data" / "isaac-agent-bridge"
        app = create_app(
            data_dir=tmp_path / "user-data",
            game_bridge=game_bridge,
            game_variant=directory_variant,
            model=FunctionModel(stream_function=model),
            knowledge_db=knowledge_db,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/agent/runs",
                json={
                    "thread_id": "wiki",
                    "run_id": "first",
                    "message": "红色苹果？",
                },
            )
            history = await client.get("/api/threads/wiki")
        assert response.status_code == 200
        assert '"type":"finish"' in response.text
        assert "Wiki checked." in response.text
        assert history.status_code == 200
        assert history.json()["messages"][-1]["sources"] == [
            {
                "title": "测试苹果",
                "url": "https://isaac.huijiwiki.com/wiki/Data:Item.tabx",
            }
        ]

    asyncio.run(check_chat())
