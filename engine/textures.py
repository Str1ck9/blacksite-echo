"""
Procedural placeholder wall textures.

Generates NumPy RGB arrays for wall types 1..4 so the renderer can sample
per-column texture strips without any on-disk assets.

All textures are WALL_HEIGHT x WALL_HEIGHT (config.WALL_HEIGHT).
Shape convention matches pygame.surfarray: (width, height, 3), uint8.
"""

from __future__ import annotations

import numpy as np

import config

TEX_SIZE = int(config.WALL_HEIGHT)


def _brick(color_a=(140, 60, 55), color_b=(90, 40, 35), mortar=(30, 25, 25)) -> np.ndarray:
    """Brick pattern with offset rows."""
    s = TEX_SIZE
    tex = np.zeros((s, s, 3), dtype=np.uint8)
    brick_w = s // 4
    brick_h = s // 8
    for row in range(s // brick_h):
        y0 = row * brick_h
        y1 = y0 + brick_h
        offset = (brick_w // 2) if row % 2 else 0
        for col in range(-1, s // brick_w + 1):
            x0 = col * brick_w + offset
            x1 = x0 + brick_w
            xa = max(x0, 0)
            xb = min(x1, s)
            if xa >= xb:
                continue
            base = color_a if (row + col) % 2 == 0 else color_b
            tex[xa:xb, y0:y1] = base
        # mortar horizontal
        tex[:, y1 - 1:y1] = mortar
    # mortar vertical (rough)
    for row in range(s // brick_h):
        y0 = row * brick_h
        y1 = y0 + brick_h
        offset = (brick_w // 2) if row % 2 else 0
        for col in range(-1, s // brick_w + 2):
            x = col * brick_w + offset
            if 0 <= x < s:
                tex[x, y0:y1] = mortar
    # subtle noise
    rng = np.random.default_rng(1)
    noise = rng.integers(-8, 8, size=(s, s, 1), dtype=np.int16)
    tex = np.clip(tex.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return tex


def _metal(color_a=(80, 90, 105), color_b=(55, 65, 78), rivet=(30, 34, 40)) -> np.ndarray:
    """Riveted metal panels."""
    s = TEX_SIZE
    xs = np.arange(s)
    ys = np.arange(s)
    xg, yg = np.meshgrid(xs, ys, indexing="ij")
    panel = ((xg // (s // 2)) + (yg // (s // 2))) % 2
    tex = np.where(panel[..., None] == 0, np.array(color_a), np.array(color_b)).astype(np.uint8)
    # panel seams
    tex[s // 2 - 1:s // 2 + 1, :] = rivet
    tex[:, s // 2 - 1:s // 2 + 1] = rivet
    tex[0:2, :] = rivet
    tex[:, 0:2] = rivet
    # rivets in corners of each panel
    for px in (s // 8, s // 2 + s // 8, s - s // 8):
        for py in (s // 8, s // 2 + s // 8, s - s // 8):
            tex[px - 1:px + 2, py - 1:py + 2] = rivet
    rng = np.random.default_rng(2)
    noise = rng.integers(-6, 6, size=(s, s, 1), dtype=np.int16)
    tex = np.clip(tex.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return tex


def _tech(color_bg=(25, 55, 70), color_fg=(80, 200, 220), accent=(200, 240, 255)) -> np.ndarray:
    """Sci-fi tech panel: circuits/glowing lines."""
    s = TEX_SIZE
    tex = np.tile(np.array(color_bg, dtype=np.uint8), (s, s, 1))
    # horizontal glow lines
    for y in (s // 4, s // 2, 3 * s // 4):
        tex[:, y] = color_fg
        tex[:, y - 1] = color_fg
    # vertical strips
    for x in (s // 4, 3 * s // 4):
        tex[x - 1:x + 1, s // 4:3 * s // 4] = color_fg
    # accent dots
    for (x, y) in ((s // 4, s // 4), (3 * s // 4, s // 4),
                   (s // 4, 3 * s // 4), (3 * s // 4, 3 * s // 4)):
        tex[x - 1:x + 2, y - 1:y + 2] = accent
    rng = np.random.default_rng(3)
    noise = rng.integers(-4, 4, size=(s, s, 1), dtype=np.int16)
    tex = np.clip(tex.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return tex


def _concrete(color_a=(95, 95, 92), color_b=(70, 70, 68), crack=(35, 35, 35)) -> np.ndarray:
    """Rough concrete with cracks."""
    s = TEX_SIZE
    rng = np.random.default_rng(4)
    base = rng.integers(0, 2, size=(s, s))
    tex = np.where(base[..., None] == 0, np.array(color_a), np.array(color_b)).astype(np.uint8)
    # a couple of vertical cracks
    for x in (s // 3, 2 * s // 3):
        jitter = rng.integers(-1, 2, size=s)
        for y in range(s):
            xp = np.clip(x + int(jitter[y]), 0, s - 1)
            tex[xp, y] = crack
    # noise
    noise = rng.integers(-10, 10, size=(s, s, 1), dtype=np.int16)
    tex = np.clip(tex.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return tex


_GENERATORS = {
    1: _brick,
    2: _metal,
    3: _tech,
    4: _concrete,
    # Authored level materials without dedicated generators use explicit
    # material aliases instead of becoming invisible collision walls.
    5: _metal,
    6: _concrete,
    7: _tech,
    8: _metal,
    99: _metal,
}


_CACHE: dict[int, np.ndarray] = {}


def get_texture(wall_type: int) -> np.ndarray:
    """Return an (S, S, 3) uint8 array for the given wall type.

    Prefers a hand-authored PNG from ``assets/textures/`` and falls back to a
    procedural generator (unknown types fall back to type 1) so the renderer
    always has a texture even with no assets on disk.
    """
    if wall_type not in _CACHE:
        arr = None
        try:
            from engine import assets  # local import: avoids pygame at import time
            arr = assets.wall_texture(wall_type)
        except Exception:
            arr = None
        if arr is None:
            gen = _GENERATORS.get(wall_type, _brick)
            arr = gen()
        _CACHE[wall_type] = arr
    return _CACHE[wall_type]


def get_all_textures() -> dict[int, np.ndarray]:
    """Materialize and return the full texture table."""
    for t in _GENERATORS:
        get_texture(t)
    return dict(_CACHE)
