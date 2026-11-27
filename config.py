"""
BLACKSITE: ECHO — Configuration Constants
All tunable values live here. No magic numbers in game code.
"""

# ── Display ──────────────────────────────────────────────
SCREEN_WIDTH = 1024
SCREEN_HEIGHT = 768
FPS_CAP = 60
RENDER_SCALE = 2              # integer divisor: internal render res = screen / RENDER_SCALE
FULLSCREEN = False
TITLE = "BLACKSITE: ECHO"

# ── Renderer ─────────────────────────────────────────────
RENDER_DISTANCE = 32          # grid cells
WALL_HEIGHT = 64              # texels (texture height in pixels)
WALL_WORLD_HEIGHT = 1.0       # physical wall height in grid-world units
FOV = 60                      # degrees

# ── Fog & Lighting ───────────────────────────────────────
FOG_COLOR = (10, 15, 30)      # dark blue-gray
FOG_START = 8                 # grid cells where fog begins
FOG_FULL = 24                 # grid cells where fog is opaque

# ── Player ──────────────────────────────────────────────
PLAYER_MOVE_SPEED = 3.0       # grid cells per second
PLAYER_TURN_SPEED = 120       # degrees per second (mouse)
PLAYER_MOUSE_SENS = 0.2       # mouse sensitivity multiplier
PLAYER_RADIUS = 0.3           # collision radius in grid cells
PLAYER_HEIGHT_STAND = 1.0     # standing height
PLAYER_HEIGHT_CROUCH = 0.5    # crouching height
PLAYER_MAX_HEALTH = 100
PLAYER_IFRAMES = 0.15         # seconds of invulnerability after a hit (anti-stunlock)
PLAYER_STAMINA = 100
PLAYER_STAMINA_DRAIN = 30     # per second while sprinting
PLAYER_STAMINA_REGEN = 15     # per second while not sprinting
HEAD_BOB_AMPLITUDE = 0.02
HEAD_BOB_FREQ = 8.0

# ── Weapons ──────────────────────────────────────────────
WEAPON_SWITCH_COOLDOWN = 0.3  # seconds before another switch is accepted
WEAPON_HIT_RADIUS = 0.4       # grid cells: ray-vs-enemy hit radius
ENEMY_HIT_MAX_RANGE = 0.8     # grid cells: max distance from a hit point to the enemy it damages
# Weapon 1: Wrench (melee)
WRENCH_DAMAGE = 25
WRENCH_RANGE = 1.2            # grid cells
WRENCH_SWING_TIME = 0.5       # seconds between swings
WRENCH_NOISE = 0              # silent

# Weapon 2: Pistol
PISTOL_DAMAGE = 20
PISTOL_MAG_SIZE = 15
PISTOL_MAX_AMMO = 60
PISTOL_PICKUP_RESERVE = 15    # reserve granted on first unlock (plus a full mag)
PISTOL_FIRE_RATE = 0.25       # seconds between shots
PISTOL_RELOAD_TIME = 1.5
PISTOL_SPREAD = 0.02          # degrees
PISTOL_RECOIL = 0.5           # vertical kick
PISTOL_NOISE = 40             # grid cells alert radius

# Weapon 3: Shotgun
SHOTGUN_DAMAGE = 8            # per pellet
SHOTGUN_PELLETS = 8
SHOTGUN_MAG_SIZE = 6
SHOTGUN_MAX_AMMO = 24
SHOTGUN_PICKUP_RESERVE = 6
SHOTGUN_FIRE_RATE = 1.0
SHOTGUN_RELOAD_TIME = 0.6     # per shell
SHOTGUN_SPREAD = 3.0
SHOTGUN_RECOIL = 2.0
SHOTGUN_NOISE = 60

# Weapon 4: SMG
SMG_DAMAGE = 10
SMG_MAG_SIZE = 30
SMG_MAX_AMMO = 120
SMG_PICKUP_RESERVE = 30
SMG_FIRE_RATE = 0.08
SMG_RELOAD_TIME = 2.0
SMG_SPREAD = 1.5
SMG_RECOIL = 0.3
SMG_NOISE = 35

# Damage multipliers
DMG_HEADSHOT = 3.0
DMG_BODY = 1.0
DMG_LIMB = 0.5

# ── Enemies ──────────────────────────────────────────────
# Drone
DRONE_HEALTH = 40
DRONE_MOVE_SPEED = 2.0
DRONE_ATTACK_DAMAGE = 8
DRONE_ATTACK_RANGE = 1.5
DRONE_PATROL_SPEED = 1.0
DRONE_ALERT_RADIUS = 10       # sight range
DRONE_HEARING_RANGE = 20

# Security Guard
GUARD_HEALTH = 80
GUARD_MOVE_SPEED = 1.5
GUARD_PATROL_SPEED = 0.8
GUARD_ALERT_RADIUS = 12
GUARD_HEARING_RANGE = 30
GUARD_ATTACK_DAMAGE = 15
GUARD_FIRE_RATE = 1.0
GUARD_ACCURACY = 0.6          # chance to hit (0-1)

# Heavy
HEAVY_HEALTH = 150
HEAVY_MOVE_SPEED = 1.0
HEAVY_CHARGE_SPEED = 4.0
HEAVY_ALERT_RADIUS = 8
HEAVY_HEARING_RANGE = 25
HEAVY_ATTACK_DAMAGE = 30
HEAVY_CHARGE_COOLDOWN = 4.0

# ── AI ───────────────────────────────────────────────────
AI_SEARCH_TIME = 5.0           # seconds before giving up search
AI_ALERT_FADE = 3.0            # seconds alert lasts without stimulus
AI_VISION_CONE_DEG = 120       # patrolling/idle enemies only see within this cone
AI_CROUCH_SIGHT_MULT = 0.6     # detection radius multiplier while player crouches
AI_REPATH_INTERVAL = 0.4       # seconds between path recomputes per enemy
AI_PATH_MAX_NODES = 1500       # A* expansion cap per search
AI_WAYPOINT_REACHED = 0.2      # cells: distance at which a path node is consumed
ENEMY_RADIUS = 0.25            # collision radius vs walls
ENEMY_SEPARATION = 0.6         # min centre distance between living enemies
ENEMY_PLAYER_MIN_DIST = 0.5    # enemies keep at least this far from the player
ENEMY_DEATH_TIME = 0.6         # seconds of DYING animation before DEAD
ENEMY_CORPSE_SCALE = 0.6       # corpse sprite scale relative to the living sprite
ENEMY_FLINCH_TIME = 0.15
HEAVY_ROAR_TIME = 0.35         # telegraph before the lunge
HEAVY_CHARGE_TIME = 0.6        # lunge duration
HEAVY_CHARGE_MIN_DIST = 2.0
HEAVY_CHARGE_MAX_DIST = 8.0

# ── Interaction ──────────────────────────────────────────
INTERACT_RANGE = 1.5           # grid cells
PICKUP_RADIUS = 0.6            # grid cells: floor pickups auto-collect within this
TERMINAL_TEXT_SPEED = 0.03     # seconds per character

# ── Feedback (screen shake / flashes) ───────────────────
SHAKE_MELEE = (0.08, 1.5)        # (duration s, magnitude px)
SHAKE_FIRE = (0.15, 4.0)
SHAKE_HURT = (0.2, 5.0)
SHAKE_EXPLOSION = (1.0, 12.0)
MUZZLE_FLASH_TIME = 0.06         # seconds
DAMAGE_FLASH_TIME = 0.35
HIT_INDICATOR_TIME = 1.2

# ── Keys ─────────────────────────────────────────────────
KEY_FORWARD = "w"
KEY_BACK = "s"
KEY_LEFT = "a"
KEY_RIGHT = "d"
KEY_TURN_LEFT = "left"
KEY_TURN_RIGHT = "right"
KEY_CROUCH = "lctrl"
KEY_SPRINT = "lshift"
KEY_INTERACT = "e"
KEY_LEAN_LEFT = "q"
KEY_LEAN_RIGHT = "c"
KEY_WEAPON_1 = "1"
KEY_WEAPON_2 = "2"
KEY_WEAPON_3 = "3"
KEY_WEAPON_4 = "4"
KEY_RELOAD = "r"
KEY_FIRE = "space"            # fire (left mouse button also fires)
KEY_PAUSE = "escape"
KEY_MAP = "m"                 # toggle minimap
KEY_MOUSE_RELEASE = "tab"     # release/grab the mouse (was conflicting with KEY_MAP)

# ── Audio ────────────────────────────────────────────────
MASTER_VOLUME = 0.8
SFX_VOLUME = 0.8
MUSIC_VOLUME = 0.5
MAX_SOUND_DISTANCE = 30       # grid cells, sounds beyond this are silent
