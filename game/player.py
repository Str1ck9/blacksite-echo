"""
Player controller wrapping the Camera with full movement, physics, and
combat state.

Interface (public):
    Player(x, y, angle_deg)
    .update(dt, keys_pressed, mouse_rel, world_map)   # per-frame tick
    .take_damage(amount)
    .heal(amount)
    .to_dict() / .from_dict(data, world_map)          # save/load state
    .inventory, .moving
    .health, .max_health, .stamina, .crouching, .sprinting, .is_alive
"""

from __future__ import annotations

import math
from typing import Any, Sequence

import pygame

import config
from engine.camera import Camera
from game.bindings import resolve_key
from game.physics import check_collision, resolve_movement
from game.util import finite_float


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
        # Base (un-leaned) position: used for movement, collision and all
        # gameplay queries.  camera.x/y = base + lean offset (render only).
        self._base_x: float = float(x)
        self._base_y: float = float(y)
        self._lean_applied: float = 0.0             # lean offset actually applied (post-collision)

        # Key bindings resolved once from config (fall back to defaults).
        self._k_forward = resolve_key(config.KEY_FORWARD, pygame.K_w)
        self._k_back = resolve_key(config.KEY_BACK, pygame.K_s)
        self._k_left = resolve_key(config.KEY_LEFT, pygame.K_a)
        self._k_right = resolve_key(config.KEY_RIGHT, pygame.K_d)
        self._k_turn_left = resolve_key(config.KEY_TURN_LEFT, pygame.K_LEFT)
        self._k_turn_right = resolve_key(config.KEY_TURN_RIGHT, pygame.K_RIGHT)
        self._k_crouch = resolve_key(config.KEY_CROUCH, pygame.K_LCTRL)
        self._k_sprint = resolve_key(config.KEY_SPRINT, pygame.K_LSHIFT)
        self._k_lean_left = resolve_key(config.KEY_LEAN_LEFT, pygame.K_q)
        self._k_lean_right = resolve_key(config.KEY_LEAN_RIGHT, pygame.K_c)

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

        # ── inventory ───────────────────────────────────────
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
    def moving(self) -> bool:
        """True if movement input was applied on the last update."""
        return self._moving

    @property
    def inventory(self) -> tuple[str, ...]:
        """Read-only snapshot of carried item ids."""
        return tuple(self._inventory)

    @property
    def is_alive(self) -> bool:
        return self._health > 0

    @property
    def x(self) -> float:
        """Base (un-leaned) x position."""
        return self._base_x

    @property
    def y(self) -> float:
        """Base (un-leaned) y position."""
        return self._base_y

    @x.setter
    def x(self, value: float) -> None:
        self._base_x = float(value)
        self.camera.x = self._base_x

    @y.setter
    def y(self, value: float) -> None:
        self._base_y = float(value)
        self.camera.y = self._base_y

    @property
    def lean_offset(self) -> float:
        """Signed lean offset (grid cells) currently applied to the camera."""
        return self._lean_applied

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

    # ── persistence ────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Serialise position, view angle, vitals and inventory."""
        return {
            "x": self.x,
            "y": self.y,
            "angle": self.camera.angle,
            "health": self.health,
            "stamina": self.stamina,
            "inventory": list(self._inventory),
        }

    def from_dict(
        self,
        data: dict[str, Any],
        world_map: Sequence[Sequence[int]] | None = None,
    ) -> None:
        """Restore state from :meth:`to_dict` output, tolerating bad values.

        Missing or non-finite fields keep their current value; a saved position
        inside a wall is ignored.
        """
        x = finite_float(data.get("x"), self.x)
        y = finite_float(data.get("y"), self.y)
        if world_map is not None and check_collision(world_map, x, y, config.PLAYER_RADIUS):
            x, y = self.x, self.y
        self.x = x
        self.y = y
        self.camera.angle = finite_float(data.get("angle"), self.camera.angle)
        self._health = max(0.0, min(self._max_health, finite_float(data.get("health"), self._health)))
        self._stamina = max(0.0, min(self.STAMINA_MAX, finite_float(data.get("stamina"), self._stamina)))
        inventory = data.get("inventory", [])
        self._inventory = [str(i) for i in inventory] if isinstance(inventory, list) else []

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

        # ── external teleport detection ────────────────────
        # Code that writes camera.x/y directly (e.g. save-load) moves the camera
        # off base+lean; adopt that as the new base so we don't snap back.
        exp_x = self._base_x - self.camera.dir_y * self._lean_applied
        exp_y = self._base_y + self.camera.dir_x * self._lean_applied
        if abs(self.camera.x - exp_x) > 1e-6 or abs(self.camera.y - exp_y) > 1e-6:
            self._base_x = self.camera.x + self.camera.dir_y * self._lean_applied
            self._base_y = self.camera.y - self.camera.dir_x * self._lean_applied

        # ── iframes decay ──────────────────────────────────
        if self._iframes_remaining > 0:
            self._iframes_remaining = max(0.0, self._iframes_remaining - dt)

        # ── mouse look ─────────────────────────────────────
        if mouse_rel is not None:
            dx, _dy = mouse_rel
            self.camera.apply_mouse(dx)

        # ── keyboard turning (fallback) ────────────────────
        if keys_pressed[self._k_turn_left]:
            self.camera.turn(-math.radians(float(config.PLAYER_TURN_SPEED)) * dt)
        if keys_pressed[self._k_turn_right]:
            self.camera.turn(math.radians(float(config.PLAYER_TURN_SPEED)) * dt)

        # ── move direction ─────────────────────────────────
        move_x = 0.0
        move_y = 0.0

        if keys_pressed[self._k_forward]:
            move_x += self.camera.dir_x
            move_y += self.camera.dir_y
        if keys_pressed[self._k_back]:
            move_x -= self.camera.dir_x
            move_y -= self.camera.dir_y
        if keys_pressed[self._k_left]:
            move_x += self.camera.dir_y
            move_y -= self.camera.dir_x
        if keys_pressed[self._k_right]:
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
        self._crouching = bool(keys_pressed[self._k_crouch])
        self.camera.crouching = self._crouching

        # ── sprinting ─────────────────────────────────────
        # Sprint requires: holding forward (W) + holding shift + stamina > 0.
        # Gating on forward specifically stops backpedal/strafe sprinting.
        moving_forward = bool(keys_pressed[self._k_forward])
        want_sprint = (
            bool(keys_pressed[self._k_sprint]) and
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
            old_x, old_y = self._base_x, self._base_y
            nx = self._base_x + move_x * speed
            ny = self._base_y + move_y * speed
            resolved_x, resolved_y = resolve_movement(
                world_map,
                self._base_x,
                self._base_y,
                nx,
                ny,
                float(config.PLAYER_RADIUS),
            )
            self._base_x = resolved_x
            self._base_y = resolved_y
            # Only bob when the collision solver actually moved the player.
            self._moving = (
                abs(resolved_x - old_x) > 1e-6 or
                abs(resolved_y - old_y) > 1e-6
            )

        # ── leaning ────────────────────────────────────────
        self._leaning_left = bool(keys_pressed[self._k_lean_left])
        self._leaning_right = bool(keys_pressed[self._k_lean_right])

        target_lean = 0.0
        if self._leaning_left:
            target_lean = -self.LEAN_OFFSET
        elif self._leaning_right:
            target_lean = self.LEAN_OFFSET
        # Smooth lerp toward target
        lean_speed = 10.0  # transitions per second
        self._lean_value += (target_lean - self._lean_value) * min(1.0, lean_speed * dt)

        # Apply lean as a camera offset along the unit vector perpendicular
        # to the view direction (positive = right).  Only the camera is
        # shifted; base position (movement/collision/AI) is untouched.  If the
        # leaned position would clip a wall, back the offset off toward zero.
        # NOTE: dir_x/dir_y reflect the angle at the last update_view().
        perp_x, perp_y = -self.camera.dir_y, self.camera.dir_x
        applied = 0.0
        for frac in (1.0, 0.75, 0.5, 0.25):
            cand = self._lean_value * frac
            if abs(cand) < 1e-4 or not check_collision(
                world_map,
                self._base_x + perp_x * cand,
                self._base_y + perp_y * cand,
                float(config.PLAYER_RADIUS),
            ):
                applied = cand
                break
        self._lean_applied = applied
        self.camera.x = self._base_x + perp_x * applied
        self.camera.y = self._base_y + perp_y * applied

        # ── head bob / crouch ──────────────────────────────
        self.camera.update_bob(dt, self._moving, config.SCREEN_HEIGHT)
        self.camera.update_view()
