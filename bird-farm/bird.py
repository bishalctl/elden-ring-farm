"""Screen-guided farming, practice and replay for Palace Approach Ledge-Road."""

import argparse
import contextlib
import fcntl
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from evdev import InputDevice, UInput, list_devices
from evdev import ecodes as E

import grace
import hotkeys

ROUTE = Path(__file__).with_name("route.json")
KEYS = {
    getattr(E, "KEY_" + k)
    for k in [
        "W",
        "A",
        "S",
        "D",
        "E",
        "Q",
        "R",
        "F",
        "G",
        "I",
        "J",
        "K",
        "L",
        "P",
        "Y",
        "UP",
        "LEFT",
        "DOWN",
        "RIGHT",
        "ENTER",
        "ESC",
        "SPACE",
        "LEFTSHIFT",
        "LEFTCTRL",
        "LEFTALT",
    ]
}
BUTTONS = {E.BTN_LEFT, E.BTN_RIGHT, E.BTN_MIDDLE, E.BTN_SIDE, E.BTN_EXTRA}
MOTION = {E.REL_X, E.REL_Y, E.REL_WHEEL}
PAD_BUTTONS = {
    E.BTN_SOUTH,
    E.BTN_EAST,
    E.BTN_NORTH,
    E.BTN_WEST,
    E.BTN_TL,
    E.BTN_TR,
    E.BTN_THUMBL,
    E.BTN_THUMBR,
    E.BTN_SELECT,
    E.BTN_START,
}
STICKS = {E.ABS_X, E.ABS_Y, E.ABS_RX, E.ABS_RY}
AXES = STICKS | {E.ABS_Z, E.ABS_RZ, E.ABS_HAT0X, E.ABS_HAT0Y}
clock = time.monotonic


def report(message):
    print(message, flush=True)
    if shutil.which("notify-send"):
        subprocess.Popen(
            ["notify-send", "-t", "2600", "Bird farm", message],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def devices(stack):
    groups = {"keyboard": [], "mouse": [], "pad": []}
    for name in list_devices():
        dev = InputDevice(name)
        with contextlib.closing(dev):
            if any(x in dev.name.lower() for x in ("virtual", "helper", "bird farm")):
                continue
            caps = dev.capabilities()
            keys = set(caps.get(E.EV_KEY, []))
            if {E.KEY_F8, E.KEY_F10, E.KEY_W} <= keys:
                if hotkeys.auxiliary(dev.info):
                    continue
                group = "keyboard"
            elif E.BTN_LEFT in keys and E.REL_X in caps.get(E.EV_REL, []):
                group = "mouse"
            elif E.BTN_SOUTH in keys and AXES <= dict(caps.get(E.EV_ABS, [])).keys():
                group = "pad"
            else:
                continue
            groups[group].append(stack.enter_context(contextlib.closing(InputDevice(name))))
    if not groups["keyboard"]:
        raise RuntimeError("No readable F8/F10 keyboard.")
    return groups


def down(keyboards, code):
    return hotkeys.pressed(keyboards, code)


def arm(keyboards, location="the open Grace menu", *, background=False, stop_check=None):
    locate = grace.fullscreen_game if background else grace.window
    action = "Keep Elden Ring visible fullscreen" if background else "Focus Elden Ring"
    print(f"{action} at {location}. Hold F8 briefly to begin. F10 stops.", flush=True)

    def check_stop():
        if stop_check:
            stop_check(keyboards, arming=True)
        elif down(keyboards, E.KEY_F10):
            raise RuntimeError("Cancelled.")

    deadline = clock() + 180
    while clock() < deadline:
        check_stop()
        if down(keyboards, E.KEY_F8):
            target = locate()
            if target:
                while down(keyboards, E.KEY_F8):
                    check_stop()
                    if locate() != target:
                        raise RuntimeError("Game view changed while arming.")
                    time.sleep(0.01)
                check_stop()
                return target
            if background:
                raise RuntimeError("Keep the game visible fullscreen on a 16:9 monitor.")
        time.sleep(0.025)
    raise RuntimeError("Start timed out.")


def guard(keyboards, target):
    if down(keyboards, E.KEY_F10):
        raise RuntimeError("Stopped with F10.")
    grace.check(target)


def wait_until(deadline, keyboards, target):
    while True:
        guard(keyboards, target)
        left = deadline - clock()
        if left <= 0:
            return
        time.sleep(min(0.025, left))


def allowed(mode, kind, code, value):
    if kind == E.EV_KEY:
        return code in (PAD_BUTTONS if mode == "pad" else KEYS | BUTTONS) and value in (0, 1)
    if mode == "keyboard":
        return kind == E.EV_REL and code in MOTION and abs(value) <= 8192
    if kind != E.EV_ABS or code not in AXES:
        return False
    if code in STICKS:
        return -32768 <= value <= 32767
    return -1 <= value <= 1 if code in (16, 17) else 0 <= value <= 255


def validate(route):
    mode = route["mode"]
    length = route["seconds"]
    if mode not in ("keyboard", "pad") or not 4 <= length <= 120:
        raise ValueError("A loop must take 4–120 seconds.")
    if not 1 <= len(route["events"]) <= 250000:
        raise ValueError("No usable game inputs, or too many events.")
    held = set()
    last = 0
    for t, kind, code, value in route["events"]:
        if not (
            last <= t <= length
            and all(type(v) is int for v in (kind, code, value))
            and allowed(mode, kind, code, value)
        ):
            raise ValueError("Unsupported input or timestamp.")
        last = t
        if kind != E.EV_REL:
            if value:
                held.add((kind, code))
            else:
                held.discard((kind, code))
    if held:
        raise ValueError("Release all controls before ending the recording.")
    if not any(kind == E.EV_KEY and value for _, kind, _, value in route["events"]):
        raise ValueError("No button presses recorded.")
    if not 0 < route["away"] < length:
        raise ValueError("Missing time away from Grace.")
    if len(set(route["menu"])) < 180:
        raise ValueError("Not enough menu detail. Check brightness and HUD.")


def save(route):
    validate(route)
    with tempfile.NamedTemporaryFile("w", prefix=".route-", dir=ROUTE.parent, delete=False) as f:
        json.dump(route, f, separators=(",", ":"))
    os.replace(f.name, ROUTE)


def record(groups, mode, target):
    keyboards = groups["keyboard"]
    sources = groups["pad"] if mode == "pad" else keyboards + groups["mouse"]
    if not sources or (mode == "pad" and len(sources) != 1):
        raise RuntimeError("Connect exactly one Xbox-compatible pad.")
    reference = grace.sample(target)
    grace.require_menu(target, reference)
    report("Ready. Do one loop and return to the same Grace menu. F8 saves.")
    # Reopen only the selected devices to exclude all events before the start.
    events, axes = [], {}
    with contextlib.ExitStack() as stack:
        readers = [stack.enter_context(contextlib.closing(InputDevice(d.path))) for d in sources]
        start = time.time()
        deadline = clock() + 120
        away = None
        next_sample = clock() + 1
        while clock() < deadline:
            guard(keyboards, target)
            if down(keyboards, E.KEY_F8):
                break
            if away is None and clock() >= next_sample:
                if not grace.matches(reference, grace.sample(target)):
                    away = time.time() - start
                next_sample = clock() + 1
            for device in select.select(readers, [], [], 0.012)[0]:
                for event in device.read():
                    kind, code, value = event.type, event.code, event.value
                    if kind == E.EV_SYN and code == E.SYN_DROPPED:
                        raise RuntimeError("Lost input events. Retry at a lower polling rate.")
                    if not allowed(mode, kind, code, value):
                        continue
                    if kind == E.EV_ABS:
                        if code in STICKS and abs(value) < 2200:
                            value = 0
                        if axes.get(code, 0) == value:
                            continue
                        axes[code] = value
                    events.append([round(event.timestamp() - start, 6), kind, code, value])
                    if len(events) > 250000:
                        raise RuntimeError("Input limit reached.")
            time.sleep(0.001)
        else:
            raise RuntimeError("Recording timed out.")
    duration = round(time.time() - start, 6)
    if away is None:
        raise RuntimeError("Never saw the Grace menu close.")
    grace.require_menu(target, reference)
    events.sort(key=lambda row: row[0])
    save(
        {
            "mode": mode,
            "size": target[2],
            "seconds": duration,
            "away": away,
            "menu": sorted(reference),
            "events": events,
        }
    )
    report(f"Saved a {duration:.1f}s {mode} loop. No playback started.")


def output(stack, mode, groups):
    def create(caps, label):
        return stack.enter_context(contextlib.closing(UInput(caps, name="Bird farm " + label)))

    if mode == "pad":
        if len(groups["pad"]) != 1:
            raise RuntimeError("Connect exactly one Xbox-compatible pad.")
        axes = [
            (c, info._replace(value=0))
            for c, info in groups["pad"][0].capabilities()[E.EV_ABS]
            if c in AXES
        ]
        pad = create({E.EV_KEY: sorted(PAD_BUTTONS), E.EV_ABS: axes}, "controller")
        return lambda kind, code: pad
    keyboard = create({E.EV_KEY: sorted(KEYS)}, "keyboard")
    mouse = create({E.EV_KEY: sorted(BUTTONS), E.EV_REL: sorted(MOTION)}, "mouse")
    return lambda kind, code: keyboard if kind == E.EV_KEY and code in KEYS else mouse


def play_once(route, emit, keyboards, target):
    held = {}
    # Sample during a recorded pause so capture latency doesn't affect movement.
    times = [row[0] for row in route["events"]]
    pause = next(
        (i for i in range(1, len(times)) if times[i] - max(times[i - 1], route["away"]) >= 1), None
    )
    start = clock()
    next_guard = start
    try:
        for i, (t, kind, code, value) in enumerate(route["events"]):
            if i == pause:
                wait_until(start + max(times[i - 1], route["away"]) + 0.25, keyboards, target)
                if grace.matches(set(route["menu"]), grace.sample(target)):
                    raise RuntimeError("Still at Grace during the route. Check the input device.")
            due = start + t
            while clock() < due:
                if clock() >= next_guard:
                    guard(keyboards, target)
                    next_guard = clock() + 0.02
                time.sleep(max(0, min(next_guard, due) - clock()))
            if clock() >= next_guard:
                guard(keyboards, target)
                next_guard = clock() + 0.02
            if clock() - due > 0.15:
                raise RuntimeError("Timing slipped. Stopping to avoid drifting off route.")
            device = emit(kind, code)
            if kind != E.EV_REL and value:
                held[kind, code] = device
            device.write(kind, code, value)
            device.syn()
            if not value:
                held.pop((kind, code), None)
        wait_until(start + route["seconds"], keyboards, target)
    finally:
        for (kind, code), dev in held.items():
            with contextlib.suppress(OSError):
                dev.write(kind, code, 0)
                dev.syn()


def replay(groups, route, target, count):
    reference = set(route["menu"])
    if tuple(route["size"]) != target[2]:
        raise RuntimeError("Game size changed. Record again.")
    grace.require_menu(target, reference)
    keys = groups["keyboard"]
    with contextlib.ExitStack() as stack:
        emit = output(stack, route["mode"], groups)
        wait_until(clock() + 1, keys, target)
        for i in range(count):
            grace.require_menu(target, reference)
            guard(keys, target)
            play_once(route, emit, keys, target)
            grace.require_menu(target, reference)
            print(f"Returned to menu {i + 1}/{count}", flush=True)
    report(f"Finished {count} attempts. Check your rune total.")


def practice(keyboards, target, count, gain):
    reference = grace.sample(target)
    grace.require_menu(target, reference)
    report("Watching for returns to Grace. F10 stops.")
    start = clock()
    for i in range(1, count + 1):
        away = False
        streak = 0
        deadline = clock() + 120
        while clock() < deadline:
            wait_until(clock() + 0.35, keyboards, target)
            at_menu = grace.matches(reference, grace.sample(target))
            streak = streak + 1 if at_menu == away else 0
            if streak >= 2:
                if away:
                    break
                away, streak = True, 0
        else:
            raise RuntimeError("No full menu cycle for two minutes.")
        average = (clock() - start) / i
        estimate = f" · up to {gain * i:,} runes at {gain:,}/success" if gain else ""
        report(f"{i}/{count} returns · {average:.1f}s average{estimate}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    farm_parser = commands.add_parser(
        "farm", help="Run the local vision loop at Palace Approach Ledge-Road"
    )
    farm_parser.add_argument(
        "--controller", action="store_true", help="Use a virtual Xbox gamepad via /dev/uinput"
    )
    farm_parser.add_argument(
        "--background",
        action="store_true",
        help="Allow visible fullscreen play without focus (requires --controller)",
    )
    bound = farm_parser.add_mutually_exclusive_group()
    bound.add_argument("--loops", type=int, help="Number of attempts (default 1)")
    bound.add_argument(
        "--minutes", type=int, help="Finish the current attempt when this many minutes elapse"
    )
    bound.add_argument(
        "--runes",
        "--target-runes",
        dest="target_runes",
        type=int,
        metavar="TOTAL",
        help="Stop when the confirmed rune balance reaches or exceeds TOTAL",
    )
    farm_parser.add_argument(
        "--resume", action="store_true", help="Clear a previous F10 stop when you arm with F8"
    )
    commands.add_parser("watch", help="Watch for a visible bird and rune gains, no input devices")
    commands.add_parser("check", help="Check the environment without sending inputs")
    practice_parser = commands.add_parser("practice", help="Count menu returns, no input sent")
    practice_parser.add_argument("--gain", type=int, default=0, help="Runes per successful run")
    record_parser = commands.add_parser("record", help="Learn one menu-to-menu route")
    record_parser.add_argument("--pad", action="store_true", help="Record the controller instead")
    commands.add_parser("inspect", help="Check saved route, no input sent")
    play_parser = commands.add_parser("play", help="Replay only in a permitted offline environment")
    play_parser.add_argument(
        "--offline",
        action="store_true",
        required=True,
        help="Confirm you have permission and are offline. This does not change EAC.",
    )
    for sub in (practice_parser, play_parser):
        sub.add_argument("--loops", type=int, default=10 if sub == practice_parser else 1)
    args = parser.parse_args()
    if args.cmd == "farm":
        if args.background and not args.controller:
            parser.error("--background requires --controller.")
        bounds = (args.minutes, args.loops, args.target_runes)
        if all(n is None for n in bounds):
            args.loops = 1
        if any(n is not None and n < 1 for n in bounds):
            parser.error("Use a positive loop count, duration or rune target.")
    elif not 1 <= getattr(args, "loops", 1) <= 99 or getattr(args, "gain", 0) < 0:
        parser.error("Choose 1–99 loops and a nonnegative gain.")
    if args.cmd in ("inspect", "play"):
        if not ROUTE.exists():
            raise RuntimeError("No route saved yet. Record one successful run first.")
        route = json.loads(ROUTE.read_text())
        validate(route)
        print(
            f"{route['mode']}, {route['seconds']:.1f}s, {len(route['events'])} events, size {route['size']}"
        )
        if args.cmd == "inspect":
            return
    with contextlib.ExitStack() as stack:
        lock = stack.enter_context(
            open(Path(os.environ["XDG_RUNTIME_DIR"]) / "bird-farm.lock", "w")
        )
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.cmd == "watch":
            from vision import watch

            watch()
            return
        groups = devices(stack)
        if args.cmd == "check":
            for key, values in groups.items():
                print(key, ", ".join(d.name for d in values) or "none")
            print("Elden Ring focused:", bool(grace.window()))
            print("grim:", shutil.which("grim"))
            print("ydotool:", shutil.which("ydotool"))
            print("uinput writable:", os.access("/dev/uinput", os.W_OK))
            print("Route:", "saved" if ROUTE.exists() else "not recorded")
            return
        if args.cmd == "farm":
            from farm import run
            from runctl import STOP, Session, check_stop

            if STOP.exists() and not args.resume:
                raise RuntimeError("F10 stop active. Return to Grace and add --resume when ready.")
            if not args.controller and not shutil.which("ydotool"):
                raise RuntimeError("Install ydotool and start ydotoold.")
            print(
                "Steam prohibits gameplay automation. Account penalties and rune loss are possible."
            )
            if args.controller:
                print("Gamepad events are global. Close other apps that respond to controllers.")
            keys = groups["keyboard"]
            target = arm(
                keys,
                "Palace Approach Ledge-Road, on the path near Grace",
                background=args.background,
                stop_check=check_stop,
            )
            if args.resume:
                STOP.unlink(missing_ok=True)
            if args.controller:
                from controller import PadSession, create_pad

                pad = stack.enter_context(contextlib.closing(create_pad()))
                session = stack.enter_context(PadSession(target, keys, pad, args.background))
                session.wait(1.5)  # Allow Wine to discover the virtual device.
            else:
                session = stack.enter_context(Session(target, keys))
            run(session, args.loops, args.minutes, target_runes=args.target_runes)
            return
        if args.cmd == "play":
            print("Steam prohibits automation. Offline status and permission cannot be verified.")
        target = arm(groups["keyboard"])
        if args.cmd == "record":
            record(groups, "pad" if args.pad else "keyboard", target)
        elif args.cmd == "practice":
            practice(groups["keyboard"], target, args.loops, args.gain)
        else:
            replay(groups, route, target, args.loops)


if __name__ == "__main__":
    os.umask(0o077)

    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
        sys.exit(130)
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        report(f"Stopped. {exc}")
        sys.exit(1)
