from datetime import UTC, datetime

from issac_backend.game.mailbox import _validate_snapshot
from issac_backend.game.models import GameState, Snapshot
from issac_backend.game.views import state_view


def snapshot() -> Snapshot:
    return Snapshot.model_validate(
        {
            "run": {
                "game_variant": "repentance_plus",
                "mode": "hard",
                "seed": "NOT FOR MODEL",
                "floor": {"name": "Basement", "stage": 1, "instance": 2, "curses": []},
                "room": {
                    "id": 0,
                    "visit": 4,
                    "type": "treasure",
                    "is_clear": False,
                    "pickups": [
                        {
                            "id": 1,
                            "variant": 100,
                            "subtype": None,
                            "price": 0,
                            "option_group_id": 1,
                        },
                        {
                            "id": 2,
                            "variant": 100,
                            "subtype": 182,
                            "price": -4,
                            "option_group_id": 1,
                        },
                    ],
                    "doors": [{"slot": "right", "state": "open", "target_room": 1}],
                    "tinted_rocks": [{"kind": "tinted", "position": {"x": 2, "y": 3}}],
                    "enemies": [
                        {
                            "type": 10,
                            "variant": 0,
                            "subtype": 0,
                            "count": 2,
                            "is_boss": False,
                            "is_champion": False,
                        },
                        {
                            "type": 10,
                            "variant": 0,
                            "subtype": 0,
                            "count": 1,
                            "is_boss": False,
                            "is_champion": True,
                        },
                    ],
                },
                "map": {
                    "dimension": 0,
                    "current_room": 0,
                    "rooms": [
                        {
                            "id": 0,
                            "position": {"x": 6, "y": 6},
                            "shape": 1,
                            "visited": True,
                            "type": "treasure",
                            "cleared": False,
                        },
                        {
                            "id": 1,
                            "position": {"x": 7, "y": 6},
                            "shape": 1,
                            "visited": False,
                        },
                    ],
                    "connections": [{"from_room": 0, "to_room": 1}],
                },
            },
            "players": [
                {
                    "player_id": 0,
                    "character": {"id": 0, "name": "Isaac"},
                    "health": {
                        "red_hearts": 2.5,
                        "red_heart_containers": 3.0,
                        "soul_hearts": 0.0,
                        "black_hearts": 0.0,
                        "bone_hearts": 0,
                        "extra_lives": 0,
                    },
                    "resources": {"coins": 0, "keys": 2, "bombs": 1},
                    "stats": {
                        "damage": 3.5,
                        "tears_per_second": 2.73,
                        "movement_speed": 1.0,
                        "tear_range": 6.5,
                        "shot_speed": 1.0,
                        "luck": 0.0,
                    },
                    "inventory": {
                        "active_slots": [
                            {"slot": "primary", "id": 105, "charge": 4, "max_charge": 6}
                        ],
                        "pocket_items": [
                            {"slot": 0, "type": "pill", "id": 4, "identified": False}
                        ],
                        "trinkets": [{"slot": 0, "id": 1, "golden": True}],
                        "passive_collectibles": [
                            {"id": 3, "count": 1},
                            {"id": 4, "count": 2},
                        ],
                    },
                }
            ],
        }
    )


def live(value: Snapshot, *, seq: int = 1, session: str = "one") -> GameState:
    return GameState(
        status="live",
        snapshot=value,
        seq=seq,
        run_id="run",
        game_variant="repentance_plus",
        bridge_session=session,
        observed_at=datetime.now(UTC),
    )


def test_full_views_are_ordered_and_expose_only_selected_fields() -> None:
    state = live(snapshot())
    default = state_view(state, None, ("summary",), delta=False)
    assert list(default["sections"]) == ["summary"]
    assert default["mode"] == "full" and "seed" not in str(default)
    summary = default["sections"]["summary"]["data"]
    assert summary["mode"] == "hard" and summary["enemy_count"] == 3
    assert "extra_lives" not in summary["health"]
    result = state_view(
        state, None, ("inventory", "room", "map", "enemies"), delta=False
    )
    sections = result["sections"]
    assert list(sections) == ["inventory", "room", "map", "enemies"]
    inventory = sections["inventory"]["data"]
    assert list(inventory) == ["active", "pocket", "trinkets", "passive"]
    assert inventory["active"][0]["key"] == "c105"
    assert inventory["pocket"] == [
        {"slot": 0, "kind": "pill", "color": 4, "identified": False}
    ]
    room = sections["room"]["data"]
    assert room["pickups"][0] == {
        "id": 1,
        "kind": "collectible",
        "hidden": True,
        "option_group": 1,
    }
    assert room["pickups"][1]["cost"] == {"heart_containers": 1, "soul_hearts": 2}
    assert room["tinted_rocks"] == [{"position": {"x": 2, "y": 3}, "kind": "tinted"}]
    assert sections["enemies"]["data"] == {
        "count": 3,
        "bosses": 0,
        "champions": 1,
        "groups": [{"entity": "10.0.0", "count": 3, "champions": 1}],
    }
    assert "type" not in sections["map"]["data"]["rooms"][1]


def test_delta_uses_identity_and_only_returns_changes() -> None:
    previous = snapshot()
    current = previous.model_copy(deep=True)
    player = current.players[0]
    assert (
        player.inventory is not None
        and player.inventory.passive_collectibles is not None
    )
    player.inventory.passive_collectibles.reverse()
    assert (
        state_view(live(current), live(previous), ("inventory",), delta=True)[
            "sections"
        ]
        == {}
    )
    assert player.resources is not None and current.run.room is not None
    assert current.run.room.pickups is not None
    player.resources.keys = 1
    player.inventory.active_slots[0].charge = 6
    player.inventory.passive_collectibles[0].id = 182
    current.run.room.pickups.reverse()
    delta = state_view(
        live(current, seq=2),
        live(previous),
        ("player", "inventory", "room"),
        delta=True,
    )
    assert delta["mode"] == "delta" and "since" in delta
    assert delta["sections"] == {
        "player": {"changed": {"resources.keys": {"from": 2, "to": 1}}},
        "inventory": {
            "changed": {"active.primary.charge": {"from": 4, "to": 6}},
            "added": {"passive": [{"key": "c182", "count": 2}]},
            "removed": {"passive": [{"key": "c4", "count": 2}]},
        },
    }


def test_delta_resets_at_scope_boundaries_and_omits_hidden_values() -> None:
    previous = snapshot()
    current = previous.model_copy(deep=True)
    assert current.run.room is not None and current.run.room.pickups is not None
    current.run.room.pickups[1].subtype = None
    current.run.floor.curses = ["lost", "unknown", "blind"]
    baseline = live(previous)
    result = state_view(
        live(current, seq=2), baseline, ("room", "map", "player"), delta=True
    )
    assert result["sections"]["map"] == {
        "reset": "availability_changed",
        "status": "unavailable",
        "reason": "curse_of_lost",
    }
    assert result["sections"]["player"]["reason"] == "curse_of_unknown"
    assert result["sections"]["player"]["changed"]["health"] == {"to": None}
    assert result["sections"]["room"]["changed"]["pickups.2.key"] == {"to": None}
    assert "c182" not in str(result)
    full = state_view(live(current), None, ("map", "player", "room"), delta=True)
    assert full["mode"] == "full" and full["reason"] == "no_baseline"
    assert "health" not in full["sections"]["player"]["data"]
    assert "target_room" not in full["sections"]["room"]["data"]["doors"][0]

    moved = previous.model_copy(deep=True)
    assert moved.run.room is not None and moved.run.map is not None
    moved.run.room.visit = 5
    moved.run.map.dimension = 1
    delta = state_view(
        live(moved, seq=3), baseline, ("room", "map", "inventory"), delta=True
    )
    assert delta["sections"]["room"]["reset"] == "room_changed"
    assert delta["sections"]["map"]["reset"] == "floor_changed"
    assert "inventory" not in delta["sections"]
    changed_game = state_view(
        live(moved, session="reconnected"), baseline, ("room",), delta=True
    )
    assert changed_game["mode"] == "full" and changed_game["reason"] == "game_changed"
    stale = state_view(GameState(status="stale"), baseline, ("summary",), delta=True)
    assert stale == {"status": "stale"}


def test_malformed_optional_map_and_rocks_leave_other_sections_available() -> None:
    payload = snapshot().model_dump()
    payload["run"]["map"]["rooms"].pop()
    payload["run"]["room"]["tinted_rocks"] = [{"kind": "unknown"}]
    state = live(_validate_snapshot(payload))
    result = state_view(state, None, ("summary", "room", "map"), delta=False)
    assert result["status"] == "live"
    sections = result["sections"]
    assert sections["summary"]["status"] == "available"
    assert sections["map"] == {"status": "unavailable", "reason": "not_collected"}
    assert sections["room"]["status"] == "partial"
    assert "tinted_rocks" not in sections["room"]["data"]
    assert "target_room" not in sections["room"]["data"]["doors"][0]
    assert sections["room"]["data"]["pickups"][1]["key"] == "c182"
