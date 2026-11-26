"""Tests for noise-alert persistence, reload() result, and per-weapon cooldowns."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import config
from game.enemies import AIState, Enemy, EnemyManager, EnemyType, NoiseEvent
from game.weapons import WeaponState

OPEN_MAP = [[0] * 30 for _ in range(30)]
FAR_PLAYER = (28.0, 28.0)


def _enemy() -> Enemy:
    e = Enemy(EnemyType.GUARD, 5.0, 5.0)
    e.patrol_waypoints = [(5.0, 5.0)]
    return e


class AlertTests(unittest.TestCase):
    def _noise(self, x: float, y: float) -> list[NoiseEvent]:
        return [NoiseEvent(x=x, y=y, radius=50.0)]

    def test_alert_persists_and_moves(self) -> None:
        e = _enemy()
        e.hearing_range = 50.0
        e.update(0.016, OPEN_MAP, *FAR_PLAYER, self._noise(15.0, 5.0))
        self.assertEqual(e.state, AIState.ALERT)
        x0 = e.x
        for _ in range(30):
            e.update(0.016, OPEN_MAP, *FAR_PLAYER, [])
        self.assertEqual(e.state, AIState.ALERT)
        self.assertGreater(e.x, x0)

    def test_alert_expires_to_search_then_patrol(self) -> None:
        e = _enemy()
        e.hearing_range = 50.0
        e.move_speed = 0.0
        e.update(0.016, OPEN_MAP, *FAR_PLAYER, self._noise(15.0, 5.0))
        e.update(config.AI_ALERT_FADE + 0.1, OPEN_MAP, *FAR_PLAYER, [])
        self.assertEqual(e.state, AIState.SEARCH)
        self.assertEqual(e._last_known_player, (15.0, 5.0))
        e.update(config.AI_SEARCH_TIME + 0.1, OPEN_MAP, *FAR_PLAYER, [])
        self.assertEqual(e.state, AIState.PATROL)

    def test_alert_arrival_goes_to_search(self) -> None:
        e = _enemy()
        e.hearing_range = 50.0
        e.update(0.016, OPEN_MAP, *FAR_PLAYER, self._noise(5.2, 5.0))
        e.update(0.016, OPEN_MAP, *FAR_PLAYER, [])
        self.assertEqual(e.state, AIState.SEARCH)

    def test_alarm_sets_timer(self) -> None:
        m = EnemyManager([_enemy()])
        m.trigger_alarm_all(20.0, 20.0)
        e = m.all_enemies[0] if not callable(m.all_enemies) else m.all_enemies()[0]
        self.assertEqual(e.state, AIState.ALERT)
        self.assertEqual(e._alert_timer, config.AI_ALERT_FADE)


class WeaponTests(unittest.TestCase):
    def test_reload_return_values(self) -> None:
        ws = WeaponState(starting_weapon=1)
        self.assertFalse(ws.reload())  # full mag
        ws._mag[1] -= 2
        self.assertTrue(ws.reload())
        self.assertFalse(ws.reload())  # already reloading
        ws.cancel_reload()
        ws._reserve[1] = 0
        self.assertFalse(ws.reload())  # no reserve
        self.assertFalse(WeaponState(starting_weapon=0).reload())  # melee

    def test_switch_preserves_cooldown(self) -> None:
        ws = WeaponState(starting_weapon=2)
        self.assertEqual(len(ws.fire(OPEN_MAP, 5.0, 5.0, 0.0)) > 0, True)
        cd = ws.cooldown
        self.assertGreater(cd, 0)
        ws.update(0.1)
        self.assertTrue(ws.switch_weapon(1))
        ws.update(ws.SWITCH_COOLDOWN)
        self.assertTrue(ws.switch_weapon(2))
        ws.update(ws.SWITCH_COOLDOWN)
        self.assertGreater(ws.cooldown, 0)
        self.assertEqual(ws.fire(OPEN_MAP, 5.0, 5.0, 0.0), [])
        # remaining = fire_rate - total elapsed (0.1 + 0.3 + 0.3)
        self.assertAlmostEqual(ws.cooldown, max(0.0, cd - 0.7), places=6)


if __name__ == "__main__":
    unittest.main()
