import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import bird
import grace
from bird import E

TARGET = ("0x1", (0, 0), (2048, 1152))
MENU = set(range(400))


def route():
    return {
        "mode": "keyboard",
        "menu": list(MENU),
        "size": list(TARGET[2]),
        "seconds": 8,
        "away": 1.2,
        "events": [
            [0.1, E.EV_KEY, E.KEY_W, 1],
            [0.8, E.EV_KEY, E.KEY_W, 0],
            [1, E.EV_REL, E.REL_X, -45],
            [2, E.EV_KEY, E.BTN_LEFT, 1],
            [2.5, E.EV_KEY, E.BTN_LEFT, 0],
        ],
    }


class Tests(unittest.TestCase):
    def test_sample(self):
        header = b"P6\n320 360\n255\n"
        frame = bytearray([20] * 320 * 360 * 3)
        for i in range(40, 240, 18):
            offset = (320 * i + 40) * 3
            frame[offset : offset + 120 * 3] = bytes([180]) * 120 * 3
        with (
            patch.object(grace, "window", return_value=TARGET),
            patch.object(grace.subprocess, "check_output", return_value=header + frame) as grim,
        ):
            reference = grace.sample(TARGET)
            self.assertIn("81,82 512x576", grim.call_args.args[0])
        self.assertTrue(grace.matches(reference, reference))
        self.assertFalse(grace.matches(reference, set()))
        self.assertFalse(grace.matches(set(), set()))
        self.assertFalse(grace.matches(reference, {p + 320 * 4 for p in reference}))

    def test_focus(self):
        with patch.object(grace, "window", return_value=None), self.assertRaises(RuntimeError):
            grace.check(TARGET)

    def test_pad_deadman(self):
        pad = route()
        pad.update(
            mode="pad",
            events=[
                [1, E.EV_KEY, E.BTN_EAST, 1],
                [1.2, E.EV_KEY, E.BTN_EAST, 0],
                [2, E.EV_ABS, E.ABS_RX, -20000],
            ],
        )
        with self.assertRaises(ValueError):
            bird.validate(pad)
        pad["events"].append([3, E.EV_ABS, E.ABS_RX, 0])
        bird.validate(pad)

    def test_validation(self):
        bird.validate(route())
        for invalid in [
            [1, E.EV_KEY, E.KEY_LEFTMETA, 1],
            [1, E.EV_KEY, E.KEY_F10, 1],
            [float("nan"), E.EV_REL, 0, 1],
            [5, E.EV_REL, 0, 1],
            [1, E.EV_REL, 1, 10000],
        ]:
            r = route()
            r["events"][2] = invalid
            with self.assertRaises(ValueError):
                bird.validate(r)

    def test_save_preserves_previous(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(bird, "ROUTE", Path(directory) / "route.json"),
        ):
            bird.save(route())
            previous = bird.ROUTE.read_bytes()
            r = route()
            r["events"].pop()
            with self.assertRaises(ValueError):
                bird.save(r)
            self.assertEqual(previous, bird.ROUTE.read_bytes())
            self.assertEqual(0o600, bird.ROUTE.stat().st_mode & 0o777)

    def test_record_from_open_menu(self):
        dev = Mock()
        dev.path = "mock"
        dev.read.return_value = [
            Mock(type=E.EV_KEY, code=code, value=value, timestamp=Mock(return_value=t))
            for code, value, t in [
                (E.KEY_ESC, 1, 0.1),
                (E.KEY_ESC, 0, 0.3),
                (E.KEY_F8, 1, 0.4),
                (E.KEY_E, 1, 5),
                (E.KEY_E, 0, 5.1),
            ]
        ]
        ticks = [0.0]
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(bird, "clock", lambda: ticks[0]))
            stack.enter_context(patch.object(bird.time, "time", lambda: ticks[0]))
            stack.enter_context(
                patch.object(bird.time, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + 1))
            )
            stack.enter_context(patch.object(grace, "window", return_value=TARGET))
            stack.enter_context(
                patch.object(grace, "sample", side_effect=[MENU, MENU, set(), MENU])
            )
            stack.enter_context(patch.object(bird, "InputDevice", return_value=dev))
            stack.enter_context(
                patch.object(bird, "down", lambda k, c: c == E.KEY_F8 and ticks[0] == 7)
            )
            stack.enter_context(
                patch.object(bird.select, "select", lambda *args: ([dev] if ticks[0] == 6 else [],))
            )
            stack.enter_context(patch.object(bird, "report"))
            save = stack.enter_context(patch.object(bird, "save"))
            ui = stack.enter_context(patch.object(bird, "UInput"))
            bird.record({"keyboard": [dev], "mouse": []}, "keyboard", TARGET)
            r = save.call_args.args[0]
            bird.validate(r)
            self.assertEqual(len(r["events"]), 4)
            self.assertEqual(r["seconds"], 7)
            ui.assert_not_called()

    def test_still_in_menu_midway(self):
        r = route()
        r["events"][-1][0] = 6
        dev = Mock()
        ticks = [0.0]
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(bird, "clock", lambda: ticks[0]))
            stack.enter_context(
                patch.object(bird.time, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + s))
            )
            stack.enter_context(patch.object(grace, "window", return_value=TARGET))
            stack.enter_context(patch.object(grace, "sample", return_value=MENU))
            with self.assertRaisesRegex(RuntimeError, "Still at Grace"):
                bird.play_once(r, lambda *_: dev, [], TARGET)
            dev.write.assert_called_with(E.EV_KEY, E.BTN_LEFT, 0)

    def test_stop(self):
        keyboard = Mock()
        keyboard.active_keys.return_value = [E.KEY_F10]
        with self.assertRaisesRegex(RuntimeError, "F10"):
            bird.guard([keyboard], TARGET)

    def test_interrupted_release(self):
        r = route()
        r["events"][0][0] = 0
        device = Mock()
        with (
            patch.object(bird, "guard", side_effect=[None, RuntimeError("stop")]),
            self.assertRaises(RuntimeError),
        ):
            bird.play_once(r, lambda *_: device, [], TARGET)
        self.assertEqual(
            [c.args for c in device.write.call_args_list],
            [(E.EV_KEY, E.KEY_W, 1), (E.EV_KEY, E.KEY_W, 0)],
        )

    def test_playback(self):
        keyboard, mouse = Mock(), Mock()
        ticks = [0.0]
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(bird, "clock", lambda: ticks[0]))
            stack.enter_context(
                patch.object(bird.time, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + s))
            )
            stack.enter_context(patch.object(grace, "window", return_value=TARGET))
            stack.enter_context(patch.object(grace, "sample", return_value=MENU))
            stack.enter_context(patch.object(bird, "report"))
            stack.enter_context(patch.object(bird, "UInput", side_effect=[keyboard, mouse]))
            bird.replay({"keyboard": []}, route(), TARGET, 2)
            self.assertEqual(keyboard.write.call_count, 4)
            self.assertEqual(mouse.write.call_count, 6)
            self.assertAlmostEqual(ticks[0], 17, places=2)
            keyboard.close.assert_called_once()
            mouse.close.assert_called_once()

    def test_bad_start(self):
        with (
            patch.object(grace, "sample", return_value=set()),
            patch.object(bird, "output") as output,
        ):
            with self.assertRaises(RuntimeError):
                bird.replay({}, route(), TARGET, 3)
            output.assert_not_called()

    def test_practice_no_devices_written(self):
        frames = [MENU, MENU, set(), set(), MENU, MENU]
        with (
            patch.object(grace, "sample", side_effect=frames),
            patch.object(bird, "wait_until"),
            patch.object(bird, "report") as report,
            patch.object(bird, "UInput") as ui,
        ):
            bird.practice([], TARGET, 1, 11038)
            ui.assert_not_called()
            self.assertIn("11,038", report.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
