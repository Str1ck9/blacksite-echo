"""
Map loading from JSON and game entity/trigger definitions.

Public:
    load_map(path) -> dict
    MapData — parsed level data
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LevelEntity:
    """A placed entity in the level (enemy, pickup, door, terminal, etc.)."""
    type: str
    x: float
    y: float
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class LevelTrigger:
    """An area trigger that fires when the player enters."""
    type: str
    x: float
    y: float
    radius: float = 3.0
    props: dict[str, Any] = field(default_factory=dict)
    fired: bool = False


@dataclass
class MapData:
    """Parsed level data."""
    name: str
    width: int
    height: int
    grid: list[list[int]]
    entities: list[LevelEntity]
    triggers: list[LevelTrigger]
    player_spawn: tuple[float, float]
    player_angle: float = 0.0
    fog_color: tuple[int, int, int] = (10, 15, 30)
    fog_distance: float = 12.0
    ambient_track: str = ""


def load_map(path: str) -> MapData:
    """Load a level from a JSON file."""
    with open(path) as f:
        data = json.load(f)
    return _parse_map_data(data)


def _parse_map_data(data: dict) -> MapData:
    """Parse raw JSON dict into MapData."""
    entities = []
    player_spawn = (1.5, 1.5)
    player_angle = 0.0

    for ent in data.get("entities", []):
        etype, normalized_props = _normalize_entity(ent)
        ex = float(ent.get("x", 0))
        ey = float(ent.get("y", 0))
        props = normalized_props

        if etype == "spawn_player":
            player_spawn = (ex, ey)
            player_angle = ent.get("angle", 0.0)
            continue

        entities.append(LevelEntity(type=etype, x=ex, y=ey, props=props))

    triggers = []
    for t in data.get("triggers", []):
        trigger_type, trigger_props = _normalize_trigger(t)
        triggers.append(LevelTrigger(
            type=trigger_type,
            x=float(t.get("x", 0)),
            y=float(t.get("y", 0)),
            radius=float(t.get("radius", 3.0)),
            props=trigger_props,
        ))

    grid = data.get("grid", [])
    _validate_grid(grid, data.get("width"), data.get("height"))
    width = data.get("width", len(grid[0]) if grid else 0)
    height = data.get("height", len(grid))

    fog_color_tuple = tuple(data.get("fog_color", [10, 15, 30]))
    if len(fog_color_tuple) != 3:
        fog_color_tuple = (10, 15, 30)

    return MapData(
        name=data.get("name", "Untitled"),
        width=width,
        height=height,
        grid=grid,
        entities=entities,
        triggers=triggers,
        player_spawn=player_spawn,
        player_angle=player_angle,
        fog_color=fog_color_tuple,  # type: ignore[arg-type]
        fog_distance=float(data.get("fog_distance", 12.0)),
        ambient_track=data.get("ambient_track", ""),
    )


def _normalize_entity(ent: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Convert authored level entities into the runtime entity contract.

    Level content intentionally uses readable names such as ``enemy_drone``
    and ``keycard_red``.  Runtime code should not need to know every content
    naming convention, so the conversion happens once at the data boundary.
    """
    raw_type = str(ent.get("type", "")).strip().lower()
    props = {k: v for k, v in ent.items() if k not in ("type", "x", "y")}

    if raw_type.startswith("keycard_"):
        return "keycard", {**props, "color": raw_type.removeprefix("keycard_")}

    if raw_type.startswith("spawn_"):
        weapon_id = raw_type.removeprefix("spawn_")
        if weapon_id in {"wrench", "pistol", "shotgun", "smg"}:
            return "weapon_pickup", {**props, "weapon_id": weapon_id}

    if raw_type == "ammo_box":
        return "ammo_pickup", {**props, "rounds": int(props.get("rounds", 30))}

    if raw_type.startswith("enemy_"):
        enemy_type = raw_type.removeprefix("enemy_")
        if enemy_type in {"drone", "guard", "heavy"}:
            return "enemy", {**props, "kind": enemy_type}

    if raw_type == "door":
        locked = bool(props.get("locked", False))
        keycard = props.get("keycard")
        required_keycard = None
        if keycard:
            required_keycard = str(keycard)
            if not required_keycard.startswith("keycard_"):
                required_keycard = f"keycard_{required_keycard}"
        return "door", {
            **props,
            "state": "LOCKED" if locked else "CLOSED",
            "required_keycard": required_keycard,
            "id": props.get("id") or props.get("tag"),
        }

    if raw_type == "vent":
        dest = props.get("dest")
        if isinstance(dest, (list, tuple)) and len(dest) == 2:
            return "vent", {**props, "exit_x": float(dest[0]), "exit_y": float(dest[1])}
        return "vent", props

    if raw_type == "terminal":
        return "terminal", {
            **props,
            "id": props.get("id") or props.get("script"),
        }

    return raw_type, props


def _normalize_trigger(trigger: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    raw_type = str(trigger.get("type", "")).strip().lower()
    props = {
        k: v for k, v in trigger.items()
        if k not in ("type", "x", "y", "radius")
    }
    if raw_type == "trigger_message":
        return "briefing", {**props, "text": props.get("message", "")}
    if raw_type == "trigger_level_complete":
        return "extraction", props
    return raw_type, props


def _validate_grid(grid: Any, declared_width: Any, declared_height: Any) -> None:
    if not isinstance(grid, list) or not grid or not all(isinstance(row, list) for row in grid):
        raise ValueError("level grid must be a non-empty list of rows")
    width = len(grid[0])
    if width == 0 or any(len(row) != width for row in grid):
        raise ValueError("level grid must be rectangular and non-empty")
    if declared_width is not None and int(declared_width) != width:
        raise ValueError(f"declared width {declared_width} does not match grid width {width}")
    if declared_height is not None and int(declared_height) != len(grid):
        raise ValueError(f"declared height {declared_height} does not match grid height {len(grid)}")
    if any(not isinstance(cell, int) or cell < 0 for row in grid for cell in row):
        raise ValueError("level grid cells must be non-negative integers")
