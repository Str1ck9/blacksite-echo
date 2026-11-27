"""
Billboard sprite system.

Sprites are camera-facing, sorted back-to-front, scaled by distance, occluded
per-column against the renderer's wall z-buffer, and — when a texture is
available — alpha-composited with distance fog. Sprites without a texture fall
back to a solid colored silhouette so the system still works asset-less.

Textured sprites may be animated: a sprite whose asset resolves to multiple
frames cycles through them based on the ``anim_time`` passed to ``draw_sprites``.

Grounded sprites (pickups, enemies) rest their base on the floor line rather
than floating centered on the horizon.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

import config
from engine import assets
from engine.camera import Camera, projection_focal

# Placeholder colors for sprite types without a texture.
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
    scale: float = 1.0                 # sprite height in world units
    v_offset: float = 0.0              # vertical offset in world units (up = +)
    tex_name: str | None = None        # asset sprite name; None -> solid color
    anim_speed: float = 6.0            # frames/sec for multi-frame sheets
    grounded: bool = True              # rest base on floor line vs. eye level
    fog_cap: float = 1.0               # max fog blend (enemies stay visible in fog)
    anim_row: int = 0                  # sheet row (enemy sheets: 0 walk, 1 attack, 2 hurt, 3 death)
    frame: int | None = None           # fixed frame index (overrides anim_time); -1 = last


def draw_sprites(
    frame: np.ndarray,
    sprites: Sequence[Sprite],
    camera: Camera,
    zbuffer: np.ndarray,
    horizon_shift: int = 0,
    anim_time: float = 0.0,
) -> None:
    """Draw sprites into the (W, H, 3) framebuffer.

    Args:
        frame:   (W, H, 3) uint8 framebuffer from the renderer.
        sprites: iterable of Sprite instances.
        camera:  active Camera.
        zbuffer: (W,) perpendicular distances from the wall pass.
        horizon_shift: pixels the horizon has been shifted this frame.
        anim_time: seconds, used to advance multi-frame sprite animations.
    """
    if not sprites:
        return

    W = frame.shape[0]
    H = frame.shape[1]
    half_h = H // 2

    dx, dy = camera.dir_x, camera.dir_y
    plx, ply = camera.plane_x, camera.plane_y

    det = plx * dy - dx * ply
    if abs(det) < 1e-9:
        return
    inv_det = 1.0 / det

    sx = np.array([s.x for s in sprites], dtype=np.float32) - camera.x
    sy = np.array([s.y for s in sprites], dtype=np.float32) - camera.y

    # Transform into camera space: transform_x = horizontal offset, y = depth.
    transform_x = inv_det * (dy * sx - dx * sy)
    transform_y = inv_det * (-ply * sx + plx * sy)

    focal = projection_focal(W)
    fog_start = float(config.FOG_START)
    fog_full = float(config.FOG_FULL)
    fog_col = np.array(config.FOG_COLOR, dtype=np.float32)

    order = np.argsort(-transform_y)                    # far first
    for idx in order:
        depth = float(transform_y[idx])
        if depth <= 0.05:
            continue
        sprite = sprites[idx]

        screen_x = int((W / 2) * (1.0 + transform_x[idx] / depth))
        full_wall_h = focal / depth                     # px for one world unit
        sprite_h = abs(int(full_wall_h * sprite.scale))
        sprite_w = sprite_h
        if sprite_h <= 0 or sprite_w <= 0:
            continue

        centre = half_h + horizon_shift
        if sprite.grounded:
            floor_y = centre + full_wall_h * 0.5 - sprite.v_offset * full_wall_h
            top_y = int(floor_y) - sprite_h
        else:
            v_shift = sprite.v_offset * full_wall_h
            top_y = int(centre - v_shift) - sprite_h // 2

        x_left = screen_x - sprite_w // 2
        draw_start_x = max(0, x_left)
        draw_end_x = min(W, x_left + sprite_w)
        draw_start_y = max(0, top_y)
        draw_end_y = min(H, top_y + sprite_h)
        if draw_end_x <= draw_start_x or draw_end_y <= draw_start_y:
            continue

        # Per-column occlusion against the wall z-buffer.
        cols = np.arange(draw_start_x, draw_end_x)
        cols = cols[zbuffer[cols] > depth]
        if cols.size == 0:
            continue
        rows = np.arange(draw_start_y, draw_end_y)

        f = max(0.0, min(1.0, (depth - fog_start) / max(fog_full - fog_start, 1e-3)))
        # Enemies/threats must never fully dissolve into the fog: an enemy that
        # can shoot you should always be at least faintly visible.
        f = min(f, sprite.fog_cap)

        tex = _resolve_texture(sprite, anim_time)
        if tex is None:
            _paint_solid(frame, cols, rows, sprite, f, fog_col)
        else:
            _paint_textured(frame, cols, rows, x_left, top_y,
                            sprite_w, sprite_h, tex, f, fog_col)


def _resolve_texture(sprite: Sprite, anim_time: float) -> np.ndarray | None:
    """Return the (fw, fh, 4) frame to draw for this sprite, or None."""
    if not sprite.tex_name:
        return None
    frames = assets.sprite_frames(sprite.tex_name, sprite.anim_row)
    if frames is None or frames.shape[0] == 0:
        return None
    if frames.shape[0] == 1:
        return frames[0]
    if sprite.frame is not None:
        return frames[max(-frames.shape[0], min(frames.shape[0] - 1, sprite.frame))]
    frame_idx = int(anim_time * sprite.anim_speed) % frames.shape[0]
    return frames[frame_idx]


def _paint_textured(frame, cols, rows, x_left, top_y, sprite_w, sprite_h,
                    tex, f, fog_col) -> None:
    fw, fh = tex.shape[0], tex.shape[1]
    u = np.clip((cols - x_left) * fw // sprite_w, 0, fw - 1)
    v = np.clip((rows - top_y) * fh // sprite_h, 0, fh - 1)
    block = tex[np.ix_(u, v)]                           # (nc, nr, 4) [x, y]
    alpha = block[..., 3:4].astype(np.float32) / 255.0
    if not alpha.any():
        return
    rgb = block[..., :3].astype(np.float32)
    if f > 0.0:
        rgb = rgb * (1.0 - f) + fog_col * f
    dst = frame[np.ix_(cols, rows)].astype(np.float32)
    out = dst * (1.0 - alpha) + rgb * alpha
    frame[np.ix_(cols, rows)] = np.clip(out, 0, 255).astype(np.uint8)


def _paint_solid(frame, cols, rows, sprite, f, fog_col) -> None:
    color = np.array(SPRITE_COLORS.get(sprite.kind, (255, 255, 255)), dtype=np.float32)
    shaded = (color * (1.0 - f) + fog_col * f).astype(np.uint8)
    frame[np.ix_(cols, rows)] = shaded


def default_sprite_set() -> list[Sprite]:
    """A few placeholder sprites for the test scene."""
    return [
        Sprite(3.5, 3.5, "drone"),
        Sprite(5.5, 4.5, "guard"),
        Sprite(4.5, 6.0, "pickup", scale=0.6),
        Sprite(2.5, 5.5, "prop",   scale=0.8),
    ]
