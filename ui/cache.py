"""Per-game cache of prebuilt UI surfaces."""

from __future__ import annotations

from typing import Any, Callable

import pygame

from ui.theme import solid


class UICache:
    """Holds reusable surfaces so per-frame drawing allocates nothing."""

    def __init__(self) -> None:
        self.surfaces: dict[Any, pygame.Surface] = {}
        self.minimap_surf: pygame.Surface | None = None
        self.minimap_map: list[list[int]] | None = None
        self.wrap_cache: tuple[Any, list[tuple[int, int]]] | None = None

    def cached(self, key: Any, build: Callable[[], pygame.Surface]) -> pygame.Surface:
        surf = self.surfaces.get(key)
        if surf is None:
            surf = build()
            self.surfaces[key] = surf
        return surf

    def blit_tint(self, screen: pygame.Surface, color: tuple[int, int, int], alpha: int) -> None:
        """Blit a cached full-screen solid colour at *alpha* (0-255)."""
        size = screen.get_size()
        tint = self.cached(("tint", color, size), lambda: solid(size, color))
        tint.set_alpha(max(0, min(255, alpha)))
        screen.blit(tint, (0, 0))

    def scanlines(self, size: tuple[int, int], alpha: int) -> pygame.Surface:
        def build() -> pygame.Surface:
            overlay = pygame.Surface(size, pygame.SRCALPHA)
            for y in range(0, size[1], 3):
                pygame.draw.line(overlay, (0, 0, 0, alpha), (0, y), (size[0], y), 1)
            return overlay

        return self.cached(("scan", alpha, size), build)
