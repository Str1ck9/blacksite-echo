"""Phase 2 flow tests: terminal puzzles, comms fragments, countdown, cameras, pickups."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
_TMP = tempfile.mkdtemp(prefix="blacksite-p2-")
os.environ["BLACKSITE_DATA_DIR"] = _TMP

import pygame  # noqa: E402

import main  # noqa: E402
from game.interact import (  # noqa: E402
    AmmoPickup,
    Door,
    DoorState,
    HealthStation,
    Keycard,
    SecurityCamera,
    Terminal,
    WeaponPickup,
    make_power_routing_terminal,
)
from game.weapons import WEAPON_DEFS  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="blacksite-p2-case-")
        os.environ["BLACKSITE_DATA_DIR"] = self._tmp
        self.game = main.Game(headless=True)
        self.game._start_new_game()
        self.game.state = main.GameState.PLAYING

    def tearDown(self) -> None:
        pygame.quit()
        os.environ["BLACKSITE_DATA_DIR"] = _TMP
        shutil.rmtree(self._tmp, ignore_errors=True)

    def key(self, k: int) -> None:
        self.game._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=k))

    def terminal(self, script: str) -> Terminal:
        for obj in self.game.interactables.objects:
            if isinstance(obj, Terminal) and obj.script == script:
                return obj
        self.fail(f"no terminal with script {script}")

    def open_terminal(self, term: Terminal) -> None:
        term.interact()
        self.game.state = main.GameState.TERMINAL
        scr = term.term_screen
        scr.update(1e6)

    def finish_terminal(self, term: Terminal) -> None:
        """Read through a single-page lore terminal."""
        self.open_terminal(term)
        self.key(pygame.K_SPACE)

    def place_player(self, x: float, y: float) -> None:
        self.game.player.x = x
        self.game.player.y = y


class TerminalPuzzleTests(_Base):
    def _power_terminal(self) -> Terminal:
        term = make_power_routing_terminal()
        term.script = "terminal_power_route"
        self.game.interactables.add_object(term, "test_power")
        self.open_terminal(term)
        return term

    def test_space_does_not_skip_choice_page(self) -> None:
        term = self._power_terminal()
        self.key(pygame.K_SPACE)
        self.key(pygame.K_RETURN)
        self.assertEqual(term.term_screen.current_page_index, 0)
        self.assertFalse(term.completed)

    def test_wrong_choice_denied_and_stays(self) -> None:
        term = self._power_terminal()
        self.key(pygame.K_1)
        self.assertEqual(self.game.hud_message, "[TERMINAL] ACCESS DENIED")
        self.assertEqual(term.term_screen.current_page_index, 0)
        self.assertFalse(term.completed)

    def test_correct_choice_advances_and_completes(self) -> None:
        term = self._power_terminal()
        self.key(pygame.K_2)
        self.assertEqual(term.term_screen.current_page_index, 1)
        self.assertTrue(term.completed)
        term.term_screen.update(1e6)
        self.key(pygame.K_SPACE)
        self.assertEqual(self.game.state, main.GameState.PLAYING)

    def test_no_correct_choice_accepts_any(self) -> None:
        from game.interact import TerminalPage
        term = Terminal(x=0, y=0, pages=[
            TerminalPage(lines=["x"], choices={"1": "a", "2": "b"}),
            TerminalPage(lines=["done"]),
        ])
        self.game.interactables.add_object(term, "test_any")
        self.open_terminal(term)
        self.key(pygame.K_1)
        self.assertEqual(term.term_screen.current_page_index, 1)

    def test_closing_early_does_not_complete(self) -> None:
        term = self._power_terminal()
        self.key(pygame.K_1)
        self.key(pygame.K_e)
        self.assertFalse(term.completed)


class FragmentCountdownTests(_Base):
    def blast(self) -> Door:
        door = self.game.interactables.get_door("blast_door")
        self.assertIsNotNone(door)
        return door

    def test_blast_door_requires_all_fragments(self) -> None:
        door = self.blast()
        door.state = DoorState.LOCKED
        player = self.game.player
        for n, script in enumerate(("terminal_comms_1", "terminal_comms_2"), start=1):
            self.finish_terminal(self.terminal(script))
            self.assertEqual(self.game.hud_message, f"FRAGMENT {n}/3")
            self.assertTrue(door.interact(player, self.game.world_map).startswith("DOOR LOCKED"))
        self.assertIsNone(self.game.self_destruct_remaining)
        self.finish_terminal(self.terminal("terminal_comms_3"))
        self.assertEqual(len(self.game.comms_fragments), 3)
        self.assertEqual(self.game.self_destruct_remaining, main.SELF_DESTRUCT_SECONDS)
        self.assertIn("UNLOCKED", door.interact(player, self.game.world_map))
        self.assertEqual(door.state, DoorState.OPEN)

    def test_fragment_idempotent(self) -> None:
        term = self.terminal("terminal_comms_1")
        self.finish_terminal(term)
        self.game._script_comms_fragment("comms_1")
        self.assertEqual(len(self.game.comms_fragments), 1)

    def test_countdown_expiry_game_over(self) -> None:
        self.game._start_self_destruct(5.0)
        self.assertFalse(self.game._update_self_destruct(4.0))
        self.assertAlmostEqual(self.game.self_destruct_remaining, 1.0)
        self.assertTrue(self.game._update_self_destruct(1.5))
        self.assertEqual(self.game.state, main.GameState.GAME_OVER)
        self.assertEqual(self.game.game_over_title, "SIGNAL CONSUMED")

    def test_countdown_ticks_in_update_playing(self) -> None:
        self.game._start_self_destruct(10.0)
        self.game._update_playing(0.5)
        self.assertLess(self.game.self_destruct_remaining, 10.0)

    def test_fragments_and_timer_round_trip(self) -> None:
        for script in ("terminal_comms_1", "terminal_comms_2", "terminal_comms_3"):
            self.finish_terminal(self.terminal(script))
        self.game.self_destruct_remaining = 123.0
        self.game._checkpoint("test")
        g2 = main.Game(headless=True)
        try:
            g2._continue_game()
            self.assertEqual(g2.comms_fragments, {"comms_1", "comms_2", "comms_3"})
            self.assertEqual(g2.self_destruct_remaining, 123.0)
            self.assertIsNotNone(g2.interactables.get_door("blast_door").unlock_condition)
        finally:
            pass

    def test_game_over_retry_and_menu(self) -> None:
        self.game._checkpoint("test")
        self.game._enter_game_over("MISSION FAILED")
        self.assertEqual(self.game.game_over_options, ["Retry from checkpoint", "Main Menu"])
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.state, main.GameState.PLAYING)
        self.game._enter_game_over("MISSION FAILED")
        self.key(pygame.K_DOWN)
        self.key(pygame.K_RETURN)
        self.assertEqual(self.game.state, main.GameState.MAIN_MENU)

    def test_game_over_without_save_only_menu(self) -> None:
        main._save_path().unlink(missing_ok=True)
        self.game._enter_game_over()
        self.assertEqual(self.game.game_over_options, ["Main Menu"])


class CameraTests(_Base):
    def _setup(self) -> tuple[SecurityCamera, SimpleNamespace, list[list[int]]]:
        world = [[1] * 12 for _ in range(5)]
        for x in range(1, 11):
            for y in range(1, 4):
                world[y][x] = 0
        cam = SecurityCamera(x=1.5, y=2.5, angle=0.0)
        player = SimpleNamespace(x=8.5, y=2.5, crouching=False)
        return cam, player, world

    def test_standing_ramp(self) -> None:
        cam, player, world = self._setup()
        self.assertFalse(cam.update(0.4, player, world))
        self.assertAlmostEqual(cam.detection, 0.5)
        self.assertTrue(cam.update(0.5, player, world))
        self.assertEqual(cam.detection, 1.0)

    def test_crouching_slower(self) -> None:
        cam, player, world = self._setup()
        player.crouching = True
        self.assertFalse(cam.update(1.0, player, world))
        self.assertAlmostEqual(cam.detection, 1.0 / 1.5)
        self.assertTrue(cam.update(0.6, player, world))

    def test_decay_when_unseen(self) -> None:
        cam, player, world = self._setup()
        cam.update(0.4, player, world)
        player.y = 20.0  # out of range
        cam.update(0.25, player, world)
        self.assertAlmostEqual(cam.detection, 0.25)
        cam.update(5.0, player, world)
        self.assertEqual(cam.detection, 0.0)

    def test_disabled_resets(self) -> None:
        cam, player, world = self._setup()
        cam.update(0.4, player, world)
        cam.disabled = True
        self.assertFalse(cam.update(0.1, player, world))
        self.assertEqual(cam.detection, 0.0)

    def test_main_alert_sfx_once_and_alarm(self) -> None:
        cam, player, world = self._setup()
        g = self.game
        g.interactables._cameras = [cam]
        g.world_map = world
        g.player.x, g.player.y = 8.5, 2.5
        played: list[str] = []
        g._sfx = lambda name, position=None: played.append(name)  # type: ignore[method-assign]
        g._update_cameras(0.2)
        g._update_cameras(0.2)
        self.assertEqual(played.count("camera_alert"), 1)
        self.assertGreater(g.interactables.camera_detection, 0.0)
        g._update_cameras(0.5)
        self.assertEqual(cam.detection, 1.0)


class PickupTests(_Base):
    def _add(self, obj):
        self.game.interactables.add_object(obj)
        return obj

    def test_keycard_auto_collect_no_prompt(self) -> None:
        card = self._add(Keycard(x=5.0, y=5.0, color="red"))
        self.assertEqual(card.get_interact_prompt(), "")
        self.place_player(5.3, 5.0)
        self.game._collect_pickups()
        self.assertTrue(card.collected)
        self.assertTrue(self.game.player.has_item("keycard_red"))

    def test_out_of_range_not_collected(self) -> None:
        card = self._add(Keycard(x=5.0, y=5.0))
        self.place_player(5.9, 5.0)
        self.game._collect_pickups()
        self.assertFalse(card.collected)

    def test_weapon_auto_collect_and_equip(self) -> None:
        wp = self._add(WeaponPickup(x=6.0, y=6.0, weapon_id="shotgun"))
        slot = next(i for i, w in enumerate(WEAPON_DEFS) if w["id"] == "shotgun")
        self.assertNotIn(slot, self.game.weapons.unlocked_slots)
        self.place_player(6.0, 6.2)
        self.game._collect_pickups()
        self.assertTrue(wp.collected)
        self.assertIn(slot, self.game.weapons.unlocked_slots)
        self.assertEqual(self.game.weapons.current_index, slot)

    def test_ammo_collected_only_if_room(self) -> None:
        w = self.game.weapons
        slot = next(i for i, d in enumerate(WEAPON_DEFS) if d["id"] == "pistol")
        w.unlock_weapon(slot)
        w.switch_weapon(slot)
        box = self._add(AmmoPickup(x=7.0, y=7.0, weapon_slot=slot, rounds=10))
        self.place_player(7.0, 7.0)
        w._reserve[slot] = WEAPON_DEFS[slot]["max_ammo"]
        self.game._collect_pickups()
        self.assertFalse(box.collected)
        self.assertEqual(self.game.hud_message, "AMMO FULL")
        w._reserve[slot] = 0
        self.game._collect_pickups()
        self.assertTrue(box.collected)
        self.assertEqual(w.reserve_ammo_for_slot(slot), 10)

    def test_check_interaction_ignores_pickups(self) -> None:
        self._add(Keycard(x=5.0, y=5.0))
        self.place_player(4.0, 5.0)
        self.game.player.camera.angle = 0.0
        obj = self.game.interactables.check_interaction(self.game.player, self.game.world_map)
        self.assertNotIsInstance(obj, Keycard)

    def test_health_station_refuses_at_full(self) -> None:
        station = HealthStation(x=1.0, y=1.0)
        player = self.game.player
        self.assertEqual(station.interact(player), "HEALTH FULL")
        self.assertFalse(station.used)
        player.take_damage(40)
        self.assertIn("restored", station.interact(player))
        self.assertTrue(station.used)


if __name__ == "__main__":
    unittest.main()
