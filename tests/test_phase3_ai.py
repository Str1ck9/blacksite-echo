"""Phase 3 AI: pathfinding, dying/corpses, events, separation."""

from __future__ import annotations

import os
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import config  # noqa: E402
from game.enemies import AIState, Enemy, EnemyManager, EnemyType  # noqa: E402
from game.pathfinding import find_path  # noqa: E402


def _room_with_wall(door: int | None = None) -> list[list[int]]:
    """10x10 room split by a vertical wall at x=5 with a gap at y=8 (or a door)."""
    m = [[1] * 10] + [[1] + [0] * 8 + [1] for _ in range(8)] + [[1] * 10]
    for y in range(1, 9):
        m[y][5] = 1
    m[8][5] = 0 if door is None else door
    return m


class PathfindingTests(unittest.TestCase):
    def test_path_goes_around_wall(self) -> None:
        m = _room_with_wall()
        path = find_path(m, (2.5, 2.5), (8.5, 2.5))
        self.assertIsNotNone(path)
        self.assertEqual(path[-1], (8.5, 2.5))
        self.assertIn((5.5, 8.5), path)
        for x, y in path:
            self.assertEqual(m[int(y)][int(x)], 0)

    def test_no_corner_cutting(self) -> None:
        m = [[1, 1, 1, 1], [1, 0, 1, 1], [1, 0, 0, 1], [1, 1, 1, 1]]
        path = find_path(m, (1.5, 1.5), (2.5, 2.5))
        self.assertEqual(path, [(1.5, 2.5), (2.5, 2.5)])

    def test_closed_door_blocks_path(self) -> None:
        self.assertIsNone(find_path(_room_with_wall(door=99), (2.5, 2.5), (8.5, 2.5)))

    def test_node_budget(self) -> None:
        self.assertIsNone(find_path(_room_with_wall(), (2.5, 2.5), (8.5, 2.5), max_nodes=3))

    def test_enemy_reaches_target_around_wall(self) -> None:
        m = _room_with_wall()
        e = Enemy(EnemyType.GUARD, 2.5, 2.5)
        e.alert_radius = 0.0                     # never spots the player
        e.state = AIState.SEARCH
        e._search_timer = 100.0
        e._last_known_player = (8.5, 2.5)
        for _ in range(60 * 30):
            e.update(1 / 60, m, 1.5, 8.5, [])   # player out of the way, behind the guard
            e._search_timer = 100.0
            if abs(e.x - 8.5) < 0.3 and abs(e.y - 2.5) < 0.3:
                break
        self.assertLess(abs(e.x - 8.5) + abs(e.y - 2.5), 0.6)


class DeathTests(unittest.TestCase):
    def test_dying_then_dead_and_not_hittable(self) -> None:
        m = _room_with_wall()
        e = Enemy(EnemyType.DRONE, 2.5, 2.5)
        mgr = EnemyManager([e])
        killed, _ = mgr.hit_enemy(2.5, 2.5, 9999)
        self.assertTrue(killed)
        self.assertEqual(e.state, AIState.DYING)
        self.assertNotIn(e, mgr.alive_enemies)
        self.assertEqual(mgr.hit_enemy(2.5, 2.5, 10), (False, ""))
        self.assertEqual(len(mgr.get_sprites()), 1)
        steps = int(float(config.ENEMY_DEATH_TIME) * 60) - 3
        for _ in range(steps):
            mgr.update(1 / 60, m, 8.5, 8.5)
        self.assertEqual(e.state, AIState.DYING)
        for _ in range(10):
            mgr.update(1 / 60, m, 8.5, 8.5)
        self.assertEqual(e.state, AIState.DEAD)
        spr = mgr.get_sprites()
        self.assertEqual(len(spr), 1)
        self.assertEqual(spr[0].anim_row, 3)
        self.assertEqual(spr[0].frame, -1)

    def test_restored_dead_renders_as_corpse(self) -> None:
        e = Enemy(EnemyType.GUARD, 2.5, 2.5)
        e.state = AIState.DEAD
        spr = EnemyManager([e]).get_sprites()
        self.assertEqual(len(spr), 1)
        self.assertEqual(spr[0].frame, -1)


class EventTests(unittest.TestCase):
    def test_hurt_died_drop(self) -> None:
        e = Enemy(EnemyType.GUARD, 2.5, 2.5)
        e.drop_chance_ammo = 1.0
        e.drop_chance_health = 1.0
        mgr = EnemyManager([e])
        mgr.hit_enemy(2.5, 2.5, 1)
        mgr.hit_enemy(2.5, 2.5, 9999)
        evts = mgr.drain_events()
        types = [x["type"] for x in evts]
        self.assertEqual(types, ["hurt", "died", "drop", "drop"])
        self.assertEqual({x.get("item") for x in evts if x["type"] == "drop"}, {"ammo", "health"})
        for x in evts:
            self.assertEqual(x["kind"], "guard")
            self.assertIn("x", x)
            self.assertIn("y", x)
        self.assertEqual(mgr.drain_events(), [])

    def test_alerted_and_fired(self) -> None:
        m = [[1] * 14] + [[1] + [0] * 12 + [1]] + [[1] * 14]
        g = Enemy(EnemyType.GUARD, 3.5, 1.5)
        g.state = AIState.PATROL
        mgr = EnemyManager([g])
        types: list[str] = []
        for _ in range(120):
            mgr.update(1 / 60, m, 8.5, 1.5)
            types += [x["type"] for x in mgr.drain_events()]
        self.assertEqual(types.count("alerted"), 1)
        self.assertIn("fired", types)

    def test_heavy_roar_then_charge(self) -> None:
        m = [[1] * 14] + [[1] + [0] * 12 + [1]] + [[1] * 14]
        h = Enemy(EnemyType.HEAVY, 3.5, 1.5)
        h.charge_cooldown = 0.0
        h.state = AIState.CHASE
        mgr = EnemyManager([h])
        types: list[str] = []
        for _ in range(int(float(config.HEAVY_ROAR_TIME) * 60) + 5):
            mgr.update(1 / 60, m, 9.5, 1.5)
            types += [x["type"] for x in mgr.drain_events()]
        self.assertLess(types.index("roared"), types.index("charge"))
        self.assertGreater(h._charge_timer, 0.0)

    def test_alarm_emits_alerted(self) -> None:
        mgr = EnemyManager([Enemy(EnemyType.DRONE, 2.5, 2.5)])
        mgr.trigger_alarm_all(5.0, 5.0)
        self.assertEqual([x["type"] for x in mgr.drain_events()], ["alerted"])


class SeparationTests(unittest.TestCase):
    def test_enemies_separate_and_avoid_player(self) -> None:
        m = [[1] * 12] + [[1] + [0] * 10 + [1] for _ in range(10)] + [[1] * 12]
        a = Enemy(EnemyType.GUARD, 5.5, 5.5)
        b = Enemy(EnemyType.GUARD, 5.5, 5.5)
        c = Enemy(EnemyType.GUARD, 8.6, 8.5)
        for e in (a, b, c):
            e.state = AIState.IDLE
            e.patrol_waypoints = [(e.x, e.y)]
        mgr = EnemyManager([a, b, c])
        mgr.update(1 / 60, m, 8.5, 8.5)
        self.assertGreaterEqual(abs(a.x - b.x) + abs(a.y - b.y), float(config.ENEMY_SEPARATION) - 1e-6)
        import math
        self.assertGreaterEqual(math.hypot(c.x - 8.5, c.y - 8.5),
                                float(config.ENEMY_PLAYER_MIN_DIST) - 1e-6)


class PerfTests(unittest.TestCase):
    def test_level_update_budget(self) -> None:
        import main
        level = main.load_level()
        grid = level.grid
        base = main.build_enemies(level)
        results = {}
        for label, alarm in (("patrol", False), ("alarm", True)):
            mgr = EnemyManager([Enemy(e.etype, e.x, e.y, patrol_waypoints=list(e.patrol_waypoints))
                                for e in base.all_enemies])
            px, py = level.player_spawn
            if alarm:
                mgr.trigger_alarm_all(px, py)
            n = 600
            t0 = time.perf_counter()
            for i in range(n):
                mgr.update(1 / 60, grid, px, py)
                if alarm and i % 60 == 0:
                    mgr.add_noise(px, py, 40.0)
            results[label] = (time.perf_counter() - t0) / n * 1000
        print(f"\n[perf] EnemyManager.update avg ms ({len(base.all_enemies)} enemies): "
              + ", ".join(f"{k}={v:.3f}" for k, v in results.items()))
        self.assertLess(max(results.values()), 4.0)  # target ~2 ms; slack for CI noise

if __name__ == "__main__":
    unittest.main()
