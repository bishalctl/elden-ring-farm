"""Screen-guided Palace Approach farm, calibrated at 1280x720 logical samples."""

from pathlib import Path

import terrain
from controller import PadSession
from runctl import clock
from vision import arrows_available, capture, cv, engine, np, read_total

DATA = Path(__file__).parent / "calibration"


def template(name):
    result = cv.imread(str(DATA / (name + ".png")), 0)
    if result is None:
        raise RuntimeError("Missing calibration: " + name)
    return result


PROMPT = template("prompt")
TITLE = template("grace")
WEST = template("west")
NORTH = template("north")
TREE = template("branches")
SCOPE = template("scope")
GROUND = template("ground")
BASE = clock()


def log(*args):
    print(f"{clock() - BASE:5.2f}", *args, flush=True)


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def find(image, pattern):
    _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(image, pattern, cv.TM_CCOEFF_NORMED))
    return score, x, y


def prompt(im):
    return find(im[565:650, 390:900, 1], PROMPT)[0] > 0.79


def menu(im):
    return find(im[78:145, 55:370, 1], TITLE)[0] > 0.75


def west_position(im):
    west = im[65:87, 545:675, 1]
    strength, x, y = find(west, WEST)
    if strength > 0.63 and abs(y - 4) <= 1:
        return x + 551

    # The W can straddle the dark cliff and bright sky. Remove that gradient
    # and require the N glyph at the matching compass bearing as confirmation.
    def high_pass(image):
        f = image.astype("float32")
        return f - cv.GaussianBlur(f, (0, 0), 1.0)

    score, x, y = find(high_pass(west), high_pass(WEST))
    north, u, v = find(im[65:87, 680:811, 1], NORTH)
    if score > 0.52 and north > 0.68 and abs(u - x - 1) <= 1 and y == v == 4:
        return x + 551
    return None


def direction(im):
    x = west_position(im)
    require(x is not None, "West compass mark not visible")
    return x


def compass_frame(s):
    # The HUD sometimes fades in after the ground on leaving the Grace menu.
    # Do not move or rotate on an uncertain heading.
    for _ in range(6):
        im = s.frame()
        if west_position(im) is not None:
            return im
        s.wait(0.12)
    raise RuntimeError("West compass mark not visible")


def scoped(im):
    ratings = [
        find(im[y - 10 : y + 10, x - 10 : x + 10, 1], SCOPE[y - 300 : y - 280, x - 580 : x - 560])[
            0
        ]
        for x in (600, 680)
        for y in (320, 400)
    ]
    return np.median(ratings) > 0.75


def tree(im):
    offsets = []
    for x, y in [(780, 465), (855, 464), (910, 507), (800, 559), (861, 609)]:
        p = TREE[y - 446 : y - 326, x - 758 : x - 646]
        score, u, v = find(im[100:720, 360:1250, 2], p)
        if score > 0.46:
            offsets.append([u + 416 - x, v + 160 - y])
    require(len(offsets) >= 2, "Tree not in scope")
    xy = np.median(offsets, axis=0)
    good = [d for d in offsets if np.max(np.abs(d - xy)) <= 8]
    require(len(good) >= 2, "Inconsistent tree alignment")
    return np.median(good, axis=0)


def align(s, goal=(0, 0)):
    for _ in range(7 if isinstance(s, PadSession) else 5):
        im = s.frame()
        require(scoped(im), "Scope is not fully open")
        dx, dy = tree(im) - goal
        log("tree offset", dx, dy)
        if max(abs(dx), abs(dy)) < 5:
            return im
        require(abs(dx) < 225 and abs(dy) < 370, "View too far off for correction")
        if isinstance(s, PadSession):
            s.aim(dx, dy)
            s.wait(0.21)
        else:
            s.turn(round(dx / 0.89), round(dy / 0.9))
            s.wait(0.13)
    raise RuntimeError("Aim did not settle")


def rest_prompt(s):
    s.check()
    hud = capture(s.target, 390, 565, 510, 85, 1)
    return find(hud[:, :, 1], PROMPT)[0] > 0.79


def run_to_grace(s):
    """Watch the prompt during the return. Release the stick on the first match."""
    s.down("s")
    try:
        deadline = clock() + 1.57
        while clock() < deadline:
            if rest_prompt(s):
                return True
    finally:
        s.up("s")
    return False


def rest(s, *, returning=False):
    confirmed = returning and run_to_grace(s)
    end = clock() + 0.75
    while not confirmed and not rest_prompt(s):
        require(clock() < end, "Rest prompt not visible")
        s.wait(0.045)
    s.tap("e")
    log("rest pressed")
    s.wait(2.67)
    end = clock() + 4
    while clock() < end:
        if menu(s.frame()):
            log("At Grace")
            s.wait(0.17)
            return
        s.wait(0.08)
    raise RuntimeError("Rest menu did not open")


RIDGE = template("ridge")
BIRD = template("bird")
with np.load(DATA / "track.npz") as track:
    TIMES = track["ts"]
    MODEL = track["model"].astype("float32")
EMPTY = (TIMES > 17) & (TIMES < 23)


def stand(s):
    require(menu(s.frame()), "Expected Palace Approach Ledge-Road menu")
    s.tap("q")
    if isinstance(s, PadSession):
        # Start looking down during the stand animation. No walking until
        # the compass, ground and Grace prompt are all confirmed.
        s.wait(2.35)
        s.stick(0, 1, 0.75)
        s.wait(0.28)
        return center_at_grace(s, departure=True)
    s.wait(3.12)
    for _ in range(4):
        im = compass_frame(s)
        x = direction(im)
        require(abs(x - 592) <= 15, "Unexpected orientation at Grace")
        if abs(x - 592) <= 1:
            break
        s.turn(round((x - 592) * 10), 0)
        s.wait(0.16)
    score, u, v = find(im[:470, :575, 1], GROUND)
    log("west", x, "path", round(score, 2), u, v)
    require(
        abs(x - 592) <= 1 and score > 0.49 and 55 < u < 160 and 25 < v < 265,
        "Cannot verify starting position at Grace",
    )
    return im


def ridge(im):
    score, x, y = find(im[75:403, 383:872, 1], RIDGE)
    x -= 140
    y += 108
    log("ledge", round(score, 2), x, y)
    require(
        score > 0.68 and abs(x) < 70 and 114 < y < 268 and abs(direction(im) - 592) <= 2,
        "Cannot locate the ledge tip",
    )
    require(terrain.edge_check(im, x, y), "Rock surface and ledge tip disagree")
    return x, y


def approach(s):
    if isinstance(s, PadSession):
        s.approach_ledge()
    else:
        s.tap("w", 1.545)
        s.turn(0, 1650)
    s.wait(0.9)
    x, y = ridge(s.frame())
    if y < 193:
        # Only one bounded correction, never chase an absent or ambiguous landmark.
        s.tap("w", min(0.19, (221 - y) / 500 + 0.027))
        s.wait(0.83)
        x, y = ridge(s.frame())
    require(181 <= y <= 263, "Outside calibrated shooting position")
    return x, y


# Move the patrol search with the tree. This leaves enough time for analog
# feedback before the crossing instead of racing the draw with a stick pulse.
PAD_OFFSET = (-82, -70)


def scope(s):
    s.turn(0, -1040 if isinstance(s, PadSession) else -975)
    s.wait(0.26)
    s.down("right")
    s.wait(0.85)
    if isinstance(s, PadSession):
        align(s, PAD_OFFSET)
        return
    s.turn(0, -210)
    s.wait(0.2)
    align(s)


def phase(im):
    # Normalized correlation with samples of a full patrol. Compare the best
    # sample with the section where only the tree and water occupy this crop.
    v = cv.resize(
        cv.GaussianBlur(im[:, :, 2], (7, 7), 2.2), (54, 38), interpolation=cv.INTER_AREA
    ).astype("float32")
    v = (v - v.mean()) / (v.std() + 0.01)
    q = (v * MODEL).mean(axis=(1, 2))
    j = q.argmax()
    return float(TIMES[j]), float(q[j]), float(q[j] - q[EMPTY].mean())


def gap(s):
    return capture(s.target, 500, 180, 400, 410, 1)


def zoom_crop(im):
    vals = [
        find(im[y - 10 : y + 10, x - 10 : x + 10, 1], SCOPE[y - 120 : y - 100, x - 80 : x - 60])[0]
        for x in (100, 180)
        for y in (140, 220)
    ]
    return np.median(vals) > 0.73


# (tree offset, first and last phase bounds). Each pair of central
# samples predicts a different gap after the full draw and flight.
CROSSINGS = (
    (PAD_OFFSET, 10.60, 10.95),
    ((-50, -76), 13.50, 13.80),
    ((9, -45), 16.32, 16.59),
)


class CrossingTracker:
    """Follow the outbound pass without mistaking a single late match for motion."""

    def __init__(self):
        self.index = 0
        self.history = []
        self.expires = 0

    def observe(self, t, score, contrast, now):
        _, lo, hi = CROSSINGS[self.index]
        if not self.index and lo < t < hi and score > 0.85 and contrast > 0.06:
            return True
        self.history = [(p, at) for p, at in self.history if now - at < 0.55]
        if score > 0.85 and contrast > 0.085 and 11.0 < t < 17.4:
            # Samples are ~160 ms apart. Demand progression at patrol speed
            # within two samples of tolerance, also after moving the camera.
            moving = any(
                now - at >= 0.08 and t > p and abs((t - p) - (now - at)) < 0.32
                for p, at in self.history
            )
            self.history.append((t, now))
            if moving and self.index and lo < t < hi and now < self.expires:
                return True
            if moving and t > hi:
                for i in range(self.index + 1, len(CROSSINGS)):
                    _, start, end = CROSSINGS[i]
                    if t <= start - 0.75:
                        self.index = i
                        self.expires = now + (end - t) + 0.65
                        self.history.clear()
                        return False
        if self.index and now >= self.expires:
            self.index = 0
            self.history.clear()
        return False


def fire_when_clear(s):
    tracker = CrossingTracker()
    dx, dy = 0, 0
    if isinstance(s, PadSession):
        im = s.frame()
        require(scoped(im), "Scope is not fully open")
        dx, dy = map(round, tree(im))
        require(max(abs(dx - PAD_OFFSET[0]), abs(dy - PAD_OFFSET[1])) < 5, "Aim drifted")
    start = clock()
    first = True
    while clock() - start < 37:
        s.check()
        t, score, contrast = phase(capture(s.target, 661 + dx, 410 + dy, 229, 179, 1))
        if first:
            log(
                "scope ready · patrol phase",
                round(t, 2),
                "match",
                round(score, 2),
                "contrast",
                round(contrast, 3),
            )
            first = False
        if isinstance(s, PadSession):
            previous = tracker.index
            clear = tracker.observe(t, score, contrast, clock())
            if tracker.index != previous:
                goal = CROSSINGS[tracker.index][0]
                log("realigning for crossing", tracker.index + 1, "phase", round(t, 2))
                im = align(s, goal)
                dx, dy = map(round, tree(im))
                continue
        else:
            clear = 10.48 < t < 11.05 and score > 0.69 and contrast > 0.045
        if clear:
            log("crossing", round(t, 2), round(score, 2), "wait", round(clock() - start, 2))
            # The measured crossing predicts the gap after a full draw and
            # ~1.67–1.9 s of flight. The offset includes the measured vertical drop.
            if not isinstance(s, PadSession):
                s.turn(92, 78)
            s.wait(0.107)
            require(zoom_crop(gap(s)), "Scope changed before draw")
            s.tap("left", 1.25)
            log("released")
            return clock(), tracker.index
        s.wait(0.03)
    raise RuntimeError("No clear crossing in one patrol")


def bar(im):
    b, g, r = cv.split(im[90:320].astype("int16"))
    mask = ((r - b > 80) & (r - g > 70) & (r > 137)).astype("uint8")
    return cv.morphologyEx(mask, cv.MORPH_OPEN, np.ones((1, 28), "uint8")).sum() > 100


def hit(s, fire):
    s.wait(fire + 1.48 - clock())
    count = 0
    while clock() < fire + 2.2:
        s.check()
        count = count + 1 if bar(gap(s)) else 0
        if count >= 2:
            log("hit", round(clock() - fire, 2))
            return True
    return False


class Fall:
    def __init__(self):
        self.points = []

    def step(self, im, t):
        b, _, r = cv.split(im.astype("int16"))
        y, x = np.where((r - b > 52) & (r > 125))
        if not 60 < len(y) < 620:
            return False
        x, y = float(np.median(x)), float(np.median(y) + 45)
        self.points = [p for p in self.points if t - p[0] < 0.82 and abs(x - p[1]) < 35]
        self.points.append((t, x, y))
        return (
            t >= 4.1
            and y >= 149
            and len(self.points) >= 4
            and y - min(p[2] for p in self.points) > 56
            and self.points[-3][2] < self.points[-2][2] < y
        )


def stationary(frames):
    """Require a stable match in the small opening at the original impact point."""
    points = []
    for im in frames:
        score, x, y = find(im[165:247, 84:186, 2], BIRD)
        if score < 0.65 or not zoom_crop(im):
            return None
        points.append([x - 29, y - 17])
    if len(points) < 4 or np.ptp(points, axis=0).max() > 4:
        return None
    dx, dy = np.median(points, axis=0)
    if abs(dx) > 18 or abs(dy) > 12:
        return None
    return round(dx / 0.89), round(dy / 0.9)


def check_arrows(s):
    """Require two matching reads before authorizing another shot."""
    previous = None
    for _ in range(4):
        s.check()
        available = arrows_available(capture(s.target, 32, 642, 32, 38, 2))
        if available is not None and available == previous:
            return available
        previous = available
        s.wait(0.04)
    return None


def follow_up(s, fire):
    frames = []
    for _ in range(5):
        s.check()
        frames.append(gap(s))
        s.wait(0.07)
    offset = stationary(frames)
    if offset is None:
        return fire, (0, 0)
    if not check_arrows(s):
        log("No arrows confirmed in the first slot. Skipping retry.")
        return fire, (0, 0)
    log("stationary bird, retrying once")
    if any(offset):
        s.turn(*offset)
    s.wait(0.11)
    require(zoom_crop(gap(s)), "Scope lost before retry")
    s.tap("left", 1.25)
    second = clock()
    if not hit(s, second):
        log("second hit unconfirmed")
    return second, offset


def fall(s, fire, correction, *, backup=False):
    if backup:
        # The normal post-shot turn brings the tree back to (0, 0).
        # Go there directly from either later view while the bird charges.
        align(s, (0, 0))
        s.wait(max(0, fire + 2.26 - clock()))
    else:
        s.wait(fire + 2.13 - clock())
        s.turn(-92 - correction[0], -78 - correction[1])
        s.wait(0.13)
    s.up("right")
    s.wait(0.36)
    s.turn(0, 724)
    s.wait(0.28)
    track = Fall()
    detected = False
    while clock() < fire + 5.45:
        s.check()
        im = capture(s.target, 516, 117, 224, 169, 1)
        if track.step(im, clock() - fire):
            log("airborne", round(clock() - fire, 2))
            detected = True
            break
    if isinstance(s, PadSession):
        # Keep the compass against the rock instead of the bright sky.
        s.stick(0, 1, 0.65)
        s.wait(0.25)
    else:
        s.turn(0, -724)
        s.wait(0.09)
    return detected


def balance(s, cmd, seconds=3, minimum=0):
    until = clock() + seconds
    prev = None
    while clock() < until:
        s.check()
        val = read_total(capture(s.target, 1100, 640, 180, 80, 2), cmd)
        if val is not None and val >= minimum and prev == val:
            return val
        prev = val
        s.wait(0.06)
    return None


def back(s, offset):
    im = compass_frame(s)
    west = direction(im)
    require(abs(west - 591) <= 4, "Wrong direction for return")
    # Cancel lateral drift on the safe leg back from the ledge.
    if isinstance(s, PadSession):
        # Returning toward x=14 left the next start right on the lateral
        # correction threshold (x=15). Aim closer to the lane centre.
        target = 592 + max(-5, min(4, round(offset * 1.2 / 12.5)))
        for _ in range(3):
            if abs(west - target) <= 1:
                break
            s.turn((west - target) * 12.5, 0)
            s.wait(0.18)
            im = compass_frame(s)
            west = direction(im)
        require(abs(west - target) <= 1, "Cannot confirm return heading")
        name, _, progress, heading = terrain.locate(im)
        require(
            name in ("edge", "edge2") and 820 < progress < 1010 and abs(heading - west) <= 6,
            "Cannot verify the return path",
        )
        rest(s, returning=True)
        return
    correction = -round(max(-65, min(65, (offset - 14) * 1.2)))
    s.turn(correction, 0)
    s.wait(0.055)
    s.tap("s", 1.695)
    s.wait(0.075)
    rest(s)


def cycle(s, cmd):
    # Rest can refill the equipped stack from storage. Check again at Grace
    # before every departure, including the first one.
    available = check_arrows(s)
    require(
        available is not None, "Cannot read the first arrow slot. Check arrows and HUD at Grace."
    )
    require(available, "Out of arrows in the first slot. Restock at Grace before restarting.")
    offset, _ = approach(s)
    scope(s)
    fire, crossing = fire_when_clear(s)
    correction = (0, 0)
    confirmed = hit(s, fire)
    if not confirmed:
        log("hit unconfirmed")
        # Only the original opening has a calibrated stationary retry.
        if not crossing:
            fire, correction = follow_up(s, fire)
    dropped = fall(s, fire, correction, backup=bool(crossing))
    if not dropped:
        log("descent unconfirmed, returning after observation window")
    back(s, offset)
    log("rest menu after release", round(clock() - fire, 2))
    stand(s)
    return balance(s, cmd)


def orient(s):
    """Turn in place until west is at the calibrated heading. No walking."""
    for _ in range(8):
        im = s.frame()
        west = west_position(im)
        if west is None:
            # The compass wraps. Search a wider strip before rotating.
            strength, u, v = find(im[65:87, 463:815, 1], WEST)
            if strength > 0.75 and v == 4:
                west = u + 469
            else:
                matches = sorted(terrain.candidates(im), reverse=True)
                if matches and matches[0][0] >= 25:
                    west = matches[0][4]
                else:
                    s.turn(1440, 0)
                    s.wait(0.22)
                    continue
        if abs(west - 592) <= 1:
            return im
        s.turn(round((west - 592) * 12.5), 0)
        s.wait(0.21)
    raise RuntimeError("Unable to find west from this view")


def acquire(s, im):
    """Recover along the known path using verified top-down views."""
    if menu(im):
        s.tap("q")
        s.wait(3.3)
        require(not menu(s.frame()), "Could not leave Grace")
    s.turn(0, 1800)
    s.wait(0.65)
    center_at_grace(s)


def center_at_grace(s, *, departure=False):
    """Look down before entering. Recheck the mapped path after every step."""
    for _ in range(7):
        im = orient(s)
        name, x, y, west = terrain.locate(im)
        log("terrain", name, x, y, west)
        require(abs(west - 592) <= 6, "Terrain and compass disagree")
        if departure:
            require(
                name in ("home", "out3", "rear1") and abs(x) < 160 and -260 < y < 285,
                "Outside the Grace approach area",
            )
        centered = abs(x + 20) <= (23 if isinstance(s, PadSession) and not departure else 35)
        if name == "home" and prompt(im) and centered and -28 <= y <= 20:
            if departure:
                return im
            s.turn(0, -1100)
            s.wait(0.35)
            require(prompt(s.frame()), "Lost rest prompt")
            return
        # First retreat from the cliff. Forward steps are permitted only
        # behind Grace, with every move followed by a fresh localization.
        if y > 20:
            key, distance = "s", y
        elif y < -28:
            key, distance = "w", -y
        elif abs(x + 20) > 20:
            key, distance = ("d" if x + 20 > 0 else "a"), abs(x + 20)
        else:
            raise RuntimeError("No rest prompt at the mapped Grace position")
        duration = min(0.78, max(0.078, distance / 635 + 0.028))
        s.tap(key, duration)
        if departure:
            s.stick(0, 1, 0.2)
            s.wait(0.60)
        else:
            s.turn(0, 1250)
            s.wait(0.91)
    raise RuntimeError("Could not center at Grace within seven corrections")


def run(s, loops=None, minutes=None, *, target_runes=None):
    limits = [n for n in (loops, minutes, target_runes) if n is not None]
    require(len(limits) == 1 and limits[0] > 0, "Set one positive loop, time or rune limit")
    cmd = engine()
    start = clock()
    im = s.frame()
    if target_runes is not None:
        log(f"target balance {target_runes:,} runes")
        # Check a visible HUD before any movement. A seated character may
        # need to leave the Grace menu before the counter becomes readable.
        if not menu(im):
            visible = balance(s, cmd, seconds=1.2)
            if visible is not None and visible >= target_runes:
                log(f"target already reached at {visible:,} runes")
                return
    acquire(s, im)
    rest(s)
    stand(s)
    total = balance(s, cmd)
    require(total is not None, "Cannot read starting rune balance")
    initial = total
    log("starting runes", total)
    n = 0
    misses = 0
    while (
        (loops is None or n < loops)
        and (minutes is None or clock() - start < 60 * minutes)
        and (target_runes is None or total < target_runes)
    ):
        then = clock()
        after = cycle(s, cmd)
        require(after is not None, "Cannot verify runes after reset")
        require(after >= total, "Rune balance decreased or read incorrectly. Check character.")
        n += 1
        misses = 0 if after > total else misses + 1
        log(
            f"run {n} · {clock() - then:.1f}s · {after:,} runes (+{after - total:,}) · session +{after - initial:,}"
        )
        total = after
        require(misses < 3, "Three resets without a gain. Check ammunition and position.")
    if target_runes is not None:
        log(f"target reached at {total:,} runes")
    log("finished at Grace")
