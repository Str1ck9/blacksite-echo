"""Phase 5 tests: public state accessors, autostart, CLI flags."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
_TMP = tempfile.mkdtemp(prefix="blacksite-p5-")
os.environ["BLACKSITE_DATA_DIR"] = _TMP

import main  # noqa: E402
from game.interact import Terminal, TerminalPage, TerminalScreen  # noqa: E402
from game.player import Player  # noqa: E402
from game.weapons import WeaponState  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


class StateRoundTripTests(unittest.TestCase):
    def test_player_round_trip_and_bad_values(self) -> None:
        p = Player(x=3.5, y=3.5, angle_deg=10.0)
        p.add_item("keycard_blue")
        p.take_damage(30)
        data = p.to_dict()
        q = Player(x=1.5, y=1.5, angle_deg=0.0)
        q.from_dict(data)
        self.assertEqual((q.x, q.y, q.health, q.inventory), (3.5, 3.5, 70.0, ("keycard_blue",)))
        q.from_dict({"x": "nan", "health": 1e9, "inventory": "bad"})
        self.assertEqual(q.x, 3.5)
        self.assertEqual(q.health, q.max_health)
        self.assertEqual(q.inventory, ())

    def test_weapon_round_trip(self) -> None:
        w = WeaponState(starting_weapon=1)
        w.fire([[0] * 5 for _ in range(5)], 2.5, 2.5, 0.0, enemies=[])
        data = w.to_dict()
        v = WeaponState(starting_weapon=0, unlocked_slots={0})
        v.from_dict(data)
        self.assertEqual(v.to_dict(), data)

    def test_terminal_reveal_all(self) -> None:
        screen = TerminalScreen()
        screen.open_terminal([TerminalPage(lines=["hello world"])])
        self.assertFalse(screen.text_fully_revealed)
        screen.reveal_all()
        self.assertTrue(screen.text_fully_revealed)
        self.assertEqual(screen.revealed_text, "hello world")
        self.assertIsInstance(Terminal(x=0, y=0).term_screen, TerminalScreen)


class AutostartTests(unittest.TestCase):
    def test_autostart_begins_playing_and_runs(self) -> None:
        game = main.Game(headless=True, autostart=True)
        self.assertEqual(game.state, main.GameState.PLAYING)
        self.assertIsNotNone(game.player)
        self.assertEqual(game.run(max_frames=10), 0)

    def test_cli_flags(self) -> None:
        self.assertEqual(main.main(["--headless", "--autostart", "--frames", "5", "--seed", "3"]), 0)


if __name__ == "__main__":
    unittest.main()
