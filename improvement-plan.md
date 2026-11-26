# BLACKSITE: ECHO — Improvement Plan

Code review of `main` at `9c6ad1d`, 2026-11-26. Scope: all Python source (~7,000 lines), `level/level1.json`, assets, tests, and docs.

## Status

Updated 2026-11-26. Work is on branch `improvements/phase-1`.

| Phase | State | Commit |
|---|---|---|
| 1 Bugs | Done | `61e9345` |
| 2 Level design | Done | `d727cd9` |
| 3 Enemy AI and combat feel | Done | `16343a3` |
| 4 Rendering and presentation | Done | `8833b4d` |
| 5 Code health and tooling | In progress | uncommitted |

- Skipped: item 4.10 (bundle a monospace font). Fonts still come from the host system.
- Known limitation: dropped pickups do not persist across save/load.

## 1. Summary

The engine is in better shape than the game built on it. The raycaster, sprite compositing, save/load and settings code are solid and defensively written. The gaps are in gameplay wiring: several advertised systems are either bypassable, broken by a small logic error, or implemented but never called.

The five findings that matter most:

1. **The level can be finished without touching a single locked door, keycard or terminal.** A flood fill from the spawn reaches the extraction trigger using only the three unlocked doors.
2. **Enemies do not investigate noise.** A gunshot puts an enemy in `ALERT` for exactly one frame, then it returns to patrol.
3. **Doors auto-close on the player** and trap them inside a solid cell with no way to move.
4. **Ammo is never scarce.** Every weapon starts with a full magazine and maximum reserve, so the five ammo boxes do nothing, and the SMG has no pickup in the level.
5. **Roughly half the audio and all the positional mixing are unused.** 13 of 28 synthesized sounds are never played and no call passes a source position.

Baseline at review time:

| Check | Result |
|---|---|
| Unit tests | 22 pass (1.8 s) |
| `pyflakes` | 19 warnings (unused imports and locals; the 3 "undefined name" hits are string annotations and harmless) |
| Frame time in gameplay | 13.6 ms average at 1024×768 on this Mac, Python 3.15.2, headless. Budget at 60 fps is 16.7 ms |
| CI, lint config, type checking | None |

How findings were checked: items marked **(verified)** were reproduced with a script; the rest come from reading the code.

## 2. Phase 1 — Bugs (do first)

Effort: S = under an hour, M = a few hours, L = a day or more. Estimates are rough.

| # | Problem | Where | Fix | Effort |
|---|---|---|---|---|
| 1.1 | **Door closes on the player (verified).** After 5 s an open door becomes solid even if someone is standing in it. `resolve_movement` then rejects every move, so the player is stuck. Manually closing a door has the same problem. | `game/interact.py:270-276`, `:259-262` | Before closing, test whether the player or any living enemy overlaps the door cell; if so, reset the timer. `Door.update` needs the occupant positions passed in. | S |
| 1.2 | **Noise alert lasts one frame (verified).** Noise events live for a single update. On the next frame `_update_state` sees `ALERT` with no stimulus and drops to `PATROL` (or `SEARCH` if the player was seen earlier). The enemy moves about 0.025 cells. `AI_ALERT_FADE` exists in config but is never read. | `game/enemies.py:269-276`, `:482-483` | Give `ALERT` its own timer (`AI_ALERT_FADE`) and keep moving to `_alert_target` until it expires or the target is reached. Remove `ALERT` from the "lost player" branch. | S |
| 1.3 | **Settings → Back from the main menu resumes the old session.** "Came from pause" is inferred from `self.player is not None`, but Quit to Menu, Game Over and Level Complete all leave the player object alive. Back then lands on the pause menu of a finished or dead game. | `main.py:1066`, `:1075`, `:1047-1049` | Store the previous state when entering `SETTINGS` and return to it. Clear session objects on Quit to Menu. | S |
| 1.4 | **New Game silently overwrites the Continue save.** `_enter_playing` writes a "Level Start" checkpoint as soon as the intro is dismissed. | `main.py:1176` | Confirm before starting a new game when a save exists, or defer the first write until a real checkpoint. | S |
| 1.5 | **Blood particles on every shot.** The red burst is emitted before the `entity_id is None` check, so wall hits and misses bleed too. | `main.py:932-942` | Emit blood only for entity hits, sparks only for wall hits. | S |
| 1.6 | **Wrench shows a muzzle flash, screen shake and plays the footstep sound.** Fire feedback is identical for all weapons. | `main.py:920-924` | Branch on `weapon["melee"]`: no flash, own swing sound. | S |
| 1.7 | **Reload sound plays when no reload starts** (full magazine, melee, empty reserve). | `main.py:866-868` | Have `reload()` return a bool and gate the sound on it. | S |
| 1.8 | **Ammo pickup message lies.** `AmmoPickup.interact` reports "AMMO acquired (+30)" before the caller finds out zero rounds fit and un-collects the box. With the wrench equipped the box targets slot 0, which holds no ammo. | `game/interact.py:366-370`, `main.py:983-990` | Compute the added amount first, then mark collected and build the message from the real number. Default a slotless box to the first unlocked ranged weapon that has room. | S |
| 1.9 | **Corrupt save can crash Continue.** `load_save` accepts any JSON value, and `apply_save` calls `.get` on `player` and `weapons` without checking they are dicts. The `version` and `level_name` fields are written but never read. | `main.py:462-469`, `:481`, `:505`, `:761-781` | Validate the top-level shape and version in `load_save`; wrap `_continue_game` so a bad file shows a message instead of a traceback. | S |
| 1.10 | **Trigger-spawned enemies vanish on load.** Enemies are saved and restored by list index. After an ambush trigger fires, the save has two extra entries; on load the trigger is marked fired, so they are never recreated. | `main.py:446-449`, `:528-543`, `:1334-1346` | Save type and position for each enemy and rebuild spawned ones, or re-run fired spawn triggers before applying enemy state. | M |
| 1.11 | **Weapon switch clears the fire cooldown.** Shotgun, switch away, switch back takes 0.6 s against a 1.0 s fire rate. | `game/weapons.py:578` | Keep per-weapon cooldowns, or do not reset on switch. | S |

## 3. Phase 2 — Make the level design function

These are the changes that turn the vertical slice into the game described in `game-idea.md`.

| # | Problem | Evidence | Fix | Effort |
|---|---|---|---|---|
| 2.1 | **Critical path is fully bypassable (verified).** Extraction at (60.5, 45.5) is reachable with only `airlock_outer`, `airlock_inner` and `maintenance` open. No locked door is on any required route, including `blast_door`. | Flood fill over `level/level1.json` | Edit the grid so each gate actually separates its zone. Add a test that asserts extraction is unreachable until each required door opens, so this cannot regress. | M |
| 2.2 | **Terminals are not puzzles.** On the power-routing terminal any choice, or pressing Enter past the choice page, completes it and unlocks the linked door. The level text says "select 2". | `main.py:1122-1153`, `game/interact.py:797-801` | Give `TerminalPage` a `correct_choice`; block page advance until a choice is made; only complete on the right one. | M |
| 2.3 | **Story beats are text only.** Terminal `comms_3` announces "SELF DESTRUCT INITIATED. 05:00 to extraction" but there is no timer. The three "encryption fragment" terminals are not tracked; only the third is linked to a door. | `level/level1.json`, `main.py:1156-1161` | Add a script dispatch table keyed on `terminal.script`. Require all three fragments for the blast door. Add a countdown state with HUD timer (the `countdown_beep` and `explosion` sounds already exist). | M |
| 2.4 | **No ammo economy (verified).** `WeaponState` starts every slot at full magazine plus `max_ammo` reserve: pistol 15/60, shotgun 6/24. Boxes cannot add anything until reserves drop. | `game/weapons.py:199-203` | Start reserves at zero and grant a small amount with each weapon pickup. Retune box counts afterwards. | S |
| 2.5 | **SMG is unobtainable; wrench pickup is redundant.** The level has no `spawn_smg`. `spawn_wrench` sits near the start but the player already owns the wrench. | `level/level1.json`, `main.py:727` | Either start unarmed and keep the wrench pickup, or delete it. Place the SMG (the armory is the obvious spot). | S |
| 2.6 | **Only one automatic checkpoint.** The `checkpoint` trigger type is implemented but the level contains none, so dying late means replaying everything unless the player saved manually. Game Over only offers "return to menu". | `main.py:1321-1323`, `level/level1.json` | Add 3–4 checkpoint triggers at zone boundaries. Add "Retry from checkpoint" on the Game Over screen. | S |
| 2.7 | **Stealth does not exist.** Enemies see 360° (the `angle` field is never used for vision), crouching does not reduce detection, and cameras raise the alarm on the first frame of contact with no warning. | `game/enemies.py:210-223`, `:255`, `game/interact.py:383-396` | Add a vision cone, a shorter detection radius while crouched, and a 1–2 s camera detection ramp with the existing `camera_alert` sound. | M |
| 2.8 | **Lean is computed and discarded.** `Q`/`C` update `_lean_value`, which nothing reads. The README lists leaning as a feature. | `game/player.py:282-298` | Offset the camera along the plane vector by `_lean_value` (with a collision check), or remove the keys and the README line. | S |
| 2.9 | **Key bindings in config are mostly ignored.** Movement, turn, crouch, sprint, lean and weapon keys are hardcoded `pygame.K_*`. Only pause, map, reload, interact and mouse-release honour `config.KEY_*`. The README says all bindings live in `config.py`. | `game/player.py:194-225`, `:283-284`, `main.py:869`, `:1116` | Resolve every `KEY_*` once at startup and pass a bindings object to `Player`. | S |
| 2.10 | **Pickups behave inconsistently.** Keycards auto-collect on contact but still show "[E] Pick up". Weapons and ammo need `E`. Picking up a weapon does not equip it. A health station is consumed even at full health. | `game/interact.py:314-317`, `:418-424`, `:670-681` | Auto-collect all floor pickups, auto-equip a newly unlocked weapon, refuse the health station at full health. | S |

## 4. Phase 3 — Enemy AI and combat feel

| # | Problem | Where | Fix | Effort |
|---|---|---|---|---|
| 3.1 | **No pathfinding.** Enemies steer in a straight line and stop at the first wall. After an alarm, a guard walked into a wall and timed out back to patrol (verified). 2 of 42 authored patrol legs cross walls. | `game/enemies.py:295-319` | Grid BFS or A* on the 64×64 map, recomputed every 0.3–0.5 s per enemy and whenever a door changes. | M |
| 3.2 | **Enemies are silent.** Guards deal hitscan damage with no gunshot or tracer; the player only sees the red flash. `guard_alert`, `guard_pain`, `heavy_roar`, `heavy_charge` and `drone_hum` are synthesized but never played. | `game/enemies.py:373-378`, `main.py:1256-1274` | Return richer events from `EnemyManager.update` (fired, alerted, hurt, roared) with positions and play them through `_sfx(name, position=...)`. | S |
| 3.3 | **Positional audio is never used.** `AudioManager.play_sound` supports pan and attenuation, but every `_sfx` call omits `position`. | `main.py:699-712` and all callers | Pass positions for enemy, door and pickup sounds. Comes almost free with 3.2. | S |
| 3.4 | **Death is instant.** `take_damage` sets `DEAD` and the sprite disappears the same frame. `AIState.DYING`, `death_timer`, `drop_chance_ammo` and `drop_chance_health` are unused. Enemy sheets are 8×4 frames but only row 0 is loaded. | `game/enemies.py:386-395`, `:469-471`, `engine/assets.py` (`sprite_frames`) | Use `DYING` with a short timer, load the remaining sheet rows per state, leave a corpse sprite, roll drops. | M |
| 3.5 | **Enemies ignore each other and the player's body.** They can stack on one cell or stand inside the player. | `game/enemies.py:315-319` | Simple circle separation in `EnemyManager.update`. | S |
| 3.6 | **Hit location is a dice roll.** Headshots are chosen by a distance-weighted random draw, not by aim. | `game/weapons.py:136-150` | Acceptable without vertical look. If mouse pitch is added later, derive the location from the vertical hit position on the sprite. | — |

## 5. Phase 4 — Rendering and presentation

### Performance

Measured profile of one gameplay frame (13.6 ms):

| Stage | Time | Note |
|---|---|---|
| `_paint_columns` | 11 ms | Python loop over 1,024 columns, with a `np.clip` call per column |
| `clear` | 3.3 ms | Full-frame broadcast fill of floor and ceiling colours |
| `present` | 0.9 ms | |
| Sprites, HUD, overlays | ~1.5 ms | |

This holds 60 fps here with about 3 ms to spare, so it will drop frames on slower machines.

| # | Change | Where | Effort |
|---|---|---|---|
| 4.1 | **Render at a lower internal resolution and scale up.** A 512×384 buffer scaled 2× with `pygame.transform.scale` roughly halves the column count and quarters the pixel work, and suits the retro look. Make the internal size a setting. This is the single largest win. | `engine/renderer.py:286-356`, `config.py` | M |
| 4.2 | Stop casting rays past `fog_full`. Beyond that distance walls are pure fog colour, yet DDA runs up to 72 steps. | `engine/renderer.py:109` onward | S |
| 4.3 | Convert the map to a NumPy array once and update it when a door changes, instead of on every frame. | `engine/renderer.py:131` (`_as_np_map`) | S |
| 4.4 | Pre-fill floor and ceiling from a cached background array (`np.copyto`) instead of two broadcast assignments. | `engine/renderer.py:89-95` | S |
| 4.5 | Cache per-frame surfaces: the weapon viewmodel is rescaled with `smoothscale` every frame; the damage flash issues 320 `draw.rect` calls; muzzle flash, hit indicator, fade and pause each allocate a full-screen alpha surface per frame; the minimap draws 4,096 rects per frame. | `main.py:1489-1492`, `:1567-1581`, `:1450`, `:1610`, `:1374`, `:1648-1654` | S |

### Visuals

| # | Problem | Fix | Effort |
|---|---|---|---|
| 4.6 | **Floor and ceiling are flat, unfogged colours.** Fogged walls end in a band that does not match the ground, which is clearly visible in `docs/screenshot.png`. | Precompute a per-row gradient toward the fog colour at the horizon. Cheap and a large visual gain. Textured floor casting is optional after 4.1. | S |
| 4.7 | **Doors look like walls.** All nine doors use cell value 8, which maps to `wall_rusted.png`. `wall_door.png` is mapped to value 99, which the level never uses. | Change door cells to 99 in the level, or map by entity. | S |
| 4.8 | **Several interactables are invisible.** Terminals draw as flat grey squares; cameras, vents and the alarm panel have no sprite at all. `wall_computer.png`, `wall_hazard.png`, `wall_ice.png` and `font_atlas.png` are in the repo but unused. | Add sprites or wall textures for each; use `wall_computer` for terminal cells. | M |
| 4.9 | **Terminal text does not wrap.** Lines are rendered as-is at 28 px in an ~844 px panel; anything over about 50 characters runs off the edge. | Word-wrap to the panel width in `_draw_terminal_overlay` (`main.py:1795-1802`). | S |
| 4.10 | **Fonts come from the host system.** `SysFont("Menlo,Courier,monospace")` gives different metrics on each OS, and the terminal box-drawing characters depend on the fallback font. | Bundle one permissively licensed monospace TTF in `assets/fonts/`. | S |
| 4.11 | **Fullscreen changes the display mode** to 1024×768 instead of scaling. There is no vsync and no pause on focus loss. | Use `pygame.SCALED | pygame.FULLSCREEN` with `vsync=1`; pause and release the mouse on `WINDOWFOCUSLOST`. | S |
| 4.12 | Pixel-art viewmodels are blurred by `smoothscale`. | Use nearest-neighbour `scale` (and cache, per 4.5). | S |

## 6. Phase 5 — Code health and tooling

| # | Item | Detail | Effort |
|---|---|---|---|
| 5.1 | **Split `main.py` (1,899 lines).** One `Game` class owns the state machine, input, save/load, level bridging, particles and every draw routine. | Suggested modules: `game/save.py`, `game/session.py` (level → objects), `ui/menus.py`, `ui/overlays.py`, `ui/world_view.py`. One class per game state with `handle_event/update/draw`. | L |
| 5.2 | **Stop reaching into private state.** `main.py` reads and writes `player._inventory`, `player._health`, `player._moving`, `weapons._mag`, `weapons._current`, `door._update_map`, `screen._build_full_text`. | Add `to_dict`/`from_dict` on `Player`, `WeaponState`, `Enemy`; add `TerminalScreen.reveal_all()`. | M |
| 5.3 | **Tests and headless runs use the real save directory.** `Game(headless=True)` reads settings from, and writes the sound cache to, `~/Library/Application Support/blacksite-echo/`. Any test that reaches a checkpoint or extraction would overwrite or delete a real save. `_save_path()` also runs `mkdir` on every call, including once per frame from the main menu. | Add a `BLACKSITE_DATA_DIR` override, resolve the path once at startup, and point tests at a temp directory. | S |
| 5.4 | **The headless smoke run never leaves the main menu.** `--headless --frames N` renders N menu frames and exits, so it exercises none of the renderer, AI or level code. | Add `--autostart` (skip menu and cutscene) and a scripted-input mode; run that in CI. | S |
| 5.5 | **No CI.** | GitHub Actions: `ruff`, `unittest`, headless autostart smoke, on Python 3.11 and latest. | S |
| 5.6 | **Dependencies.** `Pillow` is listed but never imported. Nothing is pinned. There is no `pyproject.toml`. | Drop Pillow, pin upper bounds, add `pyproject.toml` with ruff and mypy config. | S |
| 5.7 | **Dead code and unused config.** 19 constants are never read: `NUM_RAYS`, `AMBIENT_LIGHT`, `WEAPON_SLOTS`, `SMG_SUPPRESSED_NOISE`, `AI_ALERT_FADE`, and 14 `KEY_*` bindings. Also unused: `GameState.LOADING`, `death_fade`, `Player._weapons` / `add_weapon` / `has_weapon`, `Door.orientation`, `TERMINAL_PROMPTS`, `Interactable.width/height`, the unreachable `TERMINAL` branch in `_try_interact`. `AmmoPickup` reports its type as `WEAPON_PICKUP`. | Remove, or wire up where a Phase 2 item needs it. Clear the 19 pyflakes warnings in the same pass. | S |
| 5.8 | **Magic numbers.** `config.py` says "no magic numbers in game code", but enemy radius (0.25), hit radius (0.4), attack cooldowns, charge duration, switch cooldown and all screen-shake values are inline. | Move to config as they are touched. | S |
| 5.9 | **Test gaps.** No tests for the game state machine, save/load round trip through `Game`, door occupancy, noise response, terminal completion, or level integrity. | Add alongside the Phase 1 and 2 fixes. A level validator (reachability, patrol legs, entities in open cells, door cells match door entities) is the highest-value single test. | M |
| 5.10 | **Stale docs.** `plan.md` still references `/Users/james/Projects/fps-game/`, `pygame_gui`, `lighting.py`, `entities.py` and tools that do not exist. `physics.py` documents `raycast_hit` as returning a tuple; it returns a dict. | Archive `plan.md` under `docs/` or delete it; fix the docstring. | S |
| 5.11 | **Logging.** Every HUD message, save and level load goes to stdout via `print`. A missing sound name prints on every play attempt. | Switch to `logging` with a `--verbose` flag. | S |

## 7. Minor items

- Mouse clicks fire the weapon even when the mouse is not grabbed, so the click that refocuses the window shoots (`main.py:893-899`).
- Wall-mounted interactables skip the line-of-sight test, and in this level terminals and health stations sit in open cells, so they can be used through a wall within 1.5 cells (`game/interact.py:616`).
- Area triggers use distance only, so they can fire through walls (`main.py:1280-1288`).
- The vent message shows raw coordinates: "VENT — moved to (42.5, 25.5)" (`game/interact.py:471`).
- Head-bob decay (`bob_time *= 0.9`) is frame-rate dependent (`engine/camera.py`, `update_bob`).
- Audio keeps playing while paused; `_apply_mute` flattens stereo panning on all channels.
- 1,536 of 3,459 open cells (44%) are unreachable from the spawn even with every door open. Worth confirming that this is intended exterior space and not sealed-off rooms.

## 8. Suggested order

| Step | Contents | Outcome |
|---|---|---|
| 1 | Phase 1 (all), plus 5.3 and 5.4 | No known soft-locks or crashes; tests cannot touch real saves |
| 2 | 2.1, 2.4, 2.5, 2.6, then 2.2 and 2.3 | The level has to be played as designed, with scarce ammo and a real finale |
| 3 | 3.1, 3.2, 3.3, then 2.7 | Enemies that hunt, can be heard, and can be avoided |
| 4 | 4.1, 4.6, 4.7, 4.5, 4.9 | Frame-time headroom and a visibly better picture |
| 5 | 5.5, 5.6, 5.7, 5.9 | CI and a level validator guarding the above |
| 6 | 5.1, 5.2 | Refactor once behaviour is pinned by tests |

Steps 1 and 2 are mostly small, independent changes. The `main.py` split (5.1) is deliberately last: doing it before the behaviour fixes would mean refactoring code that is about to change.
