> **Historical document.** This is the original build plan, written before implementation. It is stale: it references a different project path, `pygame_gui`, and files that were never created. See `README.md` for the current layout and `improvement-plan.md` for current work.

# BLACKSITE: ECHO — Build Plan

## Overview

**Project:** BLACKSITE: ECHO
**Engine:** Pygame-CE (Community Edition) + custom software renderer
**Target:** 20–30 minute vertical slice, single-player tactical FPS
**Visual style:** 2001-era retro — low-res textures, baked lighting, fog, CRT HUD
**Platform:** macOS (primary), cross-platform ideal
**Project root:** `/Users/james/Projects/fps-game/`

---

## Architecture

```
fps-game/
├── plan.md                    # This file
├── README.md                  # Project overview
├── requirements.txt           # Python dependencies
├── main.py                    # Entry point — game loop, state machine
├── config.py                  # Constants, keybinds, tuning values
├── engine/
│   ├── __init__.py
│   ├── renderer.py            # Raycasting engine (DDA-style or sector-based)
│   ├── camera.py              # Player camera, look, bob
│   ├── sprites.py             # Billboard sprite system
│   ├── lighting.py            # Fog, distance fading, simple point lights
│   └── hud.py                 # CRT overlay, HUD rendering (health, ammo, messages)
├── game/
│   ├── __init__.py
│   ├── player.py              # Player state, movement, collision
│   ├── weapons.py             # Weapon definitions, firing, recoil
│   ├── enemies.py             # Enemy AI (patrol, alert, chase, attack)
│   ├── interact.py            # Terminal hacking, switch flipping, door handling
│   ├── physics.py             # Simple AABB collision, gravity
│   └── audio.py               # Sound manager (3D positional audio)
├── level/
│   ├── __init__.py
│   ├── map.py                 # 2D grid map format, loading
│   ├── level1.json            # Level data (grid, entities, triggers)
│   └── entities.py            # Entity placement, spawn points, triggers
├── assets/
│   ├── textures/              # Wall, floor, ceiling textures (64x64 or 128x128)
│   ├── sprites/               # Enemy, weapon, item sprites
│   ├── sounds/                # Footsteps, weapons, ambient, enemy, UI
│   ├── music/                 # Ambient background tracks
│   └── fonts/                 # Bitmap fonts for HUD/terminals
├── tools/
│   ├── map_editor.py          # Simple grid-based level editor
│   ├── texture_packer.py      # Pack textures into sprite sheets
│   └── asset_pipeline.py      # Downscale, convert, generate assets
└── tests/
    ├── test_renderer.py
    ├── test_physics.py
    └── test_map.py
```

---

## Phase 0: Foundation Setup (Day 1)

### 0.1 Project Initialization
**Who:** Orchestrator (Data)
**What:** Create directory structure, `requirements.txt`, `config.py`, `.gitignore`
**Details:**
```
pygame-ce>=2.5.0
numpy
pygame_gui          # Terminal screens, menus
```
- Git init with standard Python `.gitignore`
- All directories created with `__init__.py` files
- Config file with all tunable constants documented

### 0.2 Configuration Constants
**File:** `config.py`
**Must define:**
- Screen resolution: 1024×768 default, windowed
- FPS cap: 60
- Renderer: wall height (64 texels), render distance (32 grid cells)
- Player: move speed, turn speed, crouch height multiplier, lean angle
- Weapons: damage values, fire rates, recoil patterns, ammo counts
- Enemies: patrol speed, alert radius, chase speed, health values
- Keybinds: WASD movement, mouse look, E interact, 1-4 weapons, Shift crouch, Q/E lean
- Fog: color (dark blue-gray), start distance, full opacity distance
- Audio: master volume, SFX volume, music volume

**Status:** ❌ Not started

---

## Phase 1: Core Renderer (Day 1–2)

### 1.1 Raycasting Engine
**Who:** Coder sub-agent
**Files:** `engine/renderer.py`
**Technique:** DDA (Digital Differential Analyzer) raycasting, Wolfenstein-3D-style
**Must handle:**
- Cast one ray per screen column (1024 rays per frame)
- Read from 2D grid map for wall type and distance
- Calculate wall slice height from perpendicular distance (fisheye correction)
- Draw textured wall columns (vertical line from texture column)
- Floor and ceiling casting (flat-shaded or simple gradient)
- Variable wall heights (allowing half-height walls, windows)
- At least 4 distinct wall texture types
- Performance target: 60 FPS at 1024×768 on Apple Silicon

**Pixel format:** Surface → array manipulation via NumPy for speed, then blit to screen

### 1.2 Sprite System
**Files:** `engine/sprites.py`
**Must handle:**
- Billboard sprites (always face camera)
- Z-sorting (draw back-to-front, interleaved with wall columns)
- Distance-based scaling
- Animation frames (simple list of surfaces per sprite type)
- Sprite types: enemy, pickup_item, decorative, door, terminal

### 1.3 Lighting & Fog
**Files:** `engine/lighting.py`
**Must handle:**
- Distance-based fog (lerp to fog color based on distance)
- Simple point lights (apply brightness multiplier near light sources)
- Flicker effect for fluorescent lights
- Dark corridors where player needs flashlight

### 1.4 HUD & CRT Overlay
**Files:** `engine/hud.py`
**Must render:**
- Health bar (segmented, chunky style)
- Ammo counter (large font, weapon-specific)
- Weapon name and fire mode indicator
- Interaction prompt ("Press E to..." with scanline effect)
- CRT scanline overlay (semi-transparent horizontal lines)
- Vignette (dark corners)
- Optional: slight screen curvature or chromatic aberration (very subtle)
- Damage feedback (red flash at screen edges)

**Status:** ❌ Not started

---

## Phase 2: Player & Movement (Day 2)

### 2.1 Player Controller
**Who:** Coder sub-agent
**File:** `game/player.py`
**Must implement:**
- WASD movement with collision detection
- Mouse look (horizontal only for raycasting, optional vertical offset)
- Crouching (half height, slower movement, smaller hitbox)
- Leaning (Q/E — offset raycast origin, visual tilt)
- Sprint (hold Shift, limited stamina)
- Head bob (subtle sine wave on camera Y during movement)
- Collision radius: 0.3 grid cells
- Player height states: standing (1.0), crouching (0.5)

### 2.2 Physics & Collision
**File:** `game/physics.py`
**Must implement:**
- AABB collision vs grid map walls
- Sliding along walls when moving diagonally into them
- Gravity/falling (for pits, drops) — optional for vertical slice
- Entity-vs-entity collision (player bumping enemies)
- Raycast for hitscan weapons and enemy line-of-sight

**Status:** ❌ Not started

---

## Phase 3: Weapons & Combat (Day 2–3)

### 3.1 Weapon System
**Who:** Coder sub-agent
**File:** `game/weapons.py`
**Planned weapons (4 for vertical slice):**
1. **Wrench/Pipe** — melee, silent, low damage, "oh shit" weapon
2. **Pistol (M9-style)** — semi-auto, moderate damage, 15-round magazine, moderate noise
3. **Shotgun (SPAS-12 style)** — pump-action, high close damage, 6-shell tube, loud
4. **SMG (MP5-style)** — full-auto, low per-shot damage, 30-round magazine, suppressable

**Must implement:**
- Weapon switching (1-4 keys, scroll wheel)
- Firing (hitscan raycast from camera)
- Recoil (screen kick pattern per weapon)
- Spread (cone randomization for hip-fire)
- Ammo management (reserve ammo, magazine reloads)
- Reload animations (sprite sequences)
- Locational damage (headshot multiplier, body, limb)
- Noise radius (attracts enemies within range)
- Muzzle flash (brief bright sprite at gun position)

### 3.2 Damage System
**Part of weapons.py**
- Head: 3× damage
- Body: 1× damage
- Limb: 0.5× damage
- Enemy health: 30–150 HP depending on type
- Player health: 100 HP, medkits restore 25

**Status:** ❌ Not started

---

## Phase 4: Enemy AI (Day 3–4)

### 4.1 Enemy System
**Who:** Coder sub-agent
**File:** `game/enemies.py`
**Enemy types (3 for vertical slice):**
1. **Drone** — flying, patrols corridors, weak (40 HP), fast, emits light cone
2. **Security Guard (hazmat/zombie)** — walks patrol routes, medium health (80 HP), uses pistol
3. **Heavy (experiment)** — slow, high health (150 HP), melee charge attack, roars on aggro

**AI State Machine per enemy:**
```
IDLE → PATROL → ALERT (heard noise/saw player briefly) → CHASE → ATTACK → SEARCH (lost player) → PATROL
```

**Must implement:**
- Waypoint patrol (defined in level data)
- Line-of-sight check (raycast to player, blocked by walls)
- Hearing (noise events with radius and position)
- Alert level (hearing = investigate, seeing = chase)
- Path finding (simple: move toward last known position, A* not required for vertical slice)
- Attack patterns (drone: charge + shock, guard: stop and shoot, heavy: charge)
- Death (play animation, drop item, remove from map)
- Damage feedback (flash red, knockback)

**Status:** ❌ Not started

---

## Phase 5: Interaction & Puzzles (Day 3–4)

### 5.1 Interaction System
**Who:** Coder sub-agent
**File:** `game/interact.py`
**Interactable types:**
- **Terminals** — open text-screen UI, read logs, unlock doors, disable cameras
- **Switches/Levers** — toggle power, open blast doors, activate/deactivate equipment
- **Doors** — manual open, locked (need keycard/terminal), blast doors (switch only)
- **Keycards** — pickup items, color-coded (red, blue, yellow)
- **Health Stations** — wall-mounted, restore health once
- **Vents** — crouch to enter, alternate path to bypass locked areas
- **Cameras** — detect player, trigger alarm (spawn enemies or alert all)

### 5.2 Terminal UI
**Must render:**
- Green-on-black CRT text
- Command prompt style (type commands or select options)
- Scanline and flicker effects
- Lore delivery (emails, logs, system messages)
- Camera feed viewer (cycle through cameras)
- Door control (unlock specific doors)
- Power routing (mini-puzzle: redirect power between systems)

**Status:** ❌ Not started

---

## Phase 6: Level Design (Day 4–5)

### 6.1 Map Format
**Who:** Coder sub-agent
**File:** `level/map.py`
**Format:** JSON grid map
```json
{
  "name": "Arctic Facility - Level 1",
  "width": 64,
  "height": 64,
  "grid": [[0,0,1,1,...], ...],  // 0=void, 1=wall_type_1, 2=wall_type_2, etc.
  "ceiling_height": [2.5, ...],   // per-cell ceiling height for variable rooms
  "floor_height": [0.0, ...],     // per-cell floor height for pits/stairs
  "entities": [
    {"type": "enemy_drone", "x": 12.5, "y": 8.5, "patrol": [[12,8],[12,14],[18,14]]},
    {"type": "door", "x": 10, "y": 5, "locked": true, "keycard": "red"},
    {"type": "terminal", "x": 15, "y": 3, "script": "terminal_entrance"},
    {"type": "pickup_pistol", "x": 7.5, "y": 4.5},
    {"type": "spawn_player", "x": 3.5, "y": 3.5}
  ],
  "triggers": [
    {"type": "spawn_enemies", "x": 20, "y": 10, "radius": 3, "enemies": ["drone", "drone"]},
    {"type": "message", "x": 18, "y": 8, "text": "The power's out. Find the generator."}
  ],
  "ambient_track": "level1_ambient.ogg",
  "fog_color": [10, 15, 30],
  "fog_distance": 12
}
```

### 6.2 Level 1 Design — "The Signal"
**Duration:** 20–30 minutes
**Map size:** 64×64 grid (compact but dense)

**Flow:**

**Section 1: Arrival (3 min)**
- Player spawns outside facility entrance (helicopter pad)
- Snow storm, limited visibility
- Find crowbar, pry open door
- Tutorial: movement, looking, interacting
- Enter airlock, decompression cycle (ambient tension)

**Section 2: Reception & Security (5 min)**
- Dark lobby, emergency lights only
- Tutorial: first terminal — read logs about the disappearance
- Find pistol in security office (locked — need keycard from reception desk)
- First enemy encounter: 1 drone patrols lobby
- Learn combat basics
- Objective: Restore power to east wing

**Section 3: Power Substation (7 min)**
- Navigate through maintenance corridors
- 2 drones, 1 security guard
- Power routing puzzle at terminal:
  - 3 systems: Lights, Security Doors, Elevator
  - Only 2 can be powered simultaneously
  - Choice affects approach: Lights=easier combat but cameras active, Doors=locked shortcuts, Elevator=new area
- Find keycard in electrical room
- Ambush trigger: 2 drones spawn when power restored

**Section 4: Research Wing (8 min)**
- Access via elevator (if powered) or stairwell
- Laboratory rooms with lore terminals
- Heavier enemy presence: 2 guards, 1 heavy
- Multiple approaches:
  - Combat: fight through
  - Stealth: crouch, use vents, avoid cameras
  - Hacking: disable cameras at terminal, lock enemies in rooms
- Find shotgun in armory (locked, terminal hack or keycard)
- Environmental storytelling: experiments, containment breaches

**Section 5: Signal Source (5 min)**
- Communications room at deepest level
- Terminal reveals truth: the facility AI is using voice samples to lure someone
- Boss encounter: Heavy + 2 drones in comms room
- Player must hack 3 terminals while fighting
- Signal terminated → facility begins self-destruct

**Section 6: Extraction (2 min)**
- Run back through collapsing facility
- Lights flicker, screens show countdown
- Final door: hack or shoot lock
- Helicopter extraction cutscene (fade to black)

**Status:** ❌ Not started

---

## Phase 7: Audio (Day 5–6)

### 7.1 Audio System
**Who:** Coder sub-agent
**File:** `game/audio.py`
**Sound categories:**
- **Player:** footsteps (concrete, metal, snow), weapon fire, reload, pain grunts, death
- **Enemies:** drone hum, guard footsteps, heavy roar, pain, death
- **Environment:** wind (exterior), electrical hum (interior), alarms, door motors, terminal beeps
- **UI:** menu clicks, pickup chime, health station, objective update

**Implementation:**
- Pygame mixer with stereo panning (left/right based on sound source angle)
- Distance-based volume attenuation
- Ambient loop controller (crossfade between zones)
- Priority system (weapon fire > enemy alert > footsteps)

### 7.2 Asset Sourcing
All audio must be original or permissively licensed (CC0, CC-BY, or similar).
**Sources:**
- Generated via tools (sfxr, jsfxr for retro sounds)
- Recorded ambient tracks (can use AI-generated: music_generate)
- Footsteps synthesized programmatically if needed

**Status:** ❌ Not started

---

## Phase 8: Asset Creation (Day 6–8)

### 8.1 Texture Creation
**Spec:** 64×64 or 128×128, indexed or limited palette
**Method:** Programmatic generation via Python/Pillow, plus AI image generation for base textures downscaled
**Wall textures needed (8 minimum):**
1. Concrete panel (gray)
2. Metal panel (dark gray)
3. Laboratory tile (white with grid)
4. Computer panel (dark with blinking lights — animated)
5. Rusted metal (orange-brown)
6. Ice/snow wall
7. Warning stripe (yellow-black hazard)
8. Door (metal with rivets)

**Sprite sheets needed:**
- Enemy sprites: 4 frames per enemy × 4 directions + death frames
- Weapon view models
- Pickups: keycard (×3 colors), medkit, ammo box
- Environmental: terminal screen glow, flickering light, door (open/closed)

### 8.2 Sprite Generation Strategy
- Enemy sprites: AI image generation (image_generate) for base frames, downscale to 64×64
- Weapon sprites: similar approach, downscale to 128×128 view models
- UI elements: programmatic (Pillow) — bars, numbers, CRT lines
- Texture tiles: programmatic noise/texture generation + AI base images downscaled

### 8.3 Audio Generation
- Weapon sounds: jsfxr/sfxr for retro gunshot synthesis
- Ambient: music_generate for background tracks
- UI sounds: programmatic beeps and clicks
- Enemy sounds: sfxr for drones, roars, alerts

**Status:** ❌ Not started

---

## Phase 9: Integration & Polish (Day 7–8)

### 9.1 Game State Machine
**File:** `main.py`
**States:**
```
MAIN_MENU → LOADING → PLAYING → PAUSED → PLAYING
                                       → MAIN_MENU
PLAYING → CUTSCENE → PLAYING
PLAYING → GAME_OVER → MAIN_MENU
PLAYING → LEVEL_COMPLETE → MAIN_MENU
```

### 9.2 Menu System
- Main menu: New Game, Continue, Settings, Quit
- Settings: Master volume, SFX, Music, Mouse sensitivity, Keybinds (display only in v1)
- Pause menu: Resume, Settings, Quit to Menu
- CRT-style menu with scanlines and flicker

### 9.3 Save System
- Auto-save at level start and key checkpoints
- Single save slot
- JSON serialized game state (position, inventory, enemy states, puzzle states)

### 9.4 Performance Optimization
- Profile and identify bottlenecks
- Texture atlas / sprite sheet for reduced blit calls
- Dirty rectangle rendering (only redraw changed regions)
- NumPy vectorization for raycasting math
- Target: solid 60 FPS at 1024×768

### 9.5 Final Polish
- Screen shake on explosions/damage
- Particle effects: muzzle flash, sparks, blood spray (simple colored squares)
- Transition effects: fade in/out between areas
- Objective tracker (top-right, chunky text)
- Death screen with stats

**Status:** ❌ Not started

---

## Phase 10: Testing & Packaging (Day 8)

### 10.1 Testing
- Renderer: consistent 60 FPS, no artifacts
- Collision: no wall clipping, entities properly blocked
- AI: enemies respond to all stimuli, don't get stuck
- Puzzles: all interactables work, terminals respond
- Full playthrough: can be completed from start to finish
- Edge cases: dying during interactions, saving mid-combat, rapid weapon switching

### 10.2 Packaging
- `pyinstaller` for standalone macOS .app bundle
- Include all assets in bundle
- README with controls and credits
- Version tag: v0.1.0-vertical-slice

**Status:** ❌ Not started

---

## Dependency Graph

```
Phase 0 (Foundation)
  └─→ Phase 1 (Renderer) ──→ Phase 2 (Player) ──→ Phase 3 (Weapons)
        │                                               │
        │                     Phase 6 (Level) ◄─────────┘
        │                          │
        └─→ Phase 4 (Enemy AI) ◄───┘
              │
              └─→ Phase 5 (Interaction)
                    │
                    └─→ Phase 9 (Integration)
                             │
Phase 7 (Audio) ────────────┤
Phase 8 (Assets) ───────────┘
                             │
                             └─→ Phase 10 (Testing)
```

**Parallelizable work:**
- Phase 7 (Audio) and Phase 8 (Assets) can run alongside Phases 1–6
- Phase 4 (Enemy AI) and Phase 5 (Interaction) can run in parallel after Phase 2

---

## Sub-Agent Assignments

| Phase | Task | Agent | Model | Prerequisites | Est. Time |
|-------|------|-------|-------|---------------|-----------|
| 0 | Foundation | 🤖 Data | `deepseek-v4-pro` | None | 30 min |
| 1a | Research raycasting techniques | 🔍 Researcher | `deepseek-v4-flash` | None | 30 min |
| 1b | Raycasting Renderer | 💻 Coder | `deepseek-coder` | Phase 0, 1a | 4–6 hrs |
| 2a | Player controller design (doc) | 🔍 Researcher | `deepseek-v4-flash` | Phase 1b | 20 min |
| 2b | Player & Physics | 💻 Coder | `deepseek-coder` | Phase 1b, 2a | 2–3 hrs |
| 3a | Weapon stats & balance research | 🔍 Researcher | `deepseek-v4-flash` | Phase 2b | 20 min |
| 3b | Weapons & Combat | 💻 Coder | `deepseek-coder` | Phase 1b, 2b, 3a | 3–4 hrs |
| 4a | Enemy AI patterns research | 🔍 Researcher | `deepseek-v4-flash` | Phase 2b | 20 min |
| 4b | Enemy AI | 💻 Coder | `deepseek-coder` | Phase 1b, 2b, 4a | 3–4 hrs |
| 5a | Puzzle design research | 🔍 Researcher | `deepseek-v4-flash` | Phase 1b | 20 min |
| 5b | Interaction System | 💻 Coder | `deepseek-coder` | Phase 1b, 5a | 2–3 hrs |
| 6a | Map format schema design | 🗃️ SQL | `deepseek-coder` | Phase 3b, 4b, 5b | 30 min |
| 6b | Level 1 Design | 💻 Coder | `deepseek-coder` | Phase 3b, 4b, 5b, 6a | 3–4 hrs |
| 7a | Audio asset source research | 🔍 Researcher | `deepseek-v4-flash` | Phase 0 | 20 min |
| 7b | Audio System | 💻 Coder | `deepseek-coder` | Phase 0, 7a | 2–3 hrs |
| 8a | Asset spec research (sizes/formats) | 🔍 Researcher | `deepseek-v4-flash` | Phase 1b | 20 min |
| 8b | Texture generation (procedural) | 💻 Coder | `deepseek-coder` | Phase 8a | 1–2 hrs |
| 8c | Sprite generation (AI images) | 🤖 Data | `deepseek-v4-pro` | Phase 8a | 2–3 hrs |
| 8d | Audio generation (sfxr + AI music) | 🤖 Data | `deepseek-v4-pro` | Phase 7b | 1–2 hrs |
| 9 | Integration & Polish | 💻 Coder | `deepseek-coder` | All prior phases | 3–4 hrs |
| 10a | Test plan design | 🔍 Researcher | `deepseek-v4-flash` | Phase 9 | 20 min |
| 10b | Testing & Packaging | 💻 Coder | `deepseek-coder` | Phase 9, 10a | 1–2 hrs |

**Total estimated agent time:** 28–42 hours
**Calendar time (with parallelism):** ~8–10 days

---

## Team Roles

| Agent | Model | Role in Build |
|-------|-------|---------------|
| 🤖 **Data** | `deepseek-v4-pro` | Orchestrator, asset generation (AI images, audio), Phase 0 setup |
| 💻 **Coder** | `deepseek-coder` | All code: renderer, player, weapons, AI, interaction, level, audio, integration, testing |
| 🔍 **Researcher** | `deepseek-v4-flash` | Pre-phase research: raycasting techniques, weapon balance, AI patterns, puzzle design, audio sources, asset specs, test plans |
| 🗃️ **SQL** | `deepseek-coder` | Map format schema design, JSON structure, validation |

---

## Execution Order

### Batch 0 — Foundation (Data only)
1. Phase 0 — 🤖 Data: create directory structure, config, requirements.txt

### Batch 1 — Research + Renderer (parallel launch)
2. Phase 1a — 🔍 Researcher: research DDA raycasting, Pygame-CE rendering best practices
3. Phase 7a — 🔍 Researcher: research permissively licensed audio sources (CC0 sfxr variants)
4. Phase 8a — 🔍 Researcher: research retro texture/sprite specs (sizes, palettes, formats)
5. Phase 1b — 💻 Coder: raycasting renderer (uses Phase 1a research)

### Batch 2 — Core Systems (launch after Phase 1b passes visual test)
6. Phase 2a — 🔍 Researcher: player controller design patterns
7. Phase 2b — 💻 Coder: player & physics

### Batch 3 — Combat & AI (parallel after Batch 2)
8. Phase 3a — 🔍 Researcher: weapon balance research
9. Phase 4a — 🔍 Researcher: enemy AI state machine patterns
10. Phase 5a — 🔍 Researcher: puzzle/interaction design patterns
11. Phase 3b — 💻 Coder: weapons (uses 3a)
12. Phase 4b — 💻 Coder: enemy AI (uses 4a)
13. Phase 5b — 💻 Coder: interaction system (uses 5a)

### Batch 4 — Level (after Batch 3)
14. Phase 6a — 🗃️ SQL: map format schema design
15. Phase 6b — 💻 Coder: level 1 design & implementation (uses 6a)

### Batch 5 — Audio & Assets (parallel with Batch 3–4 where possible)
16. Phase 7b — 💻 Coder: audio system (uses 7a research)
17. Phase 8b — 💻 Coder: procedural texture generation (uses 8a)
18. Phase 8c — 🤖 Data: AI image generation for sprites (uses 8a)
19. Phase 8d — 🤖 Data: audio generation (sfxr + AI music, uses 7b)

### Batch 6 — Integration
20. Phase 9 — 💻 Coder: integration & polish

### Batch 7 — Testing
21. Phase 10a — 🔍 Researcher: test plan
22. Phase 10b — 💻 Coder: testing & packaging

---

## Design Principles (for AI execution)

1. **Single-file where reasonable** — Too many small files create cross-reference confusion for agents. Each module should be self-contained enough that an agent can modify it without tracing through 3 other files.

2. **JSON data over code for content** — Level layouts, entity placements, terminal scripts, weapon stats go in JSON files. Behavior goes in Python. This lets content be iterated without touching game logic.

3. **Early visual feedback** — Phase 1 must produce a visible result: a textured 3D view you can walk through, even if nothing else works. Everything builds from that foundation.

4. **Mock before polish** — Placeholder sprites (colored rectangles), placeholder sounds (beeps), placeholder levels (box rooms) before final assets. Functionality first.

5. **Config file as single source of truth** — Every tunable number lives in `config.py`. No magic numbers in code. Makes balancing trivial.

6. **Commit after each phase** — Git commits at phase completion let us rollback cleanly if a later phase breaks things.

7. **Researcher pre-flights every code phase** — Before Coder touches a module, Researcher delivers a brief with: best practices, common pitfalls, example implementations, and API references. This reduces rework.

8. **SQL owns data formats** — Map JSON schema, weapon definitions schema, entity schema — anything that's a data contract passes through SQL for normalization and validation.

9. **Data handles creative assets** — AI image generation (image_generate) for sprites, AI music generation (music_generate) for audio, and procedural texture generation orchestration. Coder writes the pipeline code, Data runs the creative tools.

7. **Vertical slice is the product** — If it's not in the 20–30 minute experience, it's cut. No scope creep. The game can be expanded later.

---

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Raycasting performance < 60 FPS | Medium | High | Use NumPy vectorization, profile early, fallback to 640×480 if needed |
| 64×64 grid too small for 30 min | Low | Medium | Start at 64×64, expand to 96×96 if pacing requires it |
| Enemy AI pathfinding complexity | Medium | Medium | Simple line-of-sight + move-toward for v1, A* only if essential |
| Asset generation quality inconsistent | Medium | Low | Programmatic textures as fallback, AI-generated sprites can be re-rolled |
| Sub-agent output doesn't integrate | Medium | Medium | Researcher pre-flights reduce rework; clear interface contracts per phase; Data reviews all Coder output before next phase starts |
| Scope creep | Medium | High | Strict adherence to vertical slice scope, cut aggressively |
| Researcher produces unactionable output | Low | Medium | All research tasks scoped with specific deliverables (code patterns, API refs, not essays) |
| SQL schema doesn't match Coder expectations | Low | Medium | Data reviews schema before Coder consumes it; schema is JSON Schema format, Coder gets example payloads |
| Agent model context limits | Medium | Medium | Each phase has bounded scope; large files use read offsets; no single file exceeds ~500 lines |
| DeepSeek model quality variance between agents | Low | Medium | Data (v4-pro) reviews all Coder (coder) output before integration; critical-path renders tested immediately |

---

## Completion Criteria

The vertical slice is complete when:
- [ ] Player can move, look, crouch, lean, interact through entire level
- [ ] 3+ enemy types present with working AI
- [ ] 4 weapons implemented with ammo management
- [ ] 3+ puzzle types (terminal, keycard, power routing, cameras)
- [ ] All 6 level sections playable from start to extraction
- [ ] Audio: ambient, SFX, and music present
- [ ] Visuals: retro aesthetic consistent throughout
- [ ] Full playthrough achievable in 20–30 minutes
- [ ] Standalone .app bundle runs on macOS
- [ ] No game-breaking bugs in normal play

---

*Plan version: 1.0 | Created: 2026-07-09 | Author: Data (Orchestrator)*
