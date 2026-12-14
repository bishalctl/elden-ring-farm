"""Controller tests with synthetic windows, hotkeys, frames and uinput devices."""

import errno
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from evdev import ecodes as E

import bird
import controller
import farm
import grace
import runctl
from controller import PadSession
from vision import np

TARGET = ("0x42", (0, 0), (1600, 900))
VIEW = grace.FullscreenView(TARGET, 1, 2, 1234, 1.2)


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        self.monitor = {
            "id": 1,
            "activeWorkspace": {"id": 2},
            "specialWorkspace": {"id": 0},
            "focused": False,
            "x": 0,
            "y": 0,
            "width": 1920,
            "height": 1080,
            "scale": 1.2,
        }
        self.game = {
            "address": TARGET[0],
            "at": [0, 0],
            "size": [1600, 900],
            "class": "steam_app_1245620",
            "title": "ELDEN RING™",
            "pid": 1234,
            "hidden": False,
            "mapped": True,
            "visible": True,
            "fullscreen": 2,
            "monitor": 1,
            "workspace": {"id": 2},
        }
        self.data = {"clients": [self.game], "monitors": [self.monitor], "activewindow": {}}
        self.enterContext(patch.object(grace, "query", side_effect=self.data.get))

    def test_focus_may_move_to_another_monitor_only_in_background(self):
        self.assertEqual(grace.fullscreen_game(), VIEW)
        PadSession(VIEW, [Mock()], Mock(), True).check_view()
        with self.assertRaisesRegex(RuntimeError, "focus"):
            PadSession(TARGET, [Mock()], Mock()).check_view()
        self.monitor["focused"] = True
        self.assertIsNone(grace.fullscreen_game())
        self.data["activewindow"] = self.game
        self.assertEqual(grace.fullscreen_game(), VIEW)
        self.game["fullscreen"] = 0
        self.assertIsNone(grace.fullscreen_game())

    def test_hidden_moved_replaced_or_covered_game_stops(self):
        s = PadSession(VIEW, [Mock()], Mock(), True)
        for obj, variants in (
            (
                self.game,
                {
                    "hidden": True,
                    "mapped": False,
                    "visible": False,
                    "fullscreen": 1,
                    "class": "other",
                    "title": "launcher",
                    "address": "0x44",
                    "pid": 1235,
                    "at": [1, 0],
                    "size": [1280, 720],
                    "workspace": {"id": 1},
                },
            ),
            (
                self.monitor,
                {
                    "specialWorkspace": {"id": 4},
                    "activeWorkspace": {"id": 3},
                    "dpmsStatus": False,
                    "disabled": True,
                    "x": 1,
                    "scale": 1.0,
                },
            ),
        ):
            for key, value in variants.items():
                with (
                    self.subTest(key=key),
                    patch.dict(obj, {key: value}),
                    self.assertRaises(RuntimeError),
                ):
                    s.check_view()
        self.data["clients"].append(dict(self.game, title="overlay", pinned=True))
        with self.assertRaises(RuntimeError):
            s.check_view()

    def test_workspace_change_and_wrong_aspect(self):
        self.game["workspace"] = self.monitor["activeWorkspace"] = {"id": 9}
        with self.assertRaises(RuntimeError):
            PadSession(VIEW, [Mock()], Mock(), True).check_view()
        self.game["size"] = [1600, 1000]
        self.monitor["height"] = 1200
        self.assertIsNone(grace.fullscreen_game())


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.pad = Mock()
        self.keyboard = Mock()
        self.keyboard.active_keys.return_value = []
        self.s = PadSession(VIEW, [self.keyboard], self.pad, True)
        self.enterContext(
            patch.object(
                runctl, "STOP", Path(self.enterContext(tempfile.TemporaryDirectory())) / "STOP"
            )
        )
        self.enterContext(patch.object(runctl.select, "select", return_value=([], [], [])))
        self.view = self.enterContext(patch.object(grace, "fullscreen_game", return_value=VIEW))
        self.enterContext(
            patch.object(runctl.subprocess, "run", side_effect=AssertionError("desktop output"))
        )

    def test_virtual_device_has_no_desktop_keys_or_relative_axes(self):
        with patch.object(controller, "UInput") as create:
            controller.create_pad()
        capabilities = create.call_args.args[0]
        self.assertEqual(set(capabilities), {E.EV_KEY, E.EV_ABS})
        self.assertEqual(set(capabilities[E.EV_KEY]), bird.PAD_BUTTONS | {E.BTN_MODE})
        self.assertEqual(set(dict(capabilities[E.EV_ABS])), bird.AXES)

    def test_routing(self):
        with self.s as s:
            for key, code in (
                ("e", E.BTN_Y),
                ("q", E.BTN_B),
                ("right", E.BTN_TL),
                ("left", E.BTN_TR),
            ):
                s.tap(key, 0)
                self.assertEqual(
                    self.pad.write.call_args_list[-2:],
                    [call(E.EV_KEY, code, 1), call(E.EV_KEY, code, 0)],
                )
            for key, axis, value in (
                ("a", E.ABS_X, -32767),
                ("d", E.ABS_X, 32767),
                ("w", E.ABS_Y, -32767),
                ("s", E.ABS_Y, 32767),
            ):
                s.tap(key, 0)
                self.assertEqual(
                    self.pad.write.call_args_list[-2:],
                    [call(E.EV_ABS, axis, value), call(E.EV_ABS, axis, 0)],
                )
            with patch.object(s, "wait"):
                s.turn(40, 0)
                s.turn(0, -975)
            self.assertFalse(hasattr(s, "emit"))

    def test_f10_during_stick_motion(self):
        with self.assertRaisesRegex(RuntimeError, "F10 stop"), self.s as s:
            s.down("right")
            s.down("left")
            s.down("w")
            self.keyboard.active_keys.side_effect = [[], [E.KEY_F10]]
            s.stick(0.5, -0.5, 0.12)
        self.assertTrue(runctl.STOP.exists())
        self.assertFalse(self.s.held)
        writes = self.pad.write.call_args_list
        self.assertIn(call(E.EV_ABS, E.ABS_RX, 16384), writes)
        final = {item.args[:2]: item.args[2] for item in writes}
        self.assertTrue(final and all(v == 0 for v in final.values()))

    def test_neutralize_on_lost_view_or_keyboard(self):
        for failure in ("view", "keyboard"):
            with self.subTest(failure=failure), self.assertRaises(RuntimeError), self.s as s:
                s.down("right")
                if failure == "view":
                    self.view.return_value = None
                else:
                    self.keyboard.active_keys.side_effect = OSError(errno.ENODEV, "gone")
                s.check()
            self.assertIn(call(E.EV_KEY, E.BTN_TL, 0), self.pad.write.call_args_list)
            self.pad.reset_mock()
            self.view.return_value = VIEW

    def test_stick_centered_after_interrupted_wait(self):
        with (
            patch.object(self.s, "wait", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.s.stick(0.75, 0, 0.15)
        self.assertEqual(
            self.pad.write.call_args_list[-2:],
            [call(E.EV_ABS, E.ABS_RX, 0), call(E.EV_ABS, E.ABS_RY, 0)],
        )

    def test_approach_motion_has_fixed_deadline(self):
        with (
            patch.object(controller, "clock", side_effect=[10, 11.25]),
            patch.object(self.s, "wait") as wait,
        ):
            self.s.approach_ledge()
        self.assertEqual(wait.call_args_list, [call(1.10), call(0.25), call(1650 / 2600 - 0.40)])
        self.assertFalse(self.s.held)
        self.assertEqual(
            self.pad.write.call_args_list,
            [
                call(E.EV_ABS, E.ABS_Y, -32767),
                call(E.EV_ABS, E.ABS_RX, 0),
                call(E.EV_ABS, E.ABS_RY, 32767),
                call(E.EV_ABS, E.ABS_Y, 0),
                call(E.EV_ABS, E.ABS_RX, 0),
                call(E.EV_ABS, E.ABS_RY, 0),
            ],
        )

    def test_approach_interruption_releases_both_sticks(self):
        with (
            patch.object(self.s, "wait", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.s.approach_ledge()
        self.assertFalse(self.s.held)
        for write in self.pad.write.call_args_list[-3:]:
            self.assertEqual(write.args[2], 0)


class CrossingTests(unittest.TestCase):
    def test_late_starts_realign_and_wait_for_new_evidence(self):
        for index, phases in [(1, [11.8, 11.96, 13.39, 13.55]), (2, [14.01, 14.18, 16.23, 16.38])]:
            with self.subTest(index=index):
                tracker = farm.CrossingTracker()
                for i, phase in enumerate(phases):
                    fire = tracker.observe(phase, 0.94, 0.13, phase)
                    self.assertEqual(fire, i == 3)
                    self.assertEqual(tracker.index, index if i else 0)

    def test_passed_backup_transitions_to_last_then_expires(self):
        tracker = farm.CrossingTracker()
        for t in [12.12, 12.28, 13.55, 13.86]:
            self.assertFalse(tracker.observe(t, 0.94, 0.14, t))
        self.assertEqual(tracker.index, 2)
        self.assertFalse(tracker.observe(16.23, 0.94, 0.14, 16.23))
        self.assertFalse(tracker.observe(16.38, 0.94, 0.14, 17.9))
        self.assertEqual(tracker.index, 0)
        self.assertTrue(tracker.observe(10.68, 0.94, 0.14, 40))

    def test_reject_stale_weak_reversed_or_jumping_matches(self):
        for t, score, contrast, now in [
            (12.12, 0.8, 0.16, 0.16),
            (12.12, 0.96, 0.04, 0.16),
            (12.12, 0.96, 0.16, 1),
            (11.8, 0.96, 0.16, 0.16),
            (11.96, 0.96, 0.16, 0.16),
            (14.18, 0.96, 0.16, 0.16),
        ]:
            tracker = farm.CrossingTracker()
            self.assertFalse(tracker.observe(11.96, 0.94, 0.16, 0))
            self.assertFalse(tracker.observe(t, score, contrast, now))
            self.assertEqual(tracker.index, 0)


class CLITests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(bird.os.environ, XDG_RUNTIME_DIR=directory))
        self.enterContext(patch.object(runctl, "STOP", Path(directory) / "STOP"))
        self.keyboard = Mock()
        self.enterContext(patch.object(bird, "devices", return_value={"keyboard": [self.keyboard]}))
        self.enterContext(patch.object(bird.shutil, "which", return_value=None))
        self.enterContext(patch.object(grace, "fullscreen_game", return_value=VIEW))
        self.enterContext(patch.object(runctl.select, "select", return_value=([], [], [])))
        self.pad = self.enterContext(patch.object(controller, "create_pad"))
        self.run = self.enterContext(patch.object(farm, "run"))
        self.wait = self.enterContext(patch.object(PadSession, "wait"))

    def launch(self, *args):
        with patch.object(sys, "argv", ["bird", "farm", *args]):
            bird.main()

    def test_controller_rune_goal_has_no_timer_or_default_loop(self):
        self.keyboard.active_keys.return_value = []
        with patch.object(bird, "arm", return_value=VIEW):
            self.launch("--controller", "--background", "--runes", "3000000")
        self.assertEqual(self.run.call_args.args[1:], (None, None))
        self.assertEqual(self.run.call_args.kwargs, {"target_runes": 3000000})

    def test_invalid_rune_goals_do_not_arm(self):
        for args in (["0"], ["-1"], ["10", "--loops", "2"], ["10", "--minutes", "1"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.launch("--runes", *args)
        self.run.assert_not_called()

    def test_background_requires_pad(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.launch("--background")
        self.pad.assert_not_called()
        self.run.assert_not_called()

    def test_arms_without_focus_and_cleans_up(self):
        self.keyboard.active_keys.return_value = []
        with (
            patch.object(bird, "down", side_effect=[True, True, False]) as key,
            patch.object(grace, "window", side_effect=AssertionError("foreground guard")),
        ):
            self.launch("--controller", "--background", "--minutes", "180")
        self.assertEqual(key.call_args_list, [call([self.keyboard], E.KEY_F8)] * 3)
        session, loops, minutes = self.run.call_args.args
        self.assertIsInstance(session, PadSession)
        self.assertEqual((session.target, session.view, loops, minutes), (TARGET, VIEW, None, 180))
        self.wait.assert_called_once_with(1.5)
        self.pad.return_value.close.assert_called_once()

    def test_f10_beats_f8_even_during_resume(self):
        runctl.STOP.touch()
        with self.assertRaisesRegex(RuntimeError, "F10 stop"):
            self.launch("--controller", "--background")
        self.keyboard.read.return_value = [SimpleNamespace(type=E.EV_KEY, code=E.KEY_F10, value=1)]
        with (
            patch.object(runctl.select, "select", return_value=([self.keyboard], [], [])),
            self.assertRaisesRegex(RuntimeError, "F10 stop"),
        ):
            self.launch("--controller", "--background", "--resume")
        self.assertTrue(runctl.STOP.exists())
        self.pad.assert_not_called()
        self.run.assert_not_called()

    def test_view_change_during_f8_prevents_device_creation(self):
        self.keyboard.active_keys.return_value = [E.KEY_F8]
        with (
            patch.object(grace, "fullscreen_game", side_effect=[VIEW, None]),
            self.assertRaisesRegex(RuntimeError, "changed while arming"),
        ):
            self.launch("--controller", "--background")
        self.pad.assert_not_called()

    def test_invalid_view_cannot_arm(self):
        self.keyboard.active_keys.return_value = [E.KEY_F8]
        with (
            patch.object(grace, "fullscreen_game", return_value=None),
            self.assertRaisesRegex(RuntimeError, "fullscreen"),
        ):
            self.launch("--controller", "--background")
        self.pad.assert_not_called()

    def test_pad_closes_on_failure(self):
        with (
            patch.object(bird, "arm", return_value=TARGET),
            patch.object(grace, "window", return_value=TARGET),
        ):
            self.keyboard.active_keys.return_value = []
            self.run.side_effect = RuntimeError("guard")
            with self.assertRaisesRegex(RuntimeError, "guard"):
                self.launch("--controller")
        self.assertIsNone(self.run.call_args.args[0].view)
        self.pad.return_value.close.assert_called_once()


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.s = Mock(spec=PadSession)
        self.s.target = TARGET

    def test_no_adjustment_or_draw_without_scope(self):
        with (
            patch.object(farm, "scoped", return_value=False),
            self.assertRaisesRegex(RuntimeError, "fully open"),
        ):
            farm.scope(self.s)
        self.s.aim.assert_not_called()
        self.s.tap.assert_not_called()

    def test_shifted_patrol_and_full_draw(self):
        with (
            patch.object(farm, "scoped", return_value=True),
            patch.object(
                farm,
                "tree",
                side_effect=[np.array([20, -100]), np.array([-80, -71]), np.array([-80, -71])],
            ),
            patch.object(farm, "phase", return_value=(10.68, 0.92, 0.11)),
            patch.object(farm, "capture") as capture,
            patch.object(farm, "zoom_crop", return_value=True),
        ):
            farm.scope(self.s)
            farm.fire_when_clear(self.s)
        self.s.aim.assert_called_once_with(102, -30)
        capture.assert_any_call(TARGET, 581, 339, 229, 179, 1)
        self.s.tap.assert_called_once_with("left", 1.25)

    def test_only_draw_after_aim_and_scope_confirmation_at_each_backup(self):
        for index, samples in [
            (1, [11.80, 11.96, 13.39, 13.55]),
            (2, [14.01, 14.18, 16.23, 16.38]),
        ]:
            target = farm.CROSSINGS[index][0]

            phases = iter(samples)

            def read_phase(_, readings=phases):
                t = next(readings)
                now.return_value = t
                return t, 0.94, 0.13

            with (
                self.subTest(index=index),
                patch.object(farm, "scoped", return_value=True),
                patch.object(farm, "tree", side_effect=[farm.PAD_OFFSET, target]),
                patch.object(farm, "align") as align,
                patch.object(farm, "log"),
                patch.object(farm, "phase", side_effect=read_phase),
                patch.object(farm, "capture") as capture,
                patch.object(farm, "clock", return_value=samples[0]) as now,
                patch.object(farm, "zoom_crop", return_value=True) as zoom,
            ):
                self.s.reset_mock()
                self.assertEqual(farm.fire_when_clear(self.s)[1], index)
                align.assert_called_once_with(self.s, target)
                capture.assert_any_call(TARGET, 661 + target[0], 410 + target[1], 229, 179, 1)
                zoom.assert_called_once()
                self.s.tap.assert_called_once_with("left", 1.25)

    def test_backup_restores_view_without_retrying_at_the_old_opening(self):
        with (
            patch.object(farm, "check_arrows", return_value=True),
            patch.object(farm, "approach", return_value=(1, 215)),
            patch.object(farm, "scope"),
            patch.object(farm, "fire_when_clear", return_value=(10, 2)),
            patch.object(farm, "hit", return_value=False),
            patch.object(farm, "follow_up") as retry,
            patch.object(farm, "align", side_effect=RuntimeError("lost tree")) as align,
            self.assertRaisesRegex(RuntimeError, "lost tree"),
        ):
            farm.cycle(self.s, Mock())
        retry.assert_not_called()
        align.assert_called_once_with(self.s, (0, 0))
        self.s.turn.assert_not_called()
        self.s.down.assert_not_called()

    def test_drift_or_scope_loss_blocks_draw(self):
        with (
            patch.object(farm, "scoped", return_value=True),
            patch.object(farm, "tree", side_effect=[(0, 0), farm.PAD_OFFSET]),
            patch.object(farm, "phase", return_value=(10.68, 0.92, 0.11)),
            patch.object(farm, "capture"),
            patch.object(farm, "zoom_crop", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "drifted"):
                farm.fire_when_clear(self.s)
            with self.assertRaisesRegex(RuntimeError, "changed"):
                farm.fire_when_clear(self.s)
        self.s.tap.assert_not_called()

    def test_unverified_edge_never_gets_a_forward_correction(self):
        with (
            patch.object(farm, "ridge", side_effect=RuntimeError("missing edge")),
            self.assertRaisesRegex(RuntimeError, "missing edge"),
        ):
            farm.approach(self.s)
        self.s.approach_ledge.assert_called_once_with()
        self.s.tap.assert_not_called()

    def test_return_requires_heading_and_terrain(self):
        with (
            patch.object(farm, "direction", return_value=591),
            patch.object(farm, "compass_frame"),
            patch.object(farm.terrain, "locate", return_value=("home", -10, 1, 592)),
        ):
            with self.assertRaisesRegex(RuntimeError, "heading"):
                farm.back(self.s, -40)
            with self.assertRaisesRegex(RuntimeError, "return path"):
                farm.back(self.s, 0)
        self.s.tap.assert_not_called()

    def test_returns_at_first_rest_prompt_without_centering(self):
        with (
            patch.object(farm, "direction", return_value=591),
            patch.object(farm, "compass_frame"),
            patch.object(farm.terrain, "locate", return_value=("edge", 0, 900, 591)) as locate,
            patch.object(farm, "rest_prompt", side_effect=[False, True]) as prompt,
            patch.object(farm, "menu", return_value=True),
            patch.object(farm, "center_at_grace") as center,
        ):
            farm.back(self.s, 0)
        self.assertEqual(self.s.method_calls[:3], [call.down("s"), call.up("s"), call.tap("e")])
        self.assertEqual(prompt.call_count, 2)
        locate.assert_called_once()
        center.assert_not_called()
        self.s.turn.assert_not_called()
        self.s.stick.assert_not_called()

    def test_release_on_failed_capture_during_return(self):
        with (
            patch.object(farm, "rest_prompt", side_effect=RuntimeError("hidden")),
            self.assertRaisesRegex(RuntimeError, "hidden"),
        ):
            farm.rest(self.s, returning=True)
        self.assertEqual(self.s.method_calls, [call.down("s"), call.up("s")])

    def test_missing_prompt_stops_after_bounded_return(self):
        with (
            patch.object(farm, "rest_prompt", return_value=False),
            patch.object(farm, "clock", side_effect=[0, 1, 1.6, 1.6, 2.5]),
            self.assertRaisesRegex(RuntimeError, "prompt"),
        ):
            farm.rest(self.s, returning=True)
        self.s.up.assert_called_once_with("s")
        self.s.tap.assert_not_called()

    def test_centering_occurs_on_departure(self):
        with (
            patch.object(farm, "menu", return_value=True),
            patch.object(farm, "center_at_grace") as center,
        ):
            farm.stand(self.s)
        self.s.tap.assert_called_once_with("q")
        center.assert_called_once_with(self.s, departure=True)

    def test_confirmed_pad_position_skips_redundant_step(self):
        with patch.object(farm, "ridge", return_value=(0, 205)) as ridge:
            self.assertEqual(farm.approach(self.s), (0, 205))
        self.s.approach_ledge.assert_called_once_with()
        self.s.tap.assert_not_called()
        ridge.assert_called_once()

    def test_short_approach_still_rechecks_ledge(self):
        with (
            patch.object(farm, "ridge", side_effect=[(0, 170), (0, 175)]) as ridge,
            self.assertRaisesRegex(RuntimeError, "shooting position"),
        ):
            farm.approach(self.s)
        self.assertEqual(ridge.call_count, 2)

    def test_home_shortcut_needs_a_strong_local_match(self):
        def strong():
            yield 100, "home", -18, 12, 592, 0
            raise AssertionError("Unexpected extra view")

        with patch.object(farm.terrain, "candidates", return_value=strong()):
            self.assertEqual(farm.terrain.locate(None), ("home", -18, 12, 592))
        weak = iter([(30, "home", 0, 0, 592, 0), (90, "out3", 16, 155, 592, 0)])
        with patch.object(farm.terrain, "candidates", return_value=weak):
            self.assertEqual(farm.terrain.locate(None), ("out3", 16, 155, 592))

    def test_early_or_uncertain_phase_does_not_start_draw(self):
        with (
            patch.object(farm, "scoped", return_value=True),
            patch.object(farm, "tree", return_value=farm.PAD_OFFSET),
            patch.object(
                farm,
                "phase",
                side_effect=[
                    (8.5, 0.96, 0.12),
                    (10.53, 0.93, 0.11),
                    (10.68, 0.8, 0.08),
                    (10.68, 0.96, 0.01),
                    (10.68, 0.96, 0.11),
                ],
            ) as phase,
            patch.object(farm, "capture"),
            patch.object(farm, "zoom_crop", return_value=True),
        ):
            farm.fire_when_clear(self.s)
        self.assertEqual(phase.call_count, 5)
        self.s.tap.assert_called_once_with("left", 1.25)
