"""
Player controller wrapping the Camera with full movement, physics, and
combat state.

Interface (public):
    Player(x, y, angle_deg)
    .update(dt, keys_pressed, mouse_rel, world_map)   # per-frame tick
    .take_damage(amount)
    .heal(amount)
    .add_weapon(weapon)
    .has_weapon(weapon_id)
    .health, .max_health, .stamina, .crouching, .sprinting, .is_alive
"""

from __future__ import annotations

import math
from typing import Any, Sequence

import pygame

import config
from engine.camera import Camera
from game.physics import resolve_movement


class Player:
    """Player entity with movement, collision, stamina, and damage system.

    Wraps a Camera instance for view/rendering state and owns the gameplay
    parameters (health, stamina, inventory) separately.
    """

    # ── constants ───────────────────────────────────────────
    STAMINA_MAX: float = float(config.PLAYER_STAMINA)
    STAMINA_DRAIN: float = float(config.PLAYER_STAMINA_DRAIN)      # per second
    STAMINA_REGEN: float = float(config.PLAYER_STAMINA_REGEN)
    CROUCH_SPEED_MULT: float = 0.5
    SPRINT_SPEED_MULT: float = 1.5
    MOVE_SPEED: float = float(config.PLAYER_MOVE_SPEED)
    LEAN_OFFSET: float = 0.3                                         # grid cells
    IFRAMES_DURATION: float = float(config.PLAYER_IFRAMES)           # seconds of invulnerability after hit

    def __init__(
        self,
        x: float = 2.5,
        y: float = 2.5,
        angle_deg: float = 0.0,
    ) -> None:
        self.camera = Camera(
            x=x,
            y=y,
            angle=math.radians(angle_deg),
        )

        # ── health ──────────────────────────────────────────
        self._health: float = float(config.PLAYER_MAX_HEALTH)
        self._max_health: float = float(config.PLAYER_MAX_HEALTH)

        # ── stamina ─────────────────────────────────────────
        self._stamina: float = self.STAMINA_MAX

        # ── movement state ──────────────────────────────────
        self._crouching: bool = False
        self._sprinting: bool = False
        self._leaning_left: bool = False
        self._leaning_right: bool = False
        self._lean_value: float = 0.0               # smooth lerp toward ±LEAN_OFFSET
        self._moving: bool = False

        # ── iframes ─────────────────────────────────────────
        self._iframes_remaining: float = 0.0

        # ── weapons / inventory ─────────────────────────────
        self._weapons: dict[str, Any] = {}          # weapon_id -> weapon_data
        self._inventory: list[str] = []              # item_id list (keycards, keys, etc.)

    # ── properties ─────────────────────────────────────────

    @property
    def health(self) -> float:
        return self._health

    @property
    def max_health(self) -> float:
        return self._max_health

    @property
    def stamina(self) -> float:
        return self._stamina

    @property
    def crouching(self) -> bool:
        return self._crouching

    @property
    def sprinting(self) -> bool:
        return self._sprinting

    @property
    def is_alive(self) -> bool:
        return self._health > 0

    @property
    def x(self) -> float:
        return self.camera.x

    @property
    def y(self) -> float:
        return self.camera.y

    @x.setter
    def x(self, value: float) -> None:
        self.camera.x = value

    @y.setter
    def y(self, value: float) -> None:
        self.camera.y = value

    # ── health interface ───────────────────────────────────

    def take_damage(self, amount: float) -> float:
        """Apply damage and return the amount actually received."""
        if self._iframes_remaining > 0:
            return 0.0
        if not self.is_alive:
            return 0.0
        amount = max(0.0, float(amount))
        before = self._health
        self._health = max(0.0, self._health - amount)
        self._iframes_remaining = self.IFRAMES_DURATION
        return before - self._health

    def heal(self, amount: float) -> None:
        """Restore health, capped at max_health."""
        self._health = min(self._max_health, self._health + amount)

    # ── weapon interface ───────────────────────────────────

    def add_weapon(self, weapon: dict[str, Any]) -> None:
        """Register a weapon dictionary keyed by weapon_id."""
        wid = weapon.get("id", "_unknown")
        self._weapons[wid] = weapon

    def has_weapon(self, weapon_id: str) -> bool:
        return weapon_id in self._weapons

    # ── inventory interface ────────────────────────────────

    def add_item(self, item_id: str) -> None:
        """Add an item (e.g. keycard_red) to the player's inventory."""
        if item_id not in self._inventory:
            self._inventory.append(item_id)

    def has_item(self, item_id: str) -> bool:
        """Return True if the player has the named item."""
        return item_id in self._inventory

    def remove_item(self, item_id: str) -> None:
        """Remove an item from inventory (e.g. consumed on use)."""
        if item_id in self._inventory:
            self._inventory.remove(item_id)

    # ── per-frame update ───────────────────────────────────

    def update(
        self,
        dt: float,
        keys_pressed: Sequence[bool],
        mouse_rel: tuple[int, int] | None,
        world_map: Sequence[Sequence[int]],
    ) -> None:
        """Tick the player for one frame.

        Args:
            dt: delta time in seconds.
            keys_pressed: pygame.key.get_pressed() result.
            mouse_rel: (dx, dy) mouse relative motion, or None.
            world_map: 2D grid (list[list[int]]) for collision.
        """
        if not self.is_alive:
            return

        # ── iframes decay ──────────────────────────────────
        if self._iframes_remaining > 0:
            self._iframes_remaining = max(0.0, self._iframes_remaining - dt)

        # ── mouse look ─────────────────────────────────────
        if mouse_rel is not None:
            dx, _dy = mouse_rel
            self.camera.apply_mouse(dx)

        # ── keyboard turning (fallback) ────────────────────
        if keys_pressed[pygame.K_LEFT]:
            self.camera.turn(-math.radians(float(config.PLAYER_TURN_SPEED)) * dt)
        if keys_pressed[pygame.K_RIGHT]:
            self.camera.turn(math.radians(float(config.PLAYER_TURN_SPEED)) * dt)

        # ── move direction ─────────────────────────────────
        move_x = 0.0
        move_y = 0.0

        if keys_pressed[pygame.K_w]:
            move_x += self.camera.dir_x
            move_y += self.camera.dir_y
        if keys_pressed[pygame.K_s]:
            move_x -= self.camera.dir_x
            move_y -= self.camera.dir_y
        if keys_pressed[pygame.K_a]:
            move_x += self.camera.dir_y
            move_y -= self.camera.dir_x
        if keys_pressed[pygame.K_d]:
            move_x -= self.camera.dir_y
            move_y += self.camera.dir_x

        mag = math.hypot(move_x, move_y)
        self._moving = mag > 1e-4
        if self._moving:
            move_x /= mag
            move_y /= mag

        # ── crouching ──────────────────────────────────────
        # Crouch and sprint are separate actions.  Using LSHIFT for both
        # made the sprint branch unreachable.
        self._crouching = bool(keys_pressed[pygame.K_LCTRL])
        self.camera.crouching = self._crouching

        # ── sprinting ─────────────────────────────────────
        # Sprint requires: holding forward (W) + holding shift + stamina > 0.
        # Gating on forward specifically stops backpedal/strafe sprinting.
        moving_forward = bool(keys_pressed[pygame.K_w])
        want_sprint = (
            bool(keys_pressed[pygame.K_LSHIFT]) and
            moving_forward and
            self._moving and
            self._stamina > 0 and
            not self._crouching
        )

        if self._stamina <= 0:
            self._sprinting = False
        elif want_sprint:
            self._sprinting = True
        else:
            self._sprinting = False

        # ── stamina ────────────────────────────────────────
        if self._sprinting:
            self._stamina = max(0.0, self._stamina - self.STAMINA_DRAIN * dt)
        else:
            self._stamina = min(self.STAMINA_MAX, self._stamina + self.STAMINA_REGEN * dt)

        # ── compute final speed ────────────────────────────
        speed = self.MOVE_SPEED
        if self._crouching:
            speed *= self.CROUCH_SPEED_MULT
        elif self._sprinting:
            speed *= self.SPRINT_SPEED_MULT
        speed *= dt

        # ── collision-resolved movement ────────────────────
        if self._moving:
            old_x, old_y = self.camera.x, self.camera.y
            nx = self.camera.x + move_x * speed
            ny = self.camera.y + move_y * speed
            resolved_x, resolved_y = resolve_movement(
                world_map,
                self.camera.x,
                self.camera.y,
                nx,
                ny,
                float(config.PLAYER_RADIUS),
            )
            self.camera.x = resolved_x
            self.camera.y = resolved_y
            # Only bob when the collision solver actually moved the player.
            self._moving = (
                abs(resolved_x - old_x) > 1e-6 or
                abs(resolved_y - old_y) > 1e-6
            )

        # ── leaning ────────────────────────────────────────
        self._leaning_left = bool(keys_pressed[pygame.K_q])
        self._leaning_right = bool(keys_pressed[pygame.K_c])

        target_lean = 0.0
        if self._leaning_left:
            target_lean = -self.LEAN_OFFSET
        elif self._leaning_right:
            target_lean = self.LEAN_OFFSET
        # Smooth lerp toward target
        lean_speed = 10.0  # transitions per second
        self._lean_value += (target_lean - self._lean_value) * min(1.0, lean_speed * dt)

        # Apply lean as visual offset to camera (renderer doesn't use this yet,
        # but store it for future use — not on Camera since it's visual-only,
        # no collision adjustment)
        # We store lean_value for the HUD/renderer to read if desired.

        # ── head bob / crouch ──────────────────────────────
        self.camera.update_bob(dt, self._moving, config.SCREEN_HEIGHT)
        self.camera.update_view()
