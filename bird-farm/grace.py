"""Hyprland window guards and visual checks for the Grace menu."""

import json
import os
import socket
import subprocess
from pathlib import Path
from typing import NamedTuple


def query(command):
    base = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(0.3)
        sock.connect(str(base / ".socket.sock"))
        sock.sendall(b"j/" + command.encode("ascii"))
        with sock.makefile("rb") as stream:
            return json.load(stream)


def game(w):
    if w.get("class", "").lower() not in ("steam_app_1245620", "eldenring.exe"):
        return None
    if not w.get("title", "").upper().startswith("ELDEN RING"):
        return None
    return w["address"], tuple(w["at"]), tuple(w["size"])


def window():
    return game(query("activewindow"))


def visible_game():
    """Locate the capture area. Input sessions also apply their own view guard."""
    focused = window()
    if focused:
        return focused
    other_screens = {
        m["id"]: m["activeWorkspace"]["id"]
        for m in query("monitors")
        if not m["focused"] and not m["specialWorkspace"]["id"]
    }
    if other_screens:
        for w in query("clients"):
            if (
                w["mapped"]
                and not w["hidden"]
                and w["fullscreen"] == 2
                and other_screens.get(w["monitor"]) == w["workspace"]["id"]
                and game(w)
            ):
                return game(w)
    return None


def check(expected):
    if window() != expected or expected is None:
        raise RuntimeError("Elden Ring lost focus, moved or changed size. Stopped.")


def edges(ppm):
    # Use bright strokes on the darker menu background. Discard the image.
    header, size, depth, pixels = ppm.split(b"\n", 3)
    w, h = map(int, size.split())
    if header != b"P6" or depth != b"255" or len(pixels) != w * h * 3:
        raise ValueError("Unexpected grim output.")
    g = pixels[1::3]
    return {
        i
        for i in range(w * 2, len(g) - w * 2)
        if g[i] > 95 and g[i] - min(g[i - 2], g[i + 2], g[i - w * 2], g[i + w * 2]) > 46
    }


def sample(target):
    check(target)
    _, (x, y), (w, h) = target
    box = f"{x + w // 25},{y + h // 14} {w // 4}x{h // 2}"
    ppm = subprocess.check_output(
        ["grim", "-s", str(1280 / w), "-g", box, "-t", "ppm", "-"], timeout=2
    )
    check(target)
    return edges(ppm)


def matches(reference, frame):
    # Dice similarity allows small changes in the ambient light and background.
    return len(reference) >= 180 and 2 * len(reference & frame) >= 0.64 * (
        len(reference) + len(frame)
    )


def require_menu(target, reference):
    if not matches(reference, sample(target)):
        raise RuntimeError("Grace menu did not match. Check position, highlighted row and HUD.")


class FullscreenView(NamedTuple):
    target: tuple
    monitor: int
    workspace: int
    pid: int
    scale: float


def fullscreen_game():
    """Require a single unobscured fullscreen game, even if it has focus."""
    monitors = {m["id"]: m for m in query("monitors")}
    clients = query("clients")
    matches = []
    for w in clients:
        target = game(w)
        if not target or not w["mapped"] or w["hidden"] or w["fullscreen"] != 2:
            continue
        m = monitors.get(w["monitor"])
        if not m or m.get("disabled") or not m.get("dpmsStatus", True):
            continue
        workspace = w["workspace"]["id"]
        if m["activeWorkspace"]["id"] != workspace or m["specialWorkspace"]["id"]:
            continue
        _, pos, (width, height) = target
        if (
            not w.get("visible", True)
            or pos != (m["x"], m["y"])
            or (width, height) != tuple(round(m[k] / m["scale"]) for k in ("width", "height"))
            or height <= 0
            or abs(width / height - 16 / 9) > 0.02
            or (m["focused"] and window() != target)
        ):
            continue
        if any(
            other is not w
            and other["monitor"] == m["id"]
            and other["mapped"]
            and not other["hidden"]
            and other.get("visible", True)
            and (
                other.get("pinned")
                or (other["workspace"]["id"] == workspace and other.get("allowedOverFullscreen"))
            )
            for other in clients
        ):
            continue
        matches.append(FullscreenView(target, m["id"], workspace, w["pid"], m["scale"]))
    return matches[0] if len(matches) == 1 else None
