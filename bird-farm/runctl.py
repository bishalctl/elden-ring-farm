"""Foreground-only controls for the calibrated farm."""

import select
import subprocess
import time
from pathlib import Path

from evdev import ecodes as E

import grace
import hotkeys
from vision import capture

clock = time.monotonic
STOP = Path(__file__).with_name("STOP")


class Session:
    def __init__(self, target, keyboards):
        if not keyboards:
            raise RuntimeError("No F10 key available")
        self.target = target
        self.held = []
        self.keys = keyboards

    def __enter__(self):
        self.check()
        return self

    def __exit__(self, *args):
        failed = []
        for key in self.held[::-1]:
            try:
                self.up(key)
            except (OSError, subprocess.SubprocessError):
                failed.append(key)
        if failed:
            raise RuntimeError("Could not release controls. Check " + ", ".join(failed))

    def check(self):
        # Also catch short taps while a frame was being captured.
        pending = select.select(self.keys, [], [], 0)[0]
        if STOP.exists() or hotkeys.pressed(self.keys, E.KEY_F10, pending):
            STOP.touch()
            raise RuntimeError("F10 stop active. Return to Grace and add --resume when ready.")
        grace.check(self.target)

    def wait(self, seconds):
        end = clock() + seconds
        while True:
            self.check()
            if clock() >= end:
                return
            time.sleep(min(0.02, max(0, end - clock())))

    def emit(self, *args):
        subprocess.run(
            ["ydotool", *map(str, args)], stdout=subprocess.DEVNULL, check=True, timeout=0.6
        )

    def send(self, key, isdown):
        if key in ("left", "right", "middle"):
            self.emit(
                "click",
                "-D",
                "0",
                hex((0x40 if isdown else 0x80) + ("left", "right", "middle").index(key)),
            )
        else:
            self.emit("key", "-d", "0", f"{getattr(E, 'KEY_' + key.upper())}:{int(isdown)}")

    def down(self, key):
        self.check()
        self.held.append(key)
        self.send(key, True)

    def up(self, key):
        self.send(key, False)
        if key in self.held:
            self.held.remove(key)

    def tap(self, key, seconds=0.08):
        self.down(key)
        try:
            self.wait(seconds)
        finally:
            self.up(key)

    def turn(self, x, y):
        self.check()
        self.emit("mousemove", "--", int(x), int(y))

    def frame(self):
        self.check()
        im = capture(self.target, 0, 0, 1280, 720, 1)
        self.check()
        return im
