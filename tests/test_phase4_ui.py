"""Phase 4 UI tests: text wrapping, cached surfaces, minimap cache, focus pause, prop sprites."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
_TMP = tempfile.mkdtemp(prefix="blacksite-p4-")
os.environ["BLACKSITE_DATA_DIR"] = _TMP

import pygame  # noqa: E402

import main  # noqa: E402
from engine import assets  # noqa: E402
from game.interact import Door  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


class WrapTests(unittest.TestCase):
    @staticmethod
    def measure(s: str) -> int:
        return len(s) * 10

    def wrap(self, text: str, width: int = 100) -> list[str]:
        return [text[a:b] for a, b in main.wrap_spans(text, self.measure, width)]

    def test_long_line_wraps_within_width(self) -> None:
        lines = self.wrap("the quick brown fox jumps over the lazy dog " * 3)
        self.assertGreater(len(lines), 3)
        self.assertTrue(all(self.measure(line) <= 100 for line in lines))
        self.assertEqual(" ".join(lines).split(), ("the quick brown fox jumps over the lazy dog " * 3).split())

    def test_explicit_newlines_preserved(self) -> None:
        self.assertEqual(self.wrap("a\n\nb"), ["a", "", "b"])

    def test_overlong_word_is_split(self) -> None:
        lines = self.wrap("x" * 35)
        self.assertEqual(lines, ["x" * 10, "x" * 10, "x" * 10, "x" * 5])

    def test_prefix_reveal_does_not_reflow(self) -> None:
        text = "alpha beta gamma delta epsilon zeta eta theta\nline two is here"
        spans = main.wrap_spans(text, self.measure, 100)
        for n in range(len(text) + 1):
            rendered = [text[a:min(b, n)] for a, b in spans if a <= n]
            # every fully revealed line equals the final layout line
            for (a, b), line in zip(spans, rendered):
                if b <= n:
                    self.assertEqual(line, text[a:b])

    def test_font_wrap(self) -> None:
        pygame.font.init()
        font = pygame.font.Font(None, 28)
        lines = main.wrap_text("word " * 80, font, 300)
        self.assertTrue(all(font.size(line)[0] <= 300 for line in lines))


class GameCaseBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="blacksite-p4case-")
        os.environ["BLACKSITE_DATA_DIR"] = self._tmp
        self.game = main.Game(headless=True)
        self.game._start_new_game()
        self.game.state = main.GameState.PLAYING
        self.game.transition_alpha = self.game.transition_target = 0.0

    def tearDown(self) -> None:
        pygame.quit()
        os.environ["BLACKSITE_DATA_DIR"] = _TMP
        shutil.rmtree(self._tmp, ignore_errors=True)

    def frame(self) -> None:
        self.game._update(1 / 60)
        self.game._draw()


class CacheTests(GameCaseBase):
    def test_overlay_surfaces_reused(self) -> None:
        g = self.game
        g.damage_flash_time = 0.3
        g.muzzle_flash_time = 0.05
        g.hit_indicator_time = 1.0
        self.frame()
        first = dict(g.ui.surfaces)
        self.assertTrue(any(k[0] == "vignette" for k in first))
        self.assertTrue(any(k[0] == "vm" for k in first))
        g.damage_flash_time = 0.3
        g.muzzle_flash_time = 0.05
        g.hit_indicator_time = 1.0
        self.frame()
        for key, surf in first.items():
            self.assertIs(g.ui.surfaces[key], surf)

    def test_minimap_cached_and_invalidated_on_door_change(self) -> None:
        g = self.game
        g.show_map = True
        self.frame()
        surf = g.ui.minimap_surf
        self.assertIsNotNone(surf)
        self.frame()
        self.assertIs(g.ui.minimap_surf, surf)
        door = next(o for o in g.interactables.objects if isinstance(o, Door))
        cx, cy = int(door.x), int(door.y)
        g.world_map[cy][cx] = 0 if g.world_map[cy][cx] else 5
        self.frame()
        self.assertIsNot(g.ui.minimap_surf, surf)

    def test_terminal_overlay_wraps_without_error(self) -> None:
        g = self.game
        term = g.interactables._terminals and next(iter(g.interactables._terminals.values()))
        term.pages[0].lines = ["word " * 80]
        term.interact()
        g.state = main.GameState.TERMINAL
        for _ in range(5):
            term.term_screen.update(0.5)
            g._draw()
        self.assertIsNotNone(g.ui.wrap_cache)
        self.assertGreater(len(g.ui.wrap_cache[1]), 1)


class FocusTests(GameCaseBase):
    def test_focus_lost_pauses_when_playing(self) -> None:
        g = self.game
        pygame.event.post(pygame.event.Event(pygame.WINDOWFOCUSLOST))
        g._pump_events()
        self.assertEqual(g.state, main.GameState.PAUSED)
        self.assertEqual(g.menu_options[0], "Resume")
        self.assertFalse(g.mouse_grabbed)

    def test_focus_lost_ignored_elsewhere(self) -> None:
        g = self.game
        g.state = main.GameState.MAIN_MENU
        g._on_focus_lost()
        self.assertEqual(g.state, main.GameState.MAIN_MENU)


class PropSpriteTests(GameCaseBase):
    def test_prop_sprites_load_64x64_rgba(self) -> None:
        for name in assets.PROP_SPRITES:
            arr = assets.prop_sprite(name)
            self.assertIsNotNone(arr, name)
            self.assertEqual(arr.shape, (64, 64, 4))
            self.assertTrue(arr[..., 3].any())
            self.assertEqual(int(arr[0, 0, 3]), 0)   # transparent corner

    def test_cameras_property(self) -> None:
        self.assertIs(self.game.interactables.cameras, self.game.interactables._cameras)
        self.assertGreater(len(self.game.interactables.cameras), 0)


if __name__ == "__main__":
    unittest.main()
