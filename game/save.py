"""Persistence: data directory, settings, and the save-game file.

The data directory can be redirected with ``BLACKSITE_DATA_DIR`` (tests and CI
use this so they never touch a real save).
"""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config
from game.enemies import AIState, Enemy, EnemyManager, EnemyType
from game.interact import InteractableManager
from game.player import Player
from game.util import finite_float
from game.weapons import WeaponState
from level.map import LevelTrigger

logger = logging.getLogger(__name__)

SAVE_VERSION = 1

_DATA_DIR_CACHE: dict[str, Path] = {}


def resolve_data_dir() -> Path:
    """Resolve (and create) the data directory once; cached per env override."""
    override = os.environ.get("BLACKSITE_DATA_DIR", "")
    cached = _DATA_DIR_CACHE.get(override)
    if cached is not None:
        return cached
    if override:
        base = Path(override).expanduser()
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "blacksite-echo"
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home())) / "blacksite-echo"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "blacksite-echo"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning("Cannot create data dir %s: %s", base, e)
    _DATA_DIR_CACHE[override] = base
    return base


def save_path() -> Path:
    """Cross-platform save location (honours BLACKSITE_DATA_DIR)."""
    return resolve_data_dir() / "save.json"


def settings_path() -> Path:
    return save_path().with_name("settings.json")


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp.replace(path)


def has_save() -> bool:
    return save_path().is_file()


def delete_save() -> None:
    """Remove the save file (e.g. after a successful extraction)."""
    try:
        save_path().unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Could not delete save: %s", e)


# ── Settings persistence ───────────────────────────────────

@dataclass
class Settings:
    mouse_sens: float = float(config.PLAYER_MOUSE_SENS)
    master_vol: float = float(config.MASTER_VOLUME)
    sfx_vol: float = float(config.SFX_VOLUME)
    music_vol: float = float(config.MUSIC_VOLUME)
    fullscreen: bool = bool(config.FULLSCREEN)

    def clamp(self) -> None:
        self.mouse_sens = max(0.05, min(1.0, finite_float(self.mouse_sens, config.PLAYER_MOUSE_SENS)))
        self.master_vol = max(0.0, min(1.0, finite_float(self.master_vol, config.MASTER_VOLUME)))
        self.sfx_vol = max(0.0, min(1.0, finite_float(self.sfx_vol, config.SFX_VOLUME)))
        self.music_vol = max(0.0, min(1.0, finite_float(self.music_vol, config.MUSIC_VOLUME)))
        self.fullscreen = bool(self.fullscreen)

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        try:
            data = json.loads(settings_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for name in ("mouse_sens", "master_vol", "sfx_vol", "music_vol", "fullscreen"):
                    if name in data:
                        setattr(settings, name, data[name])
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
        settings.clamp()
        return settings

    def save(self) -> None:
        try:
            write_json_atomic(settings_path(), {
                "mouse_sens": self.mouse_sens,
                "master_vol": self.master_vol,
                "sfx_vol": self.sfx_vol,
                "music_vol": self.music_vol,
                "fullscreen": self.fullscreen,
            })
        except OSError as e:
            logger.warning("Settings save failed: %s", e)


# ── Save / load ────────────────────────────────────────────

def save_game(
    player: Player,
    weapons: WeaponState,
    enemies: EnemyManager,
    interactables: InteractableManager,
    triggers_fired: set[int],
    stats: dict[str, Any],
    level_name: str,
) -> None:
    payload = {
        "version": SAVE_VERSION,
        "level_name": level_name,
        "player": player.to_dict(),
        "weapons": weapons.to_dict(),
        "enemies": [
            {"etype": e.etype.name, "x": e.x, "y": e.y,
             "health": e.health, "state": e.state.name}
            for e in enemies.all_enemies
        ],
        "interactables": interactables.serialize_state(),
        "triggers_fired": sorted(triggers_fired),
        "stats": dict(stats),
        "saved_at": time.time(),
    }
    try:
        write_json_atomic(save_path(), payload)
        logger.info("Wrote %s", save_path())
    except OSError as e:
        logger.error("Save failed: %s", e)


def load_save() -> dict[str, Any] | None:
    if not has_save():
        return None
    try:
        data = json.loads(save_path().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.error("Load failed: %s", e)
        return None
    if not isinstance(data, dict):
        logger.error("Load failed: top-level value is not an object")
        return None
    if data.get("version") != SAVE_VERSION:
        logger.error("Unsupported save version: %r", data.get("version"))
        return None
    for key in ("player", "weapons"):
        if not isinstance(data.get(key), dict):
            data.pop(key, None)  # treat as missing
    return data


def apply_save(
    save: dict[str, Any],
    player: Player,
    weapons: WeaponState,
    enemies: EnemyManager,
    triggers: list[LevelTrigger],
    interactables: InteractableManager | None = None,
    world_map: list[list[int]] | None = None,
) -> tuple[set[int], dict[str, Any]]:
    """Apply a loaded save to freshly built session objects.

    Returns ``(triggers_fired, stats)``. Every field is validated so a corrupt
    or hand-edited save degrades to defaults instead of crashing.
    """
    if interactables is not None and world_map is not None:
        saved_objects = save.get("interactables", {})
        if isinstance(saved_objects, dict):
            interactables.apply_state(saved_objects, world_map)

    p = save.get("player")
    player.from_dict(p if isinstance(p, dict) else {}, world_map)
    w = save.get("weapons")
    weapons.from_dict(w if isinstance(w, dict) else {})

    saved_enemies = save.get("enemies", [])
    if isinstance(saved_enemies, list):
        _apply_enemies(saved_enemies, enemies)
    else:
        # Compatibility with the original save format.
        for index in save.get("enemies_dead", []):
            if isinstance(index, int) and 0 <= index < len(enemies.all_enemies):
                enemies.all_enemies[index].state = AIState.DEAD
                enemies.all_enemies[index].health = 0.0

    raw_triggers = save.get("triggers_fired", [])
    triggers_fired: set[int] = set()
    if isinstance(raw_triggers, list):
        for value in raw_triggers:
            try:
                index = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(triggers):
                triggers_fired.add(index)
    for i, tr in enumerate(triggers):
        if i in triggers_fired:
            tr.fired = True

    stats = save.get("stats", {})
    if not isinstance(stats, dict):
        stats = {}
    return triggers_fired, stats


def _apply_enemies(saved_enemies: list[Any], enemies: EnemyManager) -> None:
    # Recreate trigger-spawned enemies that exist in the save but not in the
    # freshly built level.
    for entry in saved_enemies[len(enemies.all_enemies):]:
        if not isinstance(entry, dict):
            continue
        try:
            kind = EnemyType[str(entry.get("etype", "")).upper()]
        except KeyError:
            continue
        ex = finite_float(entry.get("x"), math.nan)
        ey = finite_float(entry.get("y"), math.nan)
        if math.isnan(ex) or math.isnan(ey):  # missing or non-finite coordinates
            continue
        enemies.add_enemy(Enemy(etype=kind, x=ex, y=ey, patrol_waypoints=[(ex, ey)]))
    for i, enemy in enumerate(enemies.all_enemies):
        if i >= len(saved_enemies) or not isinstance(saved_enemies[i], dict):
            continue
        data = saved_enemies[i]
        enemy.x = finite_float(data.get("x"), enemy.x)
        enemy.y = finite_float(data.get("y"), enemy.y)
        enemy.health = max(0.0, min(enemy.max_health, finite_float(data.get("health"), enemy.health)))
        if enemy.health <= 0:
            enemy.state = AIState.DEAD
        else:
            try:
                enemy.state = AIState[str(data.get("state", enemy.state.name)).upper()]
            except KeyError:
                pass
