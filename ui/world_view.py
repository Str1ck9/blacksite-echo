"""In-world view: 3D frame, sprites, viewmodel, HUD text and effect compositing."""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import pygame

import config
from engine import assets
from engine.sprites import Sprite, draw_sprites
from game.interact import (
    AlarmPanel,
    AmmoPickup,
    HealthPickup,
    HealthStation,
    Keycard,
    Terminal,
    Vent,
    WeaponPickup,
)
from ui import overlays
from ui.text import wrap_text
from ui.theme import C_AMBER, C_BLACK, C_GREEN, C_RED, C_WHITE

if TYPE_CHECKING:
    from main import Game


def collect_sprites(g: Game) -> list[Sprite]:
    """Gather enemy, pickup and prop sprites for this frame."""
    sprites: list[Sprite] = []
    if g.enemies is not None:
        sprites.extend(g.enemies.get_sprites())
    if g.interactables is not None:
        for obj in g.interactables.objects:
            if isinstance(obj, Keycard) and not obj.collected:
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.4,
                                      tex_name=f"keycard_{obj.color.lower()}"))
            elif isinstance(obj, WeaponPickup) and not obj.collected:
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.5,
                                      tex_name=f"weapon_{obj.weapon_id.lower()}"))
            elif isinstance(obj, AmmoPickup) and not obj.collected:
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.4,
                                      tex_name="ammo_box"))
            elif isinstance(obj, HealthPickup) and not obj.collected:
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.35,
                                      tex_name="medkit"))
            elif isinstance(obj, HealthStation) and not obj.used:
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="pickup", scale=0.6,
                                      tex_name="medkit"))
            elif isinstance(obj, Terminal):
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.6,
                                      tex_name="prop_terminal"))
            elif isinstance(obj, Vent):
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.5,
                                      tex_name="prop_vent"))
            elif isinstance(obj, AlarmPanel):
                sprites.append(Sprite(x=obj.x, y=obj.y, kind="prop", scale=0.5,
                                      tex_name="prop_alarm", grounded=False,
                                      v_offset=0.1))
        for cam in g.interactables.cameras:
            alert = cam.detection > 0.0 and not cam.disabled
            sprites.append(Sprite(x=cam.x, y=cam.y, kind="prop", scale=0.4,
                                  tex_name="prop_camera_alert" if alert else "prop_camera",
                                  grounded=False, v_offset=0.3))
    return sprites


def apply_screen_shake(g: Game) -> None:
    """Blit an offset copy of the framebuffer while the screen is shaking."""
    if g.shake_time > 0 and g.shake_magnitude > 0:
        ox = int(random.uniform(-g.shake_magnitude, g.shake_magnitude))
        oy = int(random.uniform(-g.shake_magnitude, g.shake_magnitude))
        if ox or oy:
            snapshot = g.screen.copy()
            g.screen.fill(C_BLACK)
            g.screen.blit(snapshot, (ox, oy))


def draw_status_text(g: Game) -> None:
    """Objective, self-destruct timer, camera warning and HUD message."""
    # Objective (top-right)
    # Wrapped into the right-hand column so it never reaches the health bar.
    obj_y = 18
    for line in wrap_text(g.objective_text, g.fonts.sm, 400):
        obj_surf = g.fonts.sm.render(line, True, C_AMBER)
        g.screen.blit(obj_surf,
                         (config.SCREEN_WIDTH - obj_surf.get_width() - 20, obj_y))
        obj_y += obj_surf.get_height() + 2

    # Self-destruct timer (top-center)
    if g.self_destruct_remaining is not None:
        rem = g.self_destruct_remaining
        mins, secs = divmod(int(math.ceil(rem)), 60)
        colour = C_RED if rem < 60.0 else C_AMBER
        t_surf = g.fonts.lg.render(f"SELF DESTRUCT {mins:02d}:{secs:02d}", True, colour)
        g.screen.blit(t_surf, ((config.SCREEN_WIDTH - t_surf.get_width()) // 2, 90))

    # Camera detection warning
    if g.interactables is not None and g.interactables.camera_detection > 0.0:
        pct = int(g.interactables.camera_detection * 100)
        w_surf = g.fonts.sm.render(f"CAMERA DETECTING {pct}%", True, C_RED)
        y = 150 if g.self_destruct_remaining is not None else 90
        g.screen.blit(w_surf, ((config.SCREEN_WIDTH - w_surf.get_width()) // 2, y))

    # HUD messages (center-bottom)
    if g.hud_message_time > 0 and g.hud_message:
        lines = wrap_text(g.hud_message, g.fonts.md, config.SCREEN_WIDTH - 120)
        line_h = g.fonts.md.get_linesize()
        y = config.SCREEN_HEIGHT - 120 - (len(lines) - 1) * line_h
        for line in lines:
            msg_surf = g.fonts.md.render(line, True, C_GREEN)
            g.screen.blit(msg_surf,
                             ((config.SCREEN_WIDTH - msg_surf.get_width()) // 2, y))
            y += line_h


def draw_world(g: Game) -> None:
    assert g.player and g.renderer and g.hud and g.weapons
    g.renderer.render(g.player.camera, g.world_map)
    draw_sprites(g.renderer.frame, collect_sprites(g), g.player.camera,
                 g.renderer.zbuffer,
                 horizon_shift=int(g.renderer.horizon_shift),
                 anim_time=g.game_time)
    g.renderer.present()
    apply_screen_shake(g)

    # First-person weapon viewmodel (over world, under HUD)
    draw_weapon(g)

    # HUD overlay
    sync_hud_state(g)
    g.hud.draw(g.screen, g.hud_state, extra_text=hud_prompt(g))
    draw_status_text(g)

    # Text-mode mini map
    if g.show_map:
        overlays.draw_minimap(g)

    # Muzzle flash bloom — subtle full-screen warm tint (the sprite in
    # _draw_weapon provides the localized flash).
    if g.muzzle_flash_time > 0:
        alpha = int(70 * (g.muzzle_flash_time / config.MUZZLE_FLASH_TIME))
        g.ui.blit_tint(g.screen, (255, 220, 140), alpha)

    # Damage flash (red vignette)
    if g.damage_flash_time > 0:
        overlays.draw_damage_flash(g)

    # Directional "hit from" marker
    if g.hit_indicator_time > 0:
        overlays.draw_hit_indicator(g)

    # Particles (screen-space)
    g.particles.draw(g.screen)

    # Interact prompt near crosshair (extra_text was passed to HUD; also
    # show a bigger version for clarity).
    prompt = interact_prompt_text(g)
    if prompt:
        surf = g.fonts.sm.render(prompt, True, C_WHITE)
        g.screen.blit(
            surf,
            ((config.SCREEN_WIDTH - surf.get_width()) // 2,
             config.SCREEN_HEIGHT // 2 + 40),
        )




def draw_weapon(g: Game) -> None:
    """Draw the first-person weapon viewmodel with idle bob + recoil kick."""
    if g.weapons is None or g.player is None:
        return
    weapon = g.weapons.current_weapon
    wid = str(weapon.get("id", ""))
    # Swap to the art's own firing frame (with baked-in flash) while it is up.
    fire_surf = assets.weapon_surface(f"{wid}_fire") if g.muzzle_flash_time > 0 else None
    if wid == "wrench" and g.weapons.pitch_bump > 0:
        fire_surf = assets.weapon_surface(f"{wid}_fire")
    surf = fire_surf or assets.weapon_surface(wid)
    if surf is None:
        return
    frame_key = "fire" if fire_surf is not None else "idle"

    # Scale the 128px viewmodel up so it reads at screen scale.
    scale = config.SCREEN_HEIGHT / 320.0
    sw = int(surf.get_width() * scale)
    sh = int(surf.get_height() * scale)
    # Nearest-neighbour keeps the pixel art crisp; cached per weapon.
    scaled = g.ui.cached(
        ("vm", wid, frame_key, sw, sh),
        lambda: pygame.transform.scale(surf, (sw, sh)))

    cam = g.player.camera
    # Idle/walk sway from the camera bob phase.
    moving = g.player.sprinting or g.player.moving
    sway = 1.6 if g.player.sprinting else 1.0
    bob_x = math.sin(cam.bob_time) * 10.0 * sway if moving else 0.0
    bob_y = abs(math.cos(cam.bob_time)) * 8.0 * sway if moving else 0.0
    # Recoil pushes the weapon down/back; reload dips it further.
    kick = g.weapons.pitch_bump * 5.0
    if g.weapons.reloading:
        kick += 40.0

    base_x = (config.SCREEN_WIDTH - sw) // 2 + int(bob_x)
    base_y = config.SCREEN_HEIGHT - sh + int(bob_y) + int(kick) + 4
    g.screen.blit(scaled, (base_x, base_y))

    # Localized muzzle flash sprite at the barrel tip.
    if g.muzzle_flash_time > 0 and fire_surf is None:
        flash = assets.muzzle_surface()
        if flash is not None:
            fscale = min(1.0, g.muzzle_flash_time / config.MUZZLE_FLASH_TIME)
            step = max(1, min(4, math.ceil(fscale * 4)))   # 4 discrete sizes
            fw = int(flash.get_width() * scale * (0.8 + 0.4 * step / 4))
            fh = int(flash.get_height() * scale * (0.8 + 0.4 * step / 4))
            if fw > 0 and fh > 0:
                fsurf = g.ui.cached(
                    ("flash", step, fw, fh),
                    lambda: pygame.transform.scale(flash, (fw, fh)))
                fsurf.set_alpha(int(255 * fscale))
                fx = base_x + sw // 2 - fw // 2
                fy = base_y - fh // 3
                g.screen.blit(fsurf, (fx, fy))


def sync_hud_state(g: Game) -> None:
    """Fill g.hud_state from live player/weapon state."""
    assert g.player and g.weapons
    weapon = g.weapons.current_weapon
    g.hud_state.health = int(g.player.health)
    g.hud_state.max_health = int(g.player.max_health)
    g.hud_state.ammo = int(g.weapons.mag_ammo)
    g.hud_state.mag_size = int(weapon.get("mag_size") or 0)
    g.hud_state.reserve = int(g.weapons.reserve_ammo)
    g.hud_state.weapon_name = str(weapon.get("name", "")).upper()


def hud_prompt(g: Game) -> str | None:
    # Sprint/reload state hint at the bottom
    if g.weapons is None or g.player is None:
        return None
    parts: list[str] = []
    if g.weapons.reloading:
        parts.append("RELOADING…")
    elif g.player.sprinting:
        parts.append("SPRINT")
    elif g.player.crouching:
        parts.append("CROUCH")
    if g.player.stamina < g.player.STAMINA_MAX * 0.25:
        parts.append(f"STAMINA {int(g.player.stamina):02d}")
    # Inventory
    inv = list(g.player.inventory)
    if inv:
        parts.append("KEYS: " + ",".join(k.replace("keycard_", "").upper() for k in inv))
    return " · ".join(parts) if parts else None


def interact_prompt_text(g: Game) -> str:
    if g.interactables is None or g.player is None:
        return ""
    obj = g.interactables.check_interaction(g.player, g.world_map)
    if obj is None:
        return ""
    return obj.get_interact_prompt()
