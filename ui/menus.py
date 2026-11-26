"""Menu-style screens: main menu, settings, pause overlay and the intro cutscene."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

import config
from engine import assets
from ui.theme import (
    C_AMBER,
    C_AMBER_DIM,
    C_BLACK,
    C_GREEN,
    C_GREEN_DIM,
    C_MENU_BG,
)

if TYPE_CHECKING:
    from main import Game


def draw_menu_background(g: Game) -> None:
    g.screen.fill(C_MENU_BG)
    g.screen.blit(g.ui.scanlines(g.screen.get_size(), 100), (0, 0))


def draw_main_menu(g: Game, options: list[str]) -> None:
    draw_menu_background(g)
    title_img = assets.title_surface()
    if title_img is not None:
        scale = min(2.0, (config.SCREEN_WIDTH * 0.7) / title_img.get_width())
        tw = int(title_img.get_width() * scale)
        th = int(title_img.get_height() * scale)
        scaled = g.ui.cached(("title", tw, th),
                              lambda: pygame.transform.scale(title_img, (tw, th)))
        g.screen.blit(scaled, ((config.SCREEN_WIDTH - tw) // 2, 100))
    else:
        title = g.fonts.xl.render("BLACKSITE: ECHO", True, C_GREEN)
        # Chunky drop shadow
        shadow = g.fonts.xl.render("BLACKSITE: ECHO", True, C_GREEN_DIM)
        cx = (config.SCREEN_WIDTH - title.get_width()) // 2
        g.screen.blit(shadow, (cx + 4, 120 + 4))
        g.screen.blit(title, (cx, 120))

    subtitle = g.fonts.sm.render("v0.1 · signal recovery module",
                                   True, C_AMBER_DIM)
    g.screen.blit(subtitle,
                     ((config.SCREEN_WIDTH - subtitle.get_width()) // 2, 220))

    # Options
    y = 340
    for i, label in enumerate(options):
        selected = (i == g.menu_index)
        color = C_GREEN if selected else C_GREEN_DIM
        prefix = ">" if selected else " "
        text = f"{prefix} {label}"
        surf = g.fonts.lg.render(text, True, color)
        g.screen.blit(surf,
                         ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += 64

    hint = g.fonts.sm.render(
        "W/S or ↑/↓ to select · ENTER to confirm · ESC to quit",
        True, C_AMBER_DIM)
    g.screen.blit(hint,
                     ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                      config.SCREEN_HEIGHT - 40))


def slider_str(value: float) -> str:
    """ASCII slider, e.g. ``[#####-----]  50%``."""
    v = max(0.0, min(1.0, value))
    filled = int(round(v * 10))
    return "[" + "#" * filled + "-" * (10 - filled) + f"] {int(v * 100):3d}%"


def draw_settings(g: Game) -> None:
    draw_menu_background(g)
    title = g.fonts.lg.render("SETTINGS", True, C_GREEN)
    g.screen.blit(title,
                     ((config.SCREEN_WIDTH - title.get_width()) // 2, 100))
    s = g.settings
    items = [
        ("Mouse Sensitivity", slider_str(s.mouse_sens)),
        ("Master Volume", slider_str(s.master_vol)),
        ("SFX Volume", slider_str(s.sfx_vol)),
        ("Music Volume", slider_str(s.music_vol)),
        ("Fullscreen", "[X]" if s.fullscreen else "[ ]"),
        ("Back", ""),
    ]
    y = 220
    for i, (label, val) in enumerate(items):
        selected = (i == g.settings_index)
        color = C_GREEN if selected else C_GREEN_DIM
        prefix = ">" if selected else " "
        text = f"{prefix} {label:<22} {val}"
        surf = g.fonts.md.render(text, True, color)
        g.screen.blit(surf,
                         ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += 48
    hint = g.fonts.sm.render(
        "←/→ to adjust · ENTER to confirm · ESC to go back",
        True, C_AMBER_DIM)
    g.screen.blit(hint,
                     ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                      config.SCREEN_HEIGHT - 40))


def draw_pause_overlay(g: Game) -> None:
    g.ui.blit_tint(g.screen, C_BLACK, 160)

    title = g.fonts.lg.render("PAUSED", True, C_GREEN)
    g.screen.blit(title,
                     ((config.SCREEN_WIDTH - title.get_width()) // 2, 120))
    y = 260
    for i, label in enumerate(g.menu_options):
        selected = (i == g.menu_index)
        color = C_GREEN if selected else C_GREEN_DIM
        prefix = ">" if selected else " "
        surf = g.fonts.md.render(f"{prefix} {label}", True, color)
        g.screen.blit(surf,
                         ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += 44


def draw_cutscene(g: Game) -> None:
    g.screen.fill(C_BLACK)
    # Slow fade-in as t rises
    alpha = min(1.0, g.cutscene_time * 0.6)
    y = 200
    for line in g.cutscene_lines:
        if not line:
            y += 24
            continue
        font = g.fonts.lg if line == "BLACKSITE: ECHO" else g.fonts.md
        color = C_GREEN if line == "BLACKSITE: ECHO" else C_AMBER
        surf = font.render(line, True, color)
        surf.set_alpha(int(alpha * 255))
        g.screen.blit(surf,
                         ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += surf.get_height() + 12
    # Scanline overlay
    g.screen.blit(g.ui.scanlines(g.screen.get_size(), 90), (0, 0))
