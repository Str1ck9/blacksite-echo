"""
DDA raycasting renderer (Wolfenstein 3D style).

Pipeline per frame:
    1. clear() — solid floor / ceiling fill.
    2. cast_and_draw_walls(camera, world_map)
         - one ray per screen column via NumPy-vectorized DDA
         - fisheye-corrected perpendicular distance
         - textured vertical strips blit into the framebuffer
         - distance fog lerp toward FOG_COLOR
         - writes per-column depth into `zbuffer` for sprite occlusion
    3. sprites.draw(...) — see engine/sprites.py, uses `zbuffer`.
    4. hud.draw(...)     — see engine/hud.py.

The framebuffer is a numpy (W, H, 3) uint8 array. We blit it to the pygame
display surface once per frame via `pygame.surfarray.blit_array`.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
import pygame

import config
from engine import textures as texmod
from engine.camera import Camera

# ── Placeholder map (used by the test harness) ────────────
MAP: list[list[int]] = [
    [1, 1, 1, 1, 1, 1, 1, 1],
    [1, 0, 0, 0, 0, 0, 0, 1],
    [1, 0, 2, 0, 3, 0, 0, 1],
    [1, 0, 0, 0, 0, 0, 0, 1],
    [1, 0, 0, 4, 0, 2, 0, 1],
    [1, 0, 0, 0, 0, 0, 0, 1],
    [1, 0, 0, 0, 0, 0, 0, 1],
    [1, 1, 1, 1, 1, 1, 1, 1],
]


def _as_np_map(grid: Sequence[Sequence[int]]) -> np.ndarray:
    arr = np.asarray(grid, dtype=np.int32)
    # grid stored as [row][col] = [y][x]; DDA wants [x, y].
    return arr.T.copy()


class Renderer:
    """Software raycasting renderer producing a full framebuffer per frame."""

    def __init__(
        self,
        screen: pygame.Surface,
        *,
        floor_color: tuple[int, int, int] = (35, 30, 28),
        ceiling_color: tuple[int, int, int] = (18, 20, 26),
    ) -> None:
        self.screen = screen
        self.width = config.SCREEN_WIDTH
        self.height = config.SCREEN_HEIGHT
        self.half_h = self.height // 2
        self.floor_color = np.array(floor_color, dtype=np.uint8)
        self.ceiling_color = np.array(ceiling_color, dtype=np.uint8)
        self.fog_color = np.array(config.FOG_COLOR, dtype=np.float32)
        self.fog_start = float(config.FOG_START)
        self.fog_full = float(config.FOG_FULL)
        self.render_distance = float(config.RENDER_DISTANCE)

        # Framebuffer: pygame.surfarray uses (W, H, 3) column-major.
        self.frame = np.empty((self.width, self.height, 3), dtype=np.uint8)

        # Per-column perpendicular distances (for sprite z-buffer).
        self.zbuffer = np.full(self.width, np.inf, dtype=np.float32)

        # Pre-normalize screen-column offsets: cam_x in [-1, 1].
        self._cam_x = (2.0 * np.arange(self.width, dtype=np.float32)
                       / float(self.width)) - 1.0

        # Materialize textures once (dict[int -> (S, S, 3)]).
        self._textures = texmod.get_all_textures()
        self._tex_size = config.WALL_HEIGHT

        # For horizon shift due to head bob / crouch.
        self.horizon_shift = 0

    # ── frame lifecycle ───────────────────────────────────
    def clear(self) -> None:
        """Fill framebuffer with ceiling (top half) and floor (bottom half)."""
        shift = int(self.horizon_shift)
        horizon = int(np.clip(self.half_h + shift, 0, self.height))
        self.frame[:, :horizon] = self.ceiling_color
        self.frame[:, horizon:] = self.floor_color
        self.zbuffer.fill(np.inf)

    def present(self) -> None:
        """Blit framebuffer to the display surface."""
        pygame.surfarray.blit_array(self.screen, self.frame)

    # ── main pass ─────────────────────────────────────────
    def render(self, camera: Camera, world_map: Sequence[Sequence[int]] | None = None) -> None:
        camera.update_view()
        self.horizon_shift = int(camera.pitch_offset)
        self.clear()
        self.cast_and_draw_walls(camera, world_map if world_map is not None else MAP)

    # ── DDA raycasting ────────────────────────────────────
    def cast_and_draw_walls(
        self,
        camera: Camera,
        world_map: Sequence[Sequence[int]],
    ) -> None:
        """Cast one ray per screen column and paint textured wall strips."""
        w = self.width
        h = self.height
        half_h = self.half_h
        shift = int(self.horizon_shift)

        # Player pose
        px, py = camera.x, camera.y
        dx, dy = camera.dir_x, camera.dir_y
        plx, ply = camera.plane_x, camera.plane_y

        # Vectorized ray directions: rdx = dx + plane_x * cam_x, rdy analogously.
        cam_x = self._cam_x
        rdx = dx + plx * cam_x                        # shape (W,)
        rdy = dy + ply * cam_x

        # World map as np array indexed [x, y].
        wmap = _as_np_map(world_map)
        map_w, map_h = wmap.shape

        # Deltas: distance the ray travels for one full step in x / y.
        # Safe against division by zero using np.inf where component is 0.
        eps = 1e-30
        ddx = np.where(np.abs(rdx) < eps, np.float32(1e30), np.abs(1.0 / rdx))
        ddy = np.where(np.abs(rdy) < eps, np.float32(1e30), np.abs(1.0 / rdy))

        # Current map cell indices.
        mx = np.floor(px).astype(np.int32)
        my = np.floor(py).astype(np.int32)
        mx_arr = np.full(w, mx, dtype=np.int32)
        my_arr = np.full(w, my, dtype=np.int32)

        # Step direction and side_dist (distance to next x/y grid line).
        step_x = np.where(rdx < 0, -1, 1).astype(np.int32)
        step_y = np.where(rdy < 0, -1, 1).astype(np.int32)

        side_dx = np.where(
            rdx < 0,
            (px - mx_arr) * ddx,
            (mx_arr + 1.0 - px) * ddx,
        ).astype(np.float32)
        side_dy = np.where(
            rdy < 0,
            (py - my_arr) * ddy,
            (my_arr + 1.0 - py) * ddy,
        ).astype(np.float32)

        # DDA loop (vectorized). Break when every ray has hit a wall or gone
        # past render_distance / left the map.
        max_iter = int(self.render_distance) * 2 + 8
        hit = np.zeros(w, dtype=bool)
        side = np.zeros(w, dtype=np.int8)   # 0 = x-side, 1 = y-side
        wall_type = np.zeros(w, dtype=np.int32)

        for _ in range(max_iter):
            active = ~hit
            if not active.any():
                break

            x_step_mask = active & (side_dx < side_dy)
            y_step_mask = active & ~x_step_mask
            # Advance side_dist and cell index along whichever axis is closer.
            side_dx[x_step_mask] += ddx[x_step_mask]
            mx_arr[x_step_mask] += step_x[x_step_mask]
            side[x_step_mask] = 0

            side_dy[y_step_mask] += ddy[y_step_mask]
            my_arr[y_step_mask] += step_y[y_step_mask]
            side[y_step_mask] = 1

            # Rays that left the map -> mark hit with wall_type=1 at max dist.
            out_of_bounds = active & (
                (mx_arr < 0) | (mx_arr >= map_w) |
                (my_arr < 0) | (my_arr >= map_h)
            )
            if out_of_bounds.any():
                hit |= out_of_bounds
                wall_type[out_of_bounds] = 1

            # Sample map at the current cell for still-active rays.
            still = active & ~out_of_bounds
            if still.any():
                sample = wmap[
                    np.clip(mx_arr[still], 0, map_w - 1),
                    np.clip(my_arr[still], 0, map_h - 1),
                ]
                just_hit_local = sample > 0
                # scatter back
                idx = np.nonzero(still)[0][just_hit_local]
                hit[idx] = True
                wall_type[idx] = sample[just_hit_local]

        # Perpendicular distance (fisheye correction is built into this form:
        # side_dist - delta_dist along the axis we last stepped).
        perp = np.where(
            side == 0,
            side_dx - ddx,
            side_dy - ddy,
        ).astype(np.float32)
        # Guard against zero / negative
        perp = np.maximum(perp, 1e-4)

        # Store in z-buffer for sprite occlusion.
        self.zbuffer[:] = perp

        # Slice heights.
        slice_h = (float(config.WALL_HEIGHT) / perp) * (h / 2.0)
        slice_h_i = slice_h.astype(np.int32)

        # Draw start/end pixels for each column, clipped to screen.
        centre = half_h + shift
        draw_start = np.clip(centre - slice_h_i // 2, 0, h)
        draw_end = np.clip(centre + slice_h_i // 2, 0, h)

        # Where the ray hit the wall (fraction along the wall face) — used
        # to pick the texture column.
        wall_x = np.where(
            side == 0,
            py + perp * rdy,
            px + perp * rdx,
        )
        wall_x -= np.floor(wall_x)                     # fractional part

        tex_size = self._tex_size
        tex_x = (wall_x * tex_size).astype(np.int32)
        # Flip texture for mirror-consistent look on opposite faces.
        flip_x = ((side == 0) & (rdx > 0)) | ((side == 1) & (rdy < 0))
        tex_x = np.where(flip_x, tex_size - tex_x - 1, tex_x)
        tex_x = np.clip(tex_x, 0, tex_size - 1)

        # Shading darkening for y-side hits.
        side_shade = np.where(side == 1, 0.75, 1.0).astype(np.float32)

        # Fog factor per column: 0 at fog_start, 1 at fog_full.
        fog_factor = np.clip(
            (perp - self.fog_start) / max(self.fog_full - self.fog_start, 1e-3),
            0.0,
            1.0,
        ).astype(np.float32)

        # Precompute inverse slice height for stepping through texture y.
        # step per pixel = tex_size / slice_h  (scaled by 65536 for int math)
        inv_slice = tex_size / np.maximum(slice_h, 1e-3)

        # Group columns by wall type to sample from the correct texture with
        # a single vectorized pass per type. Small number of types (≤4).
        centre_arr = np.full(w, centre, dtype=np.int32)
        for wtype, tex_arr in self._textures.items():
            cols = np.where(wall_type == wtype)[0]
            if cols.size == 0:
                continue
            self._paint_columns(
                cols=cols,
                tex_arr=tex_arr,
                tex_x=tex_x[cols],
                inv_slice=inv_slice[cols],
                slice_h=slice_h[cols],
                draw_start=draw_start[cols],
                draw_end=draw_end[cols],
                centre=centre_arr[cols],
                side_shade=side_shade[cols],
                fog_factor=fog_factor[cols],
            )

    def _paint_columns(
        self,
        *,
        cols: np.ndarray,
        tex_arr: np.ndarray,
        tex_x: np.ndarray,
        inv_slice: np.ndarray,
        slice_h: np.ndarray,
        draw_start: np.ndarray,
        draw_end: np.ndarray,
        centre: np.ndarray,
        side_shade: np.ndarray,
        fog_factor: np.ndarray,
    ) -> None:
        """Paint a set of columns from a single wall texture into ``self.frame``.

        Fully vectorized: builds an (N, H) row-index array where rows outside
        each column's [draw_start, draw_end) span are masked, samples the
        wall texture, applies shading + fog, and writes back to the frame.
        """
        h = self.height
        tex_size = tex_arr.shape[1]
        n = cols.shape[0]
        if n == 0:
            return

        # Row index grid: (H,) broadcast against (N, 1) below.
        rows = np.arange(h, dtype=np.float32)                        # (H,)

        # For each column, the top of the (unclipped) wall slice is
        # centre - slice_h/2. Texture y at screen row r is:
        #   (r - top_of_slice) * (tex_size / slice_h)
        top = centre.astype(np.float32) - slice_h * 0.5              # (N,)
        step = inv_slice.astype(np.float32)                          # (N,)

        # (N, H) texture-y as float
        ty = (rows[None, :] - top[:, None]) * step[:, None]
        ty_i = ty.astype(np.int32)
        np.clip(ty_i, 0, tex_size - 1, out=ty_i)

        # Gather texel colors: strips[i] = tex_arr[tex_x[i]] has shape (tex_size, 3)
        strips = tex_arr[tex_x]                                      # (N, tex_size, 3)

        # Fancy-index over the tex_size axis using ty_i.
        # Result shape: (N, H, 3)
        row_idx = np.arange(n)[:, None]
        colors = strips[row_idx, ty_i].astype(np.float32)

        # Apply per-column shading + fog (broadcast over height and channels).
        shade = side_shade.astype(np.float32)[:, None, None]
        colors *= shade

        fog = fog_factor.astype(np.float32)[:, None, None]
        # colors = colors*(1-fog) + fog_color*fog
        colors = colors * (1.0 - fog) + self.fog_color[None, None, :] * fog

        np.clip(colors, 0, 255, out=colors)
        colors_u8 = colors.astype(np.uint8)                          # (N, H, 3)

        # Row mask: only rows within [draw_start, draw_end) get written.
        ds = draw_start.astype(np.int32)[:, None]                    # (N, 1)
        de = draw_end.astype(np.int32)[:, None]
        row_arr = np.arange(h, dtype=np.int32)[None, :]              # (1, H)
        mask = (row_arr >= ds) & (row_arr < de)                       # (N, H) bool

        # Write masked pixels back into the framebuffer.
        # np.where broadcasts to (N, H, 3).
        target = self.frame[cols]                                     # (N, H, 3) view-copy
        np.copyto(target, colors_u8, where=mask[..., None])
        self.frame[cols] = target
