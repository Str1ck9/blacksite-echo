"""Tests for door occupancy and ammo pickup semantics in game.interact."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from game.interact import (
    AmmoPickup,
    Door,
    DoorState,
    InteractableManager,
    InteractableType,
)


def _make_world() -> list[list[int]]:
    world = [[1] * 5 for _ in range(5)]
    for y in range(1, 4):
        for x in range(1, 4):
            world[y][x] = 0
    return world


def _open_door(world: list[list[int]]) -> Door:
    door = Door(x=2, y=2, state=DoorState.OPEN, auto_close_delay=5.0)
    door._update_map(world, remove=True)
    return door


class DoorOccupancyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = _make_world()
        self.door = _open_door(self.world)

    def test_auto_close_blocked_by_occupant(self) -> None:
        self.door.update(6.0, self.world, occupants=[(2.5, 2.5)])
        self.assertEqual(self.door.state, DoorState.OPEN)
        self.assertEqual(self.world[2][2], 0)
        self.assertEqual(self.door._opened_elapsed, 0.0)

    def test_occupant_overlapping_edge_blocks(self) -> None:
        self.door.update(6.0, self.world, occupants=[(3.2, 2.5)])
        self.assertEqual(self.door.state, DoorState.OPEN)

    def test_far_occupant_does_not_block(self) -> None:
        self.door.update(6.0, self.world, occupants=[(4.5, 2.5)])
        self.assertEqual(self.door.state, DoorState.CLOSED)

    def test_auto_close_when_clear(self) -> None:
        self.door.update(6.0, self.world)
        self.assertEqual(self.door.state, DoorState.CLOSED)
        self.assertNotEqual(self.world[2][2], 0)

    def test_retries_after_occupant_leaves(self) -> None:
        self.door.update(6.0, self.world, occupants=[(2.5, 2.5)])
        self.door.update(4.0, self.world, occupants=[])
        self.assertEqual(self.door.state, DoorState.OPEN)
        self.door.update(1.5, self.world, occupants=[])
        self.assertEqual(self.door.state, DoorState.CLOSED)

    def test_manager_passes_occupants(self) -> None:
        mgr = InteractableManager()
        mgr.add_object(self.door, "d")
        mgr.update_all(6.0, self.world, occupants=[(2.5, 2.5)])
        self.assertEqual(self.door.state, DoorState.OPEN)
        mgr.update_all(6.0, self.world)
        self.assertEqual(self.door.state, DoorState.CLOSED)

    def test_manual_close_blocked(self) -> None:
        player = SimpleNamespace(x=2.5, y=2.5)
        self.assertEqual(self.door.interact(player, self.world), "DOOR BLOCKED")
        self.assertEqual(self.door.state, DoorState.OPEN)
        self.assertEqual(self.world[2][2], 0)

    def test_manual_close_when_clear(self) -> None:
        player = SimpleNamespace(x=1.5, y=2.5)
        self.assertEqual(self.door.interact(player, self.world), "DOOR CLOSED")
        self.assertEqual(self.door.state, DoorState.CLOSED)


class AmmoPickupTests(unittest.TestCase):
    def test_interact_does_not_collect(self) -> None:
        pickup = AmmoPickup(x=1, y=1, rounds=30)
        self.assertIsNone(pickup.interact(SimpleNamespace()))
        self.assertFalse(pickup.collected)

    def test_type_is_ammo_pickup(self) -> None:
        pickup = AmmoPickup(x=1, y=1)
        self.assertEqual(pickup.type, InteractableType.AMMO_PICKUP)
        mgr = InteractableManager()
        mgr.add_object(pickup)
        self.assertEqual(pickup.save_id, "ammo_pickup_0")


if __name__ == "__main__":
    unittest.main()
