"""
Enemy AI System

Three enemy types with state-machine AI: Drone, Security Guard, Heavy.
EnemyManager handles all enemies per frame.

Public:
    Enemy, EnemyManager
    EnemyType enum
    create_level1_enemies() -> list[Enemy]
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Sequence

import config
from engine.sprites import Sprite
from game.pathfinding import find_path
from game.physics import raycast_hit, resolve_movement


# ── Enums ──────────────────────────────────────────────────

class EnemyType(Enum):
    DRONE = auto()
    GUARD = auto()
    HEAVY = auto()


class AIState(Enum):
    IDLE = auto()
    PATROL = auto()
    ALERT = auto()       # heard a noise, investigating
    CHASE = auto()       # has LOS to player
    ATTACK = auto()      # close enough to execute attack
    SEARCH = auto()      # lost player, looking around
    DEAD = auto()
    DYING = auto()       # death animation playing


# ── Noise event ────────────────────────────────────────────

@dataclass
class NoiseEvent:
    x: float
    y: float
    radius: float


# ── Enemy ──────────────────────────────────────────────────

@dataclass
class Enemy:
    etype: EnemyType
    x: float
    y: float
    angle: float = 0.0          # facing direction (radians)

    # ── stats ─────────────────────────────────────────────
    health: float = field(init=False)
    max_health: float = field(init=False)
    move_speed: float = field(init=False)
    patrol_speed: float = field(init=False)
    alert_radius: float = field(init=False)
    hearing_range: float = field(init=False)
    attack_damage: float = field(init=False)
    attack_range: float = field(init=False)

    # ── AI state ──────────────────────────────────────────
    state: AIState = AIState.IDLE
    patrol_waypoints: list[tuple[float, float]] = field(default_factory=list)
    _patrol_idx: int = 0
    _alert_target: tuple[float, float] = field(default=(0, 0))
    _alert_timer: float = 0.0
    _search_timer: float = 0.0
    _attack_cooldown: float = 0.0
    _idle_timer: float = 0.0
    _last_known_player: tuple[float, float] | None = None

    # ── guard specific ────────────────────────────────────
    fire_cooldown: float = 0.0

    # ── heavy specific ────────────────────────────────────
    charge_cooldown: float = 0.0
    _charge_timer: float = 0.0        # >0 while mid-lunge (uses HEAVY_CHARGE_SPEED)
    _roar_timer: float = 0.0          # >0 while telegraphing a charge

    # ── navigation ────────────────────────────────────────
    _path: list[tuple[float, float]] = field(default_factory=list)
    _path_goal: tuple[int, int] | None = None
    _path_timer: float = 0.0

    # ── visual ────────────────────────────────────────────
    sprite_kind: str = ""
    death_timer: float = 0.0
    _flinch_timer: float = 0.0
    drop_chance_ammo: float = 0.3
    drop_chance_health: float = 0.1

    def __post_init__(self) -> None:
        if self.etype == EnemyType.DRONE:
            self.health = float(config.DRONE_HEALTH)
            self.move_speed = float(config.DRONE_MOVE_SPEED)
            self.patrol_speed = float(config.DRONE_PATROL_SPEED)
            self.alert_radius = float(config.DRONE_ALERT_RADIUS)
            self.hearing_range = float(config.DRONE_HEARING_RANGE)
            self.attack_damage = float(config.DRONE_ATTACK_DAMAGE)
            self.attack_range = float(config.DRONE_ATTACK_RANGE)
            self.charge_cooldown = 0.5  # drone charge cooldown
            self.sprite_kind = "drone"
        elif self.etype == EnemyType.GUARD:
            self.health = float(config.GUARD_HEALTH)
            self.move_speed = float(config.GUARD_MOVE_SPEED)
            self.patrol_speed = float(config.GUARD_PATROL_SPEED)
            self.alert_radius = float(config.GUARD_ALERT_RADIUS)
            self.hearing_range = float(config.GUARD_HEARING_RANGE)
            self.attack_damage = float(config.GUARD_ATTACK_DAMAGE)
            self.attack_range = 30.0  # hitscan range
            self.sprite_kind = "guard"
        elif self.etype == EnemyType.HEAVY:
            self.health = float(config.HEAVY_HEALTH)
            self.move_speed = float(config.HEAVY_MOVE_SPEED)
            self.patrol_speed = float(config.HEAVY_MOVE_SPEED) * 0.5
            self.alert_radius = float(config.HEAVY_ALERT_RADIUS)
            self.hearing_range = float(config.HEAVY_HEARING_RANGE)
            self.attack_damage = float(config.HEAVY_ATTACK_DAMAGE)
            self.attack_range = 2.0  # melee range
            self.charge_cooldown = float(config.HEAVY_CHARGE_COOLDOWN)
            self.sprite_kind = "heavy"

        self.max_health = self.health
        if not self.patrol_waypoints:
            self.patrol_waypoints = [(self.x, self.y)]

    # ── main update ────────────────────────────────────────

    def update(
        self,
        dt: float,
        world_map: Sequence[Sequence[int]],
        player_x: float,
        player_y: float,
        noises: list[NoiseEvent],
        player_crouching: bool = False,
    ) -> list[str]:
        """Tick this enemy. Returns raw event tags: "fired", "drone_charge",
        "heavy_melee", "roared", "charge"."""
        if self.state == AIState.DEAD:
            return []
        if self.state == AIState.DYING:
            self.death_timer -= dt
            if self.death_timer <= 0:
                self.death_timer = 0.0
                self.state = AIState.DEAD
            return []

        events: list[str] = []

        # Timers
        if self._idle_timer > 0:
            self._idle_timer -= dt
        if self._alert_timer > 0:
            self._alert_timer -= dt
        if self._search_timer > 0:
            self._search_timer -= dt
        if self._attack_cooldown > 0:
            self._attack_cooldown -= dt
        if self.fire_cooldown > 0:
            self.fire_cooldown -= dt
        if self.charge_cooldown > 0:
            self.charge_cooldown -= dt
        if self._charge_timer > 0:
            self._charge_timer -= dt
        if self._flinch_timer > 0:
            self._flinch_timer -= dt
        if self._path_timer > 0:
            self._path_timer -= dt
        if self._roar_timer > 0:
            self._roar_timer -= dt
            if self._roar_timer <= 0:
                self._charge_timer = float(config.HEAVY_CHARGE_TIME)
                events.append("charge")

        # Check stimuli
        dist_to_player = math.hypot(self.x - player_x, self.y - player_y)
        can_see = (
            self.in_view_cone(player_x, player_y)
            and self.check_los(world_map, player_x, player_y)
        )
        sight_radius = self.alert_radius * (
            float(config.AI_CROUCH_SIGHT_MULT) if player_crouching else 1.0
        )
        heard_noise = self._check_noises(noises)

        # State transitions
        self._update_state(dist_to_player, can_see, heard_noise, sight_radius)

        # Act
        if self.state == AIState.PATROL:
            self._patrol(dt, world_map)
        elif self.state == AIState.ALERT:
            self._navigate(dt, *self._alert_target, world_map)
        elif self.state == AIState.CHASE:
            self._last_known_player = (player_x, player_y)
            speed_override = None
            if self.etype == EnemyType.HEAVY:
                # Begin a charge: roar telegraph (stand still), then lunge.
                if (self.charge_cooldown <= 0 and self._roar_timer <= 0
                        and self._charge_timer <= 0
                        and float(config.HEAVY_CHARGE_MIN_DIST) < dist_to_player
                        <= float(config.HEAVY_CHARGE_MAX_DIST)):
                    self.charge_cooldown = float(config.HEAVY_CHARGE_COOLDOWN)
                    self._roar_timer = float(config.HEAVY_ROAR_TIME)
                    events.append("roared")
                if self._charge_timer > 0:
                    speed_override = float(config.HEAVY_CHARGE_SPEED)
            if self._roar_timer <= 0:
                if can_see:
                    self._move_toward(dt, player_x, player_y, world_map, speed_override)
                else:
                    self._navigate(dt, player_x, player_y, world_map, speed_override)
            # Face player
            self.angle = math.atan2(player_y - self.y, player_x - self.x)
        elif self.state == AIState.ATTACK:
            result = self._execute_attack(dt, world_map, player_x, player_y)
            if result:
                events.append(result)
        elif self.state == AIState.SEARCH:
            if self._last_known_player:
                self._navigate(dt, *self._last_known_player, world_map)

        # Check if within patrol range when searching — time out
        if self.state == AIState.SEARCH and self._search_timer <= 0:
            # Return to nearest patrol point
            self.state = AIState.PATROL
            self._pick_nearest_patrol()

        return events

    # ── sensory ────────────────────────────────────────────

    def check_los(
        self,
        world_map: Sequence[Sequence[int]],
        target_x: float,
        target_y: float,
    ) -> bool:
        """Line-of-sight check using DDA raycast."""
        result = raycast_hit(world_map, self.x, self.y, target_x, target_y)
        if result is None:
            return True  # no wall hit = clear LOS
        # Hit something — check if it's at or past the target
        hit_dist = result["distance"]
        target_dist = math.hypot(target_x - self.x, target_y - self.y)
        return hit_dist >= target_dist - 0.1

    def in_view_cone(self, target_x: float, target_y: float) -> bool:
        """True if the target is inside this enemy's vision cone.

        Enemies already engaged (CHASE/ATTACK/ALERT/SEARCH) see 360 degrees;
        PATROL/IDLE enemies only see within AI_VISION_CONE_DEG of `angle`.
        """
        if self.state in (AIState.CHASE, AIState.ATTACK, AIState.ALERT, AIState.SEARCH):
            return True
        dx, dy = target_x - self.x, target_y - self.y
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            return True
        diff = (math.atan2(dy, dx) - self.angle + math.pi) % math.tau - math.pi
        return abs(diff) <= math.radians(float(config.AI_VISION_CONE_DEG)) * 0.5

    def hear(self, noise: NoiseEvent) -> float | None:
        """React to a noise. Returns distance to noise or None if too far."""
        dist = math.hypot(noise.x - self.x, noise.y - self.y)
        if dist <= self.hearing_range and dist <= noise.radius:
            return dist
        return None

    def _check_noises(self, noises: list[NoiseEvent]) -> tuple[float, float] | None:
        """Return closest noise position heard, or None."""
        closest: tuple[float, float] | None = None
        closest_dist = float("inf")
        for noise in noises:
            dist = self.hear(noise)
            if dist is not None and dist < closest_dist:
                closest_dist = dist
                closest = (noise.x, noise.y)
        return closest

    # ── state machine ──────────────────────────────────────

    def _update_state(
        self,
        dist: float,
        can_see: bool,
        heard_noise: tuple[float, float] | None,
        sight_radius: float | None = None,
    ) -> None:
        """Evaluate/set AI state based on current inputs."""
        can_react = self._flinch_timer <= 0
        if sight_radius is None:
            sight_radius = self.alert_radius

        # Can see player in range
        if can_see and dist <= sight_radius:
            if dist <= self.attack_range and self._attack_cooldown <= 0:
                self.state = AIState.ATTACK
            else:
                self.state = AIState.CHASE
            return

        # Heard noise
        if heard_noise and can_react:
            self.state = AIState.ALERT
            self._alert_target = heard_noise
            self._alert_timer = float(config.AI_ALERT_FADE)
            return

        # Investigating a noise: keep going until the timer expires or we arrive
        if self.state == AIState.ALERT:
            tx, ty = self._alert_target
            arrived = math.hypot(tx - self.x, ty - self.y) < 0.5
            if self._alert_timer > 0 and not arrived:
                return
            if self._last_known_player is None:
                self._last_known_player = (tx, ty)
            self.state = AIState.SEARCH
            self._search_timer = float(config.AI_SEARCH_TIME)
            return

        # Was chasing and lost player
        if self.state in (AIState.CHASE, AIState.ATTACK):
            if self._last_known_player:
                self.state = AIState.SEARCH
                self._search_timer = float(config.AI_SEARCH_TIME)
            else:
                self.state = AIState.PATROL
                self._pick_nearest_patrol()
            return

        # Searching timer
        if self.state == AIState.SEARCH and self._search_timer <= 0:
            self.state = AIState.PATROL
            self._pick_nearest_patrol()
            return

        # Enemies with authored waypoints begin patrolling immediately.
        if self.state == AIState.IDLE and self.patrol_waypoints:
            self.state = AIState.PATROL
            return

        # Default: patrol
        if self.state not in (AIState.PATROL, AIState.IDLE, AIState.SEARCH):
            self.state = AIState.PATROL

    # ── movement ───────────────────────────────────────────

    def _move_toward(
        self,
        dt: float,
        tx: float,
        ty: float,
        world_map: Sequence[Sequence[int]],
        speed_override: float | None = None,
    ) -> None:
        """Move toward target position with collision."""
        angle = math.atan2(ty - self.y, tx - self.x)
        if speed_override is not None:
            speed = speed_override
        elif self.state == AIState.PATROL:
            speed = self.patrol_speed
        else:
            speed = self.move_speed

        dx = math.cos(angle) * speed * dt
        dy = math.sin(angle) * speed * dt
        self.angle = angle  # keep facing in sync with movement (vision cone)

        self.x, self.y = resolve_movement(
            world_map, self.x, self.y,
            self.x + dx, self.y + dy,
            float(config.ENEMY_RADIUS),
        )

    def _navigate(
        self,
        dt: float,
        tx: float,
        ty: float,
        world_map: Sequence[Sequence[int]],
        speed_override: float | None = None,
    ) -> None:
        """Move toward (tx, ty) along an A* path, repathing on a timer or goal change."""
        goal = (int(tx), int(ty))
        if (int(self.x), int(self.y)) == goal:
            self._path = []
            self._path_goal = goal
            self._move_toward(dt, tx, ty, world_map, speed_override)
            return
        if self._path_timer <= 0 or goal != self._path_goal:
            path = find_path(world_map, (self.x, self.y), (tx, ty))
            # Unreachable / over budget: fall back to steering straight.
            self._path = path if path is not None else [(tx, ty)]
            self._path_goal = goal
            self._path_timer = float(config.AI_REPATH_INTERVAL)
        reached = float(config.AI_WAYPOINT_REACHED)
        while len(self._path) > 1 and math.hypot(
            self._path[0][0] - self.x, self._path[0][1] - self.y
        ) < reached:
            self._path.pop(0)
        nx, ny = self._path[0] if self._path else (tx, ty)
        self._move_toward(dt, nx, ny, world_map, speed_override)

    def _patrol(self, dt: float, world_map: Sequence[Sequence[int]]) -> None:
        """Follow patrol waypoints."""
        if not self.patrol_waypoints:
            return
        target = self.patrol_waypoints[self._patrol_idx]
        dist = math.hypot(target[0] - self.x, target[1] - self.y)
        if dist < 0.3:
            self._patrol_idx = (self._patrol_idx + 1) % len(self.patrol_waypoints)
            self._idle_timer = random.uniform(1.0, 3.0)
        elif self._idle_timer > 0:
            return
        else:
            self._navigate(dt, target[0], target[1], world_map)
            self.angle = math.atan2(target[1] - self.y, target[0] - self.x)

    def _pick_nearest_patrol(self) -> None:
        if not self.patrol_waypoints:
            return
        best = 0
        best_dist = float("inf")
        for i, wp in enumerate(self.patrol_waypoints):
            d = math.hypot(wp[0] - self.x, wp[1] - self.y)
            if d < best_dist:
                best_dist = d
                best = i
        self._patrol_idx = best

    # ── combat ─────────────────────────────────────────────

    def _execute_attack(
        self,
        dt: float,
        world_map: Sequence[Sequence[int]],
        player_x: float,
        player_y: float,
    ) -> str | None:
        """Execute attack based on enemy type. Returns event string or None."""
        if self.etype == EnemyType.DRONE:
            # Charge burst
            dx = player_x - self.x
            dy = player_y - self.y
            dist = math.hypot(dx, dy) or 1.0
            self.x, self.y = resolve_movement(
                world_map,
                self.x,
                self.y,
                self.x + (dx / dist) * self.move_speed * dt,
                self.y + (dy / dist) * self.move_speed * dt,
                float(config.ENEMY_RADIUS),
            )
            self._attack_cooldown = 0.8
            return "drone_charge"
        elif self.etype == EnemyType.GUARD:
            if self.fire_cooldown <= 0:
                self.fire_cooldown = 1.0 / config.GUARD_FIRE_RATE
                # Use GUARD_ACCURACY to determine hit/miss
                return "fired"
            return None
        elif self.etype == EnemyType.HEAVY:
            # Point-blank slam. The charge/roar telegraph is handled in CHASE.
            self._charge_timer = 0.0
            self._roar_timer = 0.0
            self._attack_cooldown = 1.5
            return "heavy_melee"
        return None

    def take_damage(self, amount: float) -> bool:
        """Apply damage. Returns True if enemy died."""
        if not self.is_alive:
            return False
        self.health -= amount
        self._flinch_timer = float(config.ENEMY_FLINCH_TIME)
        if self.health <= 0:
            self.health = 0
            self.state = AIState.DYING
            self.death_timer = float(config.ENEMY_DEATH_TIME)
            self._path = []
            self._roar_timer = 0.0
            self._charge_timer = 0.0
            return True
        return False

    @property
    def is_alive(self) -> bool:
        return self.state not in (AIState.DEAD, AIState.DYING)

    def get_damage_to_player(self, player_x: float, player_y: float) -> float:
        """Calculate damage to deal to player based on enemy type and accuracy."""
        if self.etype == EnemyType.GUARD:
            return self.attack_damage if random.random() < float(config.GUARD_ACCURACY) else 0.0
        elif self.etype == EnemyType.DRONE:
            dist = math.hypot(self.x - player_x, self.y - player_y)
            return self.attack_damage if dist < self.attack_range else 0.0
        elif self.etype == EnemyType.HEAVY:
            dist = math.hypot(self.x - player_x, self.y - player_y)
            return self.attack_damage if dist < self.attack_range else 0.0
        return 0.0

    def to_sprite(self, view_x: float, view_y: float, view_angle: float) -> Sprite:
        """Create a Sprite for rendering this enemy."""
        # Cap fog on enemies so a hostile that can engage you never fades to
        # invisibility inside the level's short fog distance.
        tex = f"enemy_{self.sprite_kind}"
        base_scale = 0.5 if self.etype == EnemyType.DRONE else (
            1.15 if self.etype == EnemyType.HEAVY else 0.9)
        if self.state == AIState.DEAD:
            # Corpse: last death frame, on the floor, smaller. Static frame.
            return Sprite(
                kind=self.sprite_kind, x=self.x, y=self.y,
                scale=base_scale * float(config.ENEMY_CORPSE_SCALE), grounded=True,
                tex_name=tex, anim_row=3, frame=-1, fog_cap=0.35,
            )
        if self.state == AIState.DYING:
            total = max(float(config.ENEMY_DEATH_TIME), 1e-6)
            progress = 1.0 - max(0.0, self.death_timer) / total
            return Sprite(
                kind=self.sprite_kind, x=self.x, y=self.y,
                scale=base_scale, grounded=True,
                tex_name=tex, anim_row=3, frame=min(7, int(progress * 8)),
                fog_cap=0.35,
            )
        if self._flinch_timer > 0:
            row = 2
        elif self.state == AIState.ATTACK or self._roar_timer > 0:
            row = 1
        else:
            row = 0
        if self.etype == EnemyType.DRONE:
            # Drones hover as small orbs at roughly torso height.
            return Sprite(
                kind=self.sprite_kind, x=self.x, y=self.y,
                scale=0.5, v_offset=0.4, grounded=False,
                tex_name=tex, anim_speed=8.0,
                fog_cap=0.35, anim_row=row,
            )
        return Sprite(
            kind=self.sprite_kind, x=self.x, y=self.y,
            scale=base_scale, grounded=True,
            tex_name=tex, anim_speed=6.0,
            fog_cap=0.35, anim_row=row,
        )


# ── EnemyManager ───────────────────────────────────────────

_CALM_STATES = (AIState.PATROL, AIState.IDLE)
_ENGAGED_STATES = (AIState.ALERT, AIState.CHASE, AIState.ATTACK)

class EnemyManager:
    """Manages all enemies in a level."""

    def __init__(self, enemies: list[Enemy] | None = None) -> None:
        self._enemies: list[Enemy] = enemies if enemies is not None else []
        self._noises: list[NoiseEvent] = []
        self._pending_noises: list[NoiseEvent] = []
        self._events: list[dict] = []       # non-damage events for drain_events()

    @property
    def alive_enemies(self) -> list[Enemy]:
        return [e for e in self._enemies if e.is_alive]

    def drain_events(self) -> list[dict]:
        """Return and clear queued non-damage events since the last call."""
        out, self._events = self._events, []
        return out

    def _emit(self, etype: str, enemy: Enemy, **extra) -> None:
        evt = {"type": etype, "kind": enemy.sprite_kind, "x": enemy.x, "y": enemy.y}
        evt.update(extra)
        self._events.append(evt)

    @property
    def all_enemies(self) -> list[Enemy]:
        return self._enemies

    @property
    def enemy_count(self) -> int:
        return len(self.alive_enemies)

    def add_enemy(self, enemy: Enemy) -> None:
        self._enemies.append(enemy)

    def add_noise(self, x: float, y: float, radius: float) -> None:
        """Register a noise event (e.g. gunshot) that enemies can hear."""
        self._pending_noises.append(NoiseEvent(x=x, y=y, radius=radius))

    def trigger_alarm_all(self, player_x: float | None = None, player_y: float | None = None) -> None:
        """Alert all enemies, optionally giving them the player's last position."""
        for enemy in self._enemies:
            if enemy.is_alive:
                if enemy.state in _CALM_STATES:
                    self._emit("alerted", enemy)
                enemy.state = AIState.ALERT
                enemy._alert_timer = float(config.AI_ALERT_FADE)
                if player_x is not None and player_y is not None:
                    enemy._alert_target = (player_x, player_y)
                    enemy._last_known_player = (player_x, player_y)

    def get_sprites(self) -> list[Sprite]:
        """Get all enemy sprites for rendering."""
        return [e.to_sprite(0, 0, 0) for e in self._enemies]

    def update(
        self,
        dt: float,
        world_map: Sequence[Sequence[int]],
        player_x: float,
        player_y: float,
        player_crouching: bool = False,
    ) -> list[dict]:
        """Update all enemies. Returns list of damage events: [{"damage": float, "source": str}]."""
        # Swap noise buffers
        self._noises = self._pending_noises
        self._pending_noises = []

        damage_events: list[dict] = []

        for enemy in self._enemies:
            if enemy.state == AIState.DEAD:
                continue
            prev = enemy.state

            events = enemy.update(
                dt, world_map, player_x, player_y, self._noises, player_crouching,
            )

            if prev in _CALM_STATES and enemy.state in _ENGAGED_STATES:
                self._emit("alerted", enemy)

            for evt in events:
                if evt in ("fired", "drone_charge", "heavy_melee"):
                    dmg = enemy.get_damage_to_player(player_x, player_y)
                    if evt == "fired":
                        self._emit("fired", enemy, hit=dmg > 0)
                    if dmg > 0:
                        damage_events.append({
                            "damage": dmg,
                            "source": enemy.sprite_kind,
                            "x": enemy.x,
                            "y": enemy.y,
                        })
                elif evt == "roared":
                    self._emit("roared", enemy)
                    # Alert all enemies in range
                    self.add_noise(enemy.x, enemy.y, float(config.HEAVY_HEARING_RANGE))
                elif evt == "charge":
                    self._emit("charge", enemy)

        self._separate(world_map, player_x, player_y)
        return damage_events

    def _separate(
        self, world_map: Sequence[Sequence[int]], player_x: float, player_y: float,
    ) -> None:
        """Push living enemies apart and out of the player's body (wall-resolved)."""
        living = [e for e in self._enemies if e.is_alive]
        radius = float(config.ENEMY_RADIUS)
        sep = float(config.ENEMY_SEPARATION)
        sep2 = sep * sep
        n = len(living)
        for i in range(n):
            a = living[i]
            for j in range(i + 1, n):
                b = living[j]
                dx, dy = b.x - a.x, b.y - a.y
                d2 = dx * dx + dy * dy
                if d2 >= sep2:
                    continue
                d = math.sqrt(d2)
                if d < 1e-6:
                    dx, dy, d = 1.0, 0.0, 1.0  # deterministic split
                    push = sep * 0.5
                else:
                    push = (sep - d) * 0.5
                ux, uy = dx / d, dy / d
                a.x, a.y = resolve_movement(world_map, a.x, a.y, a.x - ux * push, a.y - uy * push, radius)
                b.x, b.y = resolve_movement(world_map, b.x, b.y, b.x + ux * push, b.y + uy * push, radius)
        min_d = float(config.ENEMY_PLAYER_MIN_DIST)
        for e in living:
            dx, dy = e.x - player_x, e.y - player_y
            d = math.hypot(dx, dy)
            if d >= min_d:
                continue
            if d < 1e-6:
                dx, dy, d = -math.cos(e.angle), -math.sin(e.angle), 1.0
            k = min_d / d
            e.x, e.y = resolve_movement(
                world_map, e.x, e.y, player_x + dx * k, player_y + dy * k, radius,
            )

    def hit_enemy(
        self,
        hit_x: float,
        hit_y: float,
        damage: float,
        max_range: float = 1.0,
        target_id: int | None = None,
    ) -> tuple[bool, str]:
        """Check if a hitscan hit location damages an enemy. Returns (killed, enemy_type)."""
        for enemy in self._enemies:
            if not enemy.is_alive:
                continue
            if target_id is not None and id(enemy) != target_id:
                continue
            dist = math.hypot(enemy.x - hit_x, enemy.y - hit_y)
            if target_id is not None or dist < max_range:
                killed = enemy.take_damage(damage)
                if killed:
                    self._emit("died", enemy)
                    if random.random() < enemy.drop_chance_ammo:
                        self._emit("drop", enemy, item="ammo")
                    if random.random() < enemy.drop_chance_health:
                        self._emit("drop", enemy, item="health")
                else:
                    self._emit("hurt", enemy)
                return (killed, enemy.sprite_kind)
        return (False, "")


# ── Factory ─────────────────────────────────────────────────

def create_level1_enemies() -> list[Enemy]:
    """Create enemy placement for the vertical-slice level."""
    enemies: list[Enemy] = []

    # Section 2 — Reception lobby: 1 drone
    enemies.append(Enemy(
        etype=EnemyType.DRONE,
        x=14.5, y=8.5,
        patrol_waypoints=[(14.5, 8.5), (14.5, 14.5), (18.5, 14.5), (18.5, 8.5)],
    ))

    # Section 3 — Power substation: 2 drones, 1 guard
    enemies.append(Enemy(
        etype=EnemyType.DRONE,
        x=24.5, y=6.5,
        patrol_waypoints=[(24.5, 6.5), (28.5, 6.5), (28.5, 10.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.DRONE,
        x=22.5, y=10.5,
        patrol_waypoints=[(22.5, 10.5), (26.5, 12.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.GUARD,
        x=26.5, y=9.5,
        patrol_waypoints=[(26.5, 9.5), (30.5, 9.5), (30.5, 13.5), (26.5, 13.5)],
    ))

    # Section 4 — Research wing: 2 guards, 1 heavy
    enemies.append(Enemy(
        etype=EnemyType.GUARD,
        x=36.5, y=8.5,
        patrol_waypoints=[(36.5, 8.5), (40.5, 8.5), (40.5, 12.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.GUARD,
        x=38.5, y=14.5,
        patrol_waypoints=[(38.5, 14.5), (42.5, 14.5), (42.5, 18.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.HEAVY,
        x=40.5, y=11.5,
        patrol_waypoints=[(40.5, 11.5), (44.5, 11.5), (44.5, 15.5)],
    ))

    # Section 5 — Signal source: 1 heavy, 2 drones (boss)
    enemies.append(Enemy(
        etype=EnemyType.HEAVY,
        x=52.5, y=10.5,
        patrol_waypoints=[(52.5, 10.5), (56.5, 10.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.DRONE,
        x=50.5, y=8.5,
        patrol_waypoints=[(50.5, 8.5), (54.5, 8.5)],
    ))
    enemies.append(Enemy(
        etype=EnemyType.DRONE,
        x=50.5, y=12.5,
        patrol_waypoints=[(50.5, 12.5), (54.5, 12.5)],
    ))

    return enemies
