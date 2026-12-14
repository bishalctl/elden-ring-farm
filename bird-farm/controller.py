"""Virtual Xbox-compatible gamepad for the screen-guided runner."""

import math

from evdev import AbsInfo, UInput
from evdev import ecodes as E

import grace
from runctl import ControlSession, clock

STICKS = (E.ABS_X, E.ABS_Y, E.ABS_RX, E.ABS_RY)
MOVEMENT = {
    "w": (E.ABS_Y, -32767),
    "s": (E.ABS_Y, 32767),
    "a": (E.ABS_X, -32767),
    "d": (E.ABS_X, 32767),
}
BUTTONS = {"right": E.BTN_TL, "left": E.BTN_TR, "e": E.BTN_Y, "q": E.BTN_B}


def create_pad():
    axes = [(axis, AbsInfo(0, -32768, 32767, 16, 128, 0)) for axis in STICKS]
    axes.extend((axis, AbsInfo(0, 0, 255, 0, 0, 0)) for axis in (E.ABS_Z, E.ABS_RZ))
    axes.extend((axis, AbsInfo(0, -1, 1, 0, 0, 0)) for axis in (E.ABS_HAT0X, E.ABS_HAT0Y))
    buttons = [
        E.BTN_A,
        E.BTN_B,
        E.BTN_X,
        E.BTN_Y,
        E.BTN_TL,
        E.BTN_TR,
        E.BTN_SELECT,
        E.BTN_START,
        E.BTN_MODE,
        E.BTN_THUMBL,
        E.BTN_THUMBR,
    ]
    return UInput(
        {E.EV_KEY: buttons, E.EV_ABS: axes},
        name="Bird farm Xbox 360 Controller",
        vendor=0x045E,
        product=0x028E,
        version=0x114,
        bustype=E.BUS_USB,
        phys="bird-farm/virtual",
    )


class PadSession(ControlSession):
    def __init__(self, target, keyboards, pad, background=False):
        self.view = target if background else None
        super().__init__(target.target if background else target, keyboards)
        self.pad = pad

    def check_view(self):
        if self.view is None:
            super().check_view()
        elif grace.fullscreen_game() != self.view:
            raise RuntimeError("Game moved, changed size or is no longer visible.")

    def __exit__(self, *args):
        try:
            super().__exit__(*args)
        finally:
            # Retry even partially written reports before the owner closes uinput.
            for kind, codes in ((E.EV_ABS, STICKS), (E.EV_KEY, BUTTONS.values())):
                for code in codes:
                    self.pad.write(kind, code, 0)
            self.pad.syn()

    def send(self, key, isdown):
        if key in MOVEMENT:
            axis, value = MOVEMENT[key]
            self.pad.write(E.EV_ABS, axis, value if isdown else 0)
        else:
            self.pad.write(E.EV_KEY, BUTTONS[key], int(isdown))
        self.pad.syn()

    def stick(self, x, y, seconds):
        self.check()
        try:
            self.axes(x, y)
            self.wait(seconds)
        finally:
            self.axes(0, 0)

    def axes(self, x, y):
        self.pad.write(E.EV_ABS, E.ABS_RX, round(x * 32767))
        self.pad.write(E.EV_ABS, E.ABS_RY, round(y * 32767))
        self.pad.syn()

    def approach_ledge(self):
        """Start pitching down during the last 400 ms of the 1.50 s walk."""
        try:
            self.down("w")
            try:
                end = clock() + 1.50
                self.wait(1.10)
                self.axes(0, 1)
                self.wait(max(0, end - clock()))
            finally:
                self.up("w")
            self.wait(1650 / 2600 - 0.40)
        finally:
            self.axes(0, 0)

    def aim(self, dx, dy):
        """One bounded pulse in scoped image pixels. Recheck the tree afterwards."""
        distance = max(abs(dx), abs(dy))
        if not distance:
            return
        seconds = min(0.37, max(0.095, distance / 625))

        def axis(delta):
            # Measured speed above the ~0.20 dead zone is about 1370 px/s/unit.
            if abs(delta) < 2:
                return 0
            return math.copysign(min(0.75, 0.20 + abs(delta) / (1370 * seconds)), delta)

        self.stick(axis(dx), axis(dy), seconds)

    def turn(self, x, y):
        if "right" in self.held:
            self.aim(x * 0.89, y * 0.9)
        elif y:
            # Pitch from a hard stop. The camera saturates looking down.
            self.stick(0, math.copysign(1, y), min(0.9, abs(y) / 2600))
        elif x:
            # 12.5 horizontal units per compass pixel. Small nudges at 0.33
            # move ~32 px/s, 0.45 moves ~58 and 0.75 moves ~122.
            pixels = abs(x) / 12.5
            speed, rate = (0.33, 32) if pixels < 5 else (0.45, 58) if pixels < 13 else (0.75, 122)
            self.stick(math.copysign(speed, x), 0, min(0.85, pixels / rate))
