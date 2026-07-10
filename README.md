# BLACKSITE: ECHO

A retro tactical first-person shooter built on a **from-scratch software raycasting engine** — no 3D hardware, no game engine. Just Python, [pygame](https://www.pygame.org/), and NumPy doing Wolfenstein-3D-style DDA raycasting into a framebuffer, one ray per screen column.

> *Signal originated deep below the surface. Command lost contact with the recon team 6 hours ago. You are the last operative in range. Get in. Find the source. Extract.*

![Gameplay screenshot](docs/screenshot.png)

## Features

- **Software raycaster** — vectorized NumPy DDA, fisheye-corrected perpendicular distance, textured wall strips, distance fog, and a per-column z-buffer for sprite occlusion.
- **Billboard sprites** — camera-facing, depth-sorted, fog-shaded, alpha-composited, animated from sprite sheets, and grounded to the floor.
- **First-person weapons** — melee wrench, pistol, shotgun (shell-by-shell reload), and full-auto SMG, each with its own viewmodel, recoil, spread, noise radius, and ammo economy.
- **Enemy AI** — drones, guards, and a charging heavy, driven by a line-of-sight + hearing state machine (idle → patrol → alert → chase → attack → search).
- **Interaction & puzzles** — keycard-locked doors, terminals with typewriter text and branching prompts, health stations, vents, security cameras, and alarms.
- **Positional audio** — every sound effect is procedurally synthesized with NumPy (no audio assets), panned and attenuated by listener position, and cached to disk for fast startup.
- **Full game loop** — main menu, settings, intro cutscene, pause, checkpoints with atomic save/load, game-over, and level-complete flow.
- **Headless mode** — runs windowless for CI/benchmarking (`--headless --frames N`).

## Tech stack

Python 3.11+ · [pygame-ce](https://pyga.me/) · NumPy · Pillow (procedural texture fallback)

## Getting started

```bash
git clone git@github.com:Str1ck9/blacksite-echo.git
cd blacksite-echo

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python main.py                      # play
python main.py --headless --frames 120   # windowless smoke/benchmark
```

## Controls

| Action | Key |
|--------|-----|
| Move | `W` `A` `S` `D` |
| Look | Mouse (arrow keys as fallback) |
| Sprint / Crouch | `LShift` / `LCtrl` |
| Lean left / right | `Q` / `C` |
| Fire | Left mouse |
| Reload | `R` |
| Weapons 1–4 | `1` `2` `3` `4` |
| Interact | `E` |
| Toggle minimap | `M` |
| Release/grab mouse | `Tab` |
| Pause | `Esc` |

Key bindings live in [`config.py`](config.py) alongside every other tunable (weapon stats, enemy stats, fog, movement) — no magic numbers in game code.

## Project layout

```
main.py            State machine, input, HUD polish, save/load, weapon viewmodel
config.py          All tunable constants and key bindings
engine/            Rendering core
  renderer.py        DDA raycaster + textured wall painter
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
  interact.py        Doors, terminals, pickups, cameras, alarms
  audio.py           Procedural SFX synthesis + positional mixing
level/             Level data + JSON loader
tools/             Manual smoke harness
tests/             Unittest suite
```

## Testing

Standard-library `unittest` — no test-runner dependency:

```bash
python -m unittest discover -s tests -v
```

For a live rendering sanity check:

```bash
python tools/smoke_renderer.py            # windowed
python tools/smoke_renderer.py --headless # 60-frame benchmark
```

## License

Released into the public domain under [The Unlicense](LICENSE) — copy, modify,
sell, redistribute, or do anything you want with it, no attribution required.
