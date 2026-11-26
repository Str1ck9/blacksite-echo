"""Key-binding helpers: map config key labels to pygame keycodes."""

from __future__ import annotations

import pygame

# SDL key names differ from the short labels used in config.py.
KEY_ALIASES: dict[str, str] = {
    "lctrl": "left ctrl", "rctrl": "right ctrl",
    "lshift": "left shift", "rshift": "right shift",
    "lalt": "left alt", "ralt": "right alt",
}


def resolve_key(name: str, default: int) -> int:
    """Map a config key label (e.g. 'escape', 'lctrl') to a pygame keycode.

    Returns *default* if the label is unknown or not a string.
    """
    try:
        return pygame.key.key_code(KEY_ALIASES.get(name.lower(), name.lower()))
    except (ValueError, TypeError, AttributeError):
        return default
