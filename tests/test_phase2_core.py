"""Phase 2 core tests: ammo economy, key bindings, lean, enemy stealth."""

from __future__ import annotations

import math
import os
import unittest
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402

import config  # noqa: E402
from game.bindings import resolve_key  # noqa: E402
from game.enemies import AIState, Enemy, EnemyManager, EnemyType  # noqa: E402
from game.player import Player  # noqa: E402
from game.weapons import WeaponState  # noqa: E402


class _Keys:
    def __init__(self, *keys: int) -> None:
        self._down = set(keys)

    def __getitem__(self, key: int) -> bool:
        return key in self._down


def _open_map(n: int = 20) -> list[list[int]]:
    m = [[0] * n for _ in range(n)]
    for i in range(n):
        m[0][i] = m[n - 1][i] = m[i][0] = m[i][n - 1] = 1
    return m


class AmmoEconomyTests(unittest.TestCase):
    def test_locked_weapons_start_empty(self) -> None:
        ws = WeaponState(starting_weapon=0, unlocked_slots={0})
        for slot in (1, 2, 3):
            self.assertEqual(ws.mag_ammo_for_slot(slot), 0)
            self.assertEqual(ws.reserve_ammo_for_slot(slot), 0)

    def test_unlock_grants_mag_and_pickup_reserve(self) -> None:
        ws = WeaponState(starting_weapon=0, unlocked_slots={0})
        self.assertTrue(ws.unlock_weapon(1))
        self.assertEqual(ws.mag_ammo_for_slot(1), config.PISTOL_MAG_SIZE)
        self.assertEqual(ws.reserve_ammo_for_slot(1), config.PISTOL_PICKUP_RESERVE)
        self.assertTrue(ws.unlock_weapon(2))
        self.assertEqual(ws.reserve_ammo_for_slot(2), config.SHOTGUN_PICKUP_RESERVE)
        self.assertTrue(ws.unlock_weapon(3))
        self.assertEqual(ws.reserve_ammo_for_slot(3), config.SMG_PICKUP_RESERVE)

    def test_second_unlock_does_not_regrant(self) -> None:
        ws = WeaponState(starting_weapon=0, unlocked_slots={0})
        ws.unlock_weapon(1)
        ws._mag[1] = 3
        ws._reserve[1] = 0
        self.assertFalse(ws.unlock_weapon(1))
        self.assertEqual(ws.mag_ammo_for_slot(1), 3)
        self.assertEqual(ws.reserve_ammo_for_slot(1), 0)

    def test_default_state_keeps_full_ammo(self) -> None:
        ws = WeaponState()
        self.assertEqual(ws.mag_ammo_for_slot(1), config.PISTOL_MAG_SIZE)
        self.assertEqual(ws.reserve_ammo_for_slot(1), config.PISTOL_MAX_AMMO)

    def test_starting_ranged_weapon_is_loaded(self) -> None:
        ws = WeaponState(starting_weapon=1, unlocked_slots={0})
        self.assertEqual(ws.mag_ammo_for_slot(1), config.PISTOL_MAG_SIZE)

    def test_invalid_slot_unlock(self) -> None:
        ws = WeaponState(unlocked_slots={0})
        self.assertFalse(ws.unlock_weapon(99))


class BindingTests(unittest.TestCase):
    def test_resolve_key_aliases_and_fallback(self) -> None:
        self.assertEqual(resolve_key("lctrl", 0), pygame.K_LCTRL)
        self.assertEqual(resolve_key("lshift", 0), pygame.K_LSHIFT)
        self.assertEqual(resolve_key("W", 0), pygame.K_w)
        self.assertEqual(resolve_key("bogus-key", 42), 42)
        self.assertEqual(resolve_key(None, 7), 7)  # type: ignore[arg-type]

    def test_player_honours_rebinds(self) -> None:
        with mock.patch.object(config, "KEY_FORWARD", "i"):
            p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        p.update(0.1, _Keys(pygame.K_w), None, wm)
        self.assertAlmostEqual(p.x, 5.5)  # old key does nothing
        p.update(0.1, _Keys(pygame.K_i), None, wm)
        self.assertGreater(p.x, 5.5)

    def test_default_bindings_still_work(self) -> None:
        p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        p.update(0.1, _Keys(pygame.K_LCTRL), None, wm)
        self.assertTrue(p.crouching)
        p.update(0.1, _Keys(pygame.K_w, pygame.K_LSHIFT), None, wm)
        self.assertTrue(p.sprinting)


class LeanTests(unittest.TestCase):
    def test_lean_offsets_camera_not_base(self) -> None:
        p = Player(5.5, 5.5, 0.0)  # facing +x, right is +y
        wm = _open_map()
        for _ in range(60):
            p.update(0.05, _Keys(pygame.K_c), None, wm)
        self.assertAlmostEqual(p.x, 5.5)
        self.assertAlmostEqual(p.y, 5.5)
        self.assertAlmostEqual(p.camera.x, 5.5, places=4)
        self.assertAlmostEqual(p.camera.y, 5.5 + Player.LEAN_OFFSET, places=2)
        self.assertGreater(p.lean_offset, 0.25)

    def test_lean_left_goes_opposite_way(self) -> None:
        p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        for _ in range(60):
            p.update(0.05, _Keys(pygame.K_q), None, wm)
        self.assertLess(p.camera.y, 5.5)

    def test_lean_blocked_by_wall(self) -> None:
        wm = _open_map()
        p = Player(5.5, 1.35, 0.0)  # close to north wall; lean left (-y) would clip
        for _ in range(60):
            p.update(0.05, _Keys(pygame.K_q), None, wm)
        self.assertGreaterEqual(p.camera.y, 1.0 + config.PLAYER_RADIUS - 1e-6)

    def test_lean_returns_to_center(self) -> None:
        p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        for _ in range(40):
            p.update(0.05, _Keys(pygame.K_c), None, wm)
        for _ in range(80):
            p.update(0.05, _Keys(), None, wm)
        self.assertAlmostEqual(p.camera.y, 5.5, places=2)

    def test_movement_uses_base_position(self) -> None:
        p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        for _ in range(40):
            p.update(0.05, _Keys(pygame.K_c, pygame.K_w), None, wm)
        self.assertAlmostEqual(p.y, 5.5, places=4)  # forward motion leaves base y alone

    def test_external_camera_teleport_is_adopted(self) -> None:
        p = Player(5.5, 5.5, 0.0)
        wm = _open_map()
        p.camera.x, p.camera.y = 8.5, 9.5
        p.update(0.016, _Keys(), None, wm)
        self.assertAlmostEqual(p.x, 8.5)
        self.assertAlmostEqual(p.y, 9.5)


def _guard(x: float, y: float, angle: float) -> Enemy:
    e = Enemy(x=x, y=y, etype=EnemyType.GUARD, angle=angle)
    e.state = AIState.PATROL
    return e


class StealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.wm = _open_map()

    def test_enemy_facing_away_does_not_see(self) -> None:
        e = _guard(5.0, 10.0, math.pi)  # faces -x
        e.update(0.016, self.wm, 9.0, 10.0, [])
        self.assertEqual(e.state, AIState.PATROL)

    def test_enemy_facing_sees(self) -> None:
        e = _guard(5.0, 10.0, 0.0)
        e.update(0.016, self.wm, 9.0, 10.0, [])
        self.assertIn(e.state, (AIState.CHASE, AIState.ATTACK))

    def test_cone_edges(self) -> None:
        e = _guard(5.0, 10.0, 0.0)
        inside = (5.0 + math.cos(math.radians(55)) * 3, 10.0 + math.sin(math.radians(55)) * 3)
        outside = (5.0 + math.cos(math.radians(65)) * 3, 10.0 + math.sin(math.radians(65)) * 3)
        self.assertTrue(e.in_view_cone(*inside))
        self.assertFalse(e.in_view_cone(*outside))

    def test_engaged_states_see_360(self) -> None:
        for st in (AIState.CHASE, AIState.ATTACK, AIState.ALERT, AIState.SEARCH):
            e = _guard(5.0, 10.0, math.pi)
            e.state = st
            self.assertTrue(e.in_view_cone(9.0, 10.0))

    def test_crouch_shrinks_detection_radius(self) -> None:
        # Guard alert radius 12; 0.6 * 12 = 7.2. Player at distance 9.
        standing = _guard(5.0, 10.0, 0.0)
        standing.update(0.016, self.wm, 14.0, 10.0, [])
        self.assertIn(standing.state, (AIState.CHASE, AIState.ATTACK))
        crouched = _guard(5.0, 10.0, 0.0)
        crouched.update(0.016, self.wm, 14.0, 10.0, [], player_crouching=True)
        self.assertEqual(crouched.state, AIState.PATROL)

    def test_crouch_still_seen_up_close(self) -> None:
        e = _guard(5.0, 10.0, 0.0)
        e.update(0.016, self.wm, 8.0, 10.0, [], player_crouching=True)
        self.assertIn(e.state, (AIState.CHASE, AIState.ATTACK))

    def test_manager_passes_crouch_through(self) -> None:
        e = _guard(5.0, 10.0, 0.0)
        mgr = EnemyManager([e])
        mgr.update(0.016, self.wm, 14.0, 10.0, True)
        self.assertEqual(e.state, AIState.PATROL)
        mgr.update(0.016, self.wm, 14.0, 10.0)
        self.assertIn(e.state, (AIState.CHASE, AIState.ATTACK))

    def test_angle_updates_while_moving(self) -> None:
        e = _guard(5.0, 10.0, 0.0)
        e.state = AIState.ALERT
        e._alert_target = (5.0, 15.0)
        e._alert_timer = 3.0
        e._move_toward(0.1, 5.0, 15.0, self.wm)
        self.assertAlmostEqual(e.angle, math.pi / 2)


if __name__ == "__main__":
    unittest.main()
