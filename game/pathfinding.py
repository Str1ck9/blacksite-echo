"""
Grid pathfinding for enemy AI.

8-neighbour A* over ``world_map`` (``world_map[y][x] == 0`` is open). Diagonal
steps are only allowed when both orthogonal neighbours are open, so paths
never cut wall corners. The map is read live, so closed doors (non-zero
cells) block paths and open doors (0) do not.

Public:
    find_path(world_map, start, goal, max_nodes) -> list[(x, y)] | None
"""

from __future__ import annotations

import heapq
import math
from typing import Sequence

import config

_SQRT2 = math.sqrt(2.0)
_DIRS = (
    (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
    (1, 1, _SQRT2), (1, -1, _SQRT2), (-1, 1, _SQRT2), (-1, -1, _SQRT2),
)


def _open(world_map: Sequence[Sequence[int]], x: int, y: int, w: int, h: int) -> bool:
    return 0 <= x < w and 0 <= y < h and world_map[y][x] == 0


def find_path(
    world_map: Sequence[Sequence[int]],
    start: tuple[float, float],
    goal: tuple[float, float],
    max_nodes: int | None = None,
) -> list[tuple[float, float]] | None:
    """Return cell-centre waypoints from *start* to *goal* (start cell excluded).

    The final waypoint is the exact *goal* position. Returns ``[]`` when both
    points share a cell and ``None`` when the goal is blocked, unreachable, or
    the node budget is exhausted.
    """
    h = len(world_map)
    if h == 0:
        return None
    w = len(world_map[0])
    sx, sy = int(start[0]), int(start[1])
    gx, gy = int(goal[0]), int(goal[1])
    if (sx, sy) == (gx, gy):
        return []
    if not _open(world_map, gx, gy, w, h):
        return None
    budget = int(config.AI_PATH_MAX_NODES) if max_nodes is None else int(max_nodes)

    def heur(x: int, y: int) -> float:
        dx, dy = abs(x - gx), abs(y - gy)
        return (dx + dy) + (_SQRT2 - 2.0) * min(dx, dy)  # octile

    start_c = (sx, sy)
    g_cost: dict[tuple[int, int], float] = {start_c: 0.0}
    parent: dict[tuple[int, int], tuple[int, int]] = {}
    heap: list[tuple[float, float, int, int]] = [(heur(sx, sy), 0.0, sx, sy)]
    closed: set[tuple[int, int]] = set()
    expanded = 0

    while heap:
        _, g, x, y = heapq.heappop(heap)
        c = (x, y)
        if c in closed:
            continue
        if c == (gx, gy):
            cells: list[tuple[int, int]] = []
            while c != start_c:
                cells.append(c)
                c = parent[c]
            cells.reverse()
            pts = [(cx + 0.5, cy + 0.5) for cx, cy in cells]
            pts[-1] = (float(goal[0]), float(goal[1]))
            return pts
        closed.add(c)
        expanded += 1
        if expanded > budget:
            return None
        for dx, dy, cost in _DIRS:
            nx, ny = x + dx, y + dy
            if not _open(world_map, nx, ny, w, h):
                continue
            if dx and dy and not (
                _open(world_map, x + dx, y, w, h) and _open(world_map, x, y + dy, w, h)
            ):
                continue
            n = (nx, ny)
            if n in closed:
                continue
            ng = g + cost
            if ng < g_cost.get(n, math.inf):
                g_cost[n] = ng
                parent[n] = c
                heapq.heappush(heap, (ng + heur(nx, ny), ng, nx, ny))
    return None
