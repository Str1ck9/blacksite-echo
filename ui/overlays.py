"""Full-screen overlays and effects: terminal, end screens, minimap, damage feedback."""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

import numpy as np
import pygame

import config
from ui.text import wrap_spans
from ui.theme import C_AMBER, C_BLACK, C_GREEN, C_HUD, C_RED

if TYPE_CHECKING:
    from main import Game


def draw_damage_flash(g: Game) -> None:
    """Red vignette around edges when hit (prebuilt once, alpha per frame)."""
    t = max(0.0, min(1.0, g.damage_flash_time / config.DAMAGE_FLASH_TIME))
    w, h = g.screen.get_size()
    edge_w = 80
    levels = 8
    level = max(1, min(levels, math.ceil(t * levels)))

    def build() -> pygame.Surface:
        xs = np.arange(w)
        ys = np.arange(h)
        dx = np.minimum(xs, w - 1 - xs)[:, None]
        dy = np.minimum(ys, h - 1 - ys)[None, :]
        d = np.minimum(dx, dy)
        a = np.clip(1.0 - d / edge_w, 0.0, 1.0) * (200.0 * level / levels)
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        surf.fill((200, 30, 30, 0))
        pygame.surfarray.pixels_alpha(surf)[:] = a.astype(np.uint8)
        return surf

    # Prebuilt per quantised intensity (per-pixel alpha only: the fast blit
    # path); only the four border strips are blitted.
    vignette = g.ui.cached(("vignette", level, w, h), build)
    ew = min(edge_w, w // 2, h // 2)
    blit = g.screen.blit
    blit(vignette, (0, 0), (0, 0, w, ew))
    blit(vignette, (0, h - ew), (0, h - ew, w, ew))
    blit(vignette, (0, ew), (0, ew, ew, h - 2 * ew))
    blit(vignette, (w - ew, ew), (w - ew, ew, ew, h - 2 * ew))


def draw_hit_indicator(g: Game) -> None:
    """Red wedge around the crosshair pointing toward the last attacker.

    The marker orbits the screen centre: straight up = ahead, sides = left/
    right, straight down = directly behind you. Turn toward it to find the
    threat you can't yet see.
    """
    cx = config.SCREEN_WIDTH // 2
    cy = config.SCREEN_HEIGHT // 2
    rel = g.hit_indicator_angle
    radius = min(config.SCREEN_WIDTH, config.SCREEN_HEIGHT) * 0.32
    # rel=0 -> up; +right; +/-pi -> down.
    ox = math.sin(rel)
    oy = -math.cos(rel)
    px = cx + ox * radius
    py = cy + oy * radius
    alpha = int(220 * min(1.0, g.hit_indicator_time / config.HIT_INDICATOR_TIME))

    # An arrowhead pointing outward from centre.
    size = 34.0
    tx, ty = ox, oy                 # outward
    nx, ny = -oy, ox                # perpendicular
    tip = (px + tx * size, py + ty * size)
    left = (px - tx * size * 0.4 + nx * size * 0.7,
            py - ty * size * 0.4 + ny * size * 0.7)
    right = (px - tx * size * 0.4 - nx * size * 0.7,
             py - ty * size * 0.4 - ny * size * 0.7)
    # Draw into a small cached scratch surface covering the arrow only.
    pts = [tip, left, right]
    bx = int(min(p[0] for p in pts)) - 3
    by = int(min(p[1] for p in pts)) - 3
    bw = int(max(p[0] for p in pts)) + 3 - bx
    bh = int(max(p[1] for p in pts)) + 3 - by
    overlay = g.ui.cached(("hit", 128, 128), lambda: pygame.Surface((128, 128), pygame.SRCALPHA))
    if bw <= 128 and bh <= 128:
        overlay.fill((0, 0, 0, 0))
        local = [(p[0] - bx, p[1] - by) for p in pts]
        pygame.draw.polygon(overlay, (230, 40, 40, alpha), local)
        pygame.draw.polygon(overlay, (255, 160, 160, alpha), local, 2)
        g.screen.blit(overlay, (bx, by), (0, 0, bw, bh))


def draw_world_dim(g: Game) -> None:
    """Draw the last world frame dimmed (for game-over/level-complete)."""
    if g.renderer is not None and g.player is not None:
        # Render one more frame so we have something to show.
        try:
            g.renderer.render(g.player.camera, g.world_map)
            g.renderer.present()
        except Exception:
            g.screen.fill(C_BLACK)
    else:
        g.screen.fill(C_BLACK)
    g.ui.blit_tint(g.screen, C_BLACK, 180)


def draw_minimap(g: Game) -> None:
    """Draw a small overhead map in the bottom-left corner.

    Kept clear of the top-right objective text and the top-left health bar.
    """
    if not g.world_map or g.player is None:
        return
    w = len(g.world_map[0])
    h = len(g.world_map)
    cell = 3
    pad = 20
    x0 = pad
    y0 = config.SCREEN_HEIGHT - h * cell - pad
    if g.ui.minimap_surf is None or g.ui.minimap_map != g.world_map:
        # Rebuild only when the map changed (doors open/close).
        bg = pygame.Surface((w * cell + 8, h * cell + 8), pygame.SRCALPHA)
        bg.fill((0, 0, 0, 180))
        for row in range(h):
            for col in range(w):
                v = g.world_map[row][col]
                color = (30, 60, 40) if v == 0 else (100, 180, 120)
                pygame.draw.rect(bg, color,
                                 (4 + col * cell, 4 + row * cell, cell - 1, cell - 1))
        g.ui.minimap_surf = bg
        g.ui.minimap_map = [list(r) for r in g.world_map]
    g.screen.blit(g.ui.minimap_surf, (x0 - 4, y0 - 4))
    # Player dot
    px = int(x0 + g.player.x * cell)
    py = int(y0 + g.player.y * cell)
    pygame.draw.circle(g.screen, C_AMBER, (px, py), 3)


def draw_terminal_overlay(g: Game) -> None:
    if g.interactables is None:
        return
    screen_data = g.interactables.get_active_terminal_screen()
    if screen_data is None:
        return
    pad = 60
    w = config.SCREEN_WIDTH - pad * 2
    h = config.SCREEN_HEIGHT - pad * 2
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    surf.fill((0, 8, 4, 235))
    pygame.draw.rect(surf, C_GREEN, (0, 0, w, h), 3)
    g.screen.blit(surf, (pad, pad))

    # Wrap the FULL page text once (cached) and reveal by character count,
    # so lines never reflow while the typewriter effect runs.
    full = screen_data.full_text
    text_w = w - 60
    key = (full, text_w)
    if g.ui.wrap_cache is None or g.ui.wrap_cache[0] != key:
        g.ui.wrap_cache = (key, wrap_spans(
            full, lambda s: g.fonts.md.size(s)[0], text_w))
    shown = len(screen_data.revealed_text)
    y = pad + 30
    for a, b in g.ui.wrap_cache[1]:
        if a > shown:
            break
        line = full[a:min(b, shown)]
        line_surf = g.fonts.md.render(line, True, C_GREEN)
        g.screen.blit(line_surf, (pad + 30, y))
        y += line_surf.get_height() + 4
        if y > config.SCREEN_HEIGHT - pad - 40:
            break

    # Blinking cursor if still typing
    if not screen_data.text_fully_revealed:
        blink = int(time.time() * 3) % 2 == 0
        if blink:
            cursor = g.fonts.md.render("_", True, C_GREEN)
            g.screen.blit(cursor, (pad + 30, y))

    hint = g.fonts.sm.render(
        "SPACE/ENTER to advance · 1-4 to choose · E/ESC to close",
        True, C_AMBER)
    g.screen.blit(hint,
                     ((config.SCREEN_WIDTH - hint.get_width()) // 2,
                      config.SCREEN_HEIGHT - pad + 4))


def draw_game_over(g: Game) -> None:
    title = g.fonts.xl.render(g.game_over_title, True, C_RED)
    cx = (config.SCREEN_WIDTH - title.get_width()) // 2
    g.screen.blit(title, (cx, 160))
    draw_stats_block(g, 280)
    y = config.SCREEN_HEIGHT - 150
    for i, label in enumerate(g.game_over_options):
        selected = i == g.game_over_index
        surf = g.fonts.md.render(("> " if selected else "  ") + label, True,
                                   C_AMBER if selected else C_HUD)
        g.screen.blit(surf, ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += 40


def draw_level_complete(g: Game) -> None:
    title = g.fonts.xl.render("EXTRACTION SUCCESSFUL", True, C_GREEN)
    cx = (config.SCREEN_WIDTH - title.get_width()) // 2
    g.screen.blit(title, (cx, 160))
    draw_stats_block(g, 280)
    prompt = g.fonts.md.render("Press ENTER to continue", True, C_AMBER)
    g.screen.blit(prompt,
                     ((config.SCREEN_WIDTH - prompt.get_width()) // 2,
                      config.SCREEN_HEIGHT - 90))


def draw_stats_block(g: Game, y0: int) -> None:
    elapsed = float(g.stats.get("elapsed", 0.0))
    mm = int(elapsed // 60)
    ss = int(elapsed % 60)
    rows = [
        f"Enemies neutralised : {g.stats.get('enemies_killed', 0)}",
        f"Items collected     : {g.stats.get('items_collected', 0)}",
        f"Shots fired         : {g.stats.get('shots_fired', 0)}",
        f"Damage taken        : {int(g.stats.get('damage_taken', 0))}",
        f"Time elapsed        : {mm:02d}:{ss:02d}",
    ]
    y = y0
    for row in rows:
        surf = g.fonts.md.render(row, True, C_GREEN)
        g.screen.blit(surf,
                         ((config.SCREEN_WIDTH - surf.get_width()) // 2, y))
        y += 42

