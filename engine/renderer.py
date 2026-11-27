"""
DDA raycasting renderer (Wolfenstein 3D style).

Pipeline per frame:
    1. clear() - cached fogged floor / ceiling gradient fill.
    2. cast_and_draw_walls(camera, world_map)
         - one ray per internal-resolution column via NumPy-vectorized DDA
           (rays stop once they pass fog_full + 1)
         - fisheye-corrected perpendicular distance
         - fully vectorised texture gather, shading and fog blend
         - writes per-column depth into `zbuffer` for sprite occlusion
    3. sprites.draw(...) - see engine/sprites.py, uses `zbuffer`.
    4. present() - nearest-neighbour upscale of the internal frame to the
       screen, then the HUD draws directly on the screen.

The framebuffer is a numpy (W, H, 3) uint8 array at *internal* resolution
(screen size / config.RENDER_SCALE).
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pygame

import config
from engine import textures as texmod
from engine.camera import Camera, projection_focal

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
    """Software raycasting renderer producing an internal-res framebuffer."""

    _BG_CACHE_MAX = 96

    def __init__(
        self,
        screen: pygame.Surface,
        *,
        floor_color: tuple[int, int, int] = (35, 30, 28),
        ceiling_color: tuple[int, int, int] = (18, 20, 26),
        render_scale: int | None = None,
    ) -> None:
        self.screen = screen
        scale = int(render_scale if render_scale is not None
                    else getattr(config, "RENDER_SCALE", 1))
        self.render_scale = max(1, scale)
        self.screen_width = config.SCREEN_WIDTH
        self.screen_height = config.SCREEN_HEIGHT
        self.width = max(1, self.screen_width // self.render_scale)
        self.height = max(1, self.screen_height // self.render_scale)
        self.half_h = self.height // 2
        # Projection focal length in internal pixels: (w/2) / tan(fov/2).
        # Walls, floor fog and sprites must all share this scale.
        self.focal = projection_focal(self.width)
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
        self._rows = np.arange(self.height, dtype=np.int32)

        self._tex_size = config.WALL_HEIGHT

        # Horizon shift in INTERNAL pixels (head bob / crouch / recoil).
        self.horizon_shift = 0

        # Map cache.
        self._map_src: object | None = None
        self._map_flat: np.ndarray | None = None   # (map_h, map_w) source copy
        self._map_np: np.ndarray | None = None     # [x, y] transposed copy

        # Wall texture atlas (flat gather table).
        self._tex_index: dict[int, int] = {}
        self._tex_flat: np.ndarray | None = None
        self._atlas_size = 0

        # Background (floor/ceiling) column cache keyed by horizon + fog.
        self._bg_cache: dict[tuple, np.ndarray] = {}

        # Present surfaces.
        self._present_surf: pygame.Surface | None = None
        self._present_key: tuple | None = None

    # ── map cache ─────────────────────────────────────────
    def invalidate_map(self) -> None:
        """Force the cached NumPy map to be rebuilt on the next frame."""
        self._map_flat = None
        self._map_np = None
        self._map_src = None

    def _get_map(self, world_map: Sequence[Sequence[int]]) -> np.ndarray:
        """Return the [x, y] int32 map, refreshed only if the grid changed."""
        cur = np.asarray(world_map, dtype=np.int32)
        if (
            self._map_flat is None
            or self._map_flat.shape != cur.shape
            or not np.array_equal(self._map_flat, cur)
        ):
            self._map_flat = cur
            self._map_np = cur.T.copy()
        assert self._map_np is not None
        return self._map_np

    # ── textures ──────────────────────────────────────────
    def _ensure_textures(self, wall_types: np.ndarray) -> None:
        missing = [int(t) for t in wall_types if int(t) not in self._tex_index]
        if not missing:
            return
        types = sorted(set(self._tex_index) | set(missing))
        size = self._tex_size
        stack = []
        for t in types:
            arr = texmod.get_texture(t)
            if arr.shape[0] != size or arr.shape[1] != size:
                xi = np.arange(size) * arr.shape[0] // size
                yi = np.arange(size) * arr.shape[1] // size
                arr = arr[np.ix_(xi, yi)]
            stack.append(np.ascontiguousarray(arr[..., :3], dtype=np.uint8))
        self._tex_index = {t: i for i, t in enumerate(types)}
        self._tex_flat = np.stack(stack).reshape(-1, 3)
        self._atlas_size = size

    # ── fog helpers ───────────────────────────────────────
    def _fog_factor(self, dist: np.ndarray) -> np.ndarray:
        span = max(self.fog_full - self.fog_start, 1e-3)
        return np.clip((dist - self.fog_start) / span, 0.0, 1.0).astype(np.float32)

    def _background_column(self, horizon: int) -> np.ndarray:
        """(H, 3) uint8 floor/ceiling column fogged toward the horizon."""
        key = (horizon, self.fog_color.tobytes(), self.fog_start, self.fog_full,
               self.floor_color.tobytes(), self.ceiling_color.tobytes())
        col = self._bg_cache.get(key)
        if col is not None:
            return col
        h = self.height
        rows = np.arange(h, dtype=np.float32) + 0.5
        offset = np.abs(rows - float(horizon))
        # Floor/ceiling row distance for an eye height of half a wall.
        dist = (self.focal * 0.5 * float(config.WALL_WORLD_HEIGHT)) / np.maximum(offset, 1e-3)
        f = self._fog_factor(dist)[:, None]
        base = np.where(
            (np.arange(h) >= horizon)[:, None],
            self.floor_color.astype(np.float32)[None, :],
            self.ceiling_color.astype(np.float32)[None, :],
        )
        col = (base * (1.0 - f) + self.fog_color[None, :] * f)
        col = np.clip(col + 0.5, 0, 255).astype(np.uint8)
        if len(self._bg_cache) >= self._BG_CACHE_MAX:
            self._bg_cache.clear()
        self._bg_cache[key] = col
        return col

    # ── frame lifecycle ───────────────────────────────────
    def clear(self) -> None:
        """Fill framebuffer with the cached fogged floor/ceiling gradient."""
        horizon = int(np.clip(self.half_h + int(self.horizon_shift), 0, self.height))
        np.copyto(self.frame, self._background_column(horizon)[None, :, :])
        self.zbuffer.fill(np.inf)

    def present(self) -> None:
        """Blit the internal framebuffer to the display surface (nearest)."""
        screen = self.screen
        size = screen.get_size()
        if self.render_scale == 1 and size == (self.width, self.height):
            pygame.surfarray.blit_array(screen, self.frame)
            return
        key = (size, id(screen))
        if self._present_surf is None or self._present_key != key:
            self._present_surf = pygame.Surface((self.width, self.height), 0, screen)
            self._present_key = key
        pygame.surfarray.blit_array(self._present_surf, self.frame)
        pygame.transform.scale(self._present_surf, size, screen)

    # ── main pass ─────────────────────────────────────────
    def render(self, camera: Camera, world_map: Sequence[Sequence[int]] | None = None) -> None:
        camera.update_view()
        # pitch_offset is in SCREEN pixels; convert to internal pixels.
        self.horizon_shift = int(round(
            camera.pitch_offset * self.height / float(self.screen_height)
        ))
        self.clear()
        self.cast_and_draw_walls(camera, world_map if world_map is not None else MAP)

    # ── DDA raycasting ────────────────────────────────────
    def cast_and_draw_walls(
        self,
        camera: Camera,
        world_map: Sequence[Sequence[int]],
    ) -> None:
        """Cast one ray per internal column and paint textured wall strips."""
        w = self.width
        h = self.height
        half_h = self.half_h
        shift = int(self.horizon_shift)

        px, py = camera.x, camera.y
        dx, dy = camera.dir_x, camera.dir_y
        plx, ply = camera.plane_x, camera.plane_y

        cam_x = self._cam_x
        rdx = dx + plx * cam_x
        rdy = dy + ply * cam_x

        wmap = self._get_map(world_map)
        map_w, map_h = wmap.shape

        eps = 1e-20
        safe_rdx = np.where(np.abs(rdx) < eps, np.float32(eps), rdx)
        safe_rdy = np.where(np.abs(rdy) < eps, np.float32(eps), rdy)
        ddx = np.abs(1.0 / safe_rdx).astype(np.float32)
        ddy = np.abs(1.0 / safe_rdy).astype(np.float32)

        mx = int(np.floor(px))
        my = int(np.floor(py))
        mx_arr = np.full(w, mx, dtype=np.int32)
        my_arr = np.full(w, my, dtype=np.int32)

        step_x = np.where(rdx < 0, -1, 1).astype(np.int32)
        step_y = np.where(rdy < 0, -1, 1).astype(np.int32)

        side_dx = np.where(rdx < 0, (px - mx) * ddx, (mx + 1.0 - px) * ddx).astype(np.float32)
        side_dy = np.where(rdy < 0, (py - my) * ddy, (my + 1.0 - py) * ddy).astype(np.float32)

        # Rays whose next grid crossing is beyond this distance are pure fog.
        fog_limit = min(self.fog_full + 1.0, self.render_distance + 1.0)

        max_iter = int(self.render_distance) * 2 + 8
        hit = np.zeros(w, dtype=bool)
        fogged = np.zeros(w, dtype=bool)
        side = np.zeros(w, dtype=np.int8)
        wall_type = np.zeros(w, dtype=np.int32)

        for _ in range(max_iter):
            active = ~(hit | fogged)
            if not active.any():
                break

            x_step_mask = active & (side_dx < side_dy)
            y_step_mask = active & ~x_step_mask
            side_dx[x_step_mask] += ddx[x_step_mask]
            mx_arr[x_step_mask] += step_x[x_step_mask]
            side[x_step_mask] = 0
            side_dy[y_step_mask] += ddy[y_step_mask]
            my_arr[y_step_mask] += step_y[y_step_mask]
            side[y_step_mask] = 1

            # Distance travelled to the cell just entered.
            travelled = np.where(side == 0, side_dx - ddx, side_dy - ddy)
            too_far = active & (travelled > fog_limit)
            if too_far.any():
                fogged |= too_far
                active = active & ~too_far

            out_of_bounds = active & (
                (mx_arr < 0) | (mx_arr >= map_w) |
                (my_arr < 0) | (my_arr >= map_h)
            )
            if out_of_bounds.any():
                hit |= out_of_bounds
                wall_type[out_of_bounds] = 1

            still = active & ~out_of_bounds
            idx_all = np.nonzero(still)[0]
            if idx_all.size:
                sample = wmap[mx_arr[idx_all], my_arr[idx_all]]
                m = sample > 0
                idx = idx_all[m]
                hit[idx] = True
                wall_type[idx] = sample[m]

        perp = np.where(side == 0, side_dx - ddx, side_dy - ddy).astype(np.float32)
        perp = np.maximum(perp, 1e-4)
        perp[fogged] = fog_limit

        self.zbuffer[:] = perp

        slice_h = (float(config.WALL_WORLD_HEIGHT) / perp) * self.focal
        slice_h_i = slice_h.astype(np.int32)
        centre = half_h + shift
        draw_start = np.clip(centre - slice_h_i // 2, 0, h)
        draw_end = np.clip(centre + slice_h_i // 2, 0, h)

        paint = hit & ~fogged & (draw_end > draw_start)
        cols = np.nonzero(paint)[0]
        if cols.size == 0:
            return

        wall_x = np.where(side == 0, py + perp * rdy, px + perp * rdx)
        wall_x -= np.floor(wall_x)
        tex_size = self._tex_size
        tex_x = (wall_x * tex_size).astype(np.int32)
        flip_x = ((side == 0) & (rdx > 0)) | ((side == 1) & (rdy < 0))
        tex_x = np.where(flip_x, tex_size - tex_x - 1, tex_x)
        tex_x = np.clip(tex_x, 0, tex_size - 1)

        side_shade = np.where(side == 1, 0.75, 1.0).astype(np.float32)
        fog_factor = self._fog_factor(perp)
        inv_slice = tex_size / np.maximum(slice_h, 1e-3)

        self._paint_columns(
            cols=cols,
            wall_type=wall_type[cols],
            tex_x=tex_x[cols],
            inv_slice=inv_slice[cols],
            slice_h=slice_h[cols],
            draw_start=draw_start[cols],
            draw_end=draw_end[cols],
            centre=centre,
            side_shade=side_shade[cols],
            fog_factor=fog_factor[cols],
        )

    def _paint_columns(
        self,
        *,
        cols: np.ndarray,
        wall_type: np.ndarray,
        tex_x: np.ndarray,
        inv_slice: np.ndarray,
        slice_h: np.ndarray,
        draw_start: np.ndarray,
        draw_end: np.ndarray,
        centre: int,
        side_shade: np.ndarray,
        fog_factor: np.ndarray,
    ) -> None:
        """Vectorised wall painter: one gather + blend over an (n, R) block.

        ``R`` is the union of the visible row spans, so cost scales with the
        wall area actually on screen rather than a per-column Python loop.
        """
        self._ensure_textures(np.unique(wall_type))
        assert self._tex_flat is not None
        size = self._atlas_size

        r0 = int(draw_start.min())
        r1 = int(draw_end.max())
        if r1 <= r0:
            return
        rows = self._rows[r0:r1]                                 # (R,)

        tidx = self._lookup_tex_index(wall_type)
        base = (tidx * size + tex_x) * size                      # (n,)

        top = float(centre) - slice_h * 0.5                      # (n,)
        ty = ((rows[None, :] - top[:, None]) * inv_slice[:, None]).astype(np.int32)
        np.clip(ty, 0, size - 1, out=ty)
        ty += base[:, None]
        px = self._tex_flat[ty]                                  # (n, R, 3) uint8

        # Integer shade + fog blend: out = (px * m + fog * 256 * f) >> 8
        mult = np.rint(256.0 * side_shade * (1.0 - fog_factor)).astype(np.uint16)
        add = np.rint(self.fog_color[None, :] * (256.0 * fog_factor[:, None])).astype(np.uint16)
        out16 = px.astype(np.uint16)
        out16 *= mult[:, None, None]
        out16 += add[:, None, :]
        out16 >>= 8
        out = out16.astype(np.uint8)

        ds = draw_start[:, None]
        de = draw_end[:, None]
        mask = (rows[None, :] >= ds) & (rows[None, :] < de)       # (n, R)
        region = self.frame[cols, r0:r1]                         # copy (n, R, 3)
        np.copyto(region, out, where=mask[..., None])
        self.frame[cols, r0:r1] = region

    def _lookup_tex_index(self, wall_type: np.ndarray) -> np.ndarray:
        lut = np.zeros(int(max(self._tex_index)) + 1, dtype=np.int32)
        for t, i in self._tex_index.items():
            lut[t] = i
        return lut[wall_type]
