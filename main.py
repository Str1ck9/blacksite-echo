"""
BLACKSITE: ECHO — Main Entry Point

Owns the Game coordinator: the state machine, input handling and per-frame
update. Everything else lives in sub-packages:

    game/save.py      paths, settings, save / load / apply
    game/session.py   level loading, level -> interactables / enemies bridge
    game/state.py     GameState enum
    ui/               menus, overlays, world view, text and particle helpers

Run:
    python main.py                               # normal windowed run
    python main.py --headless --frames 60        # smoke test (menu only)
    python main.py --headless --autostart --frames 120   # smoke test (gameplay)
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

# Make project root importable regardless of cwd.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pygame  # noqa: E402

import config  # noqa: E402
from engine.hud import HUD, HUDState  # noqa: E402
from engine.renderer import Renderer  # noqa: E402
from game.audio import AudioManager  # noqa: E402
from game.bindings import resolve_key as _resolve_key  # noqa: E402
from game.enemies import Enemy, EnemyManager, EnemyType  # noqa: E402
from game.interact import (  # noqa: E402
    AmmoPickup,
    Door,
    DoorState,
    HealthPickup,
    HealthStation,
    InteractableManager,
    Keycard,
    Terminal,
    TerminalScreen,
    WeaponPickup,
)
from game.player import Player  # noqa: E402
from game.save import (  # noqa: E402
    Settings,
    apply_save,
    delete_save,
    has_save,
    load_save,
    save_game,
)
from game.save import (
    save_path as _save_path,
)
from game.session import build_enemies, build_interactables, load_level  # noqa: E402
from game.state import GameState  # noqa: E402
from game.weapons import WEAPON_DEFS, WeaponState  # noqa: E402
from level.map import LevelTrigger, MapData  # noqa: E402
from ui import menus, overlays, world_view  # noqa: E402
from ui.cache import UICache  # noqa: E402
from ui.particles import ParticleSystem  # noqa: E402
from ui.text import wrap_spans, wrap_text  # noqa: E402
from ui.theme import C_BLACK, make_fonts, set_display_mode  # noqa: E402

# Re-exported so existing imports (and tests) of main.<name> keep working.
__all__ = [
    "Game", "GameState", "DoorState", "Door", "Settings", "apply_save",
    "build_enemies", "build_interactables", "load_level", "load_save",
    "save_game", "wrap_spans", "wrap_text", "main",
]

logger = logging.getLogger("blacksite")

SELF_DESTRUCT_SECONDS = 300.0
FRAGMENTS_REQUIRED = 3

PAUSE_OPTIONS = ["Resume", "Settings", "Save", "Quit to Menu"]
SETTINGS_ITEMS = ["Mouse Sensitivity", "Master Volume", "SFX Volume",
                  "Music Volume", "Fullscreen", "Back"]


class Game:
    def __init__(self, headless: bool = False, autostart: bool = False) -> None:
        self.headless = headless
        if headless:
            os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

        pygame.init()

        self.settings = Settings.load()
        self.screen = set_display_mode(self.settings.fullscreen, headless)
        pygame.display.set_caption(config.TITLE)
        self.clock = pygame.time.Clock()

        self.fonts = make_fonts()
        self.ui = UICache()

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

        # Resolved key bindings (honour config.KEY_* instead of hardcoding).
        self.k_pause = _resolve_key(config.KEY_PAUSE, pygame.K_ESCAPE)
        self.k_map = _resolve_key(config.KEY_MAP, pygame.K_m)
        self.k_reload = _resolve_key(config.KEY_RELOAD, pygame.K_r)
        self.k_fire = _resolve_key(config.KEY_FIRE, pygame.K_SPACE)
        self.k_interact = _resolve_key(config.KEY_INTERACT, pygame.K_e)
        self.k_weapons = [
            _resolve_key(getattr(config, f"KEY_WEAPON_{i}", str(i)), getattr(pygame, f"K_{i}"))
            for i in range(1, 5)
        ]
        self.k_mouse_release = _resolve_key(
            getattr(config, "KEY_MOUSE_RELEASE", "tab"), pygame.K_TAB)

        if autostart:
            self._autostart()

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
                logger.warning("Audio init failed: %s", e)
                self.audio = None

    def _autostart(self) -> None:
        """Skip menu and cutscene: begin a new game directly in PLAYING.

        No "Level Start" checkpoint is written, so smoke runs never clobber a
        real save.
        """
        self._start_new_game()
        self.state = GameState.PLAYING
        self.transition_alpha = 0.0
        self.transition_target = 0.0
        self._grab_mouse(True)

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
                logger.warning("Ambient audio failed: %s", e)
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
            "CONTROLS",
            "WASD move   Mouse look   SPACE / Left-click fire",
            "R reload   1-4 weapons   E use   Shift sprint   Ctrl crouch",
            "M map   Tab free mouse   Esc pause",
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
            logger.error("Save apply failed: %r", e)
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
        logger.debug("HUD: %s", msg)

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
        self.menu_options = list(PAUSE_OPTIONS)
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
            elif k == self.k_fire:
                self._fire()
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
            self._add_shake(*config.SHAKE_MELEE)
        else:
            self._sfx(sound_map.get(weapon["id"], "pistol_shot"))
            self.muzzle_flash_time = config.MUZZLE_FLASH_TIME
            self._add_shake(*config.SHAKE_FIRE)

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
                max_range=config.ENEMY_HIT_MAX_RANGE,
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
        items = SETTINGS_ITEMS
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
            self.menu_options = list(PAUSE_OPTIONS)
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
                screen.reveal_all()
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
        self, screen: TerminalScreen, terminal: Terminal | None, key: str,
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
            self._add_shake(*config.SHAKE_EXPLOSION)
            self._enter_game_over("SIGNAL CONSUMED")
            return True
        if remaining < 10.0:
            sec = int(math.ceil(remaining))
            if sec != self._beep_second:
                self._beep_second = sec
                self._sfx("countdown_beep")
        return False

    def _collect_pickups(self) -> None:
        """Auto-collect floor pickups within ``config.PICKUP_RADIUS`` of the player."""
        assert self.player and self.weapons and self.interactables
        for obj in self.interactables.pickups_in_range(self.player, config.PICKUP_RADIUS):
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

        # Auto-fire for SMG when holding LMB or the fire key
        if (self.mouse_grabbed and pygame.mouse.get_pressed(3)[0]) or keys[self.k_fire]:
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
                    self.damage_flash_time = config.DAMAGE_FLASH_TIME
                    self._add_shake(*config.SHAKE_HURT)
                    self._sfx("hurt")
                    # Point the player at whoever hit them.
                    if "x" in evt and "y" in evt:
                        to_src = math.atan2(evt["y"] - self.player.y,
                                            evt["x"] - self.player.x)
                        rel = to_src - self.player.camera.angle
                        self.hit_indicator_angle = (rel + math.pi) % math.tau - math.pi
                        self.hit_indicator_time = config.HIT_INDICATOR_TIME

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
            delete_save()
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
            self.menu_options = self._main_menu_options()
            menus.draw_main_menu(self, self.menu_options)
        elif st == GameState.SETTINGS:
            menus.draw_settings(self)
        elif st in (GameState.PLAYING, GameState.TERMINAL, GameState.PAUSED):
            world_view.draw_world(self)
            if st == GameState.TERMINAL:
                overlays.draw_terminal_overlay(self)
            elif st == GameState.PAUSED:
                menus.draw_pause_overlay(self)
        elif st == GameState.GAME_OVER:
            overlays.draw_world_dim(self)
            overlays.draw_game_over(self)
        elif st == GameState.LEVEL_COMPLETE:
            overlays.draw_world_dim(self)
            overlays.draw_level_complete(self)
        elif st == GameState.CUTSCENE:
            menus.draw_cutscene(self)

        # Full-screen transition overlay
        if self.transition_alpha > 0.001:
            self.ui.blit_tint(self.screen, C_BLACK, int(255 * min(1.0, self.transition_alpha)))


# ── Entry point ────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BLACKSITE: ECHO")
    parser.add_argument("--headless", action="store_true",
                        help="Run without a window (smoke test).")
    parser.add_argument("--frames", type=int, default=None,
                        help="Run for N frames then exit (for CI/tests).")
    parser.add_argument("--autostart", action="store_true",
                        help="Skip the menu and cutscene: start a new game in PLAYING "
                             "(writes no checkpoint).")
    parser.add_argument("--seed", type=int, default=None,
                        help="Seed the random number generators for reproducible runs.")
    parser.add_argument("--verbose", action="store_true",
                        help="Debug logging (includes every HUD message).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="[%(name)s] %(message)s",
    )
    if args.seed is not None:
        random.seed(args.seed)
        np.random.seed(args.seed)
    game = Game(headless=args.headless, autostart=args.autostart)
    return game.run(max_frames=args.frames)


if __name__ == "__main__":
    sys.exit(main())
