"""Local simulations only. No game, screen capture or input devices."""

import errno
import sys
import tempfile
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import bird
import farm
import hotkeys
import runctl
from vision import cv, np


def ledge(y):
    im = np.zeros((720, 1280, 3), np.uint8)
    im[69:84, 586:599, 1] = farm.WEST
    im[y - 33 : y + 32, 523:693, 1] = farm.RIDGE
    return im


class VisionTests(unittest.TestCase):
    def test_split_light_needs_north_confirmation(self):
        im = ledge(214)
        im[65:87, 545:811, 1] = farm.template("compass_test")
        self.assertEqual(farm.west_position(im), 589)
        im[65:87, 680:811, 1] = 0
        self.assertIsNone(farm.west_position(im))

    def test_wait_for_compass_without_moving(self):
        s = Mock()
        im = ledge(214)
        s.frame.side_effect = [im * 0, im * 0, im]
        self.assertEqual(farm.direction(farm.compass_frame(s)), 592)
        self.assertEqual(s.wait.call_count, 2)
        s.tap.assert_not_called()
        s.turn.assert_not_called()

    def test_no_motion_without_compass(self):
        s = Mock()
        s.frame.return_value = ledge(205) * 0
        with self.assertRaisesRegex(RuntimeError, "West compass"):
            farm.back(s, 0)
        s.tap.assert_not_called()
        s.turn.assert_not_called()

    @patch.object(farm.terrain, "edge_check", return_value=True)
    def test_near_mark_no_extra_step(self, check):
        s = Mock()
        s.frame.return_value = ledge(225)
        self.assertEqual(farm.approach(s), (0, 225))
        s.tap.assert_called_once_with("w", 1.545)

    def test_terrain_match_with_changed_stains(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        crop = cv.imread(str(farm.DATA / "edge-test.jpg"))
        im[110:580, 220:1090] = crop
        im[69:84, 586:599, 1] = farm.WEST
        cv.circle(im, (375, 342), 81, (30, 10, 195), -1)
        self.assertEqual(farm.ridge(im), (46, 158))
        self.assertFalse(farm.terrain.edge_check(im, -59, 240))

    def test_start_from_both_sides_of_grace(self):
        for pose, key in [
            (("out2", 2, 382, 592), "s"),
            (("rear1", 4, -224, 592), "w"),
            (("home", -131, 2, 592), "a"),
            (("home", 94, 2, 592), "d"),
        ]:
            with (
                patch.object(farm, "menu", return_value=False),
                patch.object(farm, "orient"),
                patch.object(farm, "prompt", return_value=True),
                patch.object(farm.terrain, "locate", side_effect=[pose, ("home", 0, 0, 592)]),
            ):
                s = Mock()
                farm.acquire(s, Mock())
                self.assertEqual(s.tap.call_count, 1)
                self.assertEqual(s.tap.call_args.args[0], key)

    def test_unknown_ground_no_walking(self):
        with (
            patch.object(farm, "menu", return_value=False),
            patch.object(farm, "orient", return_value=ledge(167) * 0),
        ):
            s = Mock()
            with self.assertRaises(RuntimeError):
                farm.acquire(s, Mock())
            s.tap.assert_not_called()

    def test_no_advance_on_wrong_mark(self):
        for selection in [np.s_[585:634], np.s_[100:400]]:
            im = ledge(154)
            im[selection] = 0
            s = Mock()
            s.frame.return_value = im
            with self.assertRaises(RuntimeError):
                farm.approach(s)
            s.tap.assert_called_once_with("w", 1.545)

    @patch.object(farm.terrain, "edge_check", return_value=True)
    def test_one_correction_max(self, check):
        s = Mock()
        s.frame.return_value = ledge(130)
        with self.assertRaises(RuntimeError):
            farm.approach(s)
        self.assertEqual(s.tap.call_args_list, [call("w", 1.545), call("w", 0.19)])

    def test_fall_needs_descent(self):
        def simulate(positions):
            track = farm.Fall()
            for i, y in enumerate(positions):
                im = np.zeros((169, 224, 3), np.uint8)
                im[y : y + 10, 80:98, 2] = 166
                if track.step(im, 3.93 + i * 0.1):
                    return True
            return False

        self.assertFalse(simulate([110] * 7))
        self.assertFalse(simulate([120, 100, 76, 50, 37]))
        self.assertTrue(simulate([25, 37, 60, 85, 100, 124]))

    def test_health_bar_ignores_scattered_red(self):
        im = np.zeros((410, 400, 3), np.uint8)
        im[101:126, ::2, 2] = 220
        self.assertFalse(farm.bar(im))
        im[156:159, 100:190, 2] = 200
        self.assertTrue(farm.bar(im))

    def test_track_recognizes_crossing(self):
        j = np.argmin(abs(farm.TIMES - 10.53))
        sample = (farm.MODEL[j] * 32 + 131).clip(0, 255).astype("uint8")
        im = cv.resize(cv.cvtColor(sample, cv.COLOR_GRAY2BGR), (229, 179))
        t, score, contrast = farm.phase(im)
        self.assertTrue(10.48 < t < 11.05 and score > 0.69 and contrast > 0.045)
        self.assertLess(farm.phase(im * 0)[1], 0.69)

    def test_stationary_retry_only_in_scope(self):
        def frame(x):
            a = np.zeros((410, 400, 3), np.uint8)
            a[182:225, 113 + x : 155 + x, 2] = farm.BIRD
            return a

        stable = [frame(0) for _ in range(5)]
        self.assertIsNone(farm.stationary(stable))
        with patch.object(farm, "zoom_crop", return_value=True):
            self.assertEqual(farm.stationary(stable), (0, 0))
            self.assertIsNone(farm.stationary(stable + [frame(11)]))


class RunnerTests(unittest.TestCase):
    def test_farm_cli_only_runs_after_arming(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            stack.enter_context(patch.dict(bird.os.environ, XDG_RUNTIME_DIR=directory))
            stack.enter_context(patch.object(sys, "argv", ["bird", "farm", "--minutes", "120"]))
            stack.enter_context(patch.object(bird, "devices", return_value={"keyboard": ["input"]}))
            stack.enter_context(patch.object(bird.shutil, "which", return_value="ydotool"))
            stack.enter_context(patch.object(runctl, "STOP", bird.Path(directory) / "STOP"))
            session = stack.enter_context(patch.object(runctl, "Session"))
            launch = stack.enter_context(patch.object(farm, "run"))
            arm = stack.enter_context(patch.object(bird, "arm", side_effect=RuntimeError("cancel")))
            with self.assertRaisesRegex(RuntimeError, "cancel"):
                bird.main()
            launch.assert_not_called()
            arm.side_effect = None
            arm.return_value = "game"
            bird.main()
            session.assert_called_once_with("game", ["input"])
            launch.assert_called_once_with(
                session.return_value.__enter__.return_value, None, 120, target_runes=None
            )

    def test_never_rest_on_message(self):
        s = Mock()
        with (
            patch.object(farm, "capture", return_value=ledge(220)[565:650, 390:900]),
            patch.object(farm, "clock", side_effect=[0, 1]),
        ):
            with self.assertRaisesRegex(RuntimeError, "prompt"):
                farm.rest(s)
            s.tap.assert_not_called()

    def test_stops_release_held_buttons(self):
        s = runctl.Session("target", [Mock()])
        with patch.object(s, "send") as send, patch.object(s, "check"):
            with self.assertRaises(RuntimeError), s:
                s.down("right")
                s.down("left")
                raise RuntimeError("guard")
            self.assertEqual(send.call_args_list[-2:], [call("left", False), call("right", False)])
            self.assertFalse(s.held)

    def test_filter_controller_and_mouse_keyboard_interfaces(self):
        for vendor, product, expected in [
            (0x2DC8, 0x310B, True),
            (0x2DC8, 0x6013, True),
            (0x373B, 0x1278, True),
            (0x3434, 0xD031, False),
        ]:
            info = SimpleNamespace(bustype=runctl.E.BUS_USB, vendor=vendor, product=product)
            self.assertEqual(hotkeys.auxiliary(info), expected)

    def test_disconnect_during_arm(self):
        lost, real = Mock(), Mock()
        lost.active_keys.side_effect = OSError(errno.ENODEV, "No such device")
        real.active_keys.return_value = [runctl.E.KEY_F8]
        keys = [lost, real]
        self.assertTrue(bird.down(keys, runctl.E.KEY_F8))
        self.assertEqual(keys, [real])

    def test_disconnect_during_farm_keeps_working_stop(self):
        lost, real = Mock(), Mock()
        lost.read.side_effect = OSError(errno.ENODEV, "No such device")
        real.active_keys.side_effect = [[], [runctl.E.KEY_F10]]
        s = runctl.Session("game", [lost, real])
        with (
            patch.object(runctl.select, "select", side_effect=[([lost], [], []), ([], [], [])]),
            patch.object(runctl, "STOP") as stop,
            patch.object(runctl.grace, "check"),
        ):
            stop.exists.return_value = False
            s.check()
            self.assertEqual(s.keys, [real])
            with self.assertRaisesRegex(RuntimeError, "F10 stop"):
                s.check()
            stop.touch.assert_called_once()

    def test_no_keyboard_releases_controls(self):
        k = Mock()
        k.active_keys.side_effect = [[], [], OSError(errno.ENODEV, "No such device")]
        s = runctl.Session("game", [k])
        with (
            patch.object(runctl.select, "select", return_value=([], [], [])),
            patch.object(runctl, "STOP") as stop,
            patch.object(runctl.grace, "check"),
            patch.object(s, "send") as send,
        ):
            stop.exists.return_value = False
            with self.assertRaisesRegex(RuntimeError, "Last F10"), s:
                s.down("right")
                s.check()
            self.assertEqual(send.call_args_list, [call("right", True), call("right", False)])

    def test_other_errors_propagate(self):
        k = Mock()
        k.active_keys.side_effect = PermissionError(errno.EACCES, "denied")
        with self.assertRaises(PermissionError):
            bird.down([k], runctl.E.KEY_F10)

    def test_short_f10_tap_latches_stop(self):
        keyboard = Mock()
        keyboard.read.return_value = [
            SimpleNamespace(type=runctl.E.EV_KEY, code=runctl.E.KEY_F10, value=1)
        ]
        with (
            patch.object(runctl.select, "select", return_value=([keyboard], [], [])),
            patch.object(runctl, "STOP") as stop,
        ):
            stop.exists.return_value = False
            with self.assertRaises(RuntimeError):
                runctl.Session("target", [keyboard]).check()
            stop.touch.assert_called_once()

    def test_already_reached_target_never_moves(self):
        s = Mock()
        with (
            patch.object(farm, "engine"),
            patch.object(farm, "menu", return_value=False),
            patch.object(farm, "balance", return_value=3000000),
            patch.object(farm, "acquire") as acquire,
        ):
            farm.run(s, target_runes=3000000)
            acquire.assert_not_called()

    def test_target_is_absolute_and_checks_before_next_departure(self):
        for start, totals in [
            (3000010, []),
            (2999999, [3000000]),
            (2980000, [2980000, 2993245, 3006490]),
        ]:
            with ExitStack() as stack:
                for name in ("engine", "stand", "acquire", "rest", "log"):
                    stack.enter_context(patch.object(farm, name))
                stack.enter_context(patch.object(farm, "menu", return_value=True))
                stack.enter_context(patch.object(farm, "balance", return_value=start))
                cycle = stack.enter_context(patch.object(farm, "cycle", side_effect=totals))
                farm.run(Mock(), target_runes=3000000)
                self.assertEqual(cycle.call_count, len(totals))

    def simulate(self, totals):
        with ExitStack() as stack:
            for name in ("log", "engine", "stand", "acquire", "rest", "balance", "cycle"):
                fake = stack.enter_context(patch.object(farm, name))
                if name == "balance":
                    fake.return_value = 100
                if name == "cycle":
                    fake.side_effect = totals
            farm.run(Mock(), loops=len(totals))
            self.assertEqual(farm.cycle.call_count, len(totals))

    def test_stop_at_grace_before_departure_when_empty_or_unclear(self):
        for readings in ([False, False], [None] * 4, [True, False, True, False]):
            s = Mock()
            with (
                patch.object(farm, "capture") as capture,
                patch.object(farm, "arrows_available", side_effect=readings),
                patch.object(farm, "approach") as approach,
                self.assertRaisesRegex(RuntimeError, "arrow"),
            ):
                farm.cycle(s, Mock())
            approach.assert_not_called()
            s.tap.assert_not_called()
            capture.assert_called_with(s.target, 32, 642, 32, 38, 2)

    def test_last_arrow_suppresses_retry_and_allows_return(self):
        for available in (False, None, True):
            s = Mock()
            with (
                patch.object(farm, "gap"),
                patch.object(farm, "stationary", return_value=(2, 3)),
                patch.object(farm, "check_arrows", return_value=available),
                patch.object(farm, "zoom_crop", return_value=True),
                patch.object(farm, "hit", return_value=True),
            ):
                result = farm.follow_up(s, 42)
            if available:
                s.tap.assert_called_once_with("left", 1.25)
            else:
                self.assertEqual(result, (42, (0, 0)))
                s.turn.assert_not_called()
                s.tap.assert_not_called()

    def test_rest_can_refill_before_next_departure(self):
        s = Mock()
        with (
            patch.object(farm, "capture"),
            patch.object(farm, "arrows_available", side_effect=[False, False, None, True, True]),
        ):
            self.assertFalse(farm.check_arrows(s))
            self.assertTrue(farm.check_arrows(s))

    def test_misses_and_recovery(self):
        self.simulate([100, 100, 200, 200, 300])
        with self.assertRaisesRegex(RuntimeError, "Three resets"):
            self.simulate([100] * 3)
        with self.assertRaisesRegex(RuntimeError, "decreased"):
            self.simulate([80])
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.simulate([None])


if __name__ == "__main__":
    unittest.main()
