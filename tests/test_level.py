"""Static structure / progression tests for level/level1.json (no pygame)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.level_check import (  # noqa: E402
    DOOR_CELL,
    cell,
    doors,
    load,
    reachable,
    simulate,
)


class LevelStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.level = load()
        cls.grid = cls.level["grid"]
        cls.doors = doors(cls.level)
        cls.extraction = next(cell(t["x"], t["y"]) for t in cls.level["triggers"]
                              if t["type"] == "trigger_level_complete")

    def test_grid_rectangular(self) -> None:
        self.assertEqual(len(self.grid), self.level["height"])
        for row in self.grid:
            self.assertEqual(len(row), self.level["width"])

    def test_door_cells_use_door_texture(self) -> None:
        door_cells = {cell(d["x"], d["y"]) for d in self.doors.values()}
        for (x, y) in door_cells:
            self.assertEqual(self.grid[y][x], DOOR_CELL, (x, y))
        for y, row in enumerate(self.grid):
            for x, v in enumerate(row):
                if v == DOOR_CELL:
                    self.assertIn((x, y), door_cells)

    def test_entities_and_triggers_in_open_cells(self) -> None:
        for e in self.level["entities"] + self.level["triggers"]:
            if e["type"] == "door":
                continue
            x, y = cell(e["x"], e["y"])
            self.assertEqual(self.grid[y][x], 0, e)

    def test_no_wrench_pickup_and_smg_present(self) -> None:
        types = [e["type"] for e in self.level["entities"]]
        self.assertNotIn("spawn_wrench", types)
        self.assertIn("spawn_smg", types)

    def test_checkpoints_present(self) -> None:
        cps = [t for t in self.level["triggers"] if t["type"] == "checkpoint"]
        self.assertGreaterEqual(len(cps), 3)

    def test_everything_reachable_with_all_doors_open(self) -> None:
        reach = reachable(self.level, set(self.doors))
        for e in self.level["entities"] + self.level["triggers"]:
            if e["type"] == "door":
                continue
            self.assertIn(cell(e["x"], e["y"]), reach, e)

    def test_extraction_blocked_with_only_unlocked_doors(self) -> None:
        self.assertNotIn(self.extraction, reachable(self.level, set()))

    def test_progression_reaches_extraction(self) -> None:
        reach, order = simulate(self.level)
        self.assertIn(self.extraction, reach, order)
        for tag in ("security", "east_service", "signal_core", "blast_door"):
            self.assertIn(tag, order)
        self.assertLess(order.index("security"), order.index("east_service"))
        self.assertLess(order.index("signal_core"), order.index("blast_door"))

    def test_each_required_gate_is_mandatory(self) -> None:
        for tag in ("security", "electrical", "east_service", "signal_core", "blast_door"):
            with self.subTest(gate=tag):
                reach, _ = simulate(self.level, forbidden={tag})
                self.assertNotIn(self.extraction, reach)

    def test_no_softlock_every_locked_door_eventually_opens(self) -> None:
        _, order = simulate(self.level)
        locked = {t for t, d in self.doors.items() if d.get("locked")}
        self.assertEqual(set(order), locked)


if __name__ == "__main__":
    unittest.main()
