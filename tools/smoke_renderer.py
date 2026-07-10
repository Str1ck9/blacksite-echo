"""
Interactive smoke harness for the raycasting engine with Player controller.

This is a manual/visual harness, NOT an automated test — it lives in tools/ so
the unittest/pytest collectors don't try to treat it as a test module.

Run:
    source .venv/bin/activate
    python tools/smoke_renderer.py            # normal windowed run
    python tools/smoke_renderer.py --headless # 60-frame benchmark, no window

Controls:
    W / A / S / D    move
    Mouse            look (horizontal)
    ← / →            turn (keyboard fallback)
    LSHIFT           sprint (moves 1.5x speed, drains stamina) OR crouch (50% speed)
    Q                lean left
    C                lean right
    Tab              release / grab mouse
    Esc              quit
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from pathlib import Path

# Make project root importable regardless of cwd.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame

import config
from engine.renderer import MAP, Renderer
from engine.sprites import Sprite, default_sprite_set, draw_sprites
from engine.hud import HUD, HUDState
from game.player import Player


def main(headless: bool = False) -> int:
    if headless:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

    pygame.init()
    flags = 0
    if config.FULLSCREEN and not headless:
        flags |= pygame.FULLSCREEN
    screen = pygame.display.set_mode(
        (config.SCREEN_WIDTH, config.SCREEN_HEIGHT), flags
    )
    pygame.display.set_caption(config.TITLE + " — Phase 2 Player Physics test")
    clock = pygame.time.Clock()

    renderer = Renderer(screen)
    player = Player(x=3.5, y=3.5, angle_deg=20)
    sprites = default_sprite_set()
    hud = HUD((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))
    hud_state = HUDState(
        health=config.PLAYER_MAX_HEALTH,
        ammo=config.PISTOL_MAG_SIZE,
        reserve=config.PISTOL_MAX_AMMO - config.PISTOL_MAG_SIZE,
        weapon_name="PISTOL",
    )

    mouse_grabbed = not headless
    if mouse_grabbed:
        pygame.mouse.set_visible(False)
        pygame.event.set_grab(True)
        pygame.mouse.set_pos(config.SCREEN_WIDTH // 2, config.SCREEN_HEIGHT // 2)

    frame_count = 0
    start_time = time.perf_counter()
    fps_report_time = start_time
    fps_frames = 0
    last_fps = 0.0
    running = True

    while running:
        dt = clock.tick(config.FPS_CAP) / 1000.0

        # ── input ─────────────────────────────────────
        mouse_rel = None
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    running = False
                elif ev.key == pygame.K_TAB:
                    mouse_grabbed = not mouse_grabbed
                    pygame.mouse.set_visible(not mouse_grabbed)
                    pygame.event.set_grab(mouse_grabbed)
                elif ev.key == pygame.K_r:
                    hud_state.ammo = hud_state.mag_size
            elif ev.type == pygame.MOUSEMOTION and mouse_grabbed:
                mouse_rel = ev.rel

        keys = pygame.key.get_pressed()

        # ── player update ─────────────────────────────
        player.update(dt, keys, mouse_rel, MAP)

        # ── damage test: press SPACE to take damage ───
        if keys[pygame.K_SPACE]:
            player.take_damage(10)

        # ── heal test: press H to heal ────────────────
        if keys[pygame.K_h]:
            player.heal(10)

        # ── sync HUD with player state ────────────────
        hud_state.health = int(round(player.health))

        # ── render ────────────────────────────────────
        renderer.render(player.camera, MAP)
        draw_sprites(
            renderer.frame,
            sprites,
            player.camera,
            renderer.zbuffer,
            horizon_shift=renderer.horizon_shift,
        )
        renderer.present()

        # Determine sprint/crouch indicator
        state_str = "idle"
        if player.crouching:
            state_str = "CROUCH"
        elif player.sprinting:
            state_str = "SPRINT"

        hud_extra = (
            f"pos=({player.x:5.2f},{player.y:5.2f})  "
            f"ang={math.degrees(player.camera.angle):6.1f}°  "
            f"HP={player.health:3.0f}  "
            f"ST={player.stamina:3.0f}  "
            f"{state_str}  "
            f"fps={last_fps:5.1f}  "
            f"[SPC] dmg [H] heal [TAB] mouse [ESC] quit"
        )
        hud.draw(screen, hud_state, extra_text=hud_extra)

        pygame.display.flip()

        # ── FPS accounting ────────────────────────────
        frame_count += 1
        fps_frames += 1
        now = time.perf_counter()
        if now - fps_report_time >= 0.5:
            last_fps = fps_frames / (now - fps_report_time)
            fps_report_time = now
            fps_frames = 0

        # headless benchmark: run 60 frames then exit.
        if headless and frame_count >= 60:
            running = False

    elapsed = time.perf_counter() - start_time
    avg_fps = frame_count / max(elapsed, 1e-6)
    pygame.quit()
    print(f"[test_renderer] frames={frame_count} elapsed={elapsed:.2f}s avg_fps={avg_fps:.1f}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--headless", action="store_true",
                        help="Run without a visible window (60-frame benchmark).")
    args = parser.parse_args()
    sys.exit(main(headless=args.headless))
