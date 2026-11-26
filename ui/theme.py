"""Shared colours, fonts and display-mode helpers."""

from __future__ import annotations

from dataclasses import dataclass

import pygame

import config

C_BLACK = (0, 0, 0)
C_MENU_BG = (6, 10, 12)
C_GREEN = (60, 220, 90)
C_GREEN_DIM = (30, 110, 45)
C_AMBER = (230, 200, 90)
C_AMBER_DIM = (110, 90, 30)
C_RED = (230, 60, 60)
C_WHITE = (220, 240, 255)
C_HUD = (140, 180, 200)


@dataclass
class Fonts:
    """The four UI font sizes."""
    xl: pygame.font.Font
    lg: pygame.font.Font
    md: pygame.font.Font
    sm: pygame.font.Font


def make_fonts() -> Fonts:
    """Build UI fonts, falling back to pygame's default font."""
    try:
        face = "Menlo,Courier,monospace"
        return Fonts(
            xl=pygame.font.SysFont(face, 84, bold=True),
            lg=pygame.font.SysFont(face, 48, bold=True),
            md=pygame.font.SysFont(face, 28, bold=True),
            sm=pygame.font.SysFont(face, 18, bold=True),
        )
    except Exception:  # SysFont can fail on exotic platforms
        return Fonts(
            xl=pygame.font.Font(None, 96),
            lg=pygame.font.Font(None, 56),
            md=pygame.font.Font(None, 32),
            sm=pygame.font.Font(None, 20),
        )


def solid(size: tuple[int, int], color: tuple[int, int, int]) -> pygame.Surface:
    surf = pygame.Surface(size)
    surf.fill(color)
    return surf


def set_display_mode(fullscreen: bool, headless: bool = False) -> pygame.Surface:
    """Create the window with SCALED (+FULLSCREEN) and vsync, degrading gracefully."""
    fs = pygame.FULLSCREEN if (fullscreen and not headless) else 0
    attempts: list[tuple[int, int]] = []
    if not headless:   # the dummy video driver has no renderer for SCALED/vsync
        attempts += [(pygame.SCALED | fs, 1), (pygame.SCALED | fs, 0), (fs, 0)]
    attempts.append((0, 0))
    last: Exception | None = None
    for flags, vsync in attempts:
        try:
            if vsync:
                return pygame.display.set_mode(
                    (config.SCREEN_WIDTH, config.SCREEN_HEIGHT), flags, vsync=vsync)
            return pygame.display.set_mode(
                (config.SCREEN_WIDTH, config.SCREEN_HEIGHT), flags)
        except (pygame.error, TypeError) as exc:
            last = exc
    raise pygame.error(f"could not create display: {last}")
