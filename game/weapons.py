"""
Weapons & Combat System

Hitscan-based weapon system that computes hit results. No rendering — the
HUD / renderer layer handles visuals.

Public interface:
    WEAPON_DEFS               — list of weapon definition dicts (indexed 0-3)
    WeaponState               — per-instance weapon state (ammo, cooldowns, etc.)
    HitResult                 — namedtuple describing one hitscan hit
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, Sequence

import config
from game.physics import raycast_hit

# ─── Hit Result ───────────────────────────────────────────────

@dataclass
class HitResult:
    """Describes the result of a single hitscan ray."""
    distance: float         # Euclidean distance from origin to hit point
    damage: float           # total damage dealt (after locational multiplier)
    location: str           # "head", "body", or "limb"
    hit_x: float            # world-space x of impact
    hit_y: float            # world-space y of impact
    cell_x: int             # map cell x of the entity / wall hit
    cell_y: int             # map cell y of the entity / wall hit
    entity_id: int | None   # entity ID of NPC hit, or None if wall / miss
    wall_x: float | None = None
    wall_y: float | None = None


# ─── Weapon Definitions ───────────────────────────────────────

WEAPON_DEFS: list[dict[str, Any]] = [
    # 0 — Wrench (melee)
    {
        "id": "wrench",
        "name": "Wrench",
        "slot": 0,
        "damage": config.WRENCH_DAMAGE,
        "range": config.WRENCH_RANGE,
        "fire_rate": config.WRENCH_SWING_TIME,
        "noise": config.WRENCH_NOISE,
        "mag_size": 0,          # melee, no magazine
        "max_ammo": 0,
        "spread": 0.0,
        "recoil": 0.3,
        "reload_time": 0.0,
        "pellets": 1,
        "auto": False,
        "melee": True,
    },
    # 1 — Pistol
    {
        "id": "pistol",
        "name": "Pistol",
        "slot": 1,
        "damage": config.PISTOL_DAMAGE,
        "range": float("inf"),   # hitscan, effectively infinite
        "fire_rate": config.PISTOL_FIRE_RATE,
        "noise": config.PISTOL_NOISE,
        "mag_size": config.PISTOL_MAG_SIZE,
        "max_ammo": config.PISTOL_MAX_AMMO,
        "spread": config.PISTOL_SPREAD,
        "recoil": config.PISTOL_RECOIL,
        "reload_time": config.PISTOL_RELOAD_TIME,
        "pellets": 1,
        "auto": False,
    },
    # 2 — Shotgun
    {
        "id": "shotgun",
        "name": "Shotgun",
        "slot": 2,
        "damage": config.SHOTGUN_DAMAGE,
        "range": float("inf"),
        "fire_rate": config.SHOTGUN_FIRE_RATE,
        "noise": config.SHOTGUN_NOISE,
        "mag_size": config.SHOTGUN_MAG_SIZE,
        "max_ammo": config.SHOTGUN_MAX_AMMO,
        "spread": config.SHOTGUN_SPREAD,
        "recoil": config.SHOTGUN_RECOIL,
        "reload_time": config.SHOTGUN_RELOAD_TIME,
        "pellets": config.SHOTGUN_PELLETS,
        "auto": False,
    },
    # 3 — SMG
    {
        "id": "smg",
        "name": "SMG",
        "slot": 3,
        "damage": config.SMG_DAMAGE,
        "range": float("inf"),
        "fire_rate": config.SMG_FIRE_RATE,
        "noise": config.SMG_NOISE,
        "mag_size": config.SMG_MAG_SIZE,
        "max_ammo": config.SMG_MAX_AMMO,
        "spread": config.SMG_SPREAD,
        "recoil": config.SMG_RECOIL,
        "reload_time": config.SMG_RELOAD_TIME,
        "pellets": 1,
        "auto": True,
    },
]


# ─── Damage Location Helpers ──────────────────────────────────

# Damage multipliers from config
DMG_HEAD_MULT = float(config.DMG_HEADSHOT)
DMG_BODY_MULT = float(config.DMG_BODY)
DMG_LIMB_MULT = float(config.DMG_LIMB)

# Probability weights for hit location depending on range.
# Head shots are more likely at close range; limbs at long range.
LOCATION_WEIGHTS_CLOSE = {"head": 0.25, "body": 0.50, "limb": 0.25}
LOCATION_WEIGHTS_MID = {"head": 0.10, "body": 0.45, "limb": 0.45}
LOCATION_WEIGHTS_FAR = {"head": 0.03, "body": 0.30, "limb": 0.67}

LOCATION_MULT = {
    "head": DMG_HEAD_MULT,
    "body": DMG_BODY_MULT,
    "limb": DMG_LIMB_MULT,
}


def _roll_location(distance: float) -> str:
    """Roll hit location based on distance."""
    if distance < 5.0:
        weights = LOCATION_WEIGHTS_CLOSE
    elif distance < 15.0:
        weights = LOCATION_WEIGHTS_MID
    else:
        weights = LOCATION_WEIGHTS_FAR
    r = random.random()
    cumulative = 0.0
    for loc, weight in weights.items():
        cumulative += weight
        if r < cumulative:
            return loc
    return "body"


def _apply_locational_damage(base_damage: float, location: str) -> float:
    """Apply the damage multiplier for a hit location."""
    return base_damage * LOCATION_MULT.get(location, DMG_BODY_MULT)


# ─── WeaponState ──────────────────────────────────────────────

class WeaponState:
    """Tracks per-instance ammo, cooldowns, and firing logic for all weapons.

    Usage:
        ws = WeaponState()
        # Each frame:
        ws.update(dt)
        # When player wants to fire:
        hits = ws.fire(world_map, camera)
        # When player presses reload:
        ws.reload()
        # Switch:
        ws.switch_weapon(1)
    """

    SWITCH_COOLDOWN: float = config.WEAPON_SWITCH_COOLDOWN  # seconds
    # Special melee "magazine" counts as infinite
    INFINITE_AMMO: int = 9999

    def __init__(
        self,
        starting_weapon: int = 1,
        unlocked_slots: set[int] | None = None,
    ) -> None:
        # Clamp to valid range
        self._current: int = max(0, min(starting_weapon, len(WEAPON_DEFS) - 1))
        self._unlocked: set[int] = (
            set(range(len(WEAPON_DEFS))) if unlocked_slots is None
            else {i for i in unlocked_slots if 0 <= i < len(WEAPON_DEFS)}
        )
        self._unlocked.add(self._current)

        # Ammo in magazine per weapon (indexed 0-3)
        self._mag: list[int] = []
        # Reserve ammo per weapon
        self._reserve: list[int] = []
        # Track partially-reloaded shells for shotgun
        self._shells_in_chamber: list[int] = []

        for slot, w in enumerate(WEAPON_DEFS):
            if w["mag_size"] > 0:
                if slot in self._unlocked:
                    self._mag.append(w["mag_size"])
                    self._reserve.append(w["max_ammo"])
                else:
                    # Locked ranged weapons start empty; ammo is granted on
                    # first unlock (see unlock_weapon).
                    self._mag.append(0)
                    self._reserve.append(0)
                self._shells_in_chamber.append(0)
            else:
                # Melee: infinite
                self._mag.append(self.INFINITE_AMMO)
                self._reserve.append(0)
                self._shells_in_chamber.append(0)

        # Timers
        self._cooldowns: list[float] = [0.0] * len(WEAPON_DEFS)  # per-slot fire cooldown
        self._reload_timer: float = 0.0       # reload timer remaining
        self._switch_timer: float = 0.0       # weapon switch cooldown
        self._firing: bool = False            # trigger held (for auto weapons)
        self._reloading: bool = False
        self._shotgun_shell_count: int = 0   # partial shells loaded this reload

        # Accumulated camera pitch bump (recoil)
        self._pitch_bump: float = 0.0
        self._pitch_decay: float = 0.0       # tracks smoothing
        self._last_fire_accepted: bool = False

    # ── properties ──────────────────────────────────────────

    @property
    def current_index(self) -> int:
        return self._current

    @property
    def current_weapon(self) -> dict[str, Any]:
        return WEAPON_DEFS[self._current]

    @property
    def mag_ammo(self) -> int:
        """Rounds in the current weapon's magazine."""
        return self._mag[self._current]

    @property
    def reserve_ammo(self) -> int:
        return self._reserve[self._current]

    @property
    def cooldown(self) -> float:
        return self._cooldowns[self._current]

    @property
    def reloading(self) -> bool:
        return self._reloading

    @property
    def switch_timer(self) -> float:
        return self._switch_timer

    @property
    def pitch_bump(self) -> float:
        return self._pitch_bump

    @property
    def firing(self) -> bool:
        return self._firing

    @property
    def last_fire_accepted(self) -> bool:
        return self._last_fire_accepted

    @property
    def unlocked_slots(self) -> set[int]:
        return set(self._unlocked)

    def is_unlocked(self, slot: int) -> bool:
        return slot in self._unlocked

    def unlock_weapon(self, slot: int) -> bool:
        if slot < 0 or slot >= len(WEAPON_DEFS):
            return False
        was_locked = slot not in self._unlocked
        self._unlocked.add(slot)
        if was_locked:
            w = WEAPON_DEFS[slot]
            if w["mag_size"] > 0:
                self._mag[slot] = w["mag_size"]
                pickup = int(getattr(config, f"{w['id'].upper()}_PICKUP_RESERVE", 0))
                self._reserve[slot] = min(w["max_ammo"], pickup)
        return was_locked

    def set_unlocked_slots(self, slots: set[int]) -> None:
        valid = {i for i in slots if 0 <= i < len(WEAPON_DEFS)}
        valid.add(self._current)
        self._unlocked = valid

    def to_dict(self) -> dict[str, Any]:
        """Serialise the selected slot, unlocked slots and ammo counts."""
        return {
            "current": self._current,
            "unlocked": sorted(self._unlocked),
            "mag": list(self._mag),
            "reserve": list(self._reserve),
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        """Restore from :meth:`to_dict` output, clamping every value."""
        try:
            current = int(data.get("current", self._current))
        except (TypeError, ValueError):
            current = self._current
        self._current = max(0, min(current, len(WEAPON_DEFS) - 1))
        unlocked = data.get("unlocked")
        if isinstance(unlocked, list):
            self.set_unlocked_slots({int(i) for i in unlocked if str(i).lstrip("-").isdigit()})
        mag = data.get("mag") or []
        reserve = data.get("reserve") or []
        for i in range(min(len(mag), len(self._mag))):
            try:
                cap = int(WEAPON_DEFS[i]["mag_size"] or self.INFINITE_AMMO)
                self._mag[i] = max(0, min(int(mag[i]), cap))
            except (TypeError, ValueError):
                continue
        for i in range(min(len(reserve), len(self._reserve))):
            try:
                self._reserve[i] = max(0, min(int(reserve[i]), int(WEAPON_DEFS[i]["max_ammo"])))
            except (TypeError, ValueError):
                continue

    def mag_ammo_for_slot(self, slot: int) -> int:
        return self._mag[slot]

    def reserve_ammo_for_slot(self, slot: int) -> int:
        return self._reserve[slot]

    def total_ammo_for_slot(self, slot: int) -> int:
        return self._mag[slot] + self._reserve[slot]

    # ── update ─────────────────────────────────────────────

    def update(self, dt: float) -> None:
        """Advance all timers by *dt* seconds."""
        for i, cd in enumerate(self._cooldowns):
            if cd > 0:
                self._cooldowns[i] = max(0.0, cd - dt)

        if self._switch_timer > 0:
            self._switch_timer = max(0.0, self._switch_timer - dt)

        if self._reload_timer > 0:
            self._reload_timer = max(0.0, self._reload_timer - dt)
            if self._reload_timer <= 0:
                self._finish_reload()

        # Decay pitch bump smoothly
        if self._pitch_bump > 0:
            self._pitch_bump = max(0.0, self._pitch_bump - 8.0 * dt)
        elif self._pitch_bump < 0:
            self._pitch_bump = min(0.0, self._pitch_bump + 8.0 * dt)

    # ── firing ─────────────────────────────────────────────

    def fire(
        self,
        world_map: Sequence[Sequence[int]],
        cam_x: float,
        cam_y: float,
        cam_angle: float,
        enemies: Sequence[dict[str, Any]] | None = None,
    ) -> list[HitResult]:
        """Fire the current weapon.

        Args:
            world_map: 2D grid for wall detection.
            cam_x, cam_y, cam_angle: camera position and yaw.
            enemies: optional list of enemy dicts with 'x','y','health','entity_id'.

        Returns:
            List of HitResult, one per pellet. Empty list if cannot fire.
        """
        w = self.current_weapon
        self._last_fire_accepted = False

        # Can't fire while reloading, switching, or on cooldown
        if self._reloading or self._switch_timer > 0 or self._cooldowns[self._current] > 0:
            return []

        # Check ammo (melee always has ammo)
        if self._mag[self._current] <= 0:
            # Try auto-reload
            self.reload()
            return []

        # Consume ammo
        if self._mag[self._current] < self.INFINITE_AMMO:
            self._mag[self._current] -= 1

        # Set cooldown
        self._cooldowns[self._current] = w["fire_rate"]
        self._last_fire_accepted = True

        # Determine how many pellets to fire
        pellets = w["pellets"]

        # Gather results
        results: list[HitResult] = []
        for _ in range(pellets):
            # Apply spread for this pellet
            spread_angle = self._spread_for_pellet(w)
            fire_angle = cam_angle + spread_angle

            # Compute end point of the ray
            max_range = w["range"]
            if max_range == float("inf"):
                max_range = 1000.0  # effectively infinite (DDA limit)

            end_x = cam_x + math.cos(fire_angle) * max_range
            end_y = cam_y + math.sin(fire_angle) * max_range

            # Trace through map
            hit = raycast_hit(world_map, cam_x, cam_y, end_x, end_y)

            if hit is None:
                # An open ray can still hit an entity.  Treat the end of the
                # weapon range as the obstruction distance for entity tests.
                hit_distance = max_range
                hit_x, hit_y = end_x, end_y
                cell_x, cell_y = int(end_x), int(end_y)
            else:
                hit_distance = hit["distance"]
                hit_x = hit["x"]
                hit_y = hit["y"]
                cell_x = hit["cell_x"]
                cell_y = hit["cell_y"]

            # If we have enemies, check whether the shot intersects one before
            # the wall.  The entity impact becomes the gameplay hit point;
            # the wall impact is retained only for effects/debugging.
            entity_id: int | None = None
            impact_x, impact_y = hit_x, hit_y
            impact_distance = hit_distance
            if enemies is not None and hit_distance > 0:
                entity_hit = self._check_entity_hit(
                    enemies, cam_x, cam_y, fire_angle, hit_distance, cell_x, cell_y,
                )
                if entity_hit is not None:
                    entity_id = int(entity_hit["entity_id"])
                    impact_x = float(entity_hit["x"])
                    impact_y = float(entity_hit["y"])
                    impact_distance = float(entity_hit["distance"])
                    cell_x = int(entity_hit["cell_x"])
                    cell_y = int(entity_hit["cell_y"])

            # Ranged shots roll a distance-weighted hit location; a melee swing
            # always connects with the body (no headshot lottery on a wrench).
            location = "body" if w.get("melee") else _roll_location(impact_distance)
            base_damage = w["damage"]
            damage = _apply_locational_damage(base_damage, location)

            results.append(HitResult(
                distance=impact_distance,
                damage=damage,
                location=location,
                hit_x=impact_x,
                hit_y=impact_y,
                cell_x=cell_x,
                cell_y=cell_y,
                entity_id=entity_id,
                wall_x=hit_x,
                wall_y=hit_y,
            ))

        # Apply recoil
        if self._last_fire_accepted:
            self._apply_recoil(w)

        return results

    def _spread_for_pellet(self, weapon: dict[str, Any]) -> float:
        """Get random spread angle in radians for one pellet."""
        spread_deg = weapon.get("spread", 0.0)
        if spread_deg <= 0:
            return 0.0
        # Random uniform in [-spread/2, spread/2] degrees
        half_spread = spread_deg * 0.5
        return math.radians(random.uniform(-half_spread, half_spread))

    @staticmethod
    def _check_entity_hit(
        enemies: Sequence[dict[str, Any]],
        cam_x: float,
        cam_y: float,
        fire_angle: float,
        wall_distance: float,
        cell_x: int,
        cell_y: int,
    ) -> dict[str, float | int] | None:
        """Return the closest entity intersected by the shot ray."""
        # Direction vector of the shot
        dir_x = math.cos(fire_angle)
        dir_y = math.sin(fire_angle)

        closest: dict[str, float | int] | None = None
        closest_t = float("inf")
        for enemy in enemies:
            e_id = enemy.get("entity_id") or id(enemy)
            e_x = enemy.get("x", 0.0)
            e_y = enemy.get("y", 0.0)

            # More precise: check if the ray passes near the entity
            # Vector from camera to entity
            ex = e_x - cam_x
            ey = e_y - cam_y
            # Project onto direction
            t = ex * dir_x + ey * dir_y
            if t <= 0:
                continue
            if t > wall_distance:
                continue
            # Closest point on ray to entity centre
            proj_x = cam_x + dir_x * t
            proj_y = cam_y + dir_y * t
            dx = e_x - proj_x
            dy = e_y - proj_y
            dist_to_ray = math.hypot(dx, dy)
            # Entity radius ~0.3 (same as player)
            if dist_to_ray < config.WEAPON_HIT_RADIUS and t < closest_t:
                closest_t = t
                closest = {
                    "entity_id": int(e_id),
                    "x": float(e_x),
                    "y": float(e_y),
                    "distance": float(t),
                    "cell_x": int(e_x),
                    "cell_y": int(e_y),
                }

        return closest

    def _apply_recoil(self, weapon: dict[str, Any]) -> None:
        """Add vertical camera pitch bump."""
        recoil = weapon.get("recoil", 0.0)
        self._pitch_bump += recoil

    # ── reload ─────────────────────────────────────────────

    def reload(self) -> bool:
        """Start reloading the current weapon. Returns True only if a reload began."""
        w = self.current_weapon
        slot = self._current

        # Melee or full magazine → no reload
        if w["mag_size"] == 0 or self._mag[slot] >= w["mag_size"]:
            return False
        if self._reserve[slot] <= 0:
            return False
        # Already reloading
        if self._reloading:
            return False

        self._reloading = True
        self._shotgun_shell_count = 0

        if w["id"] == "shotgun":
            # Shotgun reloads one shell at a time
            self._reload_timer = w["reload_time"]
        else:
            # Other weapons: full reload
            self._reload_timer = w["reload_time"]
        return True

    def _finish_reload(self) -> None:
        """Complete the current reload cycle."""
        w = self.current_weapon
        slot = self._current

        if w["id"] == "shotgun":
            # Load one shell
            if self._reserve[slot] > 0 and self._mag[slot] < w["mag_size"]:
                self._mag[slot] += 1
                self._reserve[slot] -= 1
                self._shotgun_shell_count += 1
                # Continue reloading if more shells available and not full
                if self._reserve[slot] > 0 and self._mag[slot] < w["mag_size"]:
                    self._reload_timer = w["reload_time"]
                    return

        else:
            # Full magazine reload
            needed = w["mag_size"] - self._mag[slot]
            available = min(needed, self._reserve[slot])
            self._mag[slot] += available
            self._reserve[slot] -= available

        self._reloading = False
        self._shotgun_shell_count = 0

    def cancel_reload(self) -> None:
        """Interrupt any ongoing reload (e.g. on weapon switch)."""
        self._reloading = False
        self._reload_timer = 0.0
        self._shotgun_shell_count = 0

    # ── weapon switch ──────────────────────────────────────

    def switch_weapon(self, index: int) -> bool:
        """Switch to a different weapon slot. Returns True on success."""
        if index < 0 or index >= len(WEAPON_DEFS):
            return False
        if index == self._current:
            return False
        if index not in self._unlocked:
            return False
        if self._switch_timer > 0:
            return False

        # Cancel any in-progress reload
        self.cancel_reload()

        self._current = index
        self._switch_timer = self.SWITCH_COOLDOWN
        return True

    # ── add / remove ammo (pickups) ─────────────────────────

    def add_ammo(self, weapon_slot: int, rounds: int) -> int:
        """Add *rounds* to reserve for a weapon slot. Returns actual added."""
        if weapon_slot < 0 or weapon_slot >= len(WEAPON_DEFS):
            return 0
        w = WEAPON_DEFS[weapon_slot]
        current_reserve = self._reserve[weapon_slot]
        max_reserve = w["max_ammo"]
        if current_reserve >= max_reserve:
            return 0
        added = min(rounds, max_reserve - current_reserve)
        self._reserve[weapon_slot] += added
        return added

    def add_mag_ammo(self, weapon_slot: int, rounds: int) -> int:
        """Directly add rounds to the magazine (e.g. spawn fill)."""
        if weapon_slot < 0 or weapon_slot >= len(WEAPON_DEFS):
            return 0
        w = WEAPON_DEFS[weapon_slot]
        current = self._mag[weapon_slot]
        max_mag = w["mag_size"]
        if current >= max_mag:
            return 0
        added = min(rounds, max_mag - current)
        self._mag[weapon_slot] += added
        return added

    # ── get noise (for enemy AI hearing) ───────────────────

    def get_noise_radius(self) -> float:
        """Return the noise radius (grid cells) of the current weapon's last shot."""
        return float(self.current_weapon.get("noise", 0))


# ─── Convenience Functions ────────────────────────────────────

def get_weapon_by_slot(slot: int) -> dict[str, Any]:
    """Return the weapon definition for a given slot index."""
    if 0 <= slot < len(WEAPON_DEFS):
        return WEAPON_DEFS[slot]
    raise IndexError(f"No weapon at slot {slot}")


def get_weapon_by_id(weapon_id: str) -> dict[str, Any] | None:
    """Return the weapon definition matching the given id string."""
    for w in WEAPON_DEFS:
        if w["id"] == weapon_id:
            return w
    return None
