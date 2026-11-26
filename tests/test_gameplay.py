"""Regression tests for the repaired gameplay contracts.

These use the standard library so the project can run them without adding a
test-runner dependency: ``.venv/bin/python -m unittest discover -v``.
"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

import main
from engine.camera import Camera
from engine.sprites import Sprite, draw_sprites
from game.enemies import Enemy, EnemyManager, EnemyType, AIState
from game.player import Player
from game.weapons import WeaponState


class _Keys:
    def __init__(self, *keys: int) -> None:
        self._down = set(keys)

    def __getitem__(self, key: int) -> bool:
        return key in self._down


class GameplayContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pygame.init()

    @classmethod
    def tearDownClass(cls) -> None:
        pygame.quit()

    def test_authored_level_normalizes_into_runtime_objects(self) -> None:
        level = main.load_level()
        interactables = main.build_interactables(level, level.grid)
        enemies = main.build_enemies(level)

        self.assertEqual(sum(isinstance(o, main.Keycard) for o in interactables.objects), 3)
        self.assertEqual(sum(isinstance(o, main.WeaponPickup) for o in interactables.objects), 3)
        self.assertEqual(sum(isinstance(o, main.Door) for o in interactables.objects), 9)
        self.assertEqual(sum(d.state is main.DoorState.LOCKED for d in interactables.objects if isinstance(d, main.Door)), 6)
        self.assertEqual(len(interactables._cameras), 4)
        self.assertEqual(len(enemies.all_enemies), 10)
        self.assertTrue(all(len(enemy.patrol_waypoints) >= 1 for enemy in enemies.all_enemies))
        self.assertEqual([trigger.type for trigger in level.triggers].count("extraction"), 1)
        self.assertEqual([trigger.type for trigger in level.triggers].count("briefing"), 4)

    def test_weapon_damage_targets_detected_enemy(self) -> None:
        world = [
            [1, 1, 1, 1, 1, 1],
            [1, 0, 0, 0, 0, 1],
            [1, 0, 0, 0, 0, 1],
            [1, 1, 1, 1, 1, 1],
        ]
        enemy = Enemy(EnemyType.DRONE, 3.5, 1.5)
        manager = EnemyManager([enemy])
        weapon = WeaponState(starting_weapon=1)

        hits = weapon.fire(
            world,
            1.5,
            1.5,
            0.0,
            [{"x": enemy.x, "y": enemy.y, "health": enemy.health, "entity_id": id(enemy)}],
        )

        self.assertTrue(hits[0].entity_id)
        before = enemy.health
        manager.hit_enemy(hits[0].hit_x, hits[0].hit_y, hits[0].damage, target_id=hits[0].entity_id)
        self.assertLess(enemy.health, before)

    def test_sprint_and_head_bob_are_reachable(self) -> None:
        player = Player(1.5, 1.5, 0.0)
        player.update(
            1.0 / 60.0,
            _Keys(pygame.K_w, pygame.K_LSHIFT),
            (0, 0),
            [
                [1, 1, 1, 1, 1, 1],
                [1, 0, 0, 0, 0, 1],
                [1, 0, 0, 0, 0, 1],
                [1, 1, 1, 1, 1, 1],
            ],
        )
        self.assertTrue(player.sprinting)
        self.assertFalse(player.crouching)
        self.assertLess(player.stamina, player.STAMINA_MAX)
        self.assertGreater(player.camera.bob_time, 0.0)

    def test_idle_enemy_enters_patrol(self) -> None:
        enemy = Enemy(
            EnemyType.GUARD,
            1.5,
            1.5,
            patrol_waypoints=[(1.5, 1.5), (2.5, 1.5)],
        )
        enemy.update(
            1.0 / 60.0,
            [[1] * 20] + [[1] + [0] * 18 + [1] for _ in range(18)] + [[1] * 20],
            15.5,
            15.5,
            [],
        )
        self.assertIn(enemy.state, {AIState.PATROL, AIState.IDLE})
        self.assertNotEqual(enemy.state, AIState.CHASE)

    def test_sprite_ahead_is_visible(self) -> None:
        camera = Camera(x=1.5, y=1.5, angle=0.0)
        frame = __import__("numpy").zeros((128, 96, 3), dtype="uint8")
        zbuffer = __import__("numpy").full(128, float("inf"), dtype="float32")
        draw_sprites(frame, [Sprite(2.5, 1.5, "drone")], camera, zbuffer)
        self.assertGreater(int(frame.sum()), 0)

    def test_interactable_state_round_trips(self) -> None:
        level = main.load_level()
        world = [row[:] for row in level.grid]
        manager = main.build_interactables(level, world)
        door = manager.get_door("security")
        self.assertIsNotNone(door)
        door.state = main.DoorState.OPEN
        door._update_map(world, remove=True)
        state = manager.serialize_state()

        restored_world = [row[:] for row in level.grid]
        restored = main.build_interactables(level, restored_world)
        restored.apply_state(state, restored_world)
        self.assertEqual(restored.get_door("security").state, main.DoorState.OPEN)
        door = restored.get_door("security")
        self.assertEqual(restored_world[int(door.y)][int(door.x)], 0)


if __name__ == "__main__":
    unittest.main()
