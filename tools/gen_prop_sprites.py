"""Generate the interactable prop sprites (deterministic, original pixel art).

Writes 64x64 RGBA PNGs into ``assets/sprites/``:
    prop_terminal.png, prop_camera.png, prop_camera_alert.png,
    prop_vent.png, prop_alarm.png

Run:  python tools/gen_prop_sprites.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np  # noqa: E402
import pygame  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "assets" / "sprites"
SIZE = 64

OUTLINE = (12, 14, 18)
STEEL_D = (44, 50, 58)
STEEL_M = (78, 88, 98)
STEEL_L = (118, 130, 142)
SCREEN_BG = (6, 28, 16)
GREEN = (60, 255, 130)
GREEN_D = (30, 150, 80)
RED = (230, 40, 40)
RED_D = (130, 20, 24)
AMBER = (255, 190, 60)


def _surface() -> pygame.Surface:
    return pygame.Surface((SIZE, SIZE), pygame.SRCALPHA)


def _box(s: pygame.Surface, rect: tuple[int, int, int, int], fill, edge=OUTLINE) -> None:
    pygame.draw.rect(s, edge, rect)
    x, y, w, h = rect
    pygame.draw.rect(s, fill, (x + 1, y + 1, w - 2, h - 2))


def terminal() -> pygame.Surface:
    s = _surface()
    _box(s, (14, 52, 36, 10), STEEL_D)                 # base / desk
    _box(s, (28, 44, 8, 9), STEEL_M)                   # neck
    _box(s, (10, 8, 44, 38), STEEL_M)                  # monitor body
    pygame.draw.line(s, STEEL_L, (11, 9), (52, 9))     # top highlight
    _box(s, (15, 13, 34, 26), SCREEN_BG, STEEL_D)      # screen
    for i, w in enumerate((22, 16, 26, 10, 20)):       # text lines
        pygame.draw.line(s, GREEN if i % 2 == 0 else GREEN_D,
                         (18, 17 + i * 4), (18 + w, 17 + i * 4))
    pygame.draw.rect(s, GREEN, (18, 36, 4, 2))         # cursor
    pygame.draw.rect(s, AMBER, (14, 41, 3, 2))         # status LEDs
    pygame.draw.rect(s, GREEN, (19, 41, 3, 2))
    for x in range(40, 52, 3):                         # vent slots
        pygame.draw.line(s, STEEL_D, (x, 41), (x, 43))
    return s


def camera(alert: bool = False) -> pygame.Surface:
    s = _surface()
    _box(s, (4, 6, 10, 28), STEEL_D)                   # wall mount plate
    _box(s, (12, 14, 8, 6), STEEL_M)                   # arm
    _box(s, (18, 12, 40, 20), STEEL_M)                 # housing
    pygame.draw.line(s, STEEL_L, (19, 13), (56, 13))
    _box(s, (50, 15, 10, 14), STEEL_D)                 # lens hood
    lens = RED if alert else (30, 60, 90)
    pygame.draw.circle(s, OUTLINE, (55, 22), 5)
    pygame.draw.circle(s, lens, (55, 22), 4)
    pygame.draw.rect(s, (255, 255, 255), (54, 20, 2, 2))
    led = RED if alert else RED_D
    pygame.draw.rect(s, led, (24, 17, 4, 4))           # status LED
    if alert:
        pygame.draw.rect(s, (255, 150, 150), (25, 18, 2, 2))
        pygame.draw.rect(s, (255, 80, 80, 110), (22, 15, 8, 8), 1)
    for x in range(32, 46, 4):
        pygame.draw.line(s, STEEL_D, (x, 20), (x, 28))
    return s


def vent() -> pygame.Surface:
    s = _surface()
    _box(s, (6, 14, 52, 40), STEEL_L)                  # frame
    _box(s, (10, 18, 44, 32), OUTLINE, STEEL_D)        # dark opening
    for i in range(5):                                 # louvres
        y = 21 + i * 6
        pygame.draw.rect(s, STEEL_M, (11, y, 42, 3))
        pygame.draw.line(s, STEEL_L, (11, y), (52, y))
        pygame.draw.line(s, STEEL_D, (11, y + 3), (52, y + 3))
    for (x, y) in ((8, 16), (54, 16), (8, 51), (54, 51)):  # screws
        pygame.draw.rect(s, STEEL_D, (x, y, 2, 2))
    return s


def alarm() -> pygame.Surface:
    s = _surface()
    _box(s, (14, 8, 36, 48), STEEL_M)                  # panel
    pygame.draw.line(s, STEEL_L, (15, 9), (48, 9))
    _box(s, (22, 12, 20, 12), RED_D)                   # beacon housing
    pygame.draw.circle(s, RED, (32, 18), 5)
    pygame.draw.rect(s, (255, 170, 170), (30, 16, 2, 2))
    _box(s, (20, 28, 24, 10), SCREEN_BG, STEEL_D)      # status display
    pygame.draw.line(s, GREEN_D, (23, 33), (40, 33))
    pygame.draw.rect(s, AMBER, (22, 30, 3, 2))
    _box(s, (24, 42, 16, 10), RED)                     # big button
    pygame.draw.line(s, (255, 150, 150), (25, 43), (38, 43))
    pygame.draw.line(s, RED_D, (25, 50), (38, 50))
    for y in (10, 52):                                 # hazard stripes
        for x in range(16, 48, 8):
            pygame.draw.rect(s, AMBER, (x, y, 4, 2))
    return s


SPRITES = {
    "prop_terminal.png": terminal,
    "prop_camera.png": lambda: camera(False),
    "prop_camera_alert.png": lambda: camera(True),
    "prop_vent.png": vent,
    "prop_alarm.png": alarm,
}


def main() -> int:
    pygame.init()
    pygame.display.set_mode((1, 1))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, fn in SPRITES.items():
        surf = fn()
        pygame.image.save(surf, str(OUT_DIR / name))
        arr = pygame.surfarray.array_alpha(surf)
        print(f"wrote {name} ({int((arr > 0).sum())} opaque px)")
    pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
