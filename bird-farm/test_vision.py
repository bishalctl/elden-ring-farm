import unittest
from unittest.mock import patch

import bird
import grace
from vision import Counter, Patrol, arrows_available, cv, np, read_total


class VisionTests(unittest.TestCase):
    def test_second_monitor_is_read_only(self):
        monitor = {
            "id": 0,
            "activeWorkspace": {"id": 1},
            "specialWorkspace": {"id": 0},
            "focused": False,
        }
        game = {
            "class": "steam_app_1245620",
            "title": "ELDEN RING™",
            "mapped": True,
            "fullscreen": 2,
            "hidden": False,
            "monitor": 0,
            "workspace": {"id": 1},
            "at": [1600, 0],
            "size": [2048, 1152],
            "address": "0x1",
        }
        answers = {"activewindow": {}, "clients": [game], "monitors": [monitor]}
        with patch.object(grace, "query", side_effect=answers.get):
            target = grace.visible_game()
            self.assertEqual(target, ("0x1", (1600, 0), (2048, 1152)))
            with self.assertRaises(RuntimeError):
                grace.check(target)
            monitor["activeWorkspace"]["id"] = 2
            self.assertIsNone(grace.visible_game())

    def test_two_runs(self):
        counter = Counter()
        for value in [64018, None, 77263, None, 90508]:
            for _ in range(4):
                counter.observe(value)
        self.assertEqual((counter.increases, counter.gained), (2, 26490))

    def test_no_input_access(self):
        import tempfile

        with (
            tempfile.TemporaryDirectory() as runtime,
            patch.dict("os.environ", XDG_RUNTIME_DIR=runtime),
            patch("sys.argv", ["bird", "watch"]),
            patch("bird.devices") as devices,
            patch("vision.watch") as run,
        ):
            bird.main()
            run.assert_called_once()
            devices.assert_not_called()

    def test_count_confirmed_increases(self):
        counter = Counter()
        for balance in [64018] * 3 + [None, 64099, 64888, 75056, None, 75056, 75056]:
            counter.observe(balance)
        self.assertEqual(counter.gained, 0)
        self.assertIn("11,038", counter.observe(75056))
        for balance in [75056] * 3 + [None] + [0] * 4:
            counter.observe(balance)
        self.assertEqual((counter.increases, counter.gained), (1, 11038))

    def test_primary_arrows(self):
        hud = np.zeros((76, 64, 3), np.uint8)
        hud[[7, 70], 5:57] = 180
        self.assertIsNone(arrows_available(hud))
        white = (255, 255, 255)
        cv.ellipse(hud, (46, 55), (5, 9), 0, 0, 360, white, 2)
        self.assertFalse(arrows_available(hud))
        # 10, then 1, then an obscured slot.
        cv.line(hud, (31, 46), (31, 64), white, 2)
        cv.line(hud, (27, 64), (35, 64), white, 2)
        self.assertTrue(arrows_available(hud))
        hud[42:69] = np.roll(hud[42:69], 15, axis=1)
        self.assertTrue(arrows_available(hud))
        hud[7] = 0
        self.assertIsNone(arrows_available(hud))

    def test_arrow_spacing_uses_centers_for_wide_four_and_narrow_one(self):
        hud = np.zeros((76, 64, 3), np.uint8)
        hud[[7, 70], 5:57] = 180
        hud[46:66, 33:35] = 255
        hud[57:59, 24:38] = 255
        hud[46:66, 46:49] = 255
        hud[64:66, 43:52] = 255
        self.assertTrue(arrows_available(hud))
        # A mark well outside the tens position cannot authorize a shot.
        hud[43:68, 21:39] = 0
        hud[46:66, 21:28] = 255
        self.assertIsNone(arrows_available(hud))

    def test_faint_stroke_in_fifty_is_not_zero(self):
        hud = np.zeros((76, 64, 3), np.uint8)
        hud[[7, 70], 5:57] = 180
        cv.ellipse(hud, (47, 55), (5, 9), 0, 0, 360, (255, 255, 255), 2)
        # Reproduce the split in the leading 5 at the live HUD threshold.
        hud[46:49, 27:37] = 255
        hud[48:56, 27:29] = 255
        hud[51, 27:29] = (129, 145, 158)
        hud[54:57, 27:36] = 255
        hud[56:64, 34:37] = 255
        hud[63:66, 27:36] = 255
        self.assertTrue(arrows_available(hud))
        hud[43:68, 21:39] = 0
        self.assertFalse(arrows_available(hud))

    def test_rune_count_retries_an_extra_ocr_digit(self):
        hud = np.zeros((160, 360, 3), np.uint8)
        hud[80:120, 27:29] = 255
        hud[80:120, 290:292] = 255
        for x in range(184, 274, 15):
            hud[92:112, x : x + 14] = 255
        with patch("vision.subprocess.run") as run:
            from subprocess import CompletedProcess

            run.side_effect = [
                CompletedProcess([], 0, b"7292493"),
                CompletedProcess([], 0, b"792493"),
            ]
            self.assertEqual(read_total(hud, []), 792493)
            self.assertEqual(run.call_count, 2)
        with patch("vision.subprocess.run") as run:
            run.return_value.stdout = b"7292493"
            self.assertIsNone(read_total(hud, []))

    def test_empty_hud(self):
        with patch("vision.subprocess.run") as run:
            self.assertIsNone(read_total(np.zeros((160, 360, 3), np.uint8), []))
            run.assert_not_called()

    def test_patrol(self):
        for blocked in [True, False]:
            detector = Patrol()
            view = np.full((240, 600, 3), 200, np.uint8)
            if blocked:
                for x in range(101, 160, 10):
                    view[:, x : x + 5] = 50
            for i in range(10):
                self.assertFalse(detector.observe(view, i * 0.5))
            cues = []
            for j in range(6):
                moved = view.copy()
                cv.rectangle(moved, (100 + j, 80), (160 + j, 160), (70, 70, 70), -1)
                cues.append(detector.observe(moved, 5 + j * 0.2))
            self.assertEqual(sum(cues), int(not blocked))
            self.assertFalse(detector.observe(np.zeros_like(view), 7))
            self.assertEqual(detector.streak, 0)
