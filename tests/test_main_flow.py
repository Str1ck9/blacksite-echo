"""Headless tests for main.py flow: settings return, save validation, save round-trip."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
_TMP = tempfile.mkdtemp(prefix="blacksite-test-")
os.environ["BLACKSITE_DATA_DIR"] = _TMP

import pygame  # noqa: E402

import main  # noqa: E402
from game.enemies import AIState, Enemy, EnemyType  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


class MainFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="blacksite-case-")
        os.environ["BLACKSITE_DATA_DIR"] = self._tmp
        self.save_file = Path(self._tmp) / "save.json"
        self.game = main.Game(headless=True)

    def tearDown(self) -> None:
        pygame.quit()
        os.environ["BLACKSITE_DATA_DIR"] = _TMP
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _key(self, key: int) -> None:
        self.game._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=key))

    def _start_playing(self) -> None:
        self.game._start_new_game()
        self.game.state = main.GameState.PLAYING

    def test_save_path_honours_env(self) -> None:
        self.assertEqual(main._save_path(), self.save_file)

    def test_settings_from_main_menu_returns_to_menu_after_session(self) -> None:
        self._start_playing()
        self.game._return_to_main_menu()
        self.assertIsNone(self.game.player)
        self.assertIsNone(self.game.level)
        self.game._main_menu_activate("Settings")
        self.assertEqual(self.game.state, main.GameState.SETTINGS)
        self._key(pygame.K_ESCAPE)
        self.assertEqual(self.game.state, main.GameState.MAIN_MENU)

    def test_settings_from_pause_returns_to_pause(self) -> None:
        self._start_playing()
        self.game.state = main.GameState.PAUSED
        self.game.menu_options = ["Resume", "Settings", "Save", "Quit to Menu"]
        self.game.menu_index = 1
        self._key(pygame.K_RETURN)
        self.assertEqual(self.game.state, main.GameState.SETTINGS)
        self._key(pygame.K_ESCAPE)
        self.assertEqual(self.game.state, main.GameState.PAUSED)

    def test_quit_to_menu_clears_session(self) -> None:
        self._start_playing()
        self.game.state = main.GameState.PAUSED
        self.game.menu_options = ["Resume", "Settings", "Save", "Quit to Menu"]
        self.game.menu_index = 3
        self._key(pygame.K_RETURN)
        self.assertEqual(self.game.state, main.GameState.MAIN_MENU)
        for attr in ("player", "weapons", "enemies", "interactables", "level"):
            self.assertIsNone(getattr(self.game, attr))

    def test_new_game_with_save_requires_confirmation(self) -> None:
        self.save_file.write_text("{}")
        self.game._main_menu_activate("New Game")
        self.assertTrue(self.game._confirm_overwrite)
        self.assertIsNone(self.game.player)
        self.game._main_menu_activate("Overwrite save? No")
        self.assertFalse(self.game._confirm_overwrite)
        self.assertIsNone(self.game.player)
        self.game._main_menu_activate("New Game")
        self.game._main_menu_activate("Overwrite save? Yes")
        self.assertIsNotNone(self.game.player)

    def test_load_save_validation(self) -> None:
        self.assertIsNone(main.load_save())
        cases = ["[]", "42", "not json", json.dumps({"version": 2}), json.dumps({})]
        for text in cases:
            self.save_file.write_text(text)
            self.assertIsNone(main.load_save(), text)
        self.save_file.write_text(json.dumps({"version": 1, "player": 5, "weapons": []}))
        data = main.load_save()
        self.assertIsNotNone(data)
        self.assertNotIn("player", data)
        self.assertNotIn("weapons", data)

    def test_continue_with_bad_save_does_not_crash(self) -> None:
        self.save_file.write_text(json.dumps({"version": 1, "player": "x", "weapons": 3,
                                              "enemies": "oops", "stats": 1}))
        self.game._continue_game()
        self.assertIn(self.game.state, (main.GameState.PLAYING, main.GameState.MAIN_MENU))
        self.save_file.write_text("[1,2]")
        self.game._continue_game()  # must not raise

    def test_spawned_enemies_round_trip(self) -> None:
        self._start_playing()
        g = self.game
        base = len(g.enemies.all_enemies)
        g.enemies.add_enemy(Enemy(etype=EnemyType.GUARD, x=3.5, y=3.5))
        g.enemies.add_enemy(Enemy(etype=EnemyType.HEAVY, x=4.5, y=3.5))
        g.enemies.all_enemies[-1].health = 0.0
        g._checkpoint("test")
        saved = json.loads(self.save_file.read_text())
        self.assertEqual(saved["enemies"][-1]["etype"], "HEAVY")

        g._clear_session()
        g._continue_game()
        self.assertEqual(g.state, main.GameState.PLAYING)
        enemies = g.enemies.all_enemies
        self.assertEqual(len(enemies), base + 2)
        self.assertEqual(enemies[-2].etype, EnemyType.GUARD)
        self.assertEqual(enemies[-1].etype, EnemyType.HEAVY)
        self.assertEqual(enemies[-1].state, AIState.DEAD)


if __name__ == "__main__":
    unittest.main()
