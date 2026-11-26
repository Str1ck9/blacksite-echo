"""Phase 4 renderer tests: internal resolution, map cache, fog cutoff, gradient."""

from __future__ import annotations

import os
import unittest
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np  # noqa: E402
import pygame  # noqa: E402

import config  # noqa: E402
from engine import renderer as rmod  # noqa: E402
from engine.camera import Camera  # noqa: E402
from engine.renderer import Renderer  # noqa: E402


def _room(size: int = 8) -> list[list[int]]:
    g = [[0] * size for _ in range(size)]
    for i in range(size):
        g[0][i] = g[size - 1][i] = g[i][0] = g[i][size - 1] = 1
    return g


class RenderScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pygame.init()
        cls.screen = pygame.display.set_mode((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))

    def test_shapes_scale_1_and_2(self) -> None:
        for scale in (1, 2):
            r = Renderer(self.screen, render_scale=scale)
            w, h = config.SCREEN_WIDTH // scale, config.SCREEN_HEIGHT // scale
            self.assertEqual(r.frame.shape, (w, h, 3))
            self.assertEqual(r.zbuffer.shape, (w,))
            cam = Camera(x=4.0, y=4.0)
            r.render(cam, _room())
            r.present()
            self.assertTrue(np.isfinite(r.zbuffer).all())

    def test_horizon_converted_to_internal_pixels(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        cam = Camera(x=4.0, y=4.0)
        cam.pitch_offset = 40.0
        r.render(cam, _room())
        self.assertEqual(r.horizon_shift, 20)
        r1 = Renderer(self.screen, render_scale=1)
        r1.render(cam, _room())
        self.assertEqual(r1.horizon_shift, 40)

    def test_present_fills_screen(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        r.render(Camera(x=4.0, y=4.0), _room())
        self.screen.fill((255, 0, 255))
        r.present()
        self.assertNotEqual(tuple(self.screen.get_at((1, 1)))[:3], (255, 0, 255))
        self.assertNotEqual(tuple(self.screen.get_at((1022, 766)))[:3], (255, 0, 255))


class MapCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pygame.init()
        cls.screen = pygame.display.set_mode((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))

    def test_cache_reused_and_door_change_detected(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        grid = _room()
        grid[4][5] = 5  # door-like wall east of the camera
        cam = Camera(x=4.5, y=4.5, angle=0.0)
        r.render(cam, grid)
        first = r._map_np
        d_closed = float(r.zbuffer[r.width // 2])
        r.render(cam, grid)
        self.assertIs(r._map_np, first)           # unchanged grid -> same cache
        grid[4][5] = 0                            # door opens in place
        r.render(cam, grid)
        d_open = float(r.zbuffer[r.width // 2])
        self.assertIsNot(r._map_np, first)
        self.assertGreater(d_open, d_closed + 1.0)

    def test_invalidate_map(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        grid = _room()
        r.render(Camera(x=4.0, y=4.0), grid)
        first = r._map_np
        r.invalidate_map()
        r.render(Camera(x=4.0, y=4.0), grid)
        self.assertIsNot(r._map_np, first)


class FogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        pygame.init()
        cls.screen = pygame.display.set_mode((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))

    def test_beyond_fog_rays_sample_no_textures(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        r.fog_full = 10.0
        r.fog_start = 4.0
        cam = Camera(x=40.5, y=40.5, angle=0.0)   # nearest wall is 39 cells away
        with mock.patch.object(rmod.texmod, "get_texture",
                               side_effect=AssertionError("texture sampled")):
            r.render(cam, _room(80))
        centre = r.width // 2
        self.assertLessEqual(float(r.zbuffer[centre]), r.fog_full + 1.0 + 1e-3)
        # Centre column shows no wall: rows above/below the horizon are background.
        col = r.frame[centre]
        bg = r._background_column(r.half_h)
        self.assertTrue(np.array_equal(col, bg))

    def test_floor_gradient_monotonic_toward_fog(self) -> None:
        r = Renderer(self.screen, render_scale=2)
        horizon = r.half_h
        col = r._background_column(horizon).astype(np.int32)
        fog = r.fog_color.astype(np.int32)
        floor = col[horizon:]
        ceil = col[:horizon][::-1]            # ordered horizon -> top
        for seg, base in ((floor, r.floor_color), (ceil, r.ceiling_color)):
            d = np.abs(seg - fog).sum(axis=1)
            # Distance to fog colour grows monotonically away from the horizon.
            self.assertTrue((np.diff(d) >= -1).all())
            self.assertLess(d[0], d[-1])
            self.assertLessEqual(int(np.abs(seg[-1] - base.astype(np.int32)).max()), 2)


if __name__ == "__main__":
    unittest.main()
