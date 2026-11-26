"""Level connectivity checker for level/level1.json.

Usage: python tools/level_check.py [open_tag ...]
Prints the grid with cells reachable from spawn (doors open: unlocked doors
plus any tags given) marked '*'. Pure stdlib; shared with tests/test_level.py.
"""
from __future__ import annotations

import json
import sys
from collections import deque
from pathlib import Path

LEVEL_PATH = Path(__file__).resolve().parent.parent / "level" / "level1.json"
DOOR_CELL = 99


def load(path: Path = LEVEL_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def doors(level: dict) -> dict[str, dict]:
    return {e["tag"]: e for e in level["entities"] if e["type"] == "door"}


def cell(x: float, y: float) -> tuple[int, int]:
    return int(x), int(y)


def reachable(level: dict, open_tags: set[str]) -> set[tuple[int, int]]:
    """Flood fill (4-neighbour) from spawn; door cells passable iff open.

    Unlocked doors are always open. Vents teleport to their dest.
    """
    grid = level["grid"]
    h, w = len(grid), len(grid[0])
    passable_doors = {cell(d["x"], d["y"]) for t, d in doors(level).items()
                      if not d.get("locked") or t in open_tags}
    vents: dict[tuple[int, int], tuple[int, int]] = {}
    for e in level["entities"]:
        if e["type"] == "vent":
            vents.setdefault(cell(e["x"], e["y"]), cell(*e["dest"]))
    spawn = next(e for e in level["entities"] if e["type"] == "spawn_player")
    start = cell(spawn["x"], spawn["y"])
    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        nbrs = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
        if (x, y) in vents:
            nbrs.append(vents[(x, y)])
        for nx, ny in nbrs:
            if not (0 <= nx < w and 0 <= ny < h) or (nx, ny) in seen:
                continue
            v = grid[ny][nx]
            if v == 0 or ((nx, ny) in passable_doors):
                seen.add((nx, ny))
                q.append((nx, ny))
    return seen


def terminal_unlocks(level: dict) -> dict[str, set[str]]:
    """door tag -> set of terminal scripts required to unlock it (mirrors main.py)."""
    req: dict[str, set[str]] = {}
    terms = [e for e in level["entities"] if e["type"] == "terminal"]
    for tag, d in doors(level).items():
        if not d.get("locked") or d.get("keycard"):
            continue
        if tag == "blast_door":
            req[tag] = {"terminal_comms_1", "terminal_comms_2", "terminal_comms_3"}
            continue
        cx, cy = d["x"] + 0.5, d["y"] + 0.5
        near = {t["script"] for t in terms
                if ((t["x"] - cx) ** 2 + (t["y"] - cy) ** 2) ** 0.5 <= 2.5}
        req[tag] = near
    return req


def simulate(level: dict, forbidden: set[str] = frozenset()) -> tuple[set[tuple[int, int]], list[str]]:
    """Greedy progression: open any door whose key/terminals are reachable.

    Returns final reachable set and the order doors were opened.
    """
    ds = doors(level)
    term_req = terminal_unlocks(level)
    opened: set[str] = set()
    order: list[str] = []
    while True:
        reach = reachable(level, opened)
        have_keys = {e["type"].replace("keycard_", "") for e in level["entities"]
                     if e["type"].startswith("keycard_") and cell(e["x"], e["y"]) in reach}
        have_terms = {e["script"] for e in level["entities"]
                      if e["type"] == "terminal" and cell(e["x"], e["y"]) in reach}
        progressed = False
        for tag, d in ds.items():
            if not d.get("locked") or tag in opened or tag in forbidden:
                continue
            if d.get("keycard"):
                ok = d["keycard"] in have_keys
            else:
                need = term_req.get(tag, set())
                ok = bool(need) and need <= have_terms
            # A door must be approachable from the reachable side to be opened.
            x, y = cell(d["x"], d["y"])
            adj = any(n in reach for n in [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)])
            if ok and adj:
                opened.add(tag)
                order.append(tag)
                progressed = True
        if not progressed:
            return reach, order


def render(level: dict, reach: set[tuple[int, int]]) -> str:
    out = []
    for y, row in enumerate(level["grid"]):
        s = ""
        for x, v in enumerate(row):
            if v == 0:
                s += "*" if (x, y) in reach else "."
            elif v in (8, 99):
                s += "D"
            else:
                s += str(v % 10)
        out.append(f"{y:2d} {s}")
    return "\n".join(out)


if __name__ == "__main__":
    lvl = load()
    r = reachable(lvl, set(sys.argv[1:]))
    print(render(lvl, r))
    reach, order = simulate(lvl)
    ex = next(t for t in lvl["triggers"] if t["type"] == "trigger_level_complete")
    print("progression order:", order, "extraction reached:", cell(ex["x"], ex["y"]) in reach)
