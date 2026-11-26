"""Phase 3 flow tests: enemy event audio, positional sfx, drops, pause, warn-once."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
_TMP = tempfile.mkdtemp(prefix="blacksite-p3-")
os.environ["BLACKSITE_DATA_DIR"] = _TMP

import pygame  # noqa: E402

import main  # noqa: E402
from game.audio import AudioManager  # noqa: E402
from game.interact import AmmoPickup, Door, HealthPickup, InteractableManager  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="blacksite-p3-case-")
        os.environ["BLACKSITE_DATA_DIR"] = self._tmp
        self.game = main.Game(headless=True)
        self.game._start_new_game()
        self.game.state = main.GameState.PLAYING
        self.sfx = mock.Mock()
        self.game._sfx = self.sfx

    def tearDown(self) -> None:
        pygame.quit()
        os.environ["BLACKSITE_DATA_DIR"] = _TMP
        shutil.rmtree(self._tmp, ignore_errors=True)

    def feed(self, *events: dict) -> None:
        self.game.enemies.drain_events = lambda: list(events)
        self.game._play_enemy_events()


class EnemyEventSounds(_Base):
    def test_fired_is_positional_and_quieter(self) -> None:
        self.feed({"type": "fired", "kind": "guard", "x": 3.0, "y": 4.0})
        name, pos, vol = self.sfx.call_args.args
        self.assertEqual((name, pos), ("pistol_shot", (3.0, 4.0)))
        self.assertLess(vol, 1.0)

    def test_simple_mappings(self) -> None:
        cases = {"hurt": "guard_pain", "died": "enemy_death",
                 "roared": "heavy_roar", "charge": "heavy_charge"}
        for etype, sound in cases.items():
            with self.subTest(etype):
                self.sfx.reset_mock()
                self.feed({"type": etype, "kind": "heavy", "x": 1.5, "y": 2.5})
                self.sfx.assert_called_once()
                self.assertEqual(self.sfx.call_args.args[:2], (sound, (1.5, 2.5)))

    def test_alert_sound_per_kind(self) -> None:
        for kind, sound in {"guard": "guard_alert", "drone": "drone_hum",
                            "heavy": "heavy_roar"}.items():
            with self.subTest(kind):
                self.game._alert_last.clear()
                self.sfx.reset_mock()
                self.feed({"type": "alerted", "kind": kind, "x": 5.0, "y": 6.0})
                self.assertEqual(self.sfx.call_args.args[:2], (sound, (5.0, 6.0)))

    def test_alert_rate_limited_per_kind(self) -> None:
        g = self.game
        evt = {"type": "alerted", "kind": "guard", "x": 1.0, "y": 1.0}
        g.game_time = 10.0
        self.feed(evt, evt)
        self.assertEqual(self.sfx.call_count, 1)
        g.game_time = 10.5
        self.feed(evt)
        self.assertEqual(self.sfx.call_count, 1)
        self.feed({"type": "alerted", "kind": "drone", "x": 1.0, "y": 1.0})
        self.assertEqual(self.sfx.call_count, 2)       # other kind unaffected
        g.game_time = 11.6
        self.feed(evt)
        self.assertEqual(self.sfx.call_count, 3)

    def test_missing_drain_events_is_safe(self) -> None:
        self.game.enemies = SimpleNamespace()
        self.game._play_enemy_events()
        self.sfx.assert_not_called()

    def test_fire_no_longer_plays_death_sound(self) -> None:
        import inspect
        self.assertNotIn('"enemy_death"', inspect.getsource(main.Game._fire))


class Drops(_Base):
    def test_ammo_drop_spawns_pickup(self) -> None:
        mgr = self.game.interactables
        n = len(mgr.objects)
        self.feed({"type": "drop", "kind": "guard", "x": 7.5, "y": 8.5, "item": "ammo"})
        obj = mgr.objects[-1]
        self.assertEqual(len(mgr.objects), n + 1)
        self.assertIsInstance(obj, AmmoPickup)
        self.assertEqual((obj.x, obj.y, obj.rounds, obj.weapon_slot), (7.5, 8.5, 10, None))
        self.assertTrue(obj.save_id)

    def test_health_drop_spawns_pickup(self) -> None:
        mgr = self.game.interactables
        self.feed({"type": "drop", "kind": "heavy", "x": 2.5, "y": 3.5, "item": "health"})
        obj = mgr.objects[-1]
        self.assertIsInstance(obj, HealthPickup)
        self.assertEqual(obj.amount, 25)

    def test_dropped_pickups_do_not_break_save_state(self) -> None:
        self.feed({"type": "drop", "kind": "guard", "x": 2.5, "y": 3.5, "item": "health"},
                  {"type": "drop", "kind": "guard", "x": 2.5, "y": 3.5, "item": "ammo"})
        state = self.game.interactables.serialize_state()
        self.assertIsInstance(state, dict)
        fresh = main.build_interactables(self.game.level, self.game.world_map)
        fresh.apply_state(state, self.game.world_map)   # unknown ids are ignored


class HealthPickupRules(_Base):
    def place(self) -> HealthPickup:
        p = self.game.player
        pick = HealthPickup(x=p.x, y=p.y, amount=25)
        self.game.interactables.add_object(pick)
        return pick

    def test_full_health_not_collected(self) -> None:
        pick = self.place()
        self.game._collect_pickups()
        self.assertFalse(pick.collected)

    def test_collects_when_hurt_and_caps(self) -> None:
        p = self.game.player
        p.take_damage(10)
        pick = self.place()
        before = p.health
        self.game._collect_pickups()
        self.assertTrue(pick.collected)
        self.assertEqual(p.health, p.max_health)
        self.assertLess(p.health - before, 25.0 + 1e-9)
        self.sfx.assert_any_call("pickup", (pick.x, pick.y))

    def test_collects_full_amount_when_badly_hurt(self) -> None:
        p = self.game.player
        p.take_damage(60)
        self.place()
        before = p.health
        self.game._collect_pickups()
        self.assertAlmostEqual(p.health - before, 25.0)

    def test_not_collected_twice_and_never_prompts(self) -> None:
        p = self.game.player
        p.take_damage(60)
        self.place()
        self.game._collect_pickups()
        h = p.health
        self.game._collect_pickups()
        self.assertEqual(p.health, h)
        mgr = InteractableManager()
        mgr.add_object(HealthPickup(x=p.x + 0.5, y=p.y))
        self.assertIsNone(mgr.check_interaction(p, self.game.world_map))


class PositionalSfx(_Base):
    def test_door_sfx_positional(self) -> None:
        g = self.game
        door = next(o for o in g.interactables.objects if isinstance(o, Door))
        g.interactables.check_interaction = lambda *a, **k: door
        g.interactables.interact = lambda *a, **k: None
        g._try_interact()
        self.sfx.assert_called_with("door", (door.x, door.y))

    def test_alarm_position_helper(self) -> None:
        mgr = InteractableManager()
        self.assertIsNone(mgr.alarm_position())
        from game.interact import AlarmPanel
        mgr.add_object(AlarmPanel(x=4.5, y=5.5))
        self.assertEqual(mgr.alarm_position(), (4.5, 5.5))


class AudioBehaviour(unittest.TestCase):
    def setUp(self) -> None:
        self.audio = AudioManager(use_placeholder=True)

    def tearDown(self) -> None:
        self.audio.cleanup()

    def test_missing_sound_warns_once_per_name(self) -> None:
        with self.assertLogs("game.audio", level="WARNING") as cm:
            for _ in range(3):
                self.audio.play_sound("no_such_sound")
            self.audio.play_sound("other_missing")
        self.assertEqual(len(cm.output), 2)

    def test_existing_sound_does_not_warn(self) -> None:
        with self.assertNoLogs("game.audio", level="WARNING"):
            self.audio.play_sound("pistol_shot", volume=0.5)

    def test_volume_scales_channel_volume(self) -> None:
        ch = mock.Mock()
        ch.get_busy.return_value = False
        self.audio._channel_pool = [ch]
        self.audio.play_sound("pistol_shot", volume=1.0)
        full = ch.set_volume.call_args.args[0]
        self.audio.play_sound("pistol_shot", volume=0.5)
        self.assertAlmostEqual(ch.set_volume.call_args.args[0], full * 0.5)

    def test_pause_resume_call_mixer(self) -> None:
        with mock.patch("pygame.mixer.pause") as p, mock.patch("pygame.mixer.unpause") as u, \
                mock.patch("pygame.mixer.music.pause") as mp, \
                mock.patch("pygame.mixer.music.unpause") as mu:
            self.audio.pause()
            p.assert_called_once()
            mp.assert_called_once()
            self.audio.resume()
            u.assert_called_once()
            mu.assert_called_once()


class PauseFlow(_Base):
    def test_pause_and_resume_via_keys(self) -> None:
        g = self.game
        g.audio = mock.Mock()
        g._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=g.k_pause))
        self.assertEqual(g.state, main.GameState.PAUSED)
        g.audio.pause.assert_called_once()
        g._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
        self.assertEqual(g.state, main.GameState.PLAYING)
        g.audio.resume.assert_called_once()

    def test_resume_menu_item_and_quit_to_menu(self) -> None:
        g = self.game
        g.audio = mock.Mock()
        g._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=g.k_pause))
        g._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))  # Resume
        self.assertEqual(g.audio.resume.call_count, 1)
        g._handle_keydown(pygame.event.Event(pygame.KEYDOWN, key=g.k_pause))
        g._return_to_main_menu()
        self.assertEqual(g.audio.resume.call_count, 2)

    def test_terminal_does_not_pause_audio(self) -> None:
        g = self.game
        g.audio = mock.Mock()
        g.state = main.GameState.TERMINAL
        g._update_terminal(0.016)
        g.audio.pause.assert_not_called()


if __name__ == "__main__":
    unittest.main()
