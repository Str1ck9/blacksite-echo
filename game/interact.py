"""
Interaction & Puzzle System for BLACKSITE: ECHO

Defines interactable objects (Terminal, Door, Keycard, HealthStation, Vent,
AlarmPanel) and the InteractableManager that coordinates them.

Public interface:
    InteractableType, DoorState — enums
    Terminal, Door, Keycard, HealthStation, Vent, AlarmPanel — interactable classes
    TerminalScreen — renders terminal overlay data for the HUD
    InteractableManager — holds all objects, handles proximity/interaction dispatch
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field
from collections.abc import Sequence
from typing import Any, Callable

import config
from game.physics import check_collision, raycast_hit


# ── Enums ────────────────────────────────────────────────

class InteractableType(enum.Enum):
    TERMINAL = "terminal"
    DOOR = "door"
    KEYCARD = "keycard"
    WEAPON_PICKUP = "weapon_pickup"
    HEALTH_STATION = "health_station"
    VENT = "vent"
    ALARM_PANEL = "alarm_panel"
    AMMO_PICKUP = "ammo_pickup"
    HEALTH_PICKUP = "health_pickup"


class DoorState(enum.Enum):
    OPEN = "open"
    CLOSED = "closed"
    LOCKED = "locked"


# ── Terminal Screen (renders text data for HUD) ─────────

@dataclass
class TerminalPage:
    """A single terminal page: lines of text + optional choices."""
    lines: list[str] = field(default_factory=list)
    choices: dict[str, str] = field(default_factory=dict)
    # choices: {"1": "Description of choice 1", "2": "..."}
    correct_choice: str | None = None
    # When set, only this choice key is accepted; None accepts any choice.


@dataclass
class TerminalScreen:
    """Holds the data the HUD/renderer needs to draw a terminal overlay.

    Call .update(dt) each frame while the terminal is open.
    """
    pages: list[TerminalPage] = field(default_factory=list)
    current_page_index: int = 0
    char_progress: float = 0.0          # number of revealed characters
    char_speed: float = config.TERMINAL_TEXT_SPEED
    revealed_text: str = ""
    is_open: bool = False
    _last_char_time: float = 0.0

    def open_terminal(
        self,
        pages: list[TerminalPage],
        char_speed: float | None = None,
    ) -> None:
        """Open the terminal overlay with *pages* of content."""
        self.pages = pages
        self.current_page_index = 0
        self.char_progress = 0.0
        self.char_speed = char_speed if char_speed is not None else config.TERMINAL_TEXT_SPEED
        self.revealed_text = ""
        self._last_char_time = 0.0
        self.is_open = True

    def close_terminal(self) -> None:
        """Close the terminal overlay."""
        self.is_open = False
        self.pages = []
        self.revealed_text = ""

    def update(self, dt: float) -> None:
        """Advance the character-by-character text reveal on the current page."""
        if not self.is_open or not self.pages:
            return
        if self.current_page_index >= len(self.pages):
            return

        page = self.pages[self.current_page_index]
        full_text = self._build_full_text(page)

        if self.char_progress < len(full_text):
            self.char_progress += dt / self.char_speed
            if self.char_progress > len(full_text):
                self.char_progress = float(len(full_text))
            self.revealed_text = full_text[:int(self.char_progress)]

    def next_page(self) -> None:
        """Advance to the next page (press SPACE)."""
        if not self.is_open or not self.pages:
            return
        if self.current_page_index < len(self.pages) - 1:
            self.current_page_index += 1
            self.char_progress = 0.0
            self.revealed_text = ""
        # On last page, SPACE closes the terminal
        else:
            self.close_terminal()

    def make_choice(self, key: str) -> str | None:
        """Process a menu choice (press 1-4). Returns the choice key or None."""
        if not self.is_open or not self.pages:
            return None
        page = self.pages[self.current_page_index]
        if key in page.choices:
            return page.choices[key]
        return None

    def choice_is_correct(self, key: str) -> bool:
        """True if *key* satisfies the current page's puzzle (or it has none)."""
        page = self.current_page
        if page is None or page.correct_choice is None:
            return True
        return key == page.correct_choice

    @property
    def requires_choice(self) -> bool:
        """True when the current page has choices and SPACE/ENTER must not skip them."""
        page = self.current_page
        return page is not None and bool(page.choices)

    @property
    def current_page(self) -> TerminalPage | None:
        if not self.is_open or not self.pages:
            return None
        if self.current_page_index >= len(self.pages):
            return None
        return self.pages[self.current_page_index]

    @property
    def text_fully_revealed(self) -> bool:
        """True when the current page's text has finished printing."""
        if not self.is_open or not self.pages:
            return True
        page = self.pages[self.current_page_index]
        full_text = self._build_full_text(page)
        return self.char_progress >= len(full_text)

    @property
    def full_text(self) -> str:
        """Complete text of the current page (``revealed_text`` is a prefix)."""
        page = self.current_page
        return "" if page is None else self._build_full_text(page)

    def _build_full_text(self, page: TerminalPage) -> str:
        """Combine lines and choice labels into a single string."""
        parts = list(page.lines)
        if page.choices:
            parts.append("")  # blank line before choices
            for key, desc in page.choices.items():
                parts.append(f"[{key}] {desc}")
        return "\n".join(parts)


# ── Interactable Base ───────────────────────────────────

@dataclass
class Interactable:
    """Base interactable with common fields.

    Subclasses set ``self._type`` in their own __post_init__.
    """
    x: float
    y: float
    width: float = 1.0
    height: float = 1.0
    save_id: str = ""             # assigned by InteractableManager.add_object

    def __post_init__(self) -> None:
        self._type: InteractableType | None = None

    @property
    def type(self) -> InteractableType:
        assert self._type is not None, f"{type(self).__name__} must set self._type in __post_init__"
        return self._type

    def get_interact_prompt(self) -> str:
        """Return a short prompt line for the HUD (e.g. '[E] Use Terminal')."""
        return ""


TERMINAL_PROMPTS: dict[str, str] = {}


# ── Terminal ─────────────────────────────────────────────

@dataclass
class Terminal(Interactable):
    """A wall/desk terminal the player can use.

    Pages are displayed character-by-character with CRT green-on-black.
    Includes simple option choices.
    """
    pages: list[TerminalPage] = field(default_factory=list)
    term_screen: TerminalScreen = field(default_factory=TerminalScreen)
    script: str = ""
    completed: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.TERMINAL
        if not self.term_screen:
            self.term_screen = TerminalScreen()

    def get_interact_prompt(self) -> str:
        return "[E] Use Terminal"

    def interact(self) -> TerminalScreen:
        """Open this terminal and return its screen data for the HUD."""
        self.term_screen.open_terminal(self.pages)
        return self.term_screen


# ── Door ─────────────────────────────────────────────────

@dataclass
class Door(Interactable):
    """A door in the level map.

    States: OPEN, CLOSED, LOCKED.
    Orientation affects which wall index the door controls.
    """
    orientation: str = "vertical"          # "vertical" or "horizontal"
    state: DoorState = DoorState.CLOSED
    required_keycard: str | None = None    # e.g. "keycard_blue"
    linked_terminal: Terminal | None = None  # terminal that unlocks this door
    # Optional extra unlock predicate (e.g. "all fragments collected").
    unlock_condition: Callable[[], bool] | None = None
    locked_message: str = "DOOR LOCKED — requires access"
    auto_close_delay: float = 5.0
    _opened_elapsed: float = 0.0
    closed_cell_value: int = 99
    _id: str = ""                          # unique identifier for map tracking

    def __post_init__(self) -> None:
        self._type = InteractableType.DOOR

    def get_interact_prompt(self) -> str:
        if self.state == DoorState.LOCKED:
            return "[E] Door (LOCKED)"
        if self.state == DoorState.CLOSED:
            return "[E] Open Door"
        return "[E] Close Door"

    def interact(self, player: Any, world_map: list[list[int]]) -> str | None:
        """Toggle door open/closed, or attempt unlock.

        Returns a message string for the HUD, or None.
        """
        if self.state == DoorState.LOCKED:
            # Try keycard
            if self.required_keycard and player.has_item(self.required_keycard):
                self.state = DoorState.OPEN
                self._opened_elapsed = 0.0
                self._update_map(world_map, remove=True)
                player.remove_item(self.required_keycard)
                return f"DOOR UNLOCKED — {self.required_keycard} used"
            # Try linked terminal unlock
            if self.linked_terminal and self.linked_terminal.completed:
                # Terminal has been cleared / used — door unlocked
                self.state = DoorState.OPEN
                self._opened_elapsed = 0.0
                self._update_map(world_map, remove=True)
                return "DOOR UNLOCKED — Terminal override"
            if self.unlock_condition is not None and self.unlock_condition():
                self.state = DoorState.OPEN
                self._opened_elapsed = 0.0
                self._update_map(world_map, remove=True)
                return "DOOR UNLOCKED"
            return self.locked_message

        if self.state == DoorState.OPEN:
            if self._occupied_by([(player.x, player.y)]):
                return "DOOR BLOCKED"
            self.state = DoorState.CLOSED
            self._update_map(world_map, remove=False)
            return "DOOR CLOSED"

        # CLOSED -> OPEN
        self.state = DoorState.OPEN
        self._opened_elapsed = 0.0
        self._update_map(world_map, remove=True)
        return "DOOR OPENED"

    def _occupied_by(self, occupants: Sequence[tuple[float, float]]) -> bool:
        """True if any occupant circle (PLAYER_RADIUS) overlaps this door's cell."""
        min_x, min_y = float(int(self.x)), float(int(self.y))
        radius_sq = config.PLAYER_RADIUS * config.PLAYER_RADIUS
        for ox, oy in occupants:
            nearest_x = min(max(ox, min_x), min_x + 1.0)
            nearest_y = min(max(oy, min_y), min_y + 1.0)
            if (ox - nearest_x) ** 2 + (oy - nearest_y) ** 2 < radius_sq:
                return True
        return False

    def update(
        self,
        dt: float,
        world_map: list[list[int]],
        occupants: Sequence[tuple[float, float]] | None = None,
    ) -> None:
        """Auto-close the door after the delay unless someone is standing in it."""
        if self.state == DoorState.OPEN and self.auto_close_delay > 0:
            self._opened_elapsed += max(0.0, dt)
            if self._opened_elapsed >= self.auto_close_delay:
                if occupants and self._occupied_by(occupants):
                    self._opened_elapsed = 0.0
                    return
                self.state = DoorState.CLOSED
                self._update_map(world_map, remove=False)

    def _update_map(self, world_map: list[list[int]], remove: bool) -> None:
        """Add or remove the door cell from the world map.

        For a vertical door the cell is at (x, y) with door wall value 99.
        For a horizontal door, same position but we use a different index
        convention. The map value 0 = empty, non-zero = wall.
        """
        cell_x = int(self.x)
        cell_y = int(self.y)
        if cell_y < 0 or cell_y >= len(world_map):
            return
        if cell_x < 0 or cell_x >= len(world_map[0]):
            return

        if remove:
            # Remove door by setting cell to 0 (passable)
            world_map[cell_y][cell_x] = 0
        else:
            # Restore the material that occupied the authored door cell.
            world_map[cell_y][cell_x] = self.closed_cell_value


# ── Keycard ──────────────────────────────────────────────

@dataclass
class Keycard(Interactable):
    """A pickup keycard item.

    Player walks over it to pick up; gets added to player inventory.
    """
    color: str = "blue"  # "red", "blue", "yellow"
    collected: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.KEYCARD

    def get_interact_prompt(self) -> str:
        return ""  # auto-collected on contact

    def interact(self, player: Any) -> str | None:
        """Pick up the keycard and add to player inventory.

        Returns a message for the HUD.
        """
        if self.collected:
            return None
        item_id = f"keycard_{self.color.lower()}"
        player.add_item(item_id)
        self.collected = True
        return f"{self.color.upper()} KEYCARD acquired"


@dataclass
class WeaponPickup(Interactable):
    """A weapon unlock pickup placed in the level."""
    weapon_id: str = "pistol"
    collected: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.WEAPON_PICKUP

    def get_interact_prompt(self) -> str:
        return ""  # auto-collected on contact

    def interact(self, player: Any) -> str | None:
        if self.collected:
            return None
        self.collected = True
        return f"{self.weapon_id.upper()} acquired"


@dataclass
class AmmoPickup(Interactable):
    """A reserve-ammo pickup for one weapon or the current weapon."""
    weapon_slot: int | None = None
    rounds: int = 30
    collected: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.AMMO_PICKUP

    def get_interact_prompt(self) -> str:
        return ""  # auto-collected on contact

    def interact(self, player: Any) -> str | None:
        """No-op: the caller applies the ammo, then sets ``collected`` itself."""
        return None


@dataclass
class HealthPickup(Interactable):
    """A medkit dropped by an enemy; auto-collected on contact.

    Only collected while the player is below max health, so walking over it
    at full health leaves it on the floor for later.

    Dropped pickups are runtime-only: they are not written to save files and
    do not survive a save/load round trip.
    """
    amount: float = 25.0
    collected: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.HEALTH_PICKUP

    def get_interact_prompt(self) -> str:
        return ""  # auto-collected on contact

    def collect(self, player: Any) -> float:
        """Heal *player* if hurt. Returns the health actually restored."""
        if self.collected or player.health >= player.max_health:
            return 0.0
        before = player.health
        player.heal(self.amount)
        self.collected = True
        return float(player.health - before)


@dataclass
class SecurityCamera:
    """A directional camera sensor that can raise the level alarm."""
    x: float
    y: float
    angle: float = 0.0
    range: float = 12.0
    fov_deg: float = 70.0
    disabled: bool = False
    detection: float = 0.0              # 0..1; alarm is raised at 1.0
    detect_time_crouched: float = 1.5   # seconds of continuous sight to alarm
    detect_time_standing: float = 0.8
    decay_time: float = 1.0             # seconds to fully decay when unseen

    def update(self, dt: float, player: Any, world_map: list[list[int]]) -> bool:
        """Advance the detection ramp. Returns True when fully detected."""
        if self.disabled:
            self.detection = 0.0
            return False
        dt = max(0.0, dt)
        if self.detects(player, world_map):
            crouched = bool(getattr(player, "crouching", False))
            total = self.detect_time_crouched if crouched else self.detect_time_standing
            self.detection = min(1.0, self.detection + dt / max(total, 1e-6))
        else:
            self.detection = max(0.0, self.detection - dt / max(self.decay_time, 1e-6))
        return self.detection >= 1.0

    def detects(self, player: Any, world_map: list[list[int]]) -> bool:
        if self.disabled:
            return False
        dx = player.x - self.x
        dy = player.y - self.y
        distance = math.hypot(dx, dy)
        if distance > self.range or distance < 1e-6:
            return False
        facing = (math.cos(self.angle), math.sin(self.angle))
        dot = (facing[0] * dx + facing[1] * dy) / distance
        if dot < math.cos(math.radians(self.fov_deg * 0.5)):
            return False
        hit = raycast_hit(world_map, self.x, self.y, player.x, player.y)
        return hit is None or hit["distance"] >= distance - 0.1


# ── HealthStation ────────────────────────────────────────

@dataclass
class HealthStation(Interactable):
    """Wall-mounted health station.

    Restores player to full health on E-press. One-time use per station.
    """
    used: bool = False
    heal_amount: float = float(config.PLAYER_MAX_HEALTH)

    def __post_init__(self) -> None:
        self._type = InteractableType.HEALTH_STATION

    def get_interact_prompt(self) -> str:
        if self.used:
            return "[E] Health Station (EMPTY)"
        return "[E] Use Health Station"

    def interact(self, player: Any) -> str | None:
        """Heal the player. Returns a message for the HUD."""
        if self.used:
            return "HEALTH STATION — empty"
        if player.health >= player.max_health:
            return "HEALTH FULL"
        player.heal(self.heal_amount)
        self.used = True
        return "HEALTH STATION — fully restored"


# ── Vent ─────────────────────────────────────────────────

@dataclass
class Vent(Interactable):
    """Ventilation duct entrance/exit.

    Only usable while crouching. Teleports player between entrance/exit.
    """
    exit_x: float = 0.0
    exit_y: float = 0.0
    linked_vent: Vent | None = None  # alternative to exit coordinates

    def __post_init__(self) -> None:
        self._type = InteractableType.VENT

    def get_interact_prompt(self) -> str:
        if self.linked_vent or (self.exit_x != 0.0 or self.exit_y != 0.0):
            return "[E] Enter Vent (crouch required)"
        return ""

    def interact(self, player: Any, world_map: list[list[int]] | None = None) -> str | None:
        """Teleport player to the linked vent exit.

        Player must be crouching. Returns a message for HUD or None if rejected.
        """
        if not player.crouching:
            return "VENT — must be crouching"

        # Determine target position
        if self.linked_vent:
            target_x = self.linked_vent.x
            target_y = self.linked_vent.y
        else:
            target_x = self.exit_x
            target_y = self.exit_y

        # Never drop the player inside geometry.
        if world_map is not None and check_collision(
            world_map, target_x, target_y, float(config.PLAYER_RADIUS)
        ):
            return "VENT — exit blocked"

        player.x = target_x
        player.y = target_y
        return f"VENT — moved to ({target_x:.1f}, {target_y:.1f})"


# ── Alarm Panel ──────────────────────────────────────────

@dataclass
class AlarmPanel(Interactable):
    """Wall-mounted alarm control panel.

    When alarm is active, all enemies in the level are alerted.
    Security cameras can trigger the alarm. Player can disable it.
    """
    alarm_active: bool = False
    disabled: bool = False

    def __post_init__(self) -> None:
        self._type = InteractableType.ALARM_PANEL

    def get_interact_prompt(self) -> str:
        if self.disabled:
            return "[E] Alarm Panel (DISABLED)"
        if self.alarm_active:
            return "[E] Disable Alarm"
        return "[E] Alarm Panel (idle)"

    def interact(self) -> str | None:
        """Disable the alarm. Returns a message for the HUD."""
        if self.disabled:
            return "ALARM PANEL — already disabled"
        self.alarm_active = False
        self.disabled = True
        return "ALARM DISABLED"


# ── Interaction Manager ──────────────────────────────────

class InteractableManager:
    """Manages all interactable objects in the current level.

    Handles proximity checks, facing direction checks, and dispatches
    interactions.
    """

    def __init__(self) -> None:
        self.objects: list[Interactable] = []
        self._doors: dict[str, Door] = {}          # id -> Door
        self._terminals: dict[str, Terminal] = {}   # id -> Terminal
        self._vents: list[Vent] = []
        self._alarm_panels: list[AlarmPanel] = []
        self._cameras: list[SecurityCamera] = []

    def add_object(self, obj: Interactable, obj_id: str | None = None) -> None:
        """Register an interactable object.

        For Doors and Terminals, *obj_id* is used for lookup.
        """
        self.objects.append(obj)
        obj.save_id = obj_id or f"{obj.type.value}_{len(self.objects) - 1}"

        if isinstance(obj, Door):
            key = obj_id or f"door_{len(self._doors)}"
            obj._id = key
            self._doors[key] = obj
        elif isinstance(obj, Terminal):
            key = obj_id or f"terminal_{len(self._terminals)}"
            self._terminals[key] = obj
        elif isinstance(obj, Vent):
            self._vents.append(obj)
        elif isinstance(obj, AlarmPanel):
            self._alarm_panels.append(obj)

    @property
    def cameras(self) -> list[SecurityCamera]:
        """Security cameras in the level (read-only view for rendering)."""
        return self._cameras

    def add_camera(self, camera: SecurityCamera) -> None:
        self._cameras.append(camera)

    def link_vents(self, vent_a: Vent, vent_b: Vent) -> None:
        """Link two vents as entrance/exit pair."""
        vent_a.linked_vent = vent_b
        vent_b.linked_vent = vent_a

    def alarm_position(self) -> tuple[float, float] | None:
        """World position of the first alarm panel, or None if the level has none."""
        if self._alarm_panels:
            panel = self._alarm_panels[0]
            return (panel.x, panel.y)
        return None

    def get_door(self, door_id: str) -> Door | None:
        return self._doors.get(door_id)

    def get_terminal(self, terminal_id: str) -> Terminal | None:
        return self._terminals.get(terminal_id)

    def door_linked_terminal(self, door_id: str, terminal_id: str) -> None:
        """Link a door to a terminal that can unlock it."""
        door = self.get_door(door_id)
        terminal = self.get_terminal(terminal_id)
        if door and terminal:
            door.linked_terminal = terminal

    def check_interaction(
        self,
        player: Any,
        world_map: list[list[int]],
    ) -> Interactable | None:
        """Check if the player is within range of and facing any interactable.

        Uses the player's position, facing direction, and INTERACT_RANGE.

        The query is pure; pickup collection is handled by ``collect_items``.
        This prevents rendering a prompt from mutating gameplay state.

        Returns the closest valid interactable, or None.
        """
        px = player.x
        py = player.y
        # Player facing direction (normalised)
        dir_x = player.camera.dir_x
        dir_y = player.camera.dir_y

        best_obj: Interactable | None = None
        best_score = float("inf")

        interact_range = float(config.INTERACT_RANGE)
        range_sq = interact_range * interact_range

        for obj in self.objects:
            # Floor pickups are auto-collected on contact; never prompt for them.
            if isinstance(obj, (Keycard, WeaponPickup, AmmoPickup, HealthPickup)):
                continue

            # For other interactables, check range + facing
            dx = obj.x - px
            dy = obj.y - py
            dist_sq = dx * dx + dy * dy

            if dist_sq > range_sq:
                continue

            # Check if player is facing this object (dot product of
            # direction vector and object direction)
            dist = math.sqrt(dist_sq) if dist_sq > 1e-9 else 1.0
            nx = dx / dist
            ny = dy / dist
            dot = dir_x * nx + dir_y * ny

            # Must be facing roughly toward the object (dot > 0.3 ≈ 72° cone)
            if dot < 0.3:
                continue

            target_dist = math.sqrt(dist_sq)
            wall = raycast_hit(world_map, px, py, obj.x, obj.y)
            # Doors and wall-mounted terminals intentionally occupy a solid
            # cell, so the object itself is the first wall hit.
            wall_mounted = isinstance(obj, (Door, Terminal, HealthStation, AlarmPanel))
            if not wall_mounted and wall is not None and wall["distance"] < target_dist - 0.15:
                continue

            # Prefer the nearest valid object, with alignment as the tie
            # breaker when two objects occupy the same space.
            score = dist_sq - dot * 0.05
            if score < best_score:
                best_score = score
                best_obj = obj

        return best_obj

    def interact(
        self,
        player: Any,
        obj: Interactable,
        world_map: list[list[int]],
    ) -> str | None:
        """Execute interaction with the given object.

        Returns a message string for the HUD (or None if no message).
        """
        if isinstance(obj, Terminal):
            obj.interact()  # screen data is read from the terminal by the HUD
            return "TERMINAL — press E to exit"
        elif isinstance(obj, Door):
            return obj.interact(player, world_map)
        elif isinstance(obj, Keycard):
            return obj.interact(player)
        elif isinstance(obj, (WeaponPickup, AmmoPickup)):
            return obj.interact(player)
        elif isinstance(obj, HealthStation):
            return obj.interact(player)
        elif isinstance(obj, Vent):
            return obj.interact(player, world_map)
        elif isinstance(obj, AlarmPanel):
            return obj.interact()
        return None

    def update_all(
        self,
        dt: float,
        world_map: list[list[int]],
        occupants: Sequence[tuple[float, float]] | None = None,
    ) -> None:
        """Update all interactable objects (doors auto-close, etc.)."""
        for door in self._doors.values():
            door.update(dt, world_map, occupants)
        for terminal in self._terminals.values():
            if terminal.term_screen.is_open:
                terminal.term_screen.update(dt)

    def update_terminals(self, dt: float) -> None:
        for terminal in self._terminals.values():
            if terminal.term_screen.is_open:
                terminal.term_screen.update(dt)

    def pickups_in_range(self, player: Any, radius: float = 0.6) -> list[Interactable]:
        """Uncollected floor pickups (keycards, weapons, ammo) within *radius* cells."""
        found: list[Interactable] = []
        r2 = radius * radius
        for obj in self.objects:
            if not isinstance(obj, (Keycard, WeaponPickup, AmmoPickup, HealthPickup)) or obj.collected:
                continue
            dx = obj.x - player.x
            dy = obj.y - player.y
            if dx * dx + dy * dy <= r2:
                found.append(obj)
        return found

    def close_all_terminals(self) -> None:
        """Close any open terminal screens."""
        for terminal in self._terminals.values():
            if terminal.term_screen.is_open:
                terminal.term_screen.close_terminal()

    def get_active_terminal_screen(self) -> TerminalScreen | None:
        """Return the TerminalScreen of any open terminal, or None."""
        for terminal in self._terminals.values():
            if terminal.term_screen.is_open:
                return terminal.term_screen
        return None

    def get_active_terminal(self) -> Terminal | None:
        for terminal in self._terminals.values():
            if terminal.term_screen.is_open:
                return terminal
        return None

    def complete_terminal(self, terminal: Terminal | None) -> None:
        if terminal is not None:
            terminal.completed = True

    def disable_cameras(self) -> None:
        for camera in self._cameras:
            camera.disabled = True

    def camera_detects(self, player: Any, world_map: list[list[int]]) -> bool:
        return any(camera.detects(player, world_map) for camera in self._cameras)

    def update_cameras(self, dt: float, player: Any, world_map: list[list[int]]) -> bool:
        """Tick every camera's detection ramp; True if any reached full detection."""
        alarmed = False
        for camera in self._cameras:
            if camera.update(dt, player, world_map):
                alarmed = True
        return alarmed

    @property
    def camera_detection(self) -> float:
        """Highest current detection level (0..1) across all cameras."""
        return max((c.detection for c in self._cameras), default=0.0)

    def is_any_terminal_open(self) -> bool:
        """Check if any terminal screen is currently being displayed."""
        return any(
            t.term_screen.is_open for t in self._terminals.values()
        )

    def is_alarm_active(self) -> bool:
        """Check if the alarm is currently active (undisabled)."""
        for panel in self._alarm_panels:
            if panel.alarm_active and not panel.disabled:
                return True
        return False

    def trigger_alarm(self) -> bool:
        """Activate the alarm if any panel hasn't been disabled."""
        for panel in self._alarm_panels:
            if not panel.disabled:
                was_active = panel.alarm_active
                panel.alarm_active = True
                return not was_active
        return False

    def serialize_state(self) -> dict[str, dict[str, Any]]:
        state: dict[str, dict[str, Any]] = {}
        for obj in self.objects:
            save_id = getattr(obj, "save_id", "")
            if isinstance(obj, Door):
                state[save_id] = {"state": obj.state.name}
            elif isinstance(obj, Keycard):
                state[save_id] = {"collected": obj.collected}
            elif isinstance(obj, WeaponPickup):
                state[save_id] = {"collected": obj.collected}
            elif isinstance(obj, AmmoPickup):
                state[save_id] = {"collected": obj.collected}
            elif isinstance(obj, HealthStation):
                state[save_id] = {"used": obj.used}
            elif isinstance(obj, AlarmPanel):
                state[save_id] = {"alarm_active": obj.alarm_active, "disabled": obj.disabled}
            elif isinstance(obj, Terminal):
                state[save_id] = {"completed": obj.completed}
        state["__cameras__"] = {str(i): {"disabled": c.disabled} for i, c in enumerate(self._cameras)}
        return state

    def apply_state(self, state: dict[str, dict[str, Any]], world_map: list[list[int]]) -> None:
        for obj in self.objects:
            data = state.get(getattr(obj, "save_id", ""), {})
            if isinstance(obj, Door):
                try:
                    obj.state = DoorState[str(data.get("state", obj.state.name)).upper()]
                except KeyError:
                    continue
                obj._update_map(world_map, remove=obj.state == DoorState.OPEN)
            elif isinstance(obj, (Keycard, WeaponPickup, AmmoPickup)):
                obj.collected = bool(data.get("collected", obj.collected))
            elif isinstance(obj, HealthStation):
                obj.used = bool(data.get("used", obj.used))
            elif isinstance(obj, AlarmPanel):
                obj.alarm_active = bool(data.get("alarm_active", obj.alarm_active))
                obj.disabled = bool(data.get("disabled", obj.disabled))
            elif isinstance(obj, Terminal):
                obj.completed = bool(data.get("completed", obj.completed))
        camera_state = state.get("__cameras__", {})
        for i, camera in enumerate(self._cameras):
            camera.disabled = bool(camera_state.get(str(i), {}).get("disabled", camera.disabled))


# ── Factory helpers ──────────────────────────────────────

def make_power_routing_terminal() -> Terminal:
    """Example terminal: Power Routing switchboard."""
    return Terminal(
        x=0, y=0,
        pages=[
            TerminalPage(
                lines=[
                    "╔═══════════════════════════════╗",
                    "║   POWER ROUTING TERMINAL      ║",
                    "╚═══════════════════════════════╝",
                    "",
                    "SYSTEM: BLACKSITE ECHO - SECTOR 7G",
                    "STATUS: AUXILIARY POWER ONLINE",
                    "",
                    "SELECT CIRCUIT TO ROUTE POWER:",
                ],
                choices={
                    "1": "Lights — Restore sector lighting",
                    "2": "Security Doors — Unlock blast doors",
                    "3": "Elevator — Activate lift power",
                },
                correct_choice="2",
            ),
            TerminalPage(
                lines=[
                    "╔═══════════════════════════════╗",
                    "║   CIRCUIT STATUS: ACTIVATED    ║",
                    "╚═══════════════════════════════╝",
                    "",
                    "POWER routed successfully.",
                    "Entering standby...",
                ],
            ),
        ],
    )


def make_lore_terminal(lore_text: str = "") -> Terminal:
    """Generic lore/story terminal with a single page."""
    return Terminal(
        x=0, y=0,
        pages=[
            TerminalPage(
                lines=[
                    "╔═══════════════════════════════╗",
                    "║   BLACKSITE ECHO — LOG        ║",
                    "╚═══════════════════════════════╝",
                    "",
                    *(lore_text.split("\n") if lore_text else ["[NO DATA]"]),
                    "",
                    "--- END OF LOG ---",
                ],
            ),
        ],
    )
