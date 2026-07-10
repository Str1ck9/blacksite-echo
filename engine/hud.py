"""
Retro CRT HUD overlay.

Components:
  - CRT scanline overlay (semi-transparent horizontal dark lines)
  - Vignette (dark corners)
  - Health bar (top-left, segmented)
  - Ammo counter (bottom-right)
  - Crosshair (center)

Overlays are built once and reused. Health / ammo redraw is cheap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pygame

import config


# ── Colours ─────────────────────────────────────────────
COL_BG = (0, 0, 0)
COL_HEALTH = (60, 220, 90)
COL_HEALTH_LOW = (230, 60, 60)
COL_AMMO = (230, 200, 90)
COL_HUD_FRAME = (140, 180, 200)
COL_CROSSHAIR = (220, 240, 255)


@dataclass
class HUDState:
    health: int = 100
    max_health: int = int(config.PLAYER_MAX_HEALTH)
    ammo: int = 15
    mag_size: int = int(config.PISTOL_MAG_SIZE)
    reserve: int = int(config.PISTOL_MAX_AMMO)
    weapon_name: str = "PISTOL"


class HUD:
    def __init__(self, screen_size: Optional[tuple[int, int]] = None) -> None:
        self.width = screen_size[0] if screen_size else config.SCREEN_WIDTH
        self.height = screen_size[1] if screen_size else config.SCREEN_HEIGHT

        pygame.font.init()
        # Try a monospaced retro-ish font. Fallback to default.
        try:
            self.font_lg = pygame.font.SysFont("Menlo,Courier,monospace", 48, bold=True)
            self.font_md = pygame.font.SysFont("Menlo,Courier,monospace", 22, bold=True)
            self.font_sm = pygame.font.SysFont("Menlo,Courier,monospace", 16, bold=True)
        except Exception:
            self.font_lg = pygame.font.Font(None, 48)
            self.font_md = pygame.font.Font(None, 22)
            self.font_sm = pygame.font.Font(None, 16)

        # Prebuilt overlays
        self._scanlines = self._build_scanlines()
        self._vignette = self._build_vignette()

    # ── Overlay builders ────────────────────────────────
    def _build_scanlines(self) -> pygame.Surface:
        surf = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        line_color = (0, 0, 0, 90)     # dark, semi-transparent
        for y in range(0, self.height, 3):
            pygame.draw.line(surf, line_color, (0, y), (self.width, y), 1)
        return surf

    def _build_vignette(self) -> pygame.Surface:
        """Radial-ish darkening at the corners."""
        w, h = self.width, self.height
        # Build via numpy alpha array, then push into a SRCALPHA surface.
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = w * 0.5, h * 0.5
        # normalized distance from center, 0 at centre, ~1.0 in corners.
        d = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
        alpha = np.clip((d - 0.6) / 0.6, 0.0, 1.0)      # start darkening past 60% radius
        alpha = (alpha ** 2 * 200).astype(np.uint8)      # up to 200/255

        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        rgba[..., 3] = alpha                              # black with variable alpha

        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        # pygame surfarray uses (W, H, ...); transpose accordingly.
        pygame.surfarray.pixels_alpha(surf)[:] = alpha.T
        return surf

    # ── Public draw ─────────────────────────────────────
    def draw(self, screen: pygame.Surface, state: HUDState, extra_text: str | None = None) -> None:
        # Overlays first (screen-space effects).
        screen.blit(self._vignette, (0, 0))
        screen.blit(self._scanlines, (0, 0))

        self._draw_health(screen, state)
        self._draw_ammo(screen, state)
        self._draw_crosshair(screen)

        if extra_text:
            surf = self.font_sm.render(extra_text, True, COL_HUD_FRAME)
            screen.blit(surf, (10, self.height - surf.get_height() - 8))

    # ── Elements ────────────────────────────────────────
    def _draw_health(self, screen: pygame.Surface, state: HUDState) -> None:
        x0, y0 = 20, 20
        bar_w, bar_h = 260, 26
        segments = 10
        gap = 3
        seg_w = (bar_w - gap * (segments - 1)) // segments

        # Frame
        pygame.draw.rect(screen, COL_HUD_FRAME, (x0 - 3, y0 - 3, bar_w + 6, bar_h + 6), 2)

        pct = max(0.0, min(1.0, state.health / max(state.max_health, 1)))
        filled = int(pct * segments + 0.5)
        color = COL_HEALTH_LOW if pct < 0.3 else COL_HEALTH

        for i in range(segments):
            sx = x0 + i * (seg_w + gap)
            rect = pygame.Rect(sx, y0, seg_w, bar_h)
            if i < filled:
                pygame.draw.rect(screen, color, rect)
            else:
                pygame.draw.rect(screen, (30, 40, 44), rect)

        label = self.font_sm.render(f"HP {state.health:3d}/{state.max_health}", True, COL_HUD_FRAME)
        screen.blit(label, (x0, y0 + bar_h + 4))

    def _draw_ammo(self, screen: pygame.Surface, state: HUDState) -> None:
        text = "MELEE" if state.mag_size <= 0 else f"{state.ammo:02d} / {state.reserve:03d}"
        surf = self.font_lg.render(text, True, COL_AMMO)
        x = self.width - surf.get_width() - 24
        y = self.height - surf.get_height() - 24
        # subtle glow: draw the same text a couple times offset
        glow = self.font_lg.render(text, True, (110, 80, 40))
        screen.blit(glow, (x + 2, y + 2))
        screen.blit(surf, (x, y))

        wname = self.font_md.render(state.weapon_name, True, COL_HUD_FRAME)
        screen.blit(wname, (x + surf.get_width() - wname.get_width(), y - wname.get_height() - 2))

    def _draw_crosshair(self, screen: pygame.Surface) -> None:
        cx = self.width // 2
        cy = self.height // 2
        pygame.draw.circle(screen, COL_CROSSHAIR, (cx, cy), 2)
        # small cross ticks
        for dx, dy in ((-8, 0), (8, 0), (0, -8), (0, 8)):
            pygame.draw.line(
                screen, COL_CROSSHAIR,
                (cx + dx, cy + dy),
                (cx + int(dx * 0.5), cy + int(dy * 0.5)),
                1,
            )
