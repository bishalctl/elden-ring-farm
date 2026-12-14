"""Vision for a stationary camera at Palace Approach Ledge-Road."""

import ctypes
import shutil
import subprocess
import time
import zlib  # noqa: F401 -- load the interpreter's libz first on NixOS
from collections import deque
from pathlib import Path

import grace

# Wheel dependencies live outside the normal dynamic loader search path on NixOS.
if shutil.which("gcc"):
    runtime = subprocess.check_output(["gcc", "-print-file-name=libstdc++.so.6"], text=True).strip()
    if runtime.startswith("/"):
        ctypes.CDLL(runtime)

import cv2 as cv
import numpy as np

cv.setNumThreads(1)


def capture(target, x, y, width, height, scale):
    """Crop in coordinates of a 1280x720 reference view."""
    if grace.visible_game() != target:
        raise RuntimeError("Game view changed. Stopped.")
    _, (left, top), (w, h) = target
    if abs(w / h - 16 / 9) > 0.02:
        raise RuntimeError("Use a 16:9 game viewport for the HUD detector.")
    box = f"{left + round(x * w / 1280)},{top + round(y * h / 720)} {round(width * w / 1280)}x{round(height * h / 720)}"
    frame = subprocess.check_output(
        ["grim", "-s", str(scale * 1280 / w), "-g", box, "-t", "ppm", "-"], timeout=2
    )
    if grace.visible_game() != target:
        raise RuntimeError("Game view changed. Stopped.")
    im = cv.imdecode(np.frombuffer(frame, np.uint8), cv.IMREAD_COLOR)
    if im is None:
        raise RuntimeError("Could not decode the game view.")
    return cv.resize(im, (width * scale, height * scale))


class Patrol:
    """Estimate where a moving dark silhouette is visible against the red lake."""

    def __init__(self):
        self.history = deque()
        self.previous = None
        self.streak = 0
        self.last_cue = -100
        self.box = None

    def observe(self, image, now):
        red = cv.GaussianBlur(image[:, :, 2], (5, 5), 0)
        if self.history:
            diff = cv.absdiff(red, self.history[-1][1])
            if (diff > 24).mean() > 0.19 or np.median(diff) > 10:
                self.history.clear()
                self.streak = 0
                self.previous = None
        while self.history and self.history[0][0] < now - 20:
            self.history.popleft()
        if not self.history or now - self.history[-1][0] >= 0.45:
            self.history.append((now, red))
        if len(self.history) < 6:
            return False
        # The second brightest sample suppresses momentary reflections and retains
        # foreground branches when the bird passes behind them.
        hi = np.zeros_like(red)
        background = hi
        for _, sample in self.history:
            background = cv.max(background, cv.min(hi, sample))
            hi = cv.max(hi, sample)
        dark = cv.threshold(cv.subtract(background, red), 32, 255, cv.THRESH_BINARY)[1]
        dark = cv.morphologyEx(dark, cv.MORPH_OPEN, np.ones((4, 4), np.uint8))
        blobs = cv.dilate(dark, np.ones((8, 8), np.uint8))
        stats = cv.connectedComponentsWithStats(blobs)[2][1:]
        self.box = None
        for x, y, w, h, area in sorted(stats, key=lambda s: -int(s[-1])):
            if not (1200 <= area <= 17000 and 29 <= w <= 155 and 45 <= h <= 185):
                continue
            patch = background[y : y + h, x : x + w]
            # A high fraction of persistent dark pixels indicates tree cover.
            if (patch < 101).mean() > 0.125 or np.median(patch) < 150:
                continue
            if (dark[y : y + h, x : x + w] > 0).mean() < 0.23:
                continue
            self.box = (x, y, w, h)
            break
        if self.box is None:
            self.streak = 0
            self.previous = None
            return False
        x, y, w, h = self.box
        center = (x + w / 2, y + h / 2)
        if (
            self.previous
            and abs(center[0] - self.previous[0]) < 32
            and abs(center[1] - self.previous[1]) < 32
        ):
            self.streak += 1
        else:
            self.streak = 1
        self.previous = center
        if self.streak == 3 and now - self.last_cue > 10:
            self.last_cue = now
            return True
        return False


def engine():
    binary = shutil.which("tesseract")
    if not binary:
        binary = next(iter(sorted(Path("/nix/store").glob("*-tesseract-*/bin/tesseract"))), None)
    if not binary:
        raise RuntimeError("Tesseract is required for reading runes.")
    data = Path(__file__).resolve().parent / ".venv/tessdata"
    cmd = [str(binary), "stdin", "stdout"]
    if (data / "eng.traineddata").is_file():
        cmd += ["--tessdata-dir", str(data)]
    return cmd + ["--psm", "7", "-c", "tessedit_char_whitelist=0123456789"]


def arrows_available(hud):
    """Check the primary slot only. Return None if its frame or count is unclear."""
    if hud.shape != (76, 64, 3):
        raise ValueError("Expected a 64x76 primary arrow slot.")
    # Gold horizontal frame lines persist even as the terrain behind them changes.
    white = hud.min(axis=2)
    for y in (7, 70):
        if (white[y - 2 : y + 3, 5:57] > 90).sum(axis=1).max() < 30:
            return None

    # The two right-aligned digits are 15 px apart. Ignore the small bright
    # fragments of the arrow icon above and to the left of the count.
    count = white[43:68, 21:56]
    digits = (count > 145).astype("uint8")
    # The thin vertical stroke of 5 can lose a row at this threshold,
    # leaving only the 0 in 50. Bridge short vertical gaps only where
    # there is a faint stroke. Never join neighboring digits horizontally.
    closed = cv.morphologyEx(digits, cv.MORPH_CLOSE, np.ones((3, 1), "uint8"))
    digits = closed & (count > 115)
    _, labels, stats, _ = cv.connectedComponentsWithStats(digits)
    glyphs = sorted(
        (x, y, w, h, i)
        for i, (x, y, w, h, area) in enumerate(stats[1:], 1)
        if 17 <= h <= 23 and 6 <= w <= 15 and area >= 40
    )
    if len(glyphs) not in (1, 2):
        return None
    x, y, w, h, i = glyphs[-1]
    if not 29 <= x + w <= 34:
        return None
    if len(glyphs) == 2:
        # A trailing zero in 10, 20, etc. is still usable ammunition.
        # Compare centers because a narrow 1 can start 19 px after a wide 4.
        left, _, width, _, _ = glyphs[0]
        spacing = (x + w / 2) - (left + width / 2)
        return True if 13 <= spacing <= 18 else None

    # Only zero has a clear opening extending almost the full glyph height.
    # Test for a continuous gap between strokes so thin edges may be broken.
    mask = labels[y : y + h, x : x + w] == i
    gap = (
        ~mask
        & np.maximum.accumulate(mask, axis=1)
        & np.maximum.accumulate(mask[:, ::-1], axis=1)[:, ::-1]
    )
    longest = cv.connectedComponentsWithStats(gap.astype("uint8"))[2][1:, cv.CC_STAT_HEIGHT]
    return int(longest.max(initial=0)) < 0.70 * h


def read_total(hud, cmd):
    """Read white numerals only when the HUD border and glyphs look intact."""
    image = cv.cvtColor(hud, cv.COLOR_BGR2GRAY)
    if image.shape != (160, 360):
        raise ValueError("Expected a 360x160 HUD crop.")
    if any((image[80:120, x : x + 7] > 145).sum() < 28 for x in (26, 290)):
        return None
    # A single threshold can split a glyph in Tesseract even when the HUD
    # contains six intact digits. Retry while preserving the glyph-count guard.
    for threshold in (140, 130, 150, 120, 160):
        value = _read_digits(image[84:119, 91:282], cmd, threshold)
        if value is not None:
            return value
    return None


def _read_digits(crop, cmd, threshold):
    digits = cv.threshold(crop, threshold, 255, cv.THRESH_BINARY)[1]
    x, y, w, h = cv.boundingRect(digits)
    if not (17 <= h <= 26 and 181 <= x + w <= 187 and w >= 6):
        return None
    # One connected component per digit in this HUD font. Reject truncated OCR.
    stats = cv.connectedComponentsWithStats(digits)[2][1:]
    count = sum(16 <= s[3] <= 26 and 5 <= s[2] <= 17 for s in stats)
    if not 1 <= count <= 10 or count != len(stats):
        return None
    text = cv.resize(255 - digits[y : y + h, x : x + w], None, fx=3, fy=3)
    text = cv.copyMakeBorder(text, 20, 20, 20, 20, cv.BORDER_CONSTANT, value=255)
    out = subprocess.run(
        cmd,
        input=cv.imencode(".png", text)[1].tobytes(),
        capture_output=True,
        timeout=2,
        check=True,
    )
    value = out.stdout.strip()
    if len(value) == count and value.isdigit():
        return int(value)
    return None


class Counter:
    def __init__(self):
        self.recent = deque(maxlen=3)
        self.total = None
        self.gained = 0
        self.increases = 0

    def observe(self, value):
        self.recent.append(value)
        if (
            value is None
            or len(self.recent) < 3
            or len(set(self.recent)) != 1
            or value == self.total
        ):
            return None
        last, self.total = self.total, value
        if last is None:
            return f"Starting balance {value:,}"
        if value < last:
            return f"Balance dropped to {value:,}. Counting from here."
        self.gained += value - last
        self.increases += 1
        return f"+{value - last:,} runes  ·  balance {value:,}  ·  gained {self.gained:,}"


def notify(message):
    print(message, flush=True)
    if shutil.which("notify-send"):
        subprocess.Popen(
            ["notify-send", "-t", "2600", "Palace Approach", message],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def watch():
    cmd = engine()
    print(
        "Watching for Elden Ring. Ctrl+C stops. Fullscreen on a second monitor works.",
        flush=True,
    )
    target = None
    deadline = time.monotonic() + 180
    while not target:
        target = grace.visible_game()
        if time.monotonic() > deadline:
            raise RuntimeError("Timed out waiting for Elden Ring.")
        time.sleep(0.1)
    counter, patrol = Counter(), Patrol()
    next_read = 0
    try:
        while grace.visible_game() == target:
            start = time.monotonic()
            view = capture(target, 360, 20, 600, 240, 1)
            if patrol.observe(view, start):
                notify("Possible opening by the tree. Check the bird.")
            if start >= next_read:
                message = counter.observe(read_total(capture(target, 1100, 640, 180, 80, 2), cmd))
                if message:
                    notify(message)
                next_read = start + 0.55
            time.sleep(max(0, start + 0.18 - time.monotonic()))
    finally:
        print(f"Stopped. {counter.increases} stable increases, {counter.gained:,} runes gained.")
