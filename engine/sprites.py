"""
Billboard sprite system.

Sprites are always camera-facing (billboarded), sorted back-to-front, scaled
by distance, and occluded per-column against the renderer's wall z-buffer.

For Phase 1B we render each sprite as a solid colored rectangle (placeholder).
The system already supports z-buffer occlusion so real textured sprites can
drop in later without changing the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np
import pygame

import config
from engine.camera import Camera

# Placeholder colors for sprite types.
SPRITE_COLORS: dict[str, tuple[int, int, int]] = {
    "drone":  (255, 90, 90),
    "guard":  (255, 200, 90),
    "heavy":  (200, 90, 255),
    "pickup": (90, 255, 160),
    "prop":   (200, 200, 200),
}


@dataclass
class Sprite:
    x: float
    y: float
    kind: str = "prop"
    scale: float = 1.0                 # multiplier on WALL_HEIGHT
    v_offset: float = 0.0              # vertical offset in grid units


def draw_sprites(
    frame: np.ndarray,
    sprites: Sequence[Sprite],
    camera: Camera,
    zbuffer: np.ndarray,
    horizon_shift: int = 0,
) -> None:
    """Draw sprites into the (W, H, 3) framebuffer.

    Args:
        frame:   (W, H, 3) uint8 framebuffer from the renderer.
        sprites: iterable of Sprite instances.
        camera:  active Camera.
        zbuffer: (W,) perpendicular distances from the wall pass.
        horizon_shift: pixels the horizon has been shifted this frame.
    """
    if not sprites:
        return

    W = frame.shape[0]
    H = frame.shape[1]
    half_h = H // 2

    # Camera basis
    dx, dy = camera.dir_x, camera.dir_y
    plx, ply = camera.plane_x, camera.plane_y

    # inv_det = 1 / (planeX * dirY - dirX * planeY)
    det = plx * dy - dx * ply
    if abs(det) < 1e-9:
        return
    inv_det = 1.0 / det

    # Build arrays for vectorized transform then sort.
    n = len(sprites)
    sx = np.array([s.x for s in sprites], dtype=np.float32) - camera.x
    sy = np.array([s.y for s in sprites], dtype=np.float32) - camera.y
    scales = np.array([s.scale for s in sprites], dtype=np.float32)
    voffs = np.array([s.v_offset for s in sprites], dtype=np.float32)
    kinds = [s.kind for s in sprites]

    # Transform into camera space.
    # transformX = invDet * (dirY * sx - dirX * sy)   (depth)
    # transformY = invDet * (-planeY * sx + planeX * sy)  (screen x offset)
    tx = inv_det * (dy * sx - dx * sy)
    ty = inv_det * (-ply * sx + plx * sy)

    # Cull sprites behind camera.
    order = np.argsort(-tx)                             # far first
    for idx in order:
        depth = float(tx[idx])
        if depth <= 0.05:
            continue

        screen_x = int((W / 2) * (1.0 + ty[idx] / depth))
        sprite_h = abs(int((H / depth) * scales[idx]))
        sprite_w = sprite_h

        v_shift = int((voffs[idx] * H / depth))
        centre = half_h + horizon_shift + v_shift

        draw_start_y = max(0, centre - sprite_h // 2)
        draw_end_y = min(H, centre + sprite_h // 2)
        draw_start_x = max(0, screen_x - sprite_w // 2)
        draw_end_x = min(W, screen_x + sprite_w // 2)
        if draw_end_x <= draw_start_x or draw_end_y <= draw_start_y:
            continue

        color = np.array(
            SPRITE_COLORS.get(kinds[idx], (255, 255, 255)),
            dtype=np.float32,
        )

        # Fog blend based on depth (reuse renderer constants).
        fog_start = float(config.FOG_START)
        fog_full = float(config.FOG_FULL)
        f = max(0.0, min(1.0, (depth - fog_start) / max(fog_full - fog_start, 1e-3)))
        fog_col = np.array(config.FOG_COLOR, dtype=np.float32)
        shaded = (color * (1.0 - f) + fog_col * f).astype(np.uint8)

        # Per-column occlusion vs. wall z-buffer.
        cols = np.arange(draw_start_x, draw_end_x)
        visible = zbuffer[cols] > depth
        vis_cols = cols[visible]
        if vis_cols.size == 0:
            continue

        # Simple silhouette: solid rectangle where visible.
        # (Later, sample sprite texture using (u, v) with alpha.)
        frame[vis_cols, draw_start_y:draw_end_y] = shaded


def default_sprite_set() -> list[Sprite]:
    """A few placeholder sprites for the test scene."""
    return [
        Sprite(3.5, 3.5, "drone"),
        Sprite(5.5, 4.5, "guard"),
        Sprite(4.5, 6.0, "pickup", scale=0.6),
        Sprite(2.5, 5.5, "prop",   scale=0.8),
    ]
