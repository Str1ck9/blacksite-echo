"""
Camera / viewport for the raycasting renderer.

Owns the player-visible pose used by the renderer each frame:
- (x, y) position in grid coordinates (float)
- angle in radians (yaw)
- vertical offset for head bob / crouch (in pixels, added to the horizon line)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import config


@dataclass
class Camera:
    x: float = 2.5
    y: float = 2.5
    angle: float = 0.0                          # radians, 0 = +x
    fov_deg: float = float(config.FOV)
    height: float = float(config.PLAYER_HEIGHT_STAND)

    # Head-bob / crouch state (renderer reads `pitch_offset`)
    bob_time: float = 0.0
    bob_amp: float = float(config.HEAD_BOB_AMPLITUDE)
    bob_freq: float = float(config.HEAD_BOB_FREQ)
    pitch_offset: float = 0.0                   # pixels added to horizon line
    recoil_offset: float = 0.0                  # pixels added by weapon recoil
    crouching: bool = False

    # Mouse-look
    mouse_sens: float = float(config.PLAYER_MOUSE_SENS)

    # Precomputed per-frame values (populated by update_view())
    fov_rad: float = field(init=False)
    half_fov_rad: float = field(init=False)
    dir_x: float = field(init=False, default=1.0)
    dir_y: float = field(init=False, default=0.0)
    plane_x: float = field(init=False, default=0.0)
    plane_y: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        self.fov_rad = math.radians(self.fov_deg)
        self.half_fov_rad = self.fov_rad * 0.5
        self.update_view()

    # ── input ────────────────────────────────────────────
    def apply_mouse(self, dx: int) -> None:
        """Apply raw mouse dx (pixels) to yaw."""
        # PLAYER_TURN_SPEED is deg/sec at sens=1, but for mouse we treat
        # dx directly with the sensitivity multiplier (deg per pixel).
        self.angle += math.radians(dx * self.mouse_sens)
        self.angle = (self.angle + math.pi) % math.tau - math.pi

    def turn(self, radians: float) -> None:
        self.angle = (self.angle + radians + math.pi) % math.tau - math.pi

    # ── head bob / crouch ────────────────────────────────
    def update_bob(self, dt: float, moving: bool, screen_h: int) -> None:
        if moving:
            self.bob_time += dt * self.bob_freq
            bob = math.sin(self.bob_time) * self.bob_amp
        else:
            # decay toward zero
            self.bob_time *= 0.9
            bob = math.sin(self.bob_time) * self.bob_amp * 0.25

        # crouch lowers the horizon (view drops)
        crouch_offset = 0.0
        if self.crouching:
            crouch_delta = config.PLAYER_HEIGHT_STAND - config.PLAYER_HEIGHT_CROUCH
            crouch_offset = -crouch_delta * (screen_h * 0.25)

        self.pitch_offset = bob * screen_h + crouch_offset + self.recoil_offset

    # ── view vectors ─────────────────────────────────────
    def update_view(self) -> None:
        """Recompute direction and camera-plane vectors from angle."""
        self.dir_x = math.cos(self.angle)
        self.dir_y = math.sin(self.angle)
        # Camera plane perpendicular to dir, length = tan(fov/2)
        plane_len = math.tan(self.half_fov_rad)
        self.plane_x = -self.dir_y * plane_len
        self.plane_y = self.dir_x * plane_len


def projection_focal(width_px: int, fov_deg: float | None = None) -> float:
    """Focal length in pixels for a horizontal FOV: (width/2) / tan(fov/2).

    One world unit at depth d spans ``focal / d`` pixels vertically, which
    keeps walls, floors and sprites in correct proportion to the FOV.
    """
    fov = float(config.FOV if fov_deg is None else fov_deg)
    return (width_px / 2.0) / math.tan(math.radians(fov) / 2.0)

