"""Top-level game state machine states."""

from __future__ import annotations

from enum import Enum, auto


class GameState(Enum):
    MAIN_MENU = auto()
    PLAYING = auto()
    PAUSED = auto()
    GAME_OVER = auto()
    LEVEL_COMPLETE = auto()
    TERMINAL = auto()
    CUTSCENE = auto()
    SETTINGS = auto()
