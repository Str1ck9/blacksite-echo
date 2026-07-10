"""
Shared collision and raycasting utilities for the game.

Provides:
    check_collision(world_map, x, y, radius) -> bool
    resolve_movement(world_map, px, py, nx, ny, radius) -> (float, float)
    raycast_hit(world_map, x1, y1, x2, y2) -> (hit_x, hit_y, distance, cell_value) | None
"""

from __future__ import annotations

import math
from typing import Any, Sequence

import config


def check_collision(
    world_map: Sequence[Sequence[int]],
    x: float,
    y: float,
    radius: float = float(config.PLAYER_RADIUS),
) -> bool:
    """Return True if a circle of *radius* at (x, y) overlaps any wall cell.

    Checks all grid cells that the bounding square touches.
    """
    r = float(radius)
    min_x = max(0, int(math.floor(x - r)))
    max_x = int(math.ceil(x + r))
    min_y = max(0, int(math.floor(y - r)))
    max_y = int(math.ceil(y + r))

    map_h = len(world_map)
    if map_h == 0 or not world_map[0]:
        return True
    map_w = len(world_map[0])

    # The map boundary is solid even when the authored grid leaves an open
    # exterior.  This keeps physics consistent with the renderer's out-of-
    # bounds wall treatment.
    if x - r < 0.0 or y - r < 0.0 or x + r > map_w or y + r > map_h:
        return True

    for cy in range(min_y, max_y + 1):
        if cy < 0 or cy >= map_h:
            return True
        for cx in range(min_x, max_x + 1):
            if cx < 0 or cx >= map_w:
                return True
            if world_map[cy][cx] == 0:
                continue
            # AABB check: distance from circle centre to closest point on cell
            closest_x = max(float(cx), min(x, float(cx + 1)))
            closest_y = max(float(cy), min(y, float(cy + 1)))
            dx = x - closest_x
            dy = y - closest_y
            if dx * dx + dy * dy < r * r:
                return True
    return False


def resolve_movement(
    world_map: Sequence[Sequence[int]],
    px: float,
    py: float,
    nx: float,
    ny: float,
    radius: float = float(config.PLAYER_RADIUS),
) -> tuple[float, float]:
    """Move from (px, py) toward (nx, ny) with wall sliding.

    Resolves collision by trying each axis independently with a binary-search
    snap — if the target is blocked on an axis we push back to the nearest
    valid position on that axis.
    Returns (final_x, final_y) — the closest valid position.
    """
    rx, ry = px, py

    # --- X axis ---
    if abs(nx - px) > 1e-9:
        if not check_collision(world_map, nx, py, radius):
            rx = nx
        else:
            # Binary search from px toward nx to find closest valid x.
            lo, hi = px, nx
            for _ in range(12):  # ~1/4096 precision
                mid = (lo + hi) * 0.5
                if not check_collision(world_map, mid, py, radius):
                    lo = mid
                else:
                    hi = mid
                if abs(hi - lo) < 1e-6:
                    break
            rx = lo if not check_collision(world_map, lo, py, radius) else px

    # --- Y axis ---
    if abs(ny - py) > 1e-9:
        if not check_collision(world_map, rx, ny, radius):
            ry = ny
        else:
            lo, hi = py, ny
            for _ in range(12):
                mid = (lo + hi) * 0.5
                if not check_collision(world_map, rx, mid, radius):
                    lo = mid
                else:
                    hi = mid
                if abs(hi - lo) < 1e-6:
                    break
            ry = lo if not check_collision(world_map, rx, lo, radius) else py

    return (rx, ry)


def raycast_hit(
    world_map: Sequence[Sequence[int]],
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> dict[str, Any] | None:
    """DDA line trace from (x1,y1) to (x2,y2).

    Steps along the line cell-by-cell, returning the first wall hit.

    Returns a dict with keys:
        * x, y — hit point coordinates (float, on the wall face)
        * cell_x, cell_y — map indices of the hit cell
        * cell_value — the integer value in the map (e.g. wall type)
        * distance — Euclidean distance from (x1,y1) to hit point

    Returns None if nothing is hit.
    """
    dx = x2 - x1
    dy = y2 - y1
    dist_total = math.hypot(dx, dy)
    if dist_total < 1e-9:
        return None

    # Normalised direction
    step_x = dx / dist_total
    step_y = dy / dist_total

    map_h = len(world_map)
    if map_h == 0:
        return None
    map_w = len(world_map[0])

    # Current map cell
    mx = int(math.floor(x1))
    my = int(math.floor(y1))

    # DDA setup
    eps = 1e-12
    delta_dist_x = abs(1.0 / step_x) if abs(step_x) > eps else 1e30
    delta_dist_y = abs(1.0 / step_y) if abs(step_y) > eps else 1e30

    if step_x < 0:
        s_x = -1
        side_dist_x = (x1 - mx) * delta_dist_x
    else:
        s_x = 1
        side_dist_x = (mx + 1.0 - x1) * delta_dist_x

    if step_y < 0:
        s_y = -1
        side_dist_y = (y1 - my) * delta_dist_y
    else:
        s_y = 1
        side_dist_y = (my + 1.0 - y1) * delta_dist_y

    max_dist = dist_total
    max_iter = int(dist_total) * 2 + 8

    for _ in range(max_iter):
        # Advance whichever side is closer
        if side_dist_x < side_dist_y:
            side_dist_x += delta_dist_x
            mx += s_x
            side = 0  # x-side
        else:
            side_dist_y += delta_dist_y
            my += s_y
            side = 1  # y-side

        # Bounds check
        if mx < 0 or mx >= map_w or my < 0 or my >= map_h:
            return None

        cell = world_map[my][mx]
        if cell != 0:
            # Compute perpendicular distance (matches the renderer's approach)
            if side == 0:
                perp_dist = (mx - x1 + (1 - s_x) / 2.0) / step_x
            else:
                perp_dist = (my - y1 + (1 - s_y) / 2.0) / step_y

            if perp_dist > max_dist:
                return None

            # Hit point on the wall face
            hit_x = x1 + step_x * perp_dist
            hit_y = y1 + step_y * perp_dist
            euclidean = math.hypot(hit_x - x1, hit_y - y1)

            return {
                "x": hit_x,
                "y": hit_y,
                "cell_x": mx,
                "cell_y": my,
                "cell_value": cell,
                "distance": euclidean,
                "side": side,
            }

        # If we've travelled past the target, stop
        if side_dist_x > max_dist and side_dist_y > max_dist:
            return None

    return None
