from ..game.models import GameVariant

REPENTANCE_DLC = 8
REPENTANCE_PLUS_DLC = 16
SHARED_DLC = REPENTANCE_DLC | REPENTANCE_PLUS_DLC

DLC_BY_GAME: dict[GameVariant, int] = {
    "repentance": REPENTANCE_DLC,
    "repentance_plus": REPENTANCE_PLUS_DLC,
}
DLC_LABELS = {REPENTANCE_DLC: "Repentance", REPENTANCE_PLUS_DLC: "Repentance+"}
DLC_MASKS = (*DLC_BY_GAME.values(), SHARED_DLC)
