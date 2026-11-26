"""
BLACKSITE: ECHO — Main Entry Point

Full game integration: main menu, settings, gameplay, pause, terminal,
game-over, level-complete, cutscenes, and save/load.

Run:
    python main.py            # normal windowed run
    python main.py --headless # smoke test (no window)

Delegates heavy logic to engine/ and game/ modules. This file is the state
machine + input glue + polish (screen shake, muzzle flash, damage flash,
particles, objective HUD, transitions).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Any

# Make project root importable regardless of cwd.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402
import numpy as np  # noqa: E402

import config  # noqa: E402
from engine import assets  # noqa: E402
from engine.renderer import MAP, Renderer  # noqa: E402
from engine.sprites import Sprite, draw_sprites  # noqa: E402
from engine.hud import HUD, HUDState  # noqa: E402
from game.player import Player  # noqa: E402
from game.weapons import WEAPON_DEFS, WeaponState  # noqa: E402
from game.enemies import (  # noqa: E402
    AIState,
    Enemy,
    EnemyManager,
    EnemyType,
    create_level1_enemies,
)
from game.physics import check_collision  # noqa: E402
from game.interact import (  # noqa: E402
    AlarmPanel,
    AmmoPickup,
    Door,
    DoorState,
    HealthPickup,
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
from game.audio import AudioManager  # noqa: E402
from level.map import LevelEntity, LevelTrigger, MapData, load_map  # noqa: E402


# ── Input binding resolution ───────────────────────────────

from game.bindings import resolve_key as _resolve_key  # noqa: E402

SELF_DESTRUCT_SECONDS = 300.0
FRAGMENTS_REQUIRED = 3


# ── Game State Machine ─────────────────────────────────────

class GameState(Enum):
    MAIN_MENU = auto()
    PLAYING = auto()
    PAUSED = auto()
    GAME_OVER = auto()
    LEVEL_COMPLETE = auto()
    TERMINAL = auto()
    CUTSCENE = auto()
    LOADING = auto()
    SETTINGS = auto()


# ── Colours ────────────────────────────────────────────────

C_BLACK = (0, 0, 0)
C_MENU_BG = (6, 10, 12)
C_GREEN = (60, 220, 90)
C_GREEN_DIM = (30, 110, 45)
C_AMBER = (230, 200, 90)
C_AMBER_DIM = (110, 90, 30)
C_RED = (230, 60, 60)
C_WHITE = (220, 240, 255)
C_HUD = (140, 180, 200)


# ── Save file location ─────────────────────────────────────

_DATA_DIR_CACHE: dict[str, Path] = {}


def _resolve_data_dir() -> Path:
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
        print(f"[Save] Cannot create data dir {base}: {e}")
    _DATA_DIR_CACHE[override] = base
    return base


def _save_path() -> Path:
    """Cross-platform save location (honours BLACKSITE_DATA_DIR)."""
    return _resolve_data_dir() / "save.json"


def _settings_path() -> Path:
    return _save_path().with_name("settings.json")


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp.replace(path)


def has_save() -> bool:
    return _save_path().is_file()


# ── Settings persistence ───────────────────────────────────

@dataclass
class Settings:
    mouse_sens: float = float(config.PLAYER_MOUSE_SENS)
    master_vol: float = float(config.MASTER_VOLUME)
    sfx_vol: float = float(config.SFX_VOLUME)
    music_vol: float = float(config.MUSIC_VOLUME)
    fullscreen: bool = bool(config.FULLSCREEN)

    def clamp(self) -> None:
        def number(value: Any, fallback: float) -> float:
            try:
                parsed = float(value)
                return parsed if math.isfinite(parsed) else fallback
            except (TypeError, ValueError):
                return fallback

        self.mouse_sens = max(0.05, min(1.0, number(self.mouse_sens, config.PLAYER_MOUSE_SENS)))
        self.master_vol = max(0.0, min(1.0, number(self.master_vol, config.MASTER_VOLUME)))
        self.sfx_vol = max(0.0, min(1.0, number(self.sfx_vol, config.SFX_VOLUME)))
        self.music_vol = max(0.0, min(1.0, number(self.music_vol, config.MUSIC_VOLUME)))
        self.fullscreen = bool(self.fullscreen)

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        try:
            data = json.loads(_settings_path().read_text(encoding="utf-8"))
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
            _write_json_atomic(_settings_path(), {
                "mouse_sens": self.mouse_sens,
                "master_vol": self.master_vol,
                "sfx_vol": self.sfx_vol,
                "music_vol": self.music_vol,
                "fullscreen": self.fullscreen,
            })
        except OSError as e:
            print(f"[Settings] Failed: {e}")


# ── Particle system ────────────────────────────────────────

@dataclass
class Particle:
    x: float          # screen pixels
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    color: tuple[int, int, int]
    size: int = 3


class ParticleSystem:
    def __init__(self) -> None:
        self.particles: list[Particle] = []

    def emit(self, x: float, y: float, count: int, color: tuple[int, int, int],
             speed: float = 200.0, life: float = 0.6, size: int = 3) -> None:
        for _ in range(count):
            angle = random.random() * math.tau
            v = random.uniform(0.4, 1.0) * speed
            self.particles.append(Particle(
                x=x, y=y,
                vx=math.cos(angle) * v,
                vy=math.sin(angle) * v,
                life=life,
                max_life=life,
                color=color,
                size=size,
            ))

    def update(self, dt: float) -> None:
        gravity = 500.0
        alive: list[Particle] = []
        for p in self.particles:
            p.life -= dt
            if p.life <= 0:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vy += gravity * dt
            p.vx *= 0.98
            alive.append(p)
        self.particles = alive

    def draw(self, screen: pygame.Surface) -> None:
        for p in self.particles:
            t = max(0.0, p.life / p.max_life)
            r = int(p.color[0] * t)
            g = int(p.color[1] * t)
            b = int(p.color[2] * t)
            pygame.draw.rect(
                screen, (r, g, b),
                (int(p.x), int(p.y), p.size, p.size),
            )


# ── Level utilities ────────────────────────────────────────

def _build_fallback_map() -> MapData:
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


def _find_level_file() -> Path | None:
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
    path = _find_level_file()
    if path is None:
        print("[Level] No level1.json found — using fallback map.")
        return _build_fallback_map()
    try:
        print(f"[Level] Loading {path}")
        return load_map(str(path))
    except Exception as e:
        print(f"[Level] Failed to load {path}: {e} — using fallback.")
        return _build_fallback_map()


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
                orientation=ent.props.get("orientation", "vertical"),
                state=DoorState[ent.props.get("state", "CLOSED").upper()],
                required_keycard=ent.props.get("required_keycard"),
                closed_cell_value=closed_value,
            )
            mgr.add_object(door, ent.props.get("id"))
            if door.state is DoorState.OPEN and world_map is not None:
                door._update_map(world_map, remove=True)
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


# ── Save/Load ──────────────────────────────────────────────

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
        "version": 1,
        "level_name": level_name,
        "player": {
            "x": player.x,
            "y": player.y,
            "angle": player.camera.angle,
            "health": player.health,
            "stamina": player.stamina,
            "inventory": list(player._inventory),
        },
        "weapons": {
            "current": weapons.current_index,
            "unlocked": sorted(weapons.unlocked_slots),
            "mag": [weapons.mag_ammo_for_slot(i) for i in range(len(WEAPON_DEFS))],
            "reserve": [weapons.reserve_ammo_for_slot(i) for i in range(len(WEAPON_DEFS))],
        },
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
        _write_json_atomic(_save_path(), payload)
        print(f"[Save] Wrote {_save_path()}")
    except OSError as e:
        print(f"[Save] Failed: {e}")


def load_save() -> dict[str, Any] | None:
    if not has_save():
        return None
    try:
        data = json.loads(_save_path().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[Save] Load failed: {e}")
        return None
    if not isinstance(data, dict):
        print("[Save] Load failed: top-level value is not an object")
        return None
    if data.get("version") != 1:
        print(f"[Save] Unsupported save version: {data.get('version')!r}")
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
    p = save.get("player")
    if not isinstance(p, dict):
        p = {}
    if interactables is not None and world_map is not None:
        saved_objects = save.get("interactables", {})
        if isinstance(saved_objects, dict):
            interactables.apply_state(saved_objects, world_map)
    def finite(value: Any, fallback: float) -> float:
        try:
            result = float(value)
            return result if math.isfinite(result) else fallback
        except (TypeError, ValueError):
            return fallback

    loaded_x = finite(p.get("x"), player.x)
    loaded_y = finite(p.get("y"), player.y)
    if world_map is not None and check_collision(world_map, loaded_x, loaded_y, config.PLAYER_RADIUS):
        loaded_x, loaded_y = player.x, player.y
    player.x = loaded_x
    player.y = loaded_y
    player.camera.angle = finite(p.get("angle"), player.camera.angle)
    player._health = max(0.0, min(player.max_health, finite(p.get("health"), player.health)))
    player._stamina = max(0.0, min(player.STAMINA_MAX, finite(p.get("stamina"), player.stamina)))
    inventory = p.get("inventory", [])
    player._inventory = [str(item) for item in inventory] if isinstance(inventory, list) else []

    w = save.get("weapons")
    if not isinstance(w, dict):
        w = {}
    try:
        current = int(w.get("current", weapons.current_index))
    except (TypeError, ValueError):
        current = weapons.current_index
    current = max(0, min(current, len(WEAPON_DEFS) - 1))
    weapons._current = current
    unlocked = w.get("unlocked")
    if isinstance(unlocked, list):
        weapons.set_unlocked_slots({int(i) for i in unlocked if str(i).lstrip("-").isdigit()})
    mag = w.get("mag") or []
    reserve = w.get("reserve") or []
    for i in range(min(len(mag), len(weapons._mag))):
        try:
            weapons._mag[i] = max(0, min(int(mag[i]), int(WEAPON_DEFS[i]["mag_size"] or weapons.INFINITE_AMMO)))
        except (TypeError, ValueError):
            continue
    for i in range(min(len(reserve), len(weapons._reserve))):
        try:
            weapons._reserve[i] = max(0, min(int(reserve[i]), int(WEAPON_DEFS[i]["max_ammo"])))
        except (TypeError, ValueError):
            continue

    saved_enemies = save.get("enemies", [])
    if isinstance(saved_enemies, list):
        # Recreate trigger-spawned enemies that exist in the save but not in
        # the freshly built level.
        for entry in saved_enemies[len(enemies.all_enemies):]:
            if not isinstance(entry, dict):
                continue
            try:
                kind = EnemyType[str(entry.get("etype", "")).upper()]
            except KeyError:
                continue
            ex = finite(entry.get("x"), math.nan)
            ey = finite(entry.get("y"), math.nan)
            if math.isnan(ex) or math.isnan(ey):
                continue
            enemies.add_enemy(Enemy(etype=kind, x=ex, y=ey,
                                    patrol_waypoints=[(ex, ey)]))
        for i, enemy in enumerate(enemies.all_enemies):
            if i >= len(saved_enemies) or not isinstance(saved_enemies[i], dict):
                continue
            data = saved_enemies[i]
            enemy.x = finite(data.get("x"), enemy.x)
            enemy.y = finite(data.get("y"), enemy.y)
            enemy.health = max(0.0, min(enemy.max_health, finite(data.get("health"), enemy.health)))
            if enemy.health <= 0:
                enemy.state = AIState.DEAD
            else:
                try:
                    enemy.state = AIState[str(data.get("state", enemy.state.name)).upper()]
                except KeyError:
                    pass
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


# ── The Game ───────────────────────────────────────────────

_WORD_RE = re.compile(r"\S+")


def _solid(size: tuple[int, int], color: tuple[int, int, int]) -> pygame.Surface:
    surf = pygame.Surface(size)
    surf.fill(color)
    return surf


def set_display_mode(fullscreen: bool, headless: bool = False) -> pygame.Surface:
    """Create the window with SCALED (+FULLSCREEN) and vsync, degrading gracefully."""
    fs = pygame.FULLSCREEN if (fullscreen and not headless) else 0
    attempts: list[tuple[int, int]] = []
    if not headless:   # the dummy video driver has no renderer for SCALED/vsync
        attempts += [(pygame.SCALED | fs, 1), (pygame.SCALED | fs, 0), (fs, 0)]
    attempts.append((0, 0))
    last: Exception | None = None
    for flags, vsync in attempts:
        try:
            if vsync:
                return pygame.display.set_mode(
                    (config.SCREEN_WIDTH, config.SCREEN_HEIGHT), flags, vsync=vsync)
            return pygame.display.set_mode(
                (config.SCREEN_WIDTH, config.SCREEN_HEIGHT), flags)
        except (pygame.error, TypeError) as exc:
            last = exc
    raise pygame.error(f"could not create display: {last}")


def wrap_spans(text: str, measure: Any, max_width: int) -> list[tuple[int, int]]:
    """Word-wrap *text* into ``(start, end)`` index spans of the original string.

    Explicit newlines are preserved (each starts a new span). Spaces at a wrap
    point are dropped from the spans. Words wider than *max_width* are split by
    character. Because spans index the original text, a typewriter-revealed
    prefix can be laid out with the full text's line breaks (no reflow).
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    for raw in text.split("\n"):
        end_of_raw = pos + len(raw)
        words = [(pos + m.start(), pos + m.end()) for m in _WORD_RE.finditer(raw)]
        if not words:
            spans.append((pos, end_of_raw))
        else:
            line_start = pos
            line_end: int | None = None
            for ws, we in words:
                if line_end is not None and measure(text[line_start:we]) > max_width:
                    spans.append((line_start, line_end))
                    line_start, line_end = ws, None
                # An over-long word is broken by character.
                while measure(text[line_start:we]) > max_width and we - line_start > 1:
                    c = line_start + 1
                    while c < we - 1 and measure(text[line_start:c + 1]) <= max_width:
                        c += 1
                    spans.append((line_start, c))
                    line_start = c
                line_end = we
            spans.append((line_start, line_end if line_end is not None else line_start))
        pos = end_of_raw + 1
    return spans


def wrap_text(text: str, font: pygame.font.Font, max_width: int) -> list[str]:
    """Word-wrap *text* to *max_width* pixels using *font* metrics."""
    return [text[a:b] for a, b in wrap_spans(text, lambda s: font.size(s)[0], max_width)]


class Game:
    def __init__(self, headless: bool = False) -> None:
        self.headless = headless
        if headless:
            os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

        pygame.init()

        self.settings = Settings.load()
        self.screen = set_display_mode(self.settings.fullscreen, headless)
        pygame.display.set_caption(config.TITLE)
        self.clock = pygame.time.Clock()

        # Fonts for menus / UI overlays
        try:
            self.font_xl = pygame.font.SysFont("Menlo,Courier,monospace", 84, bold=True)
            self.font_lg = pygame.font.SysFont("Menlo,Courier,monospace", 48, bold=True)
            self.font_md = pygame.font.SysFont("Menlo,Courier,monospace", 28, bold=True)
            self.font_sm = pygame.font.SysFont("Menlo,Courier,monospace", 18, bold=True)
        except Exception:
            self.font_xl = pygame.font.Font(None, 96)
            self.font_lg = pygame.font.Font(None, 56)
            self.font_md = pygame.font.Font(None, 32)
            self.font_sm = pygame.font.Font(None, 20)

        # Sub-systems built lazily when entering PLAYING
        self.renderer: Renderer | None = None
        self.hud: HUD | None = None
        self.audio: AudioManager | None = None

        # Reusable HUD state (rebuilt each frame from live game data)
        self.hud_state = HUDState()

        # Menu state
        self.state: GameState = GameState.MAIN_MENU
        self.menu_index: int = 0
        self.menu_options: list[str] = []
        self.settings_index: int = 0
        self._pending_load: bool = False
        self._confirm_overwrite: bool = False
        self._settings_return_state: GameState = GameState.MAIN_MENU

        # Playing state (created on New/Continue Game)
        self.level: MapData | None = None
        self.world_map: list[list[int]] = []
        self.player: Player | None = None
        self.weapons: WeaponState | None = None
        self.enemies: EnemyManager | None = None
        self.interactables: InteractableManager | None = None
        self.triggers_fired: set[int] = set()

        # Polish
        self.particles = ParticleSystem()
        self.shake_time: float = 0.0
        self.shake_magnitude: float = 0.0
        self.muzzle_flash_time: float = 0.0
        self.damage_flash_time: float = 0.0
        self.hit_indicator_time: float = 0.0     # directional "you were hit" marker
        self.hit_indicator_angle: float = 0.0    # radians, relative to view (0=ahead)
        self.death_fade: float = 0.0
        self.transition_alpha: float = 0.0
        self.transition_target: float = 0.0
        self.transition_callback = None  # called at black frame

        # Objective / HUD messages
        self.objective_text: str = "OBJECTIVE: Locate the extraction point"
        self.hud_message: str = ""
        self.hud_message_time: float = 0.0
        self.show_map: bool = False

        # Cutscene
        self.cutscene_lines: list[str] = []
        self.cutscene_time: float = 0.0

        # Stats
        self.stats: dict[str, Any] = {
            "enemies_killed": 0,
            "items_collected": 0,
            "shots_fired": 0,
            "damage_taken": 0,
            "start_time": 0.0,
            "elapsed": 0.0,
        }
        self.game_time: float = 0.0

        # Story state: comms fragments and the self-destruct countdown.
        self.comms_fragments: set[str] = set()
        self.self_destruct_remaining: float | None = None
        self._beep_second: int | None = None
        self.camera_alert_active: bool = False
        self._alert_last: dict[str, float] = {}   # enemy kind -> game_time of last alert sound
        self.game_over_title: str = "MISSION FAILED"
        self.game_over_options: list[str] = []
        self.game_over_index: int = 0
        self._terminal_scripts: dict[str, Any] = {
            "terminal_camera_control": self._script_camera_control,
            "terminal_comms_1": lambda: self._script_comms_fragment("comms_1"),
            "terminal_comms_2": lambda: self._script_comms_fragment("comms_2"),
            "terminal_comms_3": lambda: self._script_comms_fragment("comms_3"),
        }

        # Mouse capture
        self.mouse_grabbed = False

        # Cached per-frame surfaces (see _cached); minimap + terminal wrap caches.
        self._surf_cache: dict[Any, pygame.Surface] = {}
        self._minimap_surf: pygame.Surface | None = None
        self._minimap_map: list[list[int]] | None = None
        self._wrap_cache: tuple[Any, list[tuple[int, int]]] | None = None

        # Resolved key bindings (honour config.KEY_* instead of hardcoding).
        self.k_pause = _resolve_key(config.KEY_PAUSE, pygame.K_ESCAPE)
        self.k_map = _resolve_key(config.KEY_MAP, pygame.K_m)
        self.k_reload = _resolve_key(config.KEY_RELOAD, pygame.K_r)
        self.k_interact = _resolve_key(config.KEY_INTERACT, pygame.K_e)
        self.k_weapons = [
            _resolve_key(getattr(config, f"KEY_WEAPON_{i}", str(i)), getattr(pygame, f"K_{i}"))
            for i in range(1, 5)
        ]
        self.k_mouse_release = _resolve_key(
            getattr(config, "KEY_MOUSE_RELEASE", "tab"), pygame.K_TAB)

    # ─── Lifecycle ─────────────────────────────────────

    def _lazy_engine(self) -> None:
        if self.renderer is None:
            self.renderer = Renderer(self.screen)
        if self.hud is None:
            self.hud = HUD((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))
        if self.audio is None:
            try:
                self.audio = AudioManager(use_placeholder=True,
                                          cache_dir=_save_path().parent)
                self.audio.master_volume = self.settings.master_vol
                self.audio.sfx_volume = self.settings.sfx_vol
                self.audio.music_volume = self.settings.music_vol
                self.audio.play_ambient("ambient_hum")
            except Exception as e:
                print(f"[Audio] init failed: {e}")
                self.audio = None

    def _grab_mouse(self, grab: bool) -> None:
        if self.headless:
            return
        try:
            pygame.event.set_grab(grab)
            pygame.mouse.set_visible(not grab)
        except pygame.error:
            pass
        self.mouse_grabbed = grab

    def _sfx(self, name: str, position: tuple[float, float] | None = None,
             volume: float = 1.0) -> None:
        if self.audio is None:
            return
        listener_pos = (0.0, 0.0)
        listener_angle = 0.0
        if self.player is not None:
            listener_pos = (self.player.x, self.player.y)
            listener_angle = math.degrees(self.player.camera.angle)
        try:
            self.audio.play_sound(name, position=position,
                                  listener_pos=listener_pos,
                                  listener_angle=listener_angle,
                                  volume=volume)
        except Exception:
            pass

    def _pause_audio(self) -> None:
        if self.audio is not None:
            try:
                self.audio.pause()
            except Exception:
                pass

    def _resume_audio(self) -> None:
        if self.audio is not None:
            try:
                self.audio.resume()
            except Exception:
                pass

    # ─── Game session setup ────────────────────────────

    def _start_new_game(self) -> None:
        self._lazy_engine()
        self.level = load_level()
        # Deep copy the grid so door mutations don't corrupt the source.
        self.world_map = [row[:] for row in self.level.grid]
        spawn_x, spawn_y = self.level.player_spawn
        self.player = Player(x=spawn_x, y=spawn_y,
                             angle_deg=float(self.level.player_angle))
        self.player.camera.mouse_sens = self.settings.mouse_sens
        # The authored level starts with the wrench; ranged weapons are
        # acquired from pickups.
        self.weapons = WeaponState(starting_weapon=0, unlocked_slots={0})
        self.enemies = build_enemies(self.level)
        self.interactables = build_interactables(self.level, self.world_map)
        self.triggers_fired = set()
        self.stats = {
            "enemies_killed": 0,
            "items_collected": 0,
            "shots_fired": 0,
            "damage_taken": 0,
            "start_time": time.time(),
            "elapsed": 0.0,
        }
        self.game_time = 0.0
        self.comms_fragments = set()
        self.self_destruct_remaining = None
        self._beep_second = None
        self.camera_alert_active = False
        self._wire_blast_door()
        if self.renderer is not None:
            self.renderer.fog_color = np.array(self.level.fog_color, dtype=np.float32)
            self.renderer.fog_full = float(self.level.fog_distance)
        if self.audio is not None:
            try:
                self.audio.play_ambient(self.level.ambient_track or "ambient_hum")
            except pygame.error as e:
                print(f"[Audio] ambient failed: {e}")
        self.objective_text = "OBJECTIVE: Locate the extraction point"
        self.state = GameState.CUTSCENE
        self.cutscene_lines = [
            "BLACKSITE: ECHO",
            "",
            "Signal originated deep below the surface.",
            "Command lost contact with the recon team 6 hours ago.",
            "You are the last operative in range.",
            "",
            "Get in. Find the source. Extract.",
            "",
            "Press ENTER to begin.",
        ]
        self.cutscene_time = 0.0
        self._grab_mouse(False)

    def _wire_blast_door(self) -> None:
        """The blast door opens only once every comms fragment is collected."""
        door = self.interactables.get_door("blast_door") if self.interactables else None
        if door is not None:
            door.unlock_condition = lambda: len(self.comms_fragments) >= FRAGMENTS_REQUIRED
            door.locked_message = (
                f"DOOR LOCKED — fragments {len(self.comms_fragments)}/{FRAGMENTS_REQUIRED}"
            )

    def _continue_game(self) -> None:
        save = load_save()
        if save is None:
            return
        self._start_new_game()
        assert self.player and self.weapons and self.enemies and self.level
        try:
            self.triggers_fired, saved_stats = apply_save(
                save, self.player, self.weapons, self.enemies, self.level.triggers,
                self.interactables, self.world_map,
            )
        except Exception as e:  # corrupt/hand-edited save must not crash
            print(f"[Save] apply failed: {e!r}")
            self._clear_session()
            self.state = GameState.MAIN_MENU
            self._show_message("SAVE FILE CORRUPT - cannot continue", 4.0)
            return
        # Skip the intro cutscene
        self.state = GameState.PLAYING
        # Merge stats
        for k, v in saved_stats.items():
            self.stats[k] = v
        try:
            self.game_time = max(0.0, float(self.stats.get("elapsed", 0.0)))
        except (TypeError, ValueError):
            self.game_time = 0.0
        self.stats["start_time"] = time.time() - self.game_time
        frags = self.stats.get("comms_fragments", [])
        self.comms_fragments = (
            {str(f) for f in frags} if isinstance(frags, list) else set()
        )
        remaining = self.stats.get("self_destruct_remaining")
        try:
            self.self_destruct_remaining = (
                max(0.0, float(remaining)) if remaining is not None else None
            )
        except (TypeError, ValueError):
            self.self_destruct_remaining = None
        if self.self_destruct_remaining is not None and self.self_destruct_remaining <= 0:
            self.self_destruct_remaining = 1.0  # never load into an instant death
        self._beep_second = None
        self._wire_blast_door()
        self._grab_mouse(True)

    def _clear_session(self) -> None:
        """Drop all per-run objects so stale state can't leak into menus."""
        self.player = None
        self.weapons = None
        self.enemies = None
        self.interactables = None
        self.level = None
        self.world_map = []
        self.triggers_fired = set()
        self.show_map = False
        self._alert_last.clear()
        self._resume_audio()

    def _return_to_main_menu(self) -> None:
        self._clear_session()
        self.state = GameState.MAIN_MENU
        self.menu_index = 0
        self._confirm_overwrite = False

    def _checkpoint(self, tag: str) -> None:
        if not (self.player and self.weapons and self.enemies and
                self.interactables and self.level):
            return
        self.stats["elapsed"] = self.game_time
        self.stats["comms_fragments"] = sorted(self.comms_fragments)
        self.stats["self_destruct_remaining"] = self.self_destruct_remaining
        save_game(
            self.player, self.weapons, self.enemies, self.interactables,
            self.triggers_fired, self.stats, self.level.name,
        )
        self._show_message(f"CHECKPOINT — {tag}")

    def _show_message(self, msg: str, duration: float = 3.0) -> None:
        self.hud_message = msg
        self.hud_message_time = duration
        print(f"[HUD] {msg}")

    # ─── Main loop ─────────────────────────────────────

    def run(self, max_frames: int | None = None) -> int:
        frames = 0
        prev_time = time.perf_counter()

        try:
            while True:
                now = time.perf_counter()
                dt = min(0.05, now - prev_time)  # clamp huge stalls
                prev_time = now

                if not self._pump_events():
                    break

                self._update(dt)
                self._draw()
                pygame.display.flip()
                self.clock.tick(config.FPS_CAP)

                frames += 1
                if max_frames is not None and frames >= max_frames:
                    break
        finally:
            if self.audio is not None:
                try:
                    self.audio.cleanup()
                except Exception:
                    pass
            pygame.quit()
        return 0

    # ─── Input / events ────────────────────────────────

    def _pump_events(self) -> bool:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if not self._handle_keydown(event):
                    return False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                self._handle_mousedown(event)
            elif event.type == pygame.WINDOWFOCUSLOST:
                self._on_focus_lost()
        return True

    def _on_focus_lost(self) -> None:
        """Auto-pause (and release the mouse) when the window loses focus."""
        if self.state == GameState.PLAYING:
            self._enter_pause()

    def _enter_pause(self) -> None:
        self.state = GameState.PAUSED
        self.menu_index = 0
        self.menu_options = ["Resume", "Settings", "Save", "Quit to Menu"]
        self._grab_mouse(False)
        self._pause_audio()
        self._sfx("menu_click")   # after pause: new sounds are not paused

    def _handle_keydown(self, event: pygame.event.Event) -> bool:
        k = event.key
        st = self.state

        # Global quits from menus
        if st == GameState.MAIN_MENU:
            if k == pygame.K_ESCAPE and self._confirm_overwrite:
                self._confirm_overwrite = False
                self.menu_index = 0
            else:
                self._menu_keydown(k)
                if k == pygame.K_ESCAPE:
                    return False
        elif st == GameState.SETTINGS:
            self._settings_keydown(k)
        elif st == GameState.PLAYING:
            if k == self.k_pause:
                self._enter_pause()
            elif k == self.k_mouse_release:
                self._grab_mouse(not self.mouse_grabbed)
            elif k == self.k_map:
                self.show_map = not self.show_map
            elif k == self.k_reload and self.weapons:
                if self.weapons.reload():
                    self._sfx("reload")
            elif k in self.k_weapons and self.weapons:
                slot = self.k_weapons.index(k)
                if self.weapons.switch_weapon(slot):
                    self._sfx("menu_click")
            elif k == self.k_interact:
                self._try_interact()
        elif st == GameState.PAUSED:
            self._pause_keydown(k)
        elif st == GameState.GAME_OVER:
            self._game_over_keydown(k)
        elif st == GameState.LEVEL_COMPLETE:
            if k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self._return_to_main_menu()
        elif st == GameState.CUTSCENE:
            if k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE):
                self._begin_transition(1.0, lambda: self._enter_playing())
        elif st == GameState.TERMINAL:
            self._terminal_keydown(k)

        return True

    def _enter_game_over(self, title: str = "MISSION FAILED") -> None:
        self.state = GameState.GAME_OVER
        self.game_over_title = title
        self.game_over_options = (
            ["Retry from checkpoint", "Main Menu"] if has_save() else ["Main Menu"]
        )
        self.game_over_index = 0
        self.death_fade = 0.0
        self._grab_mouse(False)

    def _game_over_keydown(self, k: int) -> None:
        n = len(self.game_over_options) or 1
        if k in (pygame.K_w, pygame.K_UP):
            self.game_over_index = (self.game_over_index - 1) % n
            self._sfx("menu_click")
        elif k in (pygame.K_s, pygame.K_DOWN):
            self.game_over_index = (self.game_over_index + 1) % n
            self._sfx("menu_click")
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            label = self.game_over_options[self.game_over_index] if self.game_over_options else "Main Menu"
            if label == "Retry from checkpoint":
                self._continue_game()
                if self.state == GameState.PLAYING:
                    self.transition_alpha = 1.0
                    self.transition_target = 0.0
            else:
                self._return_to_main_menu()

    def _handle_mousedown(self, event: pygame.event.Event) -> None:
        if self.state != GameState.PLAYING:
            if self.state == GameState.MAIN_MENU and event.button == 1:
                self._grab_mouse(False)
            return
        if event.button == 1:
            self._fire()

    def _fire(self) -> None:
        if not (self.player and self.weapons and self.enemies):
            return
        hits = self.weapons.fire(
            self.world_map,
            self.player.x,
            self.player.y,
            self.player.camera.angle,
            enemies=[
                {"x": e.x, "y": e.y, "health": e.health, "entity_id": id(e)}
                for e in self.enemies.alive_enemies
            ],
        )
        if not self.weapons.last_fire_accepted:
            return
        self.stats["shots_fired"] += 1
        self.player.camera.recoil_offset = self.weapons.pitch_bump
        weapon = self.weapons.current_weapon
        # Sound
        sound_map = {"pistol": "pistol_shot", "shotgun": "shotgun_shot",
                     "smg": "smg_shot"}
        melee = bool(weapon.get("melee"))
        if melee:
            self._sfx("menu_click")
            self._add_shake(0.08, 1.5)
        else:
            self._sfx(sound_map.get(weapon["id"], "pistol_shot"))
            self.muzzle_flash_time = 0.06
            self._add_shake(0.15, 4.0)

        # Push noise for enemy AI
        noise_r = self.weapons.get_noise_radius()
        if noise_r > 0:
            self.enemies.add_noise(self.player.x, self.player.y, noise_r)

        # Resolve hits
        for hit in hits:
            # Screen-space feedback placeholder at the crosshair
            cx = config.SCREEN_WIDTH // 2
            cy = config.SCREEN_HEIGHT // 2
            if hit.entity_id is None:
                # Spark on wall
                self.particles.emit(cx, cy, count=3, color=(240, 210, 120),
                                    speed=120.0, life=0.3, size=2)
                continue
            self.particles.emit(cx, cy, count=4, color=(220, 40, 40),
                                speed=180.0, life=0.4, size=3)
            killed, kind = self.enemies.hit_enemy(
                hit.hit_x,
                hit.hit_y,
                hit.damage,
                max_range=0.8,
                target_id=hit.entity_id,
            )
            if killed:
                self.stats["enemies_killed"] += 1
                self._show_message(f"{kind.upper()} down", 1.5)

    def _try_interact(self) -> None:
        if not (self.player and self.interactables):
            return
        obj = self.interactables.check_interaction(self.player, self.world_map)
        if obj is None:
            return
        msg = self.interactables.interact(self.player, obj, self.world_map)
        if msg:
            self._show_message(msg)
        # Handle side effects
        if isinstance(obj, Terminal):
            self.state = GameState.TERMINAL
            self._grab_mouse(False)
            self._sfx("terminal_beep", (obj.x, obj.y))
        elif isinstance(obj, HealthStation):
            if obj.used:
                self._sfx("health_station", (obj.x, obj.y))
        elif isinstance(obj, Door):
            self._sfx("door", (obj.x, obj.y))

    def _pick_ammo_slot(self, obj: AmmoPickup) -> int | None:
        """Choose which weapon an ammo box feeds, or None if nothing has room."""
        weapons = self.weapons
        if weapons is None:
            return None

        def has_room(slot: int) -> bool:
            wdef = WEAPON_DEFS[slot]
            return (wdef["mag_size"] > 0
                    and weapons.reserve_ammo_for_slot(slot) < wdef["max_ammo"])

        if obj.weapon_slot is not None:
            try:
                return int(obj.weapon_slot)
            except (TypeError, ValueError):
                return None
        current = weapons.current_index
        if has_room(current):
            return current
        for slot in sorted(weapons.unlocked_slots):
            if 0 <= slot < len(WEAPON_DEFS) and has_room(slot):
                return slot
        return None

    # ─── Menu key handlers ─────────────────────────────

    def _menu_keydown(self, k: int) -> None:
        options = self._main_menu_options()
        self.menu_options = options
        if k in (pygame.K_w, pygame.K_UP):
            self.menu_index = (self.menu_index - 1) % len(options)
            self._sfx("menu_click")
        elif k in (pygame.K_s, pygame.K_DOWN):
            self.menu_index = (self.menu_index + 1) % len(options)
            self._sfx("menu_click")
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._main_menu_activate(options[self.menu_index])

    def _main_menu_options(self) -> list[str]:
        if self._confirm_overwrite:
            return ["Overwrite save? Yes", "Overwrite save? No"]
        opts = ["New Game"]
        if has_save():
            opts.append("Continue")
        opts.extend(["Settings", "Quit"])
        return opts

    def _main_menu_activate(self, label: str) -> None:
        if label == "Overwrite save? Yes":
            self._confirm_overwrite = False
            self._start_new_game()
        elif label == "Overwrite save? No":
            self._confirm_overwrite = False
            self.menu_index = 0
        elif label == "New Game":
            if has_save():
                self._confirm_overwrite = True
                self.menu_index = 1  # default to "No"
            else:
                self._start_new_game()
        elif label == "Continue":
            self._continue_game()
        elif label == "Settings":
            self._settings_return_state = GameState.MAIN_MENU
            self.state = GameState.SETTINGS
            self.settings_index = 0
        elif label == "Quit":
            pygame.event.post(pygame.event.Event(pygame.QUIT))

    def _pause_keydown(self, k: int) -> None:
        opts = self.menu_options
        if k in (pygame.K_w, pygame.K_UP):
            self.menu_index = (self.menu_index - 1) % len(opts)
        elif k in (pygame.K_s, pygame.K_DOWN):
            self.menu_index = (self.menu_index + 1) % len(opts)
        elif k == pygame.K_ESCAPE:
            self.state = GameState.PLAYING
            self._grab_mouse(True)
            self._resume_audio()
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            choice = opts[self.menu_index]
            if choice == "Resume":
                self.state = GameState.PLAYING
                self._grab_mouse(True)
                self._resume_audio()
            elif choice == "Settings":
                self._settings_return_state = GameState.PAUSED
                self.state = GameState.SETTINGS
                self.settings_index = 0
            elif choice == "Save":
                self._checkpoint("Manual Save")
            elif choice == "Quit to Menu":
                self._return_to_main_menu()

    def _settings_keydown(self, k: int) -> None:
        items = ["Mouse Sensitivity", "Master Volume", "SFX Volume",
                 "Music Volume", "Fullscreen", "Back"]
        if k in (pygame.K_w, pygame.K_UP):
            self.settings_index = (self.settings_index - 1) % len(items)
        elif k in (pygame.K_s, pygame.K_DOWN):
            self.settings_index = (self.settings_index + 1) % len(items)
        elif k in (pygame.K_a, pygame.K_LEFT):
            self._adjust_setting(items[self.settings_index], -0.05)
        elif k in (pygame.K_d, pygame.K_RIGHT):
            self._adjust_setting(items[self.settings_index], +0.05)
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            item = items[self.settings_index]
            if item == "Back":
                self._leave_settings()
            elif item == "Fullscreen":
                self._adjust_setting("Fullscreen", 0)
        elif k == pygame.K_ESCAPE:
            self._leave_settings()

    def _leave_settings(self) -> None:
        """Return to whichever state opened Settings."""
        if self._settings_return_state is GameState.PAUSED and self.player is not None:
            self.state = GameState.PAUSED
            self.menu_options = ["Resume", "Settings", "Save", "Quit to Menu"]
            self.menu_index = 0
        else:
            self.state = GameState.MAIN_MENU
            self.menu_index = 0

    def _adjust_setting(self, item: str, delta: float) -> None:
        s = self.settings
        if item == "Mouse Sensitivity":
            s.mouse_sens += delta
        elif item == "Master Volume":
            s.master_vol += delta
        elif item == "SFX Volume":
            s.sfx_vol += delta
        elif item == "Music Volume":
            s.music_vol += delta
        elif item == "Fullscreen":
            s.fullscreen = not s.fullscreen
            try:
                self.screen = set_display_mode(s.fullscreen, self.headless)
                if self.renderer is not None:
                    self.renderer.screen = self.screen
            except pygame.error:
                s.fullscreen = not s.fullscreen  # revert
        s.clamp()
        if self.audio is not None:
            self.audio.master_volume = s.master_vol
            self.audio.sfx_volume = s.sfx_vol
            self.audio.set_music_volume(s.music_vol)
        if self.player is not None:
            self.player.camera.mouse_sens = s.mouse_sens
        s.save()

    def _terminal_keydown(self, k: int) -> None:
        if not self.interactables:
            return
        active_terminal = self.interactables.get_active_terminal()
        screen = self.interactables.get_active_terminal_screen()
        if screen is None:
            self.state = GameState.PLAYING
            self._grab_mouse(True)
            return
        if k == pygame.K_ESCAPE or k == pygame.K_e:
            self.interactables.close_all_terminals()
            self.state = GameState.PLAYING
            self._grab_mouse(True)
            self._sfx("menu_click")
            return
        if k in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER):
            if not screen.text_fully_revealed:
                # Fast-forward: reveal fully.
                if screen.pages:
                    page = screen.pages[screen.current_page_index]
                    full = screen._build_full_text(page)
                    screen.revealed_text = full
                    screen.char_progress = float(len(full))
            elif screen.requires_choice:
                self._show_message("[TERMINAL] SELECT AN OPTION", 2.0)
            else:
                screen.next_page()
                self._sfx("terminal_beep")
                if not screen.is_open:
                    self._finish_terminal(active_terminal)
            return
        # Choice keys 1-4
        for i, key in enumerate((pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4)):
            if k == key:
                self._terminal_choice(screen, active_terminal, str(i + 1))
                return

    def _terminal_choice(
        self, screen: Any, terminal: Terminal | None, key: str,
    ) -> None:
        result = screen.make_choice(key)
        if result is None:
            return
        if not screen.choice_is_correct(key):
            self._show_message("[TERMINAL] ACCESS DENIED", 3.0)
            self._sfx("terminal_beep")
            return
        page = screen.current_page
        solved_puzzle = page is not None and page.correct_choice is not None
        self._show_message(f"[TERMINAL] {result}", 3.0)
        screen.next_page()
        self._sfx("terminal_beep")
        if solved_puzzle:
            # The puzzle itself is solved; do not require the player to sit
            # through the confirmation page for the effect to apply.
            self._complete_terminal(terminal)
        if not screen.is_open:
            self._finish_terminal(terminal)

    def _finish_terminal(self, terminal: Terminal | None) -> None:
        self._complete_terminal(terminal)
        self.state = GameState.PLAYING
        self._grab_mouse(True)

    def _complete_terminal(self, terminal: Terminal | None) -> None:
        if terminal is None or terminal.completed or not self.interactables:
            return
        self.interactables.complete_terminal(terminal)
        self._on_terminal_completed(terminal)

    def _on_terminal_completed(self, terminal: Terminal | None) -> None:
        if terminal is None:
            return
        handler = self._terminal_scripts.get(terminal.script)
        if handler is not None:
            handler()

    def _script_camera_control(self) -> None:
        if self.interactables:
            self.interactables.disable_cameras()
            self._show_message("CAMERA NETWORK DISABLED")

    def _script_comms_fragment(self, fragment_id: str) -> None:
        if fragment_id in self.comms_fragments:
            return
        self.comms_fragments.add(fragment_id)
        count = len(self.comms_fragments)
        self._show_message(f"FRAGMENT {count}/{FRAGMENTS_REQUIRED}", 4.0)
        if count >= FRAGMENTS_REQUIRED and self.self_destruct_remaining is None:
            self._start_self_destruct()

    def _start_self_destruct(self, seconds: float = SELF_DESTRUCT_SECONDS) -> None:
        self.self_destruct_remaining = float(seconds)
        self._beep_second = None
        self.objective_text = "OBJECTIVE: SELF-DESTRUCT ACTIVE - reach the blast door and extract"
        self._show_message("SELF DESTRUCT INITIATED", 4.0)
        self._sfx("alarm", self.interactables.alarm_position()
                  if self.interactables else None)

    def _update_self_destruct(self, dt: float) -> bool:
        """Tick the countdown. Returns True if it expired this frame."""
        if self.self_destruct_remaining is None:
            return False
        self.self_destruct_remaining = max(0.0, self.self_destruct_remaining - max(0.0, dt))
        remaining = self.self_destruct_remaining
        if remaining <= 0.0:
            self._sfx("explosion")
            self._add_shake(1.0, 12.0)
            self._enter_game_over("SIGNAL CONSUMED")
            return True
        if remaining < 10.0:
            sec = int(math.ceil(remaining))
            if sec != self._beep_second:
                self._beep_second = sec
                self._sfx("countdown_beep")
        return False

    def _collect_pickups(self) -> None:
        """Auto-collect floor pickups within 0.6 cells of the player."""
        assert self.player and self.weapons and self.interactables
        for obj in self.interactables.pickups_in_range(self.player, 0.6):
            if isinstance(obj, Keycard):
                msg = obj.interact(self.player)
                if msg:
                    self._show_message(msg)
                self.stats["items_collected"] += 1
                self._sfx("pickup", (obj.x, obj.y))
            elif isinstance(obj, WeaponPickup):
                msg = obj.interact(self.player)
                slot = next((i for i, w in enumerate(WEAPON_DEFS) if w["id"] == obj.weapon_id), -1)
                if self.weapons.unlock_weapon(slot):
                    self.stats["items_collected"] += 1
                    self.weapons.switch_weapon(slot)
                    self._sfx("pickup", (obj.x, obj.y))
                    if msg:
                        self._show_message(msg)
            elif isinstance(obj, AmmoPickup):
                slot = self._pick_ammo_slot(obj)
                added = self.weapons.add_ammo(slot, obj.rounds) if slot is not None else 0
                if added > 0:
                    obj.collected = True
                    name = WEAPON_DEFS[slot].get("name", WEAPON_DEFS[slot]["id"])
                    self._show_message(f"AMMO +{added} ({name})")
                    self.stats["items_collected"] += 1
                    self._sfx("pickup_ammo", (obj.x, obj.y))
                elif self.hud_message != "AMMO FULL" or self.hud_message_time <= 0:
                    self._show_message("AMMO FULL")
            elif isinstance(obj, HealthPickup):
                healed = obj.collect(self.player)
                if healed > 0:
                    self._show_message(f"HEALTH +{int(round(healed))}", 1.5)
                    self.stats["items_collected"] += 1
                    self._sfx("pickup", (obj.x, obj.y))

    def _update_cameras(self, dt: float) -> None:
        assert self.player and self.interactables and self.enemies
        alarmed = self.interactables.update_cameras(dt, self.player, self.world_map)
        detecting = self.interactables.camera_detection > 0.0
        if detecting and not self.camera_alert_active:
            self._sfx("camera_alert")
        self.camera_alert_active = detecting
        if alarmed and self.interactables.trigger_alarm():
            self.enemies.trigger_alarm_all(self.player.x, self.player.y)
            self._sfx("alarm", self.interactables.alarm_position())
            self._show_message("ALARM TRIGGERED")

    # ─── Cached surfaces ───────────────────────────────

    def _cached(self, key: Any, build: Any) -> pygame.Surface:
        surf = self._surf_cache.get(key)
        if surf is None:
            surf = build()
            self._surf_cache[key] = surf
        return surf

    def _blit_tint(self, color: tuple[int, int, int], alpha: int) -> None:
        """Blit a cached full-screen solid colour at *alpha* (0-255)."""
        size = self.screen.get_size()
        tint = self._cached(("tint", color, size), lambda: _solid(size, color))
        tint.set_alpha(max(0, min(255, alpha)))
        self.screen.blit(tint, (0, 0))

    def _scanlines(self, alpha: int) -> pygame.Surface:
        size = self.screen.get_size()

        def build() -> pygame.Surface:
            overlay = pygame.Surface(size, pygame.SRCALPHA)
            for y in range(0, size[1], 3):
                pygame.draw.line(overlay, (0, 0, 0, alpha), (0, y), (size[0], y), 1)
            return overlay

        return self._cached(("scan", alpha, size), build)

    # ─── Transitions ───────────────────────────────────

    def _begin_transition(self, target: float, callback=None) -> None:
        self.transition_target = target
        self.transition_callback = callback

    def _enter_playing(self) -> None:
        self.state = GameState.PLAYING
        self._grab_mouse(True)
        # Fade back in
        self.transition_alpha = 1.0
        self.transition_target = 0.0
        self.transition_callback = None
        self._checkpoint("Level Start")

    # ─── Polish helpers ────────────────────────────────

    def _add_shake(self, duration: float, magnitude: float) -> None:
        self.shake_time = max(self.shake_time, duration)
        self.shake_magnitude = max(self.shake_magnitude, magnitude)

    # ─── Update ────────────────────────────────────────

    def _update(self, dt: float) -> None:
        # Transitions run in every state
        if self.transition_alpha < self.transition_target:
            self.transition_alpha = min(self.transition_target, self.transition_alpha + dt * 1.5)
            if self.transition_alpha >= 0.999 and self.transition_callback:
                cb = self.transition_callback
                self.transition_callback = None
                cb()
        elif self.transition_alpha > self.transition_target:
            self.transition_alpha = max(self.transition_target, self.transition_alpha - dt * 1.5)

        if self.state == GameState.PLAYING:
            self._update_playing(dt)
        elif self.state == GameState.TERMINAL:
            self._update_terminal(dt)
        elif self.state == GameState.CUTSCENE:
            self.cutscene_time += dt
        # PAUSED / menus don't advance the world.

        # Shake / flashes / particles decay everywhere
        if self.shake_time > 0:
            self.shake_time = max(0.0, self.shake_time - dt)
            if self.shake_time == 0.0:
                self.shake_magnitude = 0.0
        if self.muzzle_flash_time > 0:
            self.muzzle_flash_time = max(0.0, self.muzzle_flash_time - dt)
        if self.damage_flash_time > 0:
            self.damage_flash_time = max(0.0, self.damage_flash_time - dt)
        if self.hit_indicator_time > 0:
            self.hit_indicator_time = max(0.0, self.hit_indicator_time - dt)
        if self.hud_message_time > 0:
            self.hud_message_time = max(0.0, self.hud_message_time - dt)
        self.particles.update(dt)

    def _update_playing(self, dt: float) -> None:
        assert self.player and self.weapons and self.enemies and self.interactables and self.level

        # Gameplay time advances only while the world is active.
        self.game_time += max(0.0, dt)
        self.stats["elapsed"] = self.game_time

        keys = pygame.key.get_pressed()
        mouse_rel = pygame.mouse.get_rel() if self.mouse_grabbed else (0, 0)

        # Advance weapon timers and publish recoil BEFORE the player tick so the
        # head-bob/horizon computed this frame reflects the current recoil.
        self.weapons.update(dt)
        self.player.camera.recoil_offset = self.weapons.pitch_bump

        # Player movement & camera
        self.player.update(dt, keys, mouse_rel, self.world_map)

        # Auto-fire for SMG when holding LMB
        if self.mouse_grabbed and pygame.mouse.get_pressed(3)[0]:
            weapon = self.weapons.current_weapon
            if weapon.get("auto"):
                self._fire()

        self._collect_pickups()
        self._update_cameras(dt)

        # Enemies
        damage_events = self.enemies.update(
            dt, self.world_map, self.player.x, self.player.y,
            player_crouching=self.player.crouching,
        )
        for evt in damage_events:
            dmg = float(evt.get("damage", 0.0))
            if dmg > 0:
                applied = self.player.take_damage(dmg)
                if applied > 0:
                    self.stats["damage_taken"] += applied
                    self.damage_flash_time = 0.35
                    self._add_shake(0.2, 5.0)
                    self._sfx("hurt")
                    # Point the player at whoever hit them.
                    if "x" in evt and "y" in evt:
                        to_src = math.atan2(evt["y"] - self.player.y,
                                            evt["x"] - self.player.x)
                        rel = to_src - self.player.camera.angle
                        self.hit_indicator_angle = (rel + math.pi) % math.tau - math.pi
                        self.hit_indicator_time = 1.2

        self._play_enemy_events()

        # Interactables
        occupants = [(self.player.x, self.player.y)]
        occupants.extend((e.x, e.y) for e in self.enemies.alive_enemies)
        self.interactables.update_all(dt, self.world_map, occupants)

        # Triggers
        for i, trigger in enumerate(self.level.triggers):
            if trigger.fired or i in self.triggers_fired:
                continue
            dx = trigger.x - self.player.x
            dy = trigger.y - self.player.y
            if dx * dx + dy * dy <= trigger.radius * trigger.radius:
                trigger.fired = True
                self.triggers_fired.add(i)
                self._on_trigger(trigger)

        # Death check
        if not self.player.is_alive:
            self._enter_game_over("MISSION FAILED")
            self._sfx("hurt")
        else:
            self._update_self_destruct(dt)

    # Enemy event -> (sound, volume) for events that map one-to-one.
    _ENEMY_EVENT_SOUNDS = {
        "hurt": ("guard_pain", 1.0),
        "died": ("enemy_death", 1.0),
        "roared": ("heavy_roar", 1.0),
        "charge": ("heavy_charge", 1.0),
    }
    _ALERT_SOUNDS = {"guard": "guard_alert", "drone": "drone_hum", "heavy": "heavy_roar"}
    _ALERT_COOLDOWN = 1.5      # seconds, per enemy kind
    _ENEMY_SHOT_VOLUME = 0.6   # quieter than the player's own weapon
    _HEALTH_DROP_AMOUNT = 25.0
    _AMMO_DROP_ROUNDS = 10

    def _play_enemy_events(self) -> None:
        """Drain EnemyManager events: positional sounds and loot drops.

        Dropped pickups are added to the InteractableManager so they render and
        collect like level pickups, but they are not part of the save file and
        vanish on save/load.
        """
        drain = getattr(self.enemies, "drain_events", None)
        if drain is None or self.interactables is None:
            return
        for evt in drain():
            kind = str(evt.get("kind", ""))
            etype = evt.get("type")
            try:
                pos = (float(evt["x"]), float(evt["y"]))
            except (KeyError, TypeError, ValueError):
                pos = None
            if etype == "fired":
                self._sfx("pistol_shot", pos, self._ENEMY_SHOT_VOLUME)
            elif etype == "alerted":
                name = self._ALERT_SOUNDS.get(kind)
                last = self._alert_last.get(kind)
                if name and (last is None or self.game_time - last >= self._ALERT_COOLDOWN):
                    self._alert_last[kind] = self.game_time
                    self._sfx(name, pos)
            elif etype in self._ENEMY_EVENT_SOUNDS:
                name, vol = self._ENEMY_EVENT_SOUNDS[etype]
                self._sfx(name, pos, vol)
            elif etype == "drop" and pos is not None:
                if evt.get("item") == "health":
                    self.interactables.add_object(HealthPickup(
                        x=pos[0], y=pos[1], amount=self._HEALTH_DROP_AMOUNT))
                elif evt.get("item") == "ammo":
                    self.interactables.add_object(AmmoPickup(
                        x=pos[0], y=pos[1], weapon_slot=None,
                        rounds=self._AMMO_DROP_ROUNDS))

    def _update_terminal(self, dt: float) -> None:
        if self.interactables is None:
            self.state = GameState.PLAYING
            return
        self.interactables.update_terminals(dt)
        # If the terminal has been closed by other means, drop back.
        if not self.interactables.is_any_terminal_open():
            self.state = GameState.PLAYING
            self._grab_mouse(True)

    def _on_trigger(self, trigger: LevelTrigger) -> None:
        t = trigger.type
        if t == "extraction":
            self.state = GameState.LEVEL_COMPLETE
            self._grab_mouse(False)
            self._show_message("EXTRACTION SUCCESSFUL")
            try:
                _save_path().unlink(missing_ok=True)
            except OSError:
                pass
        elif t == "briefing":
            # Briefings are flavour text: show them, but keep the objective.
            text = trigger.props.get("text", "")
            if text:
                self._show_message(text, 4.0)
        elif t == "checkpoint":
            tag = trigger.props.get("tag", "Checkpoint")
            self._checkpoint(str(tag))
        elif t == "objective":
            text = trigger.props.get("text", "")
            if text:
                self.objective_text = text
                self._show_message(text, 4.0)
        elif t == "alarm":
            if self.enemies is not None and self.player is not None:
                self.enemies.trigger_alarm_all(self.player.x, self.player.y)
                self._sfx("alarm", self.interactables.alarm_position()
                          if self.interactables else None)
                self._show_message("ALARM TRIGGERED")
        elif t == "spawn_enemies":
            if self.enemies is not None:
                for raw_kind in trigger.props.get("enemies", []):
                    try:
                        kind = EnemyType[str(raw_kind).upper()]
                    except KeyError:
                        continue
                    self.enemies.add_enemy(Enemy(
                        etype=kind,
                        x=trigger.x,
                        y=trigger.y,
                        patrol_waypoints=[(trigger.x, trigger.y)],
                    ))
                self._show_message("HOSTILES INBOUND", 3.0)

    # ─── Drawing ───────────────────────────────────────

    def _draw(self) -> None:
        st = self.state
        if st == GameState.MAIN_MENU:
            self._draw_main_menu()
        elif st == GameState.SETTINGS:
            self._draw_settings()
        elif st in (GameState.PLAYING, GameState.TERMINAL, GameState.PAUSED):
            self._draw_world()
            if st == GameState.TERMINAL:
                self._draw_terminal_overlay()
            elif st == GameState.PAUSED:
                self._draw_pause_overlay()
        elif st == GameState.GAME_OVER:
            self._draw_world_dim()
            self._draw_game_over()
        elif st == GameState.LEVEL_COMPLETE:
            self._draw_world_dim()
            self._draw_level_complete()
        elif st == GameState.CUTSCENE:
            self._draw_cutscene()

        # Full-screen transition overlay
        if self.transition_alpha > 0.001:
            self._blit_tint(C_BLACK, int(255 * min(1.0, self.transition_alpha)))

    # -- World render --

    def _draw_world(self) -> None:
        assert self.player and self.renderer and self.hud and self.weapons
        # Recoil pitch bump → pitch_offset already in camera bob. Renderer reads horizon_shift.
        self.renderer.render(self.player.camera, self.world_map)
        # Sprites: enemies + level entity props
        sprites: list[Sprite] = []
        if self.enemies is not None:
            sprites.extend(self.enemies.get_sprites())
        if self.interactables is not None:
            for obj in self.interactables.objects:
                if isinstance(obj, Keycard) and not obj.collected:
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.4,
                                          tex_name=f"keycard_{obj.color.lower()}"))
                elif isinstance(obj, WeaponPickup) and not obj.collected:
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.5,
                                          tex_name=f"weapon_{obj.weapon_id.lower()}"))
                elif isinstance(obj, AmmoPickup) and not obj.collected:
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.4,
                                          tex_name="ammo_box"))
                elif isinstance(obj, HealthPickup) and not obj.collected:
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.35,
                                          tex_name="medkit"))
                elif isinstance(obj, HealthStation) and not obj.used:
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.6,
                                          tex_name="medkit"))
                elif isinstance(obj, Terminal):
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.6,
                                          tex_name="prop_terminal"))
                elif isinstance(obj, Vent):
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.5,
                                          tex_name="prop_vent"))
                elif isinstance(obj, AlarmPanel):
                    sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.5,
                                          tex_name="prop_alarm", grounded=False,
                                          v_offset=0.1))
            for cam in self.interactables.cameras:
                alert = cam.detection > 0.0 and not cam.disabled
                sprites.append(Sprite(x=cam.x, y=cam.y, kind="prop", scale=0.4,
                                      tex_name="prop_camera_alert" if alert else "prop_camera",
                                      grounded=False, v_offset=0.3))
        draw_sprites(self.renderer.frame, sprites, self.player.camera,
                     self.renderer.zbuffer,
                     horizon_shift=int(self.renderer.horizon_shift),
                     anim_time=self.game_time)
        self.renderer.present()

        # Screen shake — blit an offset copy of the framebuffer
        if self.shake_time > 0 and self.shake_magnitude > 0:
            ox = int(random.uniform(-self.shake_magnitude, self.shake_magnitude))
            oy = int(random.uniform(-self.shake_magnitude, self.shake_magnitude))
            if ox or oy:
                snapshot = self.screen.copy()
                self.screen.fill(C_BLACK)
                self.screen.blit(snapshot, (ox, oy))

        # First-person weapon viewmodel (over world, under HUD)
        self._draw_weapon()

        # HUD overlay
        self._sync_hud_state()
        extra = self._hud_prompt()
        self.hud.draw(self.screen, self.hud_state, extra_text=extra)

        # Objective (top-right)
        # Wrapped into the right-hand column so it never reaches the health bar.
        obj_y = 18
        for line in wrap_text(self.objective_text, self.font_sm, 400):
            obj_surf = self.font_sm.render(line, True, C_AMBER)
            self.screen.blit(obj_surf,
                             (config.SCREEN_WIDTH - obj_surf.get_width() - 20, obj_y))
            obj_y += obj_surf.get_height() + 2

        # Self-destruct timer (top-center)
        if self.self_destruct_remaining is not None:
            rem = self.self_destruct_remaining
            mins, secs = divmod(int(math.ceil(rem)), 60)
            colour = C_RED if rem < 60.0 else C_AMBER
            t_surf = self.font_lg.render(f"SELF DESTRUCT {mins:02d}:{secs:02d}", True, colour)
            self.screen.blit(t_surf, ((config.SCREEN_WIDTH - t_surf.get_width()) // 2, 90))

        # Camera detection warning
        if self.interactables is not None and self.interactables.camera_detection > 0.0:
            pct = int(self.interactables.camera_detection * 100)
            w_surf = self.font_sm.render(f"CAMERA DETECTING {pct}%", True, C_RED)
            y = 150 if self.self_destruct_remaining is not None else 90
            self.screen.blit(w_surf, ((config.SCREEN_WIDTH - w_surf.get_width()) // 2, y))

        # HUD messages (center-bottom)
        if self.hud_message_time > 0 and self.hud_message:
            lines = wrap_text(self.hud_message, self.font_md, config.SCREEN_WIDTH - 120)
            line_h = self.font_md.get_linesize()
            y = config.SCREEN_HEIGHT - 120 - (len(lines) - 1) * line_h
            for line in lines:
                msg_surf = self.font_md.render(line, True, C_GREEN)
                self.screen.blit(msg_surf,
                                 ((config.SCREEN_WIDTH - msg_surf.get_width()) // 2, y))
                y += line_h

        # Text-mode mini map
        if self.show_map:
            self._draw_minimap()

        # Muzzle flash bloom — subtle full-screen warm tint (the sprite in
        # _draw_weapon provides the localized flash).
        if self.muzzle_flash_time > 0:
            alpha = int(70 * (self.muzzle_flash_time / 0.06))
            self._blit_tint((255, 220, 140), alpha)

        # Damage flash (red vignette)
        if self.damage_flash_time > 0:
            self._draw_damage_flash()

        # Directional "hit from" marker
        if self.hit_indicator_time > 0:
            self._draw_hit_indicator()

        # Particles (screen-space)
        self.particles.draw(self.screen)

        # Interact prompt near crosshair (extra_text was passed to HUD; also
        # show a bigger version for clarity).
        prompt = self._interact_prompt_text()
        if prompt:
            surf = self.font_sm.render(prompt, True, C_WHITE)
            self.screen.blit(
                surf,
                ((config.SCREEN_WIDTH - surf.get_width()) // 2,
                 config.SCREEN_HEIGHT // 2 + 40),
            )

    def _draw_weapon(self) -> None:
        """Draw the first-person weapon viewmodel with idle bob + recoil kick."""
        if self.weapons is None or self.player is None:
            return
        weapon = self.weapons.current_weapon
        surf = assets.weapon_surface(str(weapon.get("id", "")))
        if surf is None:
            return

        # Scale the 128px viewmodel up so it reads at screen scale.
        scale = config.SCREEN_HEIGHT / 320.0
        sw = int(surf.get_width() * scale)
        sh = int(surf.get_height() * scale)
        # Nearest-neighbour keeps the pixel art crisp; cached per weapon.
        scaled = self._cached(
            ("vm", str(weapon.get("id", "")), sw, sh),
            lambda: pygame.transform.scale(surf, (sw, sh)))

        cam = self.player.camera
        # Idle/walk sway from the camera bob phase.
        moving = self.player.sprinting or self.player._moving
        sway = 1.6 if self.player.sprinting else 1.0
        bob_x = math.sin(cam.bob_time) * 10.0 * sway if moving else 0.0
        bob_y = abs(math.cos(cam.bob_time)) * 8.0 * sway if moving else 0.0
        # Recoil pushes the weapon down/back; reload dips it further.
        kick = self.weapons.pitch_bump * 5.0
        if self.weapons.reloading:
            kick += 40.0

        base_x = (config.SCREEN_WIDTH - sw) // 2 + int(bob_x)
        base_y = config.SCREEN_HEIGHT - sh + int(bob_y) + int(kick) + 20
        self.screen.blit(scaled, (base_x, base_y))

        # Localized muzzle flash sprite at the barrel tip.
        if self.muzzle_flash_time > 0:
            flash = assets.muzzle_surface()
            if flash is not None:
                fscale = min(1.0, self.muzzle_flash_time / 0.06)
                step = max(1, min(4, math.ceil(fscale * 4)))   # 4 discrete sizes
                fw = int(flash.get_width() * scale * (0.8 + 0.4 * step / 4))
                fh = int(flash.get_height() * scale * (0.8 + 0.4 * step / 4))
                if fw > 0 and fh > 0:
                    fsurf = self._cached(
                        ("flash", step, fw, fh),
                        lambda: pygame.transform.scale(flash, (fw, fh)))
                    fsurf.set_alpha(int(255 * fscale))
                    fx = base_x + sw // 2 - fw // 2
                    fy = base_y - fh // 3
                    self.screen.blit(fsurf, (fx, fy))

    def _sync_hud_state(self) -> None:
        """Fill self.hud_state from live player/weapon state."""
        assert self.player and self.weapons
        weapon = self.weapons.current_weapon
        self.hud_state.health = int(self.player.health)
        self.hud_state.max_health = int(self.player.max_health)
        self.hud_state.ammo = int(self.weapons.mag_ammo)
        self.hud_state.mag_size = int(weapon.get("mag_size") or 0)
        self.hud_state.reserve = int(self.weapons.reserve_ammo)
        self.hud_state.weapon_name = str(weapon.get("name", "")).upper()

    def _hud_prompt(self) -> str | None:
        # Sprint/reload state hint at the bottom
        if self.weapons is None or self.player is None:
            return None
        parts: list[str] = []
        if self.weapons.reloading:
            parts.append("RELOADING…")
        elif self.player.sprinting:
            parts.append("SPRINT")
        elif self.player.crouching:
            parts.append("CROUCH")
        if self.player.stamina < self.player.STAMINA_MAX * 0.25:
            parts.append(f"STAMINA {int(self.player.stamina):02d}")
        # Inventory
        inv = list(self.player._inventory)
        if inv:
            parts.append("KEYS: " + ",".join(k.replace("keycard_", "").upper() for k in inv))
        return " · ".join(parts) if parts else None

    def _interact_prompt_text(self) -> str:
        if self.interactables is None or self.player is None:
            return ""
        obj = self.interactables.check_interaction(self.player, self.world_map)
        if obj is None:
            return ""
        return obj.get_interact_prompt()

    def _draw_damage_flash(self) -> None:
        """Red vignette around edges when hit (prebuilt once, alpha per frame)."""
        t = max(0.0, min(1.0, self.damage_flash_time / 0.35))
        w, h = self.screen.get_size()
        edge_w = 80
        levels = 8
        level = max(1, min(levels, math.ceil(t * levels)))

        def build() -> pygame.Surface:
            xs = np.arange(w)
            ys = np.arange(h)
            dx = np.minimum(xs, w - 1 - xs)[:, None]
            dy = np.minimum(ys, h - 1 - ys)[None, :]
            d = np.minimum(dx, dy)
            a = np.clip(1.0 - d / edge_w, 0.0, 1.0) * (200.0 * level / levels)
            surf = pygame.Surface((w, h), pygame.SRCALPHA)
            surf.fill((200, 30, 30, 0))
            pygame.surfarray.pixels_alpha(surf)[:] = a.astype(np.uint8)
            return surf

        # Prebuilt per quantised intensity (per-pixel alpha only: the fast blit
        # path); only the four border strips are blitted.
        vignette = self._cached(("vignette", level, w, h), build)
        ew = min(edge_w, w // 2, h // 2)
        blit = self.screen.blit
        blit(vignette, (0, 0), (0, 0, w, ew))
        blit(vignette, (0, h - ew), (0, h - ew, w, ew))
        blit(vignette, (0, ew), (0, ew, ew, h - 2 * ew))
        blit(vignette, (w - ew, ew), (w - ew, ew, ew, h - 2 * ew))

    def _draw_hit_indicator(self) -> None:
        """Red wedge around the crosshair pointing toward the last attacker.

        The marker orbits the screen centre: straight up = ahead, sides = left/
        right, straight down = directly behind you. Turn toward it to find the
        threat you can't yet see.
        """
        cx = config.SCREEN_WIDTH // 2
        cy = config.SCREEN_HEIGHT // 2
        rel = self.hit_indicator_angle
        radius = min(config.SCREEN_WIDTH, config.SCREEN_HEIGHT) * 0.32
        # rel=0 -> up; +right; +/-pi -> down.
        ox = math.sin(rel)
        oy = -math.cos(rel)
        px = cx + ox * radius
        py = cy + oy * radius
        alpha = int(220 * min(1.0, self.hit_indicator_time / 1.2))

        # An arrowhead pointing outward from centre.
        size = 34.0
        tx, ty = ox, oy                 # outward
        nx, ny = -oy, ox                # perpendicular
        tip = (px + tx * size, py + ty * size)
        left = (px - tx * size * 0.4 + nx * size * 0.7,
                py - ty * size * 0.4 + ny * size * 0.7)
        right = (px - tx * size * 0.4 - nx * size * 0.7,
                 py - ty * size * 0.4 - ny * size * 0.7)
        # Draw into a small cached scratch surface covering the arrow only.
        pts = [tip, left, right]
        bx = int(min(p[0] for p in pts)) - 3
        by = int(min(p[1] for p in pts)) - 3
        bw = int(max(p[0] for p in pts)) + 3 - bx
        bh = int(max(p[1] for p in pts)) + 3 - by
        overlay = self._cached(("hit", 128, 128), lambda: pygame.Surface((128, 128), pygame.SRCALPHA))
        if bw <= 128 and bh <= 128:
            overlay.fill((0, 0, 0, 0))
            local = [(p[0] - bx, p[1] - by) for p in pts]
            pygame.draw.polygon(overlay, (230, 40, 40, alpha), local)
            pygame.draw.polygon(overlay, (255, 160, 160, alpha), local, 2)
            self.screen.blit(overlay, (bx, by), (0, 0, bw, bh))

    def _draw_world_dim(self) -> None:
        """Draw the last world frame dimmed (for game-over/level-complete)."""
        if self.renderer is not None and self.player is not None:
            # Render one more frame so we have something to show.
            try:
                self.renderer.render(self.player.camera, self.world_map)
                self.renderer.present()
            except Exception:
                self.screen.fill(C_BLACK)
        else:
            self.screen.fill(C_BLACK)
        self._blit_tint(C_BLACK, 180)

    # ── Minimap (text mode) ────────────────────────────

    def _draw_minimap(self) -> None:
        """Draw a small overhead map in the bottom-left corner.

        Kept clear of the top-right objective text and the top-left health bar.
        """
        if not self.world_map or self.player is None:
            return
        w = len(self.world_map[0])
        h = len(self.world_map)
        cell = 3
        pad = 20
        x0 = pad
        y0 = config.SCREEN_HEIGHT - h * cell - pad
        if self._minimap_surf is None or self._minimap_map != self.world_map:
            # Rebuild only when the map changed (doors open/close).
            bg = pygame.Surface((w * cell + 8, h * cell + 8), pygame.SRCALPHA)
            bg.fill((0, 0, 0, 180))
            for row in range(h):
                for col in range(w):
                    v = self.world_map[row][col]
                    color = (30, 60, 40) if v == 0 else (100, 180, 120)
                    pygame.draw.rect(bg, color,
                                     (4 + col * cell, 4 + row * cell, cell - 1, cell - 1))
            self._minimap_surf = bg
            self._minimap_map = [list(r) for r in self.world_map]
        self.screen.blit(self._minimap_surf, (x0 - 4, y0 - 4))
        # Player dot
        px = int(x0 + self.player.x * cell)
        py = int(y0 + self.player.y * cell)
        pygame.draw.circle(self.screen, C_AMBER, (px, py), 3)

    # ── Main menu draw ─────────────────────────────────

    def _draw_menu_background(self) -> None:
        self.screen.fill(C_MENU_BG)
        # Scanlines
        self.screen.blit(self._scanlines(100), (0, 0))

    def _draw_main_menu(self) -> None:
        self._draw_menu_background()
        title_img = assets.title_surface()
        if title_img is not None:
            scale = min(2.0, (config.SCREEN_WIDTH * 0.7) / title_img.get_width())
            tw = int(title_img.get_width() * scale)
            th = int(title_img.get_height() * scale)
            scaled = self._cached(("title", tw, th),
                                  lambda: pygame.transform.scale(title_img, (tw, th)))
            self.screen.blit(scaled, ((config.SCREEN_WIDTH - tw) // 2, 100))
        else:
            title = self.font_xl.render("BLACKSITE: ECHO", True, C_GREEN)
            # Chunky drop shadow
            shadow = self.font_xl.render("BLACKSITE: ECHO", True, C_GREEN_DIM)
            cx = (config.SCREEN_WIDTH - title.get_width()) // 2
            self.screen.blit(shadow, (cx + 4, 120 + 4))
            self.screen.blit(title, (cx, 120))

        subtitle = self.font_sm.render("v0.1 · signal recovery module",
                                       True, C_AMBER_DIM)
        self.screen.blit(subtitle,
                         ((config.SCREEN_WIDTH - subtitle.get_width()) // 2, 220))

        # Options
        options = self._main_menu_options()
        self.menu_options = options
        y = 340
        for i, label in enumerate(options):
            selected = (i == self.menu_index)
            color = C_GREEN if selected else C_GREEN_DIM
            prefix = ">" if selected else " "
            text = f"{prefix} {label}"
            surf = self.font_lg.render(text, True, color)
            self.screen.blit(surf,
                             ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += 64

        hint = self.font_sm.render(
            "W/S or ↑/↓ to select · ENTER to confirm · ESC to quit",
            True, C_AMBER_DIM)
        self.screen.blit(hint,
                         ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                          config.SCREEN_HEIGHT - 40))

    # ── Settings draw ──────────────────────────────────

    def _draw_settings(self) -> None:
        self._draw_menu_background()
        title = self.font_lg.render("SETTINGS", True, C_GREEN)
        self.screen.blit(title,
                         ((config.SCREEN_WIDTH - title.get_width()) // 2, 100))
        s = self.settings
        items = [
            ("Mouse Sensitivity", self._slider_str(s.mouse_sens)),
            ("Master Volume", self._slider_str(s.master_vol)),
            ("SFX Volume", self._slider_str(s.sfx_vol)),
            ("Music Volume", self._slider_str(s.music_vol)),
            ("Fullscreen", "[X]" if s.fullscreen else "[ ]"),
            ("Back", ""),
        ]
        y = 220
        for i, (label, val) in enumerate(items):
            selected = (i == self.settings_index)
            color = C_GREEN if selected else C_GREEN_DIM
            prefix = ">" if selected else " "
            text = f"{prefix} {label:<22} {val}"
            surf = self.font_md.render(text, True, color)
            self.screen.blit(surf,
                             ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += 48
        hint = self.font_sm.render(
            "←/→ to adjust · ENTER to confirm · ESC to go back",
            True, C_AMBER_DIM)
        self.screen.blit(hint,
                         ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                          config.SCREEN_HEIGHT - 40))

    @staticmethod
    def _slider_str(value: float) -> str:
        v = max(0.0, min(1.0, value))
        filled = int(round(v * 10))
        bar = "[" + "#" * filled + "-" * (10 - filled) + f"] {int(v * 100):3d}%"
        return bar

    # ── Pause overlay ──────────────────────────────────

    def _draw_pause_overlay(self) -> None:
        self._blit_tint(C_BLACK, 160)

        title = self.font_lg.render("PAUSED", True, C_GREEN)
        self.screen.blit(title,
                         ((config.SCREEN_WIDTH - title.get_width()) // 2, 120))
        y = 260
        for i, label in enumerate(self.menu_options):
            selected = (i == self.menu_index)
            color = C_GREEN if selected else C_GREEN_DIM
            prefix = ">" if selected else " "
            surf = self.font_md.render(f"{prefix} {label}", True, color)
            self.screen.blit(surf,
                             ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += 44

    # ── Terminal overlay ───────────────────────────────

    def _draw_terminal_overlay(self) -> None:
        if self.interactables is None:
            return
        screen_data = self.interactables.get_active_terminal_screen()
        if screen_data is None:
            return
        pad = 60
        w = config.SCREEN_WIDTH - pad * 2
        h = config.SCREEN_HEIGHT - pad * 2
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        surf.fill((0, 8, 4, 235))
        pygame.draw.rect(surf, C_GREEN, (0, 0, w, h), 3)
        self.screen.blit(surf, (pad, pad))

        # Wrap the FULL page text once (cached) and reveal by character count,
        # so lines never reflow while the typewriter effect runs.
        full = screen_data.full_text
        text_w = w - 60
        key = (full, text_w)
        if self._wrap_cache is None or self._wrap_cache[0] != key:
            self._wrap_cache = (key, wrap_spans(
                full, lambda s: self.font_md.size(s)[0], text_w))
        shown = len(screen_data.revealed_text)
        y = pad + 30
        for a, b in self._wrap_cache[1]:
            if a > shown:
                break
            line = full[a:min(b, shown)]
            line_surf = self.font_md.render(line, True, C_GREEN)
            self.screen.blit(line_surf, (pad + 30, y))
            y += line_surf.get_height() + 4
            if y > config.SCREEN_HEIGHT - pad - 40:
                break

        # Blinking cursor if still typing
        if not screen_data.text_fully_revealed:
            blink = int(time.time() * 3) % 2 == 0
            if blink:
                cursor = self.font_md.render("_", True, C_GREEN)
                self.screen.blit(cursor, (pad + 30, y))

        hint = self.font_sm.render(
            "SPACE/ENTER to advance · 1-4 to choose · E/ESC to close",
            True, C_AMBER)
        self.screen.blit(hint,
                         ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                          config.SCREEN_HEIGHT - pad + 4))

    # ── Game over / level complete ─────────────────────

    def _draw_game_over(self) -> None:
        title = self.font_xl.render(self.game_over_title, True, C_RED)
        cx = (config.SCREEN_WIDTH - title.get_width()) // 2
        self.screen.blit(title, (cx, 160))
        self._draw_stats_block(280)
        y = config.SCREEN_HEIGHT - 150
        for i, label in enumerate(self.game_over_options):
            selected = i == self.game_over_index
            surf = self.font_md.render(("> " if selected else "  ") + label, True,
                                       C_AMBER if selected else C_HUD)
            self.screen.blit(surf, ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += 40

    def _draw_level_complete(self) -> None:
        title = self.font_xl.render("EXTRACTION SUCCESSFUL", True, C_GREEN)
        cx = (config.SCREEN_WIDTH - title.get_width()) // 2
        self.screen.blit(title, (cx, 160))
        self._draw_stats_block(280)
        prompt = self.font_md.render("Press ENTER to continue", True, C_AMBER)
        self.screen.blit(prompt,
                         ((config.SCREEN_WIDTH - prompt.get_width()) // 2,
                          config.SCREEN_HEIGHT - 90))

    def _draw_stats_block(self, y0: int) -> None:
        elapsed = float(self.stats.get("elapsed", 0.0))
        mm = int(elapsed // 60)
        ss = int(elapsed % 60)
        rows = [
            f"Enemies neutralised : {self.stats.get('enemies_killed', 0)}",
            f"Items collected     : {self.stats.get('items_collected', 0)}",
            f"Shots fired         : {self.stats.get('shots_fired', 0)}",
            f"Damage taken        : {int(self.stats.get('damage_taken', 0))}",
            f"Time elapsed        : {mm:02d}:{ss:02d}",
        ]
        y = y0
        for row in rows:
            surf = self.font_md.render(row, True, C_GREEN)
            self.screen.blit(surf,
                             ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += 42

    # ── Cutscene ───────────────────────────────────────

    def _draw_cutscene(self) -> None:
        self.screen.fill(C_BLACK)
        # Slow fade-in as t rises
        alpha = min(1.0, self.cutscene_time * 0.6)
        y = 200
        for line in self.cutscene_lines:
            if not line:
                y += 24
                continue
            font = self.font_lg if line == "BLACKSITE: ECHO" else self.font_md
            color = C_GREEN if line == "BLACKSITE: ECHO" else C_AMBER
            surf = font.render(line, True, color)
            surf.set_alpha(int(alpha * 255))
            self.screen.blit(surf,
                             ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
            y += surf.get_height() + 12
        # Scanline overlay
        self.screen.blit(self._scanlines(90), (0, 0))


# ── Entry point ────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BLACKSITE: ECHO")
    parser.add_argument("--headless", action="store_true",
                        help="Run without a window (smoke test).")
    parser.add_argument("--frames", type=int, default=None,
                        help="Run for N frames then exit (for CI/tests).")
    args = parser.parse_args(argv)

    game = Game(headless=args.headless)
    return game.run(max_frames=args.frames)


if __name__ == "__main__":
    sys.exit(main())
