"""
Central image-asset loader.

Loads PNGs from ``assets/`` into NumPy arrays laid out to match the renderer's
framebuffer convention: ``(width, height, C)`` indexed ``[x, y]`` (the same
orientation ``pygame.surfarray`` uses). Everything is cached, and every loader
degrades gracefully to ``None`` when a file is missing or the display/video
subsystem is unavailable, so headless and asset-less runs never crash — callers
fall back to their procedural placeholders.

Public:
    load_rgba(path)             -> (W, H, 4) uint8  | None
    load_rgb(path)              -> (W, H, 3) uint8  | None
    wall_texture(wall_type)     -> (S, S, 3) uint8  | None
    sprite_frames(name, row=0)  -> (N, fw, fh, 4) uint8 | None
    weapon_surface(weapon_id)   -> pygame.Surface   | None
    muzzle_surface()            -> pygame.Surface   | None
    title_surface()             -> pygame.Surface   | None
    prop_sprite(name)           -> (64, 64, 4) uint8 | None   (terminal/camera/vent/alarm)
"""

from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
import pygame

import config

ASSETS = Path(__file__).resolve().parent.parent / "assets"

# Map integer wall material -> texture file stem (without extension).
WALL_FILES: dict[int, str] = {
    1: "wall_1",
    2: "wall_2",
    3: "wall_3",
    4: "wall_4",
    5: "wall_metal",
    6: "wall_concrete",
    7: "wall_lab_tile",
    8: "wall_rusted",
    99: "wall_door",
}

# Enemy sheets are an 8x4 grid of 64px frames; rows: idle/walk, attack, hurt, death.
_ENEMY_FRAME = 64
_ENEMY_ANIM_FRAMES = 8


def _video_ready() -> bool:
    """True when a display surface exists (needed to decode/convert images)."""
    return bool(pygame.display.get_init() and pygame.display.get_surface() is not None)


@functools.lru_cache(maxsize=None)
def _load_surface(path_str: str) -> pygame.Surface | None:
    p = Path(path_str)
    if not p.is_file():
        return None
    try:
        surf = pygame.image.load(str(p))
    except Exception:
        return None
    if _video_ready():
        try:
            surf = surf.convert_alpha()
        except pygame.error:
            pass
    return surf


@functools.lru_cache(maxsize=None)
def load_rgba(path_str: str) -> np.ndarray | None:
    """Return an (W, H, 4) uint8 array indexed [x, y], or None."""
    surf = _load_surface(path_str)
    if surf is None:
        return None
    rgb = pygame.surfarray.array3d(surf)          # (W, H, 3) [x, y]
    try:
        alpha = pygame.surfarray.array_alpha(surf)  # (W, H)
    except Exception:
        alpha = np.full(rgb.shape[:2], 255, dtype=np.uint8)
    return np.dstack([rgb, alpha]).astype(np.uint8)


def load_rgb(path_str: str) -> np.ndarray | None:
    rgba = load_rgba(path_str)
    return None if rgba is None else np.ascontiguousarray(rgba[:, :, :3])


@functools.lru_cache(maxsize=None)
def wall_texture(wall_type: int) -> np.ndarray | None:
    """Return an (S, S, 3) uint8 wall texture for *wall_type*, or None."""
    stem = WALL_FILES.get(int(wall_type))
    if stem is None:
        return None
    arr = load_rgb(str(ASSETS / "textures" / f"{stem}.png"))
    if arr is None:
        return None
    s = int(config.WALL_HEIGHT)
    if arr.shape[0] != s or arr.shape[1] != s:
        return None
    return np.ascontiguousarray(arr)


@functools.lru_cache(maxsize=None)
def sprite_frames(name: str, row: int = 0) -> np.ndarray | None:
    """Return animation frames as (N, fw, fh, 4) uint8, indexed [frame, x, y].

    Enemy sheets are an 8x4 grid: row 0 idle/walk, 1 attack, 2 hurt, 3 death.
    *row* selects the cycle; a missing or fully transparent row falls back to
    row 0. Everything else is treated as a single-frame image (row ignored).
    """
    sheet = load_rgba(str(ASSETS / "sprites" / f"{name}.png"))
    if sheet is None:
        return None
    w, h, _ = sheet.shape
    if name.startswith("enemy_") and w >= _ENEMY_FRAME * _ENEMY_ANIM_FRAMES and h >= _ENEMY_FRAME:
        f = _ENEMY_FRAME
        r = int(row)
        if r < 0 or (r + 1) * f > h or not sheet[:, r * f:(r + 1) * f, 3].any():
            r = 0
        frames = [sheet[i * f:(i + 1) * f, r * f:(r + 1) * f, :] for i in range(_ENEMY_ANIM_FRAMES)]
        return np.ascontiguousarray(np.stack(frames, axis=0))
    return np.ascontiguousarray(sheet[np.newaxis, ...])


@functools.lru_cache(maxsize=None)
def weapon_surface(weapon_id: str) -> pygame.Surface | None:
    return _load_surface(str(ASSETS / "sprites" / f"weapon_{weapon_id}.png"))


@functools.lru_cache(maxsize=None)
def muzzle_surface() -> pygame.Surface | None:
    return _load_surface(str(ASSETS / "sprites" / "fx_muzzle_flash.png"))


@functools.lru_cache(maxsize=None)
def title_surface() -> pygame.Surface | None:
    return _load_surface(str(ASSETS / "fonts" / "title.png"))


PROP_SPRITES = ("terminal", "camera", "camera_alert", "vent", "alarm")


def prop_sprite(name: str) -> np.ndarray | None:
    """Return the (W, H, 4) RGBA array for ``prop_<name>.png``, or None."""
    if name not in PROP_SPRITES:
        return None
    frames = sprite_frames(f"prop_{name}")
    return None if frames is None else frames[0]
