# BLACKSITE: ECHO

[![CI](https://github.com/Str1ck9/blacksite-echo/actions/workflows/ci.yml/badge.svg)](https://github.com/Str1ck9/blacksite-echo/actions/workflows/ci.yml)

A retro tactical first-person shooter built on a **from-scratch software raycasting engine** — no 3D hardware, no game engine. Just Python, [pygame](https://www.pygame.org/), and NumPy doing Wolfenstein-3D-style DDA raycasting into a framebuffer, one ray per screen column.

> *Signal originated deep below the surface. Command lost contact with the recon team 6 hours ago. You are the last operative in range. Get in. Find the source. Extract.*

![Gameplay screenshot](docs/screenshot.png)

## Features

- **Half-resolution software raycaster** - vectorized NumPy DDA rendered at half resolution and scaled up, fisheye-corrected, textured walls, distance fog with a fogged floor, and a per-column z-buffer for sprite occlusion.
- **Billboard sprites** - camera-facing, depth-sorted, fog-shaded, alpha-composited, and grounded to the floor.
- **First-person weapons** - melee wrench, pistol, shotgun (shell-by-shell reload), and full-auto SMG, each with its own recoil, spread, noise radius, and ammo economy.
- **Stealth and enemy AI** - drones, guards, and a charging heavy with vision cones, line-of-sight and hearing (gunshots draw investigators), and a state machine (idle, patrol, alert, chase, attack, search). Enemies use grid pathfinding to navigate around walls and doors.
- **Security cameras** - cameras sweep the level and detect the player, raising alarms.
- **Terminal puzzles** - keycard-locked doors, terminals with typewriter text and branching prompts, health stations, vents, and alarms.
- **Self-destruct finale** - a timed countdown sequence before extraction.
- **Checkpoints with retry** - atomic save/load, checkpoint respawn on death, and retry from game-over.
- **Positional audio** - every sound effect is procedurally synthesized with NumPy (no audio assets), panned and attenuated by listener position, and cached to disk.
- **Full game loop** - main menu, settings, intro cutscene, pause, game-over, and level-complete flow.
- **Headless mode** - runs windowless for CI and benchmarking.

## Tech stack

Python 3.11+ - [pygame-ce](https://pyga.me/) (>=2.5, <3) - NumPy (>=1.26, <3)

## Getting started

```bash
git clone git@github.com:Str1ck9/blacksite-echo.git
cd blacksite-echo

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python main.py                      # play
```

### CLI flags

| Flag | Effect |
|------|--------|
| `--headless` | Run without a window or audio device (dummy SDL drivers). |
| `--frames N` | Exit after N frames (useful with `--headless`). |
| `--autostart` | Skip the menu and intro and start the level immediately. |
| `--seed N` | Seed the RNG for reproducible runs. |
| `--verbose` | Enable debug logging. |

Example: `python main.py --headless --autostart --frames 120`

### Environment variables

| Variable | Effect |
|----------|--------|
| `BLACKSITE_DATA_DIR` | Override the directory used for saves, settings, and the audio cache. Tests and CI point this at a temp directory. |

## Controls

| Action | Key |
|--------|-----|
| Move | `W` `A` `S` `D` |
| Look | Mouse (left/right arrow keys as fallback) |
| Sprint / Crouch | `LShift` / `LCtrl` |
| Lean left / right | `Q` / `C` |
| Fire | Left mouse |
| Reload | `R` |
| Weapons 1-4 | `1` `2` `3` `4` |
| Interact | `E` |
| Toggle minimap | `M` |
| Release/grab mouse | `Tab` |
| Pause | `Esc` |

Key bindings live in [`config.py`](config.py) (`KEY_*`) alongside every other tunable (weapon stats, enemy stats, fog, movement).

## Project layout

```
main.py            Entry point, CLI, state machine, input (being split into game/ and ui/)
config.py          All tunable constants and key bindings
engine/            Rendering core
  renderer.py        DDA raycaster + textured wall painter, fog floor
  camera.py          Player pose, view vectors, head-bob
  sprites.py         Billboard sprite compositing + z-occlusion
  textures.py        PNG walls with procedural fallback
  assets.py          Cached image loader (headless-safe)
  hud.py             CRT HUD: health, ammo, crosshair, scanlines, vignette
game/              Gameplay systems
  player.py          Movement, collision, stamina, damage
  physics.py         Collision + raycast utilities
  weapons.py         Hitscan combat, ammo, reload, recoil
  enemies.py         Enemy AI state machine + manager
  pathfinding.py     Grid pathfinding for enemies
  bindings.py        Key binding resolution from config.KEY_*
  interact.py        Doors, terminals, pickups, cameras, alarms
  audio.py           Procedural SFX synthesis + positional mixing
  save.py            Save/load (being added by the main.py split)
  session.py         Per-run game session state (being added by the main.py split)
ui/                Menus, HUD screens, and overlays (being added by the main.py split)
level/             Level data + JSON loader
tools/             Dev utilities
  smoke_renderer.py  Renderer smoke test / benchmark
  level_check.py     Level validator (reachability, doors, keycards)
  gen_prop_sprites.py  Generates prop sprite assets
tests/             Unittest suite
docs/              Screenshot and the historical original build plan
```

## Development

```bash
pip install -r requirements-dev.txt      # runtime deps + ruff + mypy

ruff check .                             # lint (config in pyproject.toml)
python -m unittest discover -s tests -v  # tests (standard-library unittest)

python tools/smoke_renderer.py --headless  # 60-frame rendering benchmark
python tools/level_check.py                # validate the level data
```

Tests run against a temporary `BLACKSITE_DATA_DIR`, so they never touch real saves.

### CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request, on Python 3.11 and 3.13 (Ubuntu, dummy SDL drivers): ruff, the unit tests, headless smoke runs of the game (menu and autostart), and the renderer smoke test. All steps, including ruff, are blocking.

## License

Released into the public domain under [The Unlicense](LICENSE) — copy, modify,
sell, redistribute, or do anything you want with it, no attribution required.
