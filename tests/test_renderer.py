"""
Interactive smoke test for the raycasting engine.

Run:
    source .venv/bin/activate
    python tests/test_renderer.py            # normal windowed run
    python tests/test_renderer.py --headless # 60-frame benchmark, no window

Controls:
    W / A / S / D    move
    Mouse            look (horizontal)
    ← / →            turn (keyboard fallback)
    LSHIFT           crouch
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
from engine.camera import Camera
from engine.renderer import MAP, Renderer
from engine.sprites import Sprite, default_sprite_set, draw_sprites
from engine.hud import HUD, HUDState


def try_move(cam: Camera, nx: float, ny: float, world_map) -> None:
    """Very simple axis-separated collision against the grid."""
    r = float(config.PLAYER_RADIUS)
    # X axis
    cell_x = int(nx + math.copysign(r, nx - cam.x))
    if 0 <= cell_x < len(world_map[0]) and world_map[int(cam.y)][cell_x] == 0:
        cam.x = nx
    # Y axis
    cell_y = int(ny + math.copysign(r, ny - cam.y))
    if 0 <= cell_y < len(world_map) and world_map[cell_y][int(cam.x)] == 0:
        cam.y = ny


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
    pygame.display.set_caption(config.TITLE + " — Phase 1B renderer test")
    clock = pygame.time.Clock()

    renderer = Renderer(screen)
    camera = Camera(x=2.5, y=2.5, angle=math.radians(20))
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
                dx, _ = ev.rel
                camera.apply_mouse(dx)

        keys = pygame.key.get_pressed()

        move_x = 0.0
        move_y = 0.0
        moving = False
        if keys[pygame.K_w]:
            move_x += camera.dir_x
            move_y += camera.dir_y
            moving = True
        if keys[pygame.K_s]:
            move_x -= camera.dir_x
            move_y -= camera.dir_y
            moving = True
        if keys[pygame.K_a]:
            move_x += camera.dir_y
            move_y -= camera.dir_x
            moving = True
        if keys[pygame.K_d]:
            move_x -= camera.dir_y
            move_y += camera.dir_x
            moving = True

        # normalize + apply speed
        mag = math.hypot(move_x, move_y)
        if mag > 1e-4:
            move_x /= mag
            move_y /= mag
            speed = float(config.PLAYER_MOVE_SPEED) * dt
            try_move(camera, camera.x + move_x * speed, camera.y + move_y * speed, MAP)

        if keys[pygame.K_LEFT]:
            camera.turn(-math.radians(float(config.PLAYER_TURN_SPEED)) * dt)
        if keys[pygame.K_RIGHT]:
            camera.turn(math.radians(float(config.PLAYER_TURN_SPEED)) * dt)

        camera.crouching = bool(keys[pygame.K_LSHIFT])
        camera.update_bob(dt, moving, config.SCREEN_HEIGHT)
        camera.update_view()

        # ── render ────────────────────────────────────
        renderer.render(camera, MAP)
        draw_sprites(
            renderer.frame,
            sprites,
            camera,
            renderer.zbuffer,
            horizon_shift=renderer.horizon_shift,
        )
        renderer.present()

        hud_extra = (
            f"pos=({camera.x:5.2f},{camera.y:5.2f})  "
            f"ang={math.degrees(camera.angle):6.1f}°  "
            f"fps={last_fps:5.1f}  "
            f"[TAB] toggle mouse  [ESC] quit"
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
