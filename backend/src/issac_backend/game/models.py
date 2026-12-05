from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Count = Annotated[int, Field(ge=0)]
HeartCount = Annotated[float, Field(ge=0, multiple_of=0.5)]
Percent = Annotated[float, Field(ge=0, le=100)]
GameVariant = Literal["repentance", "repentance_plus"]
DEFAULT_GAME_VARIANT: GameVariant = "repentance"
GameMode = Annotated[
    str, Field(pattern=r"^(normal|hard|greed|greedier|challenge:[1-9][0-9]*)$")
]
MAILBOX_SNAPSHOT_SCHEMA = 3


class Enemy(BaseModel):
    model_config = ConfigDict(strict=True)
    type: int
    variant: int
    subtype: int
    count: Annotated[int, Field(gt=0)]
    is_boss: bool
    is_champion: bool


class GridPosition(BaseModel):
    model_config = ConfigDict(strict=True)
    x: Count
    y: Count


class Pickup(BaseModel):
    model_config = ConfigDict(strict=True)
    id: Count | None = None
    position: GridPosition | None = None
    variant: int
    subtype: int | None = None
    price: int
    option_group_id: int
    pill_identified: bool | None = None
    pill_effect_id: Count | None = None

    @model_validator(mode="after")
    def check_pill_visibility(self) -> Self:
        if self.pill_effect_id is not None and (
            self.variant != 70 or self.pill_identified is not True
        ):
            raise ValueError("An unidentified pickup cannot have a pill effect ID")
        return self


class Door(BaseModel):
    model_config = ConfigDict(strict=True)
    slot: Literal["left", "up", "right", "down", "left_2", "up_2", "right_2", "down_2"]
    state: Literal["open", "locked", "closed"]
    target_room: Count | None = None


class TintedRock(BaseModel):
    model_config = ConfigDict(strict=True)
    position: GridPosition
    kind: Literal["tinted", "super_tinted"]


class MapRoom(BaseModel):
    model_config = ConfigDict(strict=True)
    id: Count
    position: GridPosition
    shape: Count
    visited: bool
    type: str | None = None
    cleared: bool | None = None

    @model_validator(mode="after")
    def check_clear_visibility(self) -> Self:
        if not self.visited and self.cleared is not None:
            raise ValueError("Clear status is only known for a visited room")
        return self


class MapConnection(BaseModel):
    model_config = ConfigDict(strict=True)
    from_room: Count
    to_room: Count


class FloorMap(BaseModel):
    model_config = ConfigDict(strict=True)
    dimension: Annotated[int, Field(ge=0, le=2)]
    current_room: Count
    rooms: list[MapRoom]
    connections: list[MapConnection]

    @model_validator(mode="after")
    def check_known_rooms(self) -> Self:
        ids = {room.id for room in self.rooms}
        if len(ids) != len(self.rooms) or self.current_room not in ids:
            raise ValueError("Invalid map room identities")
        if any(
            edge.from_room not in ids or edge.to_room not in ids
            for edge in self.connections
        ):
            raise ValueError("Map links must reference known rooms")
        return self


class Room(BaseModel):
    model_config = ConfigDict(strict=True)
    type: str
    type_id: int | None = None
    index: int | None = None
    is_clear: bool | None = None
    enemies: list[Enemy] | None = None
    pickups: list[Pickup] | None = None
    id: Count | None = None
    visit: Count | None = None
    doors: list[Door] | None = None
    tinted_rocks: list[TintedRock] | None = None


class ItemPool(BaseModel):
    model_config = ConfigDict(strict=True)
    pool_type: Count


class Floor(BaseModel):
    model_config = ConfigDict(strict=True)
    name: str
    stage: int | None = None
    stage_type: int | None = None
    curses: list[str] | None = None
    instance: Count | None = None


class RunStats(BaseModel):
    model_config = ConfigDict(strict=True)
    devil_room_chance: Percent | None = None
    angel_room_chance: Percent | None = None
    planetarium_chance: Percent | None = None


class Run(BaseModel):
    model_config = ConfigDict(strict=True)
    game_variant: GameVariant | None = None
    mode: GameMode | None = None
    seed: str | None = None
    floor: Floor
    stats: RunStats | None = None
    room: Room | None = None
    item_pool: ItemPool | None = None
    map: FloorMap | None = None
    map_reason: (
        Literal["curse_of_lost", "outside_floor_map", "not_collected"] | None
    ) = None


class Character(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    name: str


class Health(BaseModel):
    model_config = ConfigDict(strict=True)
    red_hearts: HeartCount | None
    red_heart_containers: HeartCount
    soul_hearts: HeartCount | None
    black_hearts: HeartCount | None
    bone_hearts: Count
    golden_hearts: Count | None = None
    eternal_hearts: Count | None = None
    rotten_hearts: Count | None = None
    broken_hearts: Count | None = None
    extra_lives: Count | None = None
    red_hearts_including_rotten: HeartCount | None = None
    soul_and_black_hearts: HeartCount | None = None


class Resources(BaseModel):
    model_config = ConfigDict(strict=True)
    coins: Count
    keys: Count
    bombs: Count


class PlayerStats(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    damage: float
    tears_per_second: float | None
    movement_speed: float
    tear_range: float
    shot_speed: float
    luck: float


class Collectible(BaseModel):
    model_config = ConfigDict(strict=True)
    id: Count
    count: Annotated[int, Field(gt=0)]


class ActiveSlot(BaseModel):
    model_config = ConfigDict(strict=True)
    slot: Literal["primary", "secondary", "pocket", "pocket2"]
    id: Count
    charge: Count
    battery_charge: Count | None = None
    charge_type: Literal["normal", "timed", "special"] | None = None
    max_charge: Count | None = None


class Trinket(BaseModel):
    model_config = ConfigDict(strict=True)
    slot: Count
    id: Count
    golden: bool | None = None


class CardItem(BaseModel):
    model_config = ConfigDict(strict=True)
    slot: Count
    type: Literal["card", "rune"] | None = None
    id: Count


class PillItem(BaseModel):
    model_config = ConfigDict(strict=True)
    slot: Count
    type: Literal["pill"]
    id: Count
    identified: bool | None = None
    effect_id: Count | None = None
    giant: bool | None = None

    @model_validator(mode="after")
    def check_effect_visibility(self) -> Self:
        if self.effect_id is not None and self.identified is not True:
            raise ValueError("An unidentified pill cannot have an effect ID")
        return self


PocketItem = CardItem | PillItem


class Inventory(BaseModel):
    model_config = ConfigDict(strict=True)
    active_slots: list[ActiveSlot]
    pocket_items: list[PocketItem]
    trinkets: list[Trinket]
    passive_collectibles: list[Collectible] | None
    all_collectibles: list[Collectible] | None = None


class Player(BaseModel):
    model_config = ConfigDict(strict=True)
    player_id: Count
    character: Character
    health: Health | None = None
    resources: Resources | None = None
    stats: PlayerStats | None = None
    inventory: Inventory | None = None


class Snapshot(BaseModel):
    model_config = ConfigDict(strict=True)
    run: Run
    players: Annotated[list[Player], Field(min_length=1)]


class GameState(BaseModel):
    status: Literal["waiting", "live", "stale", "unavailable"]
    bridge_session: str | None = Field(default=None, exclude=True)
    reason: Literal["unbound_thread", "different_game_run"] | None = Field(
        default=None, exclude=True
    )
    snapshot: Snapshot | None = None
    game_run_id: str | None = None
    run_id: str | None = None
    seq: int | None = None
    observed_at: datetime | None = None
    game_variant: GameVariant | None = None
