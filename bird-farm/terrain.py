"""Localize the player from stable features in a downward camera view."""

from pathlib import Path

from vision import cv, np

CENTER = np.array([640.0, 360.0])
MAP = Path(__file__).with_name("calibration") / "terrain.npz"


def describe(im):
    b, g, r = cv.split(im.astype(np.int16))
    # Exclude stains, glowing messages, HUD, character, cape and shadow.
    reject = ((r > g + 29) & (r > b + 16)) | (g > 214)
    mask = 255 - cv.dilate(reject.astype("uint8") * 255, np.ones((27, 27), np.uint8))
    mask[:115] = 0
    mask[580:] = 0
    mask[:, :199] = 0
    mask[:, 1090:] = 0
    mask[243:576, 494:778] = 0
    mask[395:580, 377:584] = 0
    gray = cv.createCLAHE(clipLimit=2.0).apply(im[:, :, 1])
    # SIFT builds its scale pyramid before applying the mask. Restrict that
    # work to the terrain with a border for features near the mask edges.
    region = np.s_[64:640, 144:1152]
    kp, desc = cv.SIFT_create(contrastThreshold=0.04).detectAndCompute(gray[region], mask[region])
    if desc is None or not kp:
        raise RuntimeError("No stable terrain visible")
    keep = np.argsort([-k.response for k in kp])[:950]
    points = np.float32([kp[i].pt for i in keep])
    points += (region[1].start, region[0].start)
    return points, desc[keep].astype("uint8")


def compare(ref, live):
    a, da = ref
    b, db = live
    if min(len(a), len(b)) < 12:
        return
    pairs = cv.BFMatcher().knnMatch(da, db, k=2)
    pairs = [m for m, n in pairs if m.distance < 0.73 * n.distance]
    if len(pairs) < 10:
        return
    u = np.float32([a[m.queryIdx] for m in pairs])
    v = np.float32([b[m.trainIdx] for m in pairs])
    mat, ok = cv.estimateAffinePartial2D(u, v, method=cv.RANSAC, ransacReprojThreshold=7)
    if mat is None:
        return
    good = u[ok.ravel() != 0]
    M = mat[:, :2]
    size = np.linalg.norm(M[0])
    angle = np.degrees(np.arctan2(M[1, 0], M[0, 0]))
    dx, dy = M @ CENTER + mat[:, 2] - CENTER
    return (
        len(good),
        round(dx),
        round(dy),
        round(angle, 1),
        round(size, 2),
        round(np.ptp(good[:, 0])),
        round(np.ptp(good[:, 1])),
    )


# View centres in approximate pixels along the path, plus compass W at capture.
VIEWS = {
    "home": (0, 592),
    "rear1": (-224, 592),
    "rear2": (-515, 592),
    "out3": (117, 595),
    "out2": (382, 595),
    "out1": (665, 595),
    "edge": (839, 592),
    "edge2": (925, 592),
}
with np.load(MAP) as data:
    REFS = {name: (data[name + "p"], data[name + "d"]) for name in VIEWS}


def candidates(im, views=VIEWS):
    live = describe(im)
    for name in views:
        match = compare(REFS[name], live)
        if match is None:
            continue
        n, x, y, angle, scale, w, h = match
        if n < 14 or max(w, h) < 130 or min(w, h) < 35 or not 0.79 <= scale <= 1.23:
            continue
        base, west = VIEWS[name]
        a = np.radians(angle)
        lateral = round((x * np.cos(a) + y * np.sin(a)) / scale)
        progress = round(base + (-x * np.sin(a) + y * np.cos(a)) / scale)
        yield n, name, lateral, progress, round(west + angle * 136 / 90), angle


def locate(im):
    # Home is the first reference. A strong, nearby match need not
    # wait for comparisons against all seven more distant views.
    matches = candidates(im)
    first = next(matches, None)
    if first is None:
        raise RuntimeError("Terrain not recognized near Grace")
    count, name, x, y, west, _ = first
    if name == "home" and count >= 90 and max(abs(x), abs(y)) <= 65:
        return name, x, y, west
    points = sorted([first, *matches], reverse=True)
    if points[0][0] < 19:
        raise RuntimeError("Terrain not recognized near Grace")
    _, name, x, y, w, _ = points[0]
    if abs(x) > 335 or not -750 < y < 1020:
        raise RuntimeError("Outside the calibrated path")
    return name, x, y, w


def edge_check(im, x, y):
    # Independent matches on the sloped rock beside the tip. A lost or
    # occluded reference must never authorize a step toward the ravine.
    for n, name, dx, progress, west, _ in candidates(im, ("edge", "edge2")):
        if (
            n >= 18
            and abs(west - 592) <= 6
            and abs(dx - (x - 46)) < 38
            and abs((progress - 839) - (y - 158) * 1.15) < 43
        ):
            return True
    return False
