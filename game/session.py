"""Level loading and the level-data -> game-object bridge.

Turns authored ``MapData`` into live ``InteractableManager`` / ``EnemyManager``
instances, and provides a built-in fallback map when no level file exists.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

from engine.renderer import MAP
from game.enemies import Enemy, EnemyManager, EnemyType, create_level1_enemies
from game.interact import (
    AlarmPanel,
    AmmoPickup,
    Door,
    DoorState,
    HealthStation,
    InteractableManager,
    Keycard,
    SecurityCamera,
    Terminal,
    Vent,
    WeaponPickup,
    make_lore_terminal,
    make_power_routing_terminal,
)
from level.map import LevelEntity, LevelTrigger, MapData, load_map

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent


def build_fallback_map() -> MapData:
    """Build a small self-contained level when level1.json is missing."""
    grid = [row[:] for row in MAP]

    entities: list[LevelEntity] = []
    triggers: list[LevelTrigger] = []
    # Place a health station, a keycard, a terminal, and an extraction trigger.
    entities.append(LevelEntity("keycard", 5.5, 5.5, {"color": "blue"}))
    entities.append(LevelEntity("terminal", 6.0, 2.0,
                                {"kind": "power_routing"}))
    entities.append(LevelEntity("health_station", 1.5, 6.5, {}))
    triggers.append(LevelTrigger(
        type="extraction", x=6.5, y=6.5, radius=0.9, props={},
    ))
    triggers.append(LevelTrigger(
        type="briefing", x=3.5, y=3.5, radius=1.5,
        props={"text": "OBJECTIVE: Locate the extraction point."},
    ))

    return MapData(
        name="Fallback Test Cell",
        width=len(grid[0]),
        height=len(grid),
        grid=grid,
        entities=entities,
        triggers=triggers,
        player_spawn=(3.5, 3.5),
        player_angle=20.0,
    )


def find_level_file() -> Path | None:
    for candidate in (
        ROOT / "level" / "level1.json",
        ROOT / "assets" / "level1.json",
        ROOT / "level1.json",
    ):
        if candidate.is_file():
            return candidate
    return None


def load_level() -> MapData:
    """Load level1 from disk if present, otherwise use fallback."""
    path = find_level_file()
    if path is None:
        logger.warning("No level1.json found - using fallback map.")
        return build_fallback_map()
    try:
        logger.info("Loading %s", path)
        return load_map(str(path))
    except Exception as e:
        logger.error("Failed to load %s: %s - using fallback.", path, e)
        return build_fallback_map()


# ── Level → interactables/enemies bridge ───────────────────

def build_interactables(
    level: MapData,
    world_map: list[list[int]] | None = None,
) -> InteractableManager:
    mgr = InteractableManager()
    for ent in level.entities:
        t = ent.type
        if t == "keycard":
            mgr.add_object(Keycard(x=ent.x, y=ent.y,
                                   color=ent.props.get("color", "blue")))
        elif t == "weapon_pickup":
            mgr.add_object(WeaponPickup(x=ent.x, y=ent.y,
                                        weapon_id=str(ent.props.get("weapon_id", "pistol"))))
        elif t == "ammo_pickup":
            mgr.add_object(AmmoPickup(x=ent.x, y=ent.y,
                                      weapon_slot=ent.props.get("weapon_slot"),
                                      rounds=int(ent.props.get("rounds", 30))))
        elif t == "terminal":
            script = str(ent.props.get("script", ""))
            kind = ent.props.get("kind", "")
            if not kind and script in {"terminal_electrical_hack", "terminal_power_route"}:
                kind = "power_routing"
            term = (make_power_routing_terminal() if kind == "power_routing"
                    else make_lore_terminal(ent.props.get("text", "Signal lost.\nStay alert.")))
            term.x = ent.x
            term.y = ent.y
            term.script = script
            mgr.add_object(term, ent.props.get("id"))
        elif t == "door":
            cell_x, cell_y = int(ent.x), int(ent.y)
            closed_value = 99
            if world_map and 0 <= cell_y < len(world_map) and 0 <= cell_x < len(world_map[0]):
                closed_value = world_map[cell_y][cell_x]
            door = Door(
                # Door authored coordinates identify a map cell; interact at
                # the cell centre while retaining int(x/y) for map mutation.
                x=ent.x + 0.5, y=ent.y + 0.5,
                state=DoorState[ent.props.get("state", "CLOSED").upper()],
                required_keycard=ent.props.get("required_keycard"),
                closed_cell_value=closed_value,
            )
            mgr.add_object(door, ent.props.get("id"))
            if door.state is DoorState.OPEN and world_map is not None:
                door.apply_to_map(world_map)
        elif t == "health_station":
            mgr.add_object(HealthStation(x=ent.x, y=ent.y))
        elif t == "vent":
            mgr.add_object(Vent(
                x=ent.x, y=ent.y,
                exit_x=float(ent.props.get("exit_x", ent.x)),
                exit_y=float(ent.props.get("exit_y", ent.y)),
            ))
        elif t == "alarm_panel":
            mgr.add_object(AlarmPanel(x=ent.x, y=ent.y))
        elif t == "camera":
            mgr.add_camera(SecurityCamera(
                x=ent.x,
                y=ent.y,
                angle=math.radians(float(ent.props.get("angle", 0.0))),
            ))

    # Link nearby authored terminals to locked doors.  Content can later use
    # explicit IDs, but proximity keeps the existing level data functional.
    terminals = [o for o in mgr.objects if isinstance(o, Terminal)]
    doors = [o for o in mgr.objects if isinstance(o, Door)]
    for terminal in terminals:
        for door in doors:
            if math.hypot(terminal.x - door.x, terminal.y - door.y) <= 2.5:
                door.linked_terminal = terminal
    return mgr


def build_enemies(level: MapData) -> EnemyManager:
    enemies: list[Enemy] = []
    for ent in level.entities:
        if ent.type not in ("drone", "guard", "heavy", "enemy"):
            continue
        etype_str = ent.type if ent.type != "enemy" else ent.props.get("kind", "drone")
        try:
            etype = EnemyType[etype_str.upper()]
        except KeyError:
            continue
        patrol: list[tuple[float, float]] = []
        for point in ent.props.get("patrol", ent.props.get("patrol_waypoints", [])):
            if isinstance(point, (list, tuple)) and len(point) == 2:
                patrol.append((float(point[0]) + 0.5, float(point[1]) + 0.5))
        enemies.append(Enemy(etype=etype, x=ent.x, y=ent.y, patrol_waypoints=patrol))
    if not enemies:
        # Fallback: use built-in level 1 layout but clamp to map bounds.
        map_w = len(level.grid[0]) if level.grid else 0
        map_h = len(level.grid) if level.grid else 0
        for e in create_level1_enemies():
            if 0 < e.x < map_w and 0 < e.y < map_h:
                enemies.append(e)
    return EnemyManager(enemies)
