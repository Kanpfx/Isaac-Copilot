from collections.abc import Callable
from typing import Literal, NotRequired, TypedDict

from .models import (
    FloorMap,
    GameState,
    Health,
    Inventory,
    Pickup,
    PillItem,
    Room,
    Snapshot,
)

Section = Literal["summary", "player", "inventory", "enemies", "room", "map"]

HUD_HEALTH = {
    "red_hearts",
    "red_heart_containers",
    "soul_hearts",
    "black_hearts",
    "bone_hearts",
    "rotten_hearts",
    "red_hearts_including_rotten",
    "soul_and_black_hearts",
}
PICKUP_KINDS = {
    10: "heart",
    20: "coin",
    30: "key",
    40: "bomb",
    41: "throwable_bomb",
    42: "poop",
    50: "chest",
    51: "bomb_chest",
    52: "spiked_chest",
    53: "eternal_chest",
    54: "mimic_chest",
    55: "old_chest",
    56: "wooden_chest",
    57: "mega_chest",
    58: "haunted_chest",
    60: "golden_chest",
    69: "grab_bag",
    70: "pill",
    90: "battery",
    100: "collectible",
    300: "card_or_rune",
    340: "big_chest",
    350: "trinket",
    360: "red_chest",
}
ROOM_SHAPES = (
    "unknown",
    "1x1",
    "IH",
    "IV",
    "1x2",
    "IIV",
    "2x1",
    "IIH",
    "2x2",
    "LTL",
    "LTR",
    "LBL",
    "LBR",
)
PILL_COLOR_MASK = (1 << 11) - 1
GOLDEN_TRINKET_FLAG = 1 << 15
SPECIAL_COSTS: dict[int, dict[str, int | str]] = {
    -1: {"heart_containers": 1},
    -2: {"heart_containers": 2},
    -3: {"soul_hearts": 3},
    -4: {"heart_containers": 1, "soul_hearts": 2},
    -5: {"kind": "spikes"},
    -6: {"kind": "your_soul"},
    -7: {"soul_hearts": 1},
    -8: {"soul_hearts": 2},
    -9: {"heart_containers": 1, "soul_hearts": 1},
    -10: {"kind": "devil_sacrifice_spikes"},
    -1000: {"kind": "free"},
}


class SectionView(TypedDict):
    status: Literal["available", "partial", "unavailable"]
    data: NotRequired[dict[str, object]]
    reason: NotRequired[str]


def _known(**fields: object) -> dict[str, object]:
    return {field: value for field, value in fields.items() if value is not None}


def _health(health: Health, *, summary: bool) -> dict[str, object]:
    return health.model_dump(include=HUD_HEALTH if summary else None, exclude_none=True)


def _summary(snapshot: Snapshot) -> SectionView:
    run = snapshot.run
    player = snapshot.players[0]
    room = run.room
    hidden = "unknown" in (run.floor.curses or [])
    data = _known(
        character=player.character.name or str(player.character.id),
        floor=run.floor.name or run.floor.stage,
        mode=run.mode,
        curses=run.floor.curses,
        health=_health(player.health, summary=True)
        if player.health and not hidden
        else None,
        health_hidden=True if hidden else None,
        resources=player.resources.model_dump() if player.resources else None,
        room_type=room.type if room else None,
        cleared=room.is_clear if room else None,
        enemy_count=sum(group.count for group in room.enemies)
        if room and room.enemies is not None
        else None,
    )
    if run.stats:
        chances = _known(
            devil_estimate=run.stats.devil_room_chance,
            angel_estimate=run.stats.angel_room_chance,
            planetarium=run.stats.planetarium_chance,
        )
        if chances:
            data["room_chances_percent"] = chances
    return {"status": "available", "data": data}


def _player(snapshot: Snapshot) -> SectionView:
    player = snapshot.players[0]
    hidden = "unknown" in (snapshot.run.floor.curses or [])
    data = _known(
        health=_health(player.health, summary=False)
        if player.health and not hidden
        else None,
        health_hidden=True if hidden else None,
        resources=player.resources.model_dump() if player.resources else None,
        stats={
            key: round(value, 2)
            for key, value in player.stats.model_dump(exclude_none=True).items()
        }
        if player.stats
        else None,
    )
    if not data:
        return {"status": "unavailable", "reason": "not_collected"}
    if (
        hidden
        or player.health is None
        or player.stats is None
        or player.resources is None
    ):
        return {
            "status": "partial",
            "reason": "curse_of_unknown" if hidden else "not_collected",
            "data": data,
        }
    return {"status": "available", "data": data}


def _inventory_data(inventory: Inventory) -> dict[str, object]:
    active = [
        _known(
            slot=item.slot,
            key=f"c{item.id}",
            charge=item.charge,
            battery_charge=item.battery_charge,
            max_charge=item.max_charge,
            charge_type=item.charge_type,
        )
        for item in inventory.active_slots
    ]
    pocket = []
    for item in inventory.pocket_items:
        if isinstance(item, PillItem):
            pocket.append(
                _known(
                    slot=item.slot,
                    kind="pill",
                    color=item.id,
                    identified=item.identified,
                    giant=item.giant,
                    key=f"p{item.effect_id}"
                    if item.identified and item.effect_id is not None
                    else None,
                )
            )
        else:
            pocket.append(
                {
                    "slot": item.slot,
                    "kind": item.type or "card_or_rune",
                    "key": f"k{item.id}",
                }
            )
    data: dict[str, object] = {
        "active": active,
        "pocket": pocket,
        "trinkets": [
            _known(slot=item.slot, key=f"t{item.id}", golden=item.golden)
            for item in inventory.trinkets
        ],
    }
    if inventory.passive_collectibles is not None:
        data["passive"] = [
            {"key": f"c{item.id}", "count": item.count}
            for item in inventory.passive_collectibles
        ]
    elif inventory.all_collectibles is not None:
        data["collectibles"] = [
            {"key": f"c{item.id}", "count": item.count}
            for item in inventory.all_collectibles
        ]
    return data


def _inventory(snapshot: Snapshot) -> SectionView:
    if inventory := snapshot.players[0].inventory:
        data = _inventory_data(inventory)
        if inventory.passive_collectibles is None:
            return {
                "status": "partial",
                "reason": "passive_not_collected",
                "data": data,
            }
        return {"status": "available", "data": data}
    return {"status": "unavailable", "reason": "not_collected"}


def _enemies(snapshot: Snapshot) -> SectionView:
    room = snapshot.run.room
    if room is None or room.enemies is None:
        return {"status": "unavailable", "reason": "not_collected"}
    groups: dict[str, dict[str, int | str]] = {}
    total = bosses = champions = 0
    for enemy in room.enemies:
        key = f"{enemy.type}.{enemy.variant}.{enemy.subtype}"
        group = groups.setdefault(key, {"entity": key, "count": 0})
        group["count"] = int(group["count"]) + enemy.count
        total += enemy.count
        if enemy.is_boss:
            group["bosses"] = int(group.get("bosses", 0)) + enemy.count
            bosses += enemy.count
        if enemy.is_champion:
            group["champions"] = int(group.get("champions", 0)) + enemy.count
            champions += enemy.count
    return {
        "status": "available",
        "data": {
            "count": total,
            "bosses": bosses,
            "champions": champions,
            "groups": sorted(
                groups.values(),
                key=lambda group: (not group.get("bosses"), str(group["entity"])),
            ),
        },
    }


def _pickup(pickup: Pickup) -> dict[str, object]:
    kind = PICKUP_KINDS.get(pickup.variant, "other")
    hidden = pickup.variant == 100 and pickup.subtype is None
    key = None
    if pickup.subtype is not None and pickup.subtype > 0:
        if pickup.variant == 100:
            key = f"c{pickup.subtype}"
        elif pickup.variant == 300:
            key = f"k{pickup.subtype}"
        elif pickup.variant == 350:
            key = f"t{pickup.subtype & (GOLDEN_TRINKET_FLAG - 1)}"
    if kind == "pill" and pickup.pill_identified and pickup.pill_effect_id is not None:
        key = f"p{pickup.pill_effect_id}"
    cost = None
    if pickup.price > 0:
        cost = {"coins": pickup.price}
    elif pickup.price < 0:
        cost = SPECIAL_COSTS.get(pickup.price, {"kind": "unknown"})
    return _known(
        id=pickup.id,
        kind=kind,
        key=key,
        hidden=True if hidden else None,
        color=pickup.subtype & PILL_COLOR_MASK
        if kind == "pill" and pickup.subtype is not None
        else None,
        identified=pickup.pill_identified if kind == "pill" else None,
        giant=True
        if kind == "pill" and (pickup.subtype or 0) & ~PILL_COLOR_MASK
        else None,
        golden=True
        if kind == "trinket" and (pickup.subtype or 0) & GOLDEN_TRINKET_FLAG
        else None,
        subtype=pickup.subtype if key is None and kind != "pill" else None,
        position=pickup.position.model_dump() if pickup.position else None,
        cost=cost,
        option_group=pickup.option_group_id or None,
        variant=pickup.variant if kind == "other" else None,
    )


def _room(snapshot: Snapshot) -> SectionView:
    room = snapshot.run.room
    if room is None:
        return {"status": "unavailable", "reason": "not_collected"}
    # Door targets are masked again here so older or partial replies cannot expose a hidden map room.
    floor_map = _visible_map(snapshot)
    map_rooms = {entry.id for entry in floor_map.rooms} if floor_map else set()
    doors = None
    if room.doors is not None:
        doors = [
            _known(
                slot=door.slot,
                state=door.state,
                target_room=door.target_room if door.target_room in map_rooms else None,
            )
            for door in room.doors
        ]
    data = _known(
        type=room.type,
        cleared=room.is_clear,
        pickups=[_pickup(pickup) for pickup in room.pickups]
        if room.pickups is not None
        else None,
        doors=doors,
        tinted_rocks=[rock.model_dump() for rock in room.tinted_rocks]
        if room.tinted_rocks is not None
        else None,
        item_pool_type=snapshot.run.item_pool.pool_type
        if snapshot.run.item_pool
        else None,
    )
    if room.pickups is None or room.doors is None or room.tinted_rocks is None:
        return {"status": "partial", "reason": "not_collected", "data": data}
    return {"status": "available", "data": data}


def _visible_map(snapshot: Snapshot) -> FloorMap | None:
    return snapshot.run.map if "lost" not in (snapshot.run.floor.curses or []) else None


def _map(snapshot: Snapshot) -> SectionView:
    if floor_map := _visible_map(snapshot):
        return {
            "status": "available",
            "data": {
                "dimension": floor_map.dimension,
                "current_room": floor_map.current_room,
                "rooms": [
                    {
                        **entry.model_dump(exclude_none=True),
                        "shape": ROOM_SHAPES[entry.shape]
                        if entry.shape < len(ROOM_SHAPES)
                        else "unknown",
                    }
                    for entry in floor_map.rooms
                ],
                "connections": [edge.model_dump() for edge in floor_map.connections],
            },
        }
    reason = (
        "curse_of_lost"
        if "lost" in (snapshot.run.floor.curses or [])
        else snapshot.run.map_reason
    )
    return {"status": "unavailable", "reason": reason or "not_collected"}


SECTION_VIEWS: dict[Section, Callable[[Snapshot], SectionView]] = {
    "summary": _summary,
    "player": _player,
    "inventory": _inventory,
    "enemies": _enemies,
    "room": _room,
    "map": _map,
}


def _section_scope(section: Section, snapshot: Snapshot) -> tuple[object, ...] | None:
    floor = snapshot.run.floor
    floor_key = (floor.instance, floor.stage, floor.stage_type)
    room: Room | None = snapshot.run.room
    if section in ("room", "enemies") and room is not None:
        return (*floor_key, room.visit, room.id if room.id is not None else room.index)
    if section == "map" and (floor_map := _visible_map(snapshot)) is not None:
        return (*floor_key, floor_map.dimension)
    return None


_COLLECTION_KEYS: dict[tuple[Section, str], tuple[str, ...]] = {
    ("inventory", "active"): ("slot",),
    ("inventory", "pocket"): ("slot",),
    ("inventory", "trinkets"): ("slot",),
    ("inventory", "passive"): ("key",),
    ("inventory", "collectibles"): ("key",),
    ("enemies", "groups"): ("entity",),
    ("room", "pickups"): ("id",),
    ("room", "doors"): ("slot",),
    ("room", "tinted_rocks"): ("position.x", "position.y"),
    ("map", "rooms"): ("id",),
    ("map", "connections"): ("from_room", "to_room"),
}


def _record_key(record: dict, fields: tuple[str, ...]) -> str | None:
    values = []
    for field in fields:
        outer, _, inner = field.partition(".")
        value = (record.get(outer) or {}).get(inner) if inner else record.get(outer)
        if value is None:
            return None
        values.append(str(value))
    return ":".join(values)


def _index(records: list[dict], fields: tuple[str, ...]) -> dict[str, dict] | None:
    by_key = {}
    for record in records:
        key = _record_key(record, fields)
        if key is None or key in by_key:
            return None
        by_key[key] = record
    return by_key


def _diff_fields(old: dict, new: dict, changes: dict, path: str = "") -> None:
    for name in dict.fromkeys((*old, *new)):
        if name not in new:
            changes[f"{path}{name}"] = {"to": None}
        elif name not in old:
            changes[f"{path}{name}"] = {"to": new[name]}
        elif old[name] != new[name]:
            if isinstance(old[name], dict) and isinstance(new[name], dict):
                _diff_fields(old[name], new[name], changes, f"{path}{name}.")
            else:
                changes[f"{path}{name}"] = {"from": old[name], "to": new[name]}


def _section_delta(
    section: Section, baseline: Snapshot, snapshot: Snapshot
) -> dict[str, object]:
    old = SECTION_VIEWS[section](baseline)
    new = SECTION_VIEWS[section](snapshot)
    if old["status"] == "unavailable" or new["status"] == "unavailable":
        return {"reset": "availability_changed", **new} if old != new else {}
    if _section_scope(section, baseline) != _section_scope(section, snapshot):
        return {"reset": "floor_changed" if section == "map" else "room_changed", **new}

    previous, current = old["data"], new["data"]
    changed: dict = {}
    added: dict[str, list[dict]] = {}
    removed: dict[str, list[dict]] = {}
    for field in dict.fromkeys((*previous, *current)):
        before, after = previous.get(field), current.get(field)
        keys = _COLLECTION_KEYS.get((section, field))
        if before == after:
            continue
        if keys and isinstance(before, list) and isinstance(after, list):
            old_items, new_items = _index(before, keys), _index(after, keys)
            if old_items is not None and new_items is not None:
                missing = [
                    entry
                    for identity, entry in old_items.items()
                    if identity not in new_items
                ]
                if section == "map" and field == "rooms" and missing:
                    return {"reset": "visibility_changed", **new}
                if missing:
                    # A disappeared pickup may now be obscured. Report only its last visible position.
                    if section == "room" and field == "pickups":
                        missing = [
                            _known(
                                id=entry["id"],
                                kind=entry["kind"],
                                position=entry.get("position"),
                            )
                            for entry in missing
                        ]
                    removed[field] = missing
                extra = [
                    entry
                    for identity, entry in new_items.items()
                    if identity not in old_items
                ]
                if extra:
                    added[field] = extra
                for identity, entry in new_items.items():
                    if identity in old_items:
                        _diff_fields(
                            old_items[identity], entry, changed, f"{field}.{identity}."
                        )
                continue
        if keys:
            changed[field] = {"to": after}
        else:
            _diff_fields(
                {field: before} if field in previous else {},
                {field: after} if field in current else {},
                changed,
            )
    result = {}
    if old["status"] != new["status"] or old.get("reason") != new.get("reason"):
        result.update(_known(status=new["status"], reason=new.get("reason")))
    result.update(
        _known(changed=changed or None, added=added or None, removed=removed or None)
    )
    return result


def state_view(
    state: GameState,
    baseline: GameState | None,
    sections: tuple[Section, ...],
    *,
    delta: bool,
) -> dict[str, object]:
    result: dict[str, object] = {"status": state.status}
    if state.game_variant is not None:
        result["game_variant"] = state.game_variant
    snapshot = state.snapshot
    if state.status != "live" or snapshot is None:
        if state.reason is not None:
            result["reason"] = state.reason
        if state.status == "live":
            result["status"] = "unavailable"
        return result
    if state.observed_at is not None:
        result["observed_at"] = state.observed_at.isoformat()
    if state.seq is not None:
        result["snapshot_seq"] = state.seq
    if delta and baseline is not None and baseline.snapshot is not None:
        if (
            state.run_id is not None
            and state.run_id == baseline.run_id
            and state.bridge_session == baseline.bridge_session
            and state.game_variant == baseline.game_variant
        ):
            result["mode"] = "delta"
            if baseline.observed_at is not None:
                result["since"] = baseline.observed_at.isoformat()
            result["sections"] = {
                section: change
                for section in sections
                if (change := _section_delta(section, baseline.snapshot, snapshot))
            }
            return result
        result["reason"] = "game_changed"
    elif delta:
        result["reason"] = "no_baseline"
    result["mode"] = "full"
    result["sections"] = {
        section: SECTION_VIEWS[section](snapshot) for section in sections
    }
    return result
