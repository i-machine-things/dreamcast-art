#!/usr/bin/env python3
"""Turn a disc scan into printable disc art, redrawn as clean shapes in solid colours.

    tools/make-disc.py start GAME [SCAN]    find the disc, list its colours, write a recipe
    tools/make-disc.py pick GAME X Y        show the colour of the scan at a spot
    tools/make-disc.py build GAME           build the art from the recipe and check it
    tools/make-disc.py zoom GAME X Y SIZE   close-up of a SIZE mm square, X Y is its top left corner
    tools/make-disc.py finish GAME          build, then save the SVG, PNG and Avery PDF in the game's
                                            folder. Refuses while there are CHECK lines.

GAME is the folder name, like my-game. For one disc of a set use my-game-disc-1.
SCAN defaults to work/GAME/scan.*. Until "finish", everything stays in work/GAME/:

    grid.png      the straightened scan with a ruler in mm
    compare.png   scan on the left, your art on the right
    zoom.png      the same for the close-up
    recipe.json   what to build. Edit it, build, look, repeat.

Recipe, all positions in mm from the top left of the 120 x 120 mm disc:

    port        true if the game never had an official Dreamcast release, so this is a fan-made
                port. false if it did. This picks the note printed at the bottom.
    copyright   like "©1999 SEGA". Use the year and company printed on the disc.
    rotate      degrees to turn the scan clockwise (negative: counter-clockwise) to level it
    background  colour that fills the disc wherever there is no art
    inks        the solid colours of the art. "scan" lists every shade in the scan that belongs to
                this ink, "print" is the colour to print it in. An ink printed in the background
                colour disappears. Add "outline": ["#rrggbb", 0.4] to draw a 0.4 mm edge around it.
    art         the parts of the scan to keep. Everything outside them becomes background. Art that
                reaches the green circle is extended to the edge of the disc.
    small_text  lettering with strokes thinner than this many mm is removed, and what is behind it
                filled in. Lower it if small details of the art go missing. 0 keeps everything.
    swap        areas where one ink was mistaken for another, by print colour:
                [{"box": [x0, y0, x1, y1], "ring": [20, 23.5], "from": "#rrggbb", "to": "#rrggbb"}]
                Bare metal is see-through to the data side of the disc. Near the centre that shows
                up as a dark band, arcs and tiny codes across metal lettering. They are not art:
                swap them to the metal ink. With two shapes, only where they overlap is swapped.
    heal        areas to remove from the art, like logos and badges. The shapes and colours around
                them are continued across. Keep them tight: only as big as the thing to remove.
    cover       areas to paint: {"curve": [[x, y], ...], "fill": "#rrggbb"}. Use it to redraw
                something heal didn't get right. fill defaults to the background.
    lettering   titles to set again when the scan can't give you clean ones, like a logo that runs
                across the plastic centre. Heal the old one first. The text is fitted to the box:
                [{"text": "MY GAME", "box": [x0, y0, x1, y1], "colour": "#rrggbb", "slant": 12,
                  "outline": ["#rrggbb", 0.5], "font": "narrow"}]
                font is narrow, wide or round. slant (degrees) and outline are optional.
    hub         {"r": 23, "fill": "#rrggbb"} fills the centre with one colour, or null. Only for discs
                with one plain colour or nothing printed there. Otherwise heal the plastic ring.
    rings       outlines around the disc: [{"r": 55, "w": 0.5, "colour": "#rrggbb"}]
    cd_logo     {"x": centre, "y": centre, "w": width, "colour": "#rrggbb"}, or null
    footer      Dreamcast logo, copyright, SEGA logo and note, centred. "y" is its top edge, "size"
                scales it, "plate" is a colour to put behind it or null. Always printed.
    extra       your own SVG elements, in mm, drawn on top of the art
    descreen    0 to 4, smooths away print dots before tracing
    specks      smallest detail to keep, in square mm
    disc, edge  where the disc is in the scan: [x, y, radius] in scan pixels, and the radius in mm
                where the art stops. Only change these if the red circle in grid.png is not on the
                edge of the printing.

Shapes: "box": [x0, y0, x1, y1]   "circle": [x, y, r]   "poly": [[x, y], ...] straight sides
        "curve": [[x, y], ...] smooth closed curve through the points
        "ring": [r0, r1] the band between two radii, around the disc centre
"""
import argparse
import importlib.util
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from contourpy import contour_generator
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi
from scipy import optimize

Image.MAX_IMAGE_PIXELS = None
ROOT = Path(__file__).resolve().parent.parent
LOGOS = Path(__file__).resolve().parent / "logos"
N = 2835                # 120 mm at 600 dpi
MM = 600 / 25.4
MID = N / 2
SAFE, HOLE = 56.0, 7.5  # radius in mm
PRINTED = 58.2          # usual radius of the printing on a disc
PLASTIC, HUB = 10.2, 23.5  # nothing is printed inside the first, the second is see-through
MARK = 'data-tool="make-disc"'
NOTES = {True: ["Unofficial fan-made port for Dreamcast", "Not produced or licensed by SEGA. Not for resale."],
         False: ["Personal backup copy. Not for resale."]}

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("make_sheet", ROOT / "make-sheet.py")
sheet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sheet)


# ---------------------------------------------------------------- helpers

def rgb(c):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)):
        sys.exit(f"Bad colour {c!r}. Write it as #rrggbb.")
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float)


def hexa(v):
    return "#" + "".join(f"{int(round(float(x))):02x}" for x in v)


def lab(a):
    """sRGB 0-255 to CIE Lab."""
    a = np.asarray(a, np.float32) / 255
    a = np.where(a > .04045, ((a + .055) / 1.055) ** 2.4, a / 12.92)
    xyz = a @ np.array([[.4124, .2126, .0193], [.3576, .7152, .1192], [.1805, .0722, .9505]], np.float32)
    xyz = xyz / np.array([.9505, 1, 1.089], np.float32)
    f = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def contrast(a, b):
    def lum(c):
        c = rgb(c) / 255
        c = np.where(c > .04045, ((c + .055) / 1.055) ** 2.4, c / 12.92)
        return c @ [.2126, .7152, .0722]
    a, b = sorted((lum(a), lum(b)))
    return (b + .05) / (a + .05)


def curve(points):
    """Smooth closed curve through the points."""
    p = np.array(points, float)
    if len(p) < 3:
        sys.exit("A curve needs at least 3 points.")
    a, b, c, d = np.roll(p, 1, 0), p, np.roll(p, -1, 0), np.roll(p, -2, 0)
    t = np.linspace(0, 1, 24, endpoint=False)[:, None, None]
    q = .5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3)
    return q.transpose(1, 0, 2).reshape(-1, 2).tolist()


def shape_mask(s):
    keys = [k for k in ("box", "circle", "poly", "curve", "ring") if k in s]
    if len(keys) > 1:
        return np.logical_and.reduce([shape_mask({k: s[k]}) for k in keys])
    if "curve" in s:
        s = {"poly": curve(s["curve"])}
    im = Image.new("L", (N, N), 0)
    d = ImageDraw.Draw(im)
    if "box" in s:
        x0, y0, x1, y1 = (v * MM for v in s["box"])
        d.rectangle([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], fill=255)
    elif "circle" in s:
        x, y, r = (v * MM for v in s["circle"])
        d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    elif "poly" in s:
        d.polygon([(x * MM, y * MM) for x, y in s["poly"]], fill=255)
    elif "ring" in s:
        a, b = sorted(v * MM for v in s["ring"])
        d.ellipse([MID - b, MID - b, MID + b, MID + b], fill=255)
        d.ellipse([MID - a, MID - a, MID + a, MID + a], fill=0)
    else:
        sys.exit(f"Shape needs box, circle, poly, curve or ring: {json.dumps(s)}")
    return np.array(im) > 0


def shape_path(s):
    def circle(x, y, r):
        return f"M{x - r:.1f},{y:.1f}a{r:.1f},{r:.1f} 0 1 0 {2 * r:.1f},0a{r:.1f},{r:.1f} 0 1 0 {-2 * r:.1f},0Z"
    if "box" in s:
        x0, y0, x1, y1 = (v * MM for v in s["box"])
        return f"M{x0:.1f},{y0:.1f}H{x1:.1f}V{y1:.1f}H{x0:.1f}Z"
    if "circle" in s:
        return circle(*(v * MM for v in s["circle"]))
    if "ring" in s:
        return "".join(circle(MID, MID, r * MM) for r in s["ring"])
    points = curve(s["curve"]) if "curve" in s else s["poly"]
    return "M" + " ".join(f"{x * MM:.1f},{y * MM:.1f}" for x, y in points) + "Z"


def union(shapes):
    m = np.zeros((N, N), bool)
    for s in shapes:
        m |= shape_mask(s)
    return m


# ---------------------------------------------------------------- the scan

def open_scan(path):
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        white = Image.new("RGBA", im.size, "white")
        im = Image.alpha_composite(white, im)
    return im.convert("RGB")


def find_outline(im):
    """Fit a circle to the outline of the disc. Returns x, y, radius in scan pixels."""
    k = max(im.size) / 900
    small = im.resize((round(im.width / k), round(im.height / k)), Image.LANCZOS)
    a = np.array(small).astype(float)
    h, w = a.shape[:2]
    c = max(4, round(.025 * min(h, w)))
    corners = np.concatenate([p.reshape(-1, 3) for p in (a[:c, :c], a[:c, -c:], a[-c:, :c], a[-c:, -c:])])
    m = np.abs(a - np.median(corners, 0)).max(2) > 26
    m = ndi.binary_opening(ndi.binary_fill_holes(m), iterations=2)
    l, n = ndi.label(m)
    if not n:
        return [im.width / 2, im.height / 2, min(im.size) / 2]
    m = l == 1 + np.argmax(ndi.sum(m, l, range(1, n + 1)))
    ys, xs = np.where(m)
    x, y = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    pts = []
    for t in np.linspace(0, 2 * np.pi, 720, endpoint=False):
        r = np.arange(0, math.hypot(h, w), .5)
        px, py = np.rint(x + r * np.cos(t)).astype(int), np.rint(y + r * np.sin(t)).astype(int)
        ok = (px >= 0) & (py >= 0) & (px < w) & (py < h)
        hit = np.where(m[py[ok], px[ok]])[0]
        if len(hit):
            e = r[ok][hit[-1]]
            pts.append((x + e * np.cos(t), y + e * np.sin(t)))
    p = np.array(pts)
    for _ in range(8):
        s = np.linalg.lstsq(np.c_[2 * p, np.ones(len(p))], (p ** 2).sum(1), rcond=None)[0]
        r = math.sqrt(s[2] + s[0] ** 2 + s[1] ** 2)
        e = np.abs(np.hypot(*(p - s[:2]).T) - r)
        keep = e <= max(.6, 2 * np.median(e))
        if keep.all() or keep.sum() < 60:
            break
        p = p[keep]
    return [float(v * k) for v in (s[0] + .5, s[1] + .5, r)]


def find_disc(im):
    """Find the edge of the printing, which is where the colour changes all the way round."""
    k = max(im.size) / 1000
    a = np.array(im.resize((round(im.width / k), round(im.height / k)), Image.LANCZOS)).astype(np.float32)
    a = ndi.gaussian_filter(a, (.8, .8, 0))
    size = max(a.shape[:2])
    t = np.linspace(0, 2 * np.pi, 360, endpoint=False)

    def ring(x, y, r):
        at = [y - .5 + r * np.sin(t), x - .5 + r * np.cos(t)]
        return np.stack([ndi.map_coordinates(a[..., i], at, order=1, mode="nearest") for i in range(3)], -1)

    def score(v, gap):
        x, y, r = v
        return np.minimum(np.abs(ring(x, y, r - gap) - ring(x, y, r + gap)).max(1), 160).mean()
    x, y, r = (v / k for v in find_outline(im))
    r = min(r, size / 2)
    best = (x, y, r * .97)
    for gap, step, reach, near in ((5, 5, 3, .92), (3, 2, 2, .985), (2, 1, 2, .995)):
        x, y, r0 = best
        radii = np.arange(r * .91, r * 1.0, 2) if gap == 5 else np.arange(r0 * near, r0 * (2 - near), 1)
        best = max(((x + i * step, y + j * step, q) for i in range(-reach, reach + 1)
                    for j in range(-reach, reach + 1) for q in radii), key=lambda v: score(v, gap))
    fit = optimize.minimize(lambda v: -score(v, 2), best, method="Nelder-Mead",
                            options={"initial_simplex": np.array(best) + [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]})
    x, y, r = fit.x * k
    return [round(float(v), 1) for v in (x, y, r * 60 / PRINTED)]


def straighten(im, disc, rotate):
    """Map the disc to a 2835 px square. Returns the picture and how much it was enlarged."""
    x, y, r = disc
    f = MID / r
    if f < .6:
        im = im.resize((round(im.width * f * 1.4), round(im.height * f * 1.4)), Image.LANCZOS)
        x, y, r = (v * f * 1.4 for v in (x, y, r))
    k, t = r / MID, math.radians(rotate)
    c, s = k * math.cos(t), k * math.sin(t)
    out = im.transform((N, N), Image.AFFINE, (c, s, x - c * MID - s * MID, -s, c, y + s * MID - c * MID),
                       Image.BICUBIC, fillcolor="white")
    return np.array(out), max(1.0, f)


def guess_tilt(a):
    """Angle that makes the rows of lettering line up best."""
    g = np.array(Image.fromarray(a).convert("L").resize((700, 700), Image.LANCZOS)).astype(float)
    g = np.abs(g - ndi.gaussian_filter(g, 4))
    yy, xx = np.mgrid[:700, :700] - 349.5
    r = np.hypot(xx, yy)
    g[(r > 300) | (r < 140)] = 0

    def score(t):
        p = ndi.rotate(g, t, reshape=False, order=1).sum(1)
        return (np.diff(p) ** 2).sum()
    best = max(np.arange(-20, 20.1, .5), key=score)
    best = max(np.arange(best - .5, best + .51, .1), key=score)
    return -round(float(best), 1)


def colours(a, count=12):
    """The solid colours of the scan: hex, share of the disc, and a spot in mm where each is found."""
    yy, xx = np.mgrid[2:N:5, 2:N:5]
    r = np.hypot(xx - MID, yy - MID) / MM
    ok = (r < 55.5) & (r > 23)
    small = ndi.median_filter(a, (5, 5, 1))[2::5, 2::5]
    flat = np.abs(small.astype(float) - ndi.uniform_filter(small.astype(float), (3, 3, 0))).max(2) < 9
    px, x, y = small[ok & flat].astype(float), xx[ok & flat] / MM, yy[ok & flat] / MM
    cells, where, n = np.unique((lab(px) / 5).round().astype(int), axis=0, return_inverse=True, return_counts=True)
    where = where.ravel()
    # Rare colours count for more than their size, so small but distinct inks are found too.
    weight, mean = n ** .5 * (n > 4), np.stack([np.bincount(where, px[:, i]) / n for i in range(3)], -1)
    spots, pick = lab(mean), [int(np.argmax(weight))]
    while len(pick) < count:
        d = np.min([np.linalg.norm(spots - spots[i], axis=1) for i in pick], 0)
        i = int(np.argmax(weight ** .5 * d * (d > 13)))
        if not weight[i] or d[i] <= 13:
            break
        pick.append(i)
    near = np.argmin([np.linalg.norm(spots - spots[i], axis=1) for i in pick], 0)[where]
    out = []
    for i in range(len(pick)):
        m = near == i
        if m.mean() < .002:
            continue
        c = np.median(px[m], 0)
        mask = np.zeros(ok.shape, bool)
        mask[ok & flat] = m
        j = np.unravel_index(np.argmax(ndi.uniform_filter(mask.astype(np.float32), 9) * mask), mask.shape)
        out.append((hexa(c), m.mean(), round(xx[j] / MM), round(yy[j] / MM)))
    return sorted(out, key=lambda o: -o[1])


def find_edge(a):
    """Radius where the art stops: the edge of the printing, or just inside a ring printed around it."""
    t = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    a = ndi.median_filter(a, (3, 3, 1)).astype(float)

    def ring(r):
        return a[(MID + r * MM * np.sin(t)).astype(int), (MID + r * MM * np.cos(t)).astype(int)]
    inside = ring(55.9)
    for r in np.arange(56.1, 57.6, .1):
        if (np.abs(ring(r) - inside).max(1) > 40).mean() > .6:
            return round(float(r) - .8, 1)
    return 57.4


def print_dots(a):
    """How much smoothing the scan needs, 0 if it has no visible print dots."""
    yy, xx = np.mgrid[:N, :N]
    r = np.hypot(xx - MID, yy - MID) / MM
    g = np.array(Image.fromarray(a).convert("L")).astype(np.float32)
    busy = (np.abs(g - ndi.uniform_filter(g, 9)) > 14)[(r > 24) & (r < 55)].mean()
    return 3 if busy > .25 else 0


def grid(a, path):
    """The scan with a ruler, for reading off positions."""
    z = 12
    im = Image.fromarray(a).resize((120 * z, 120 * z), Image.LANCZOS).convert("RGB")
    out = Image.new("RGB", (120 * z + 60, 120 * z + 60), "white")
    out.paste(im, (40, 40))
    d = ImageDraw.Draw(out, "RGBA")
    font = ImageFont.load_default(20)
    for v in range(0, 121, 5):
        p = 40 + v * z
        col = (255, 0, 255, 150 if v % 10 == 0 else 60)
        d.line([p, 40, p, 40 + 120 * z], fill=col)
        d.line([40, p, 40 + 120 * z, p], fill=col)
        if v % 10 == 0:
            d.text((p, 20), str(v), fill="black", font=font, anchor="mm")
            d.text((20, p), str(v), fill="black", font=font, anchor="mm")
    m = 40 + 60 * z
    for r, colour in ((PRINTED * z, (255, 0, 0, 255)), (SAFE * z, (0, 200, 0, 255))):
        d.ellipse([m - r, m - r, m + r, m + r], outline=colour, width=2)
    out.save(path)


# ---------------------------------------------------------------- tracing

def simplify(p, tol):
    """Douglas-Peucker."""
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    stack = [(0, len(p) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        d, q = p[j] - p[i], p[i + 1:j] - p[i]
        n = math.hypot(*d)
        e = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / n if n > 1e-9 else np.hypot(*q.T)
        k = int(e.argmax())
        if e[k] > tol:
            k += i + 1
            keep[k] = True
            stack += [(i, k), (k, j)]
    return np.where(keep)[0]


def soften(p, s):
    """Smooth a closed outline but leave its real corners alone."""
    n = len(p)
    sig = .9 if s < 1.3 else 1.7 * s
    if n < 8 * s:
        return p
    far = int(np.hypot(*(p - p[0]).T).argmax())
    p = np.roll(p, -far, 0)
    i = simplify(np.r_[p, p[:1]], .75 * s)[:-1]
    q = p[i]
    a, b = q - np.roll(q, 1, 0), np.roll(q, -1, 0) - q
    turn = np.abs((np.degrees(np.arctan2(b[:, 1], b[:, 0]) - np.arctan2(a[:, 1], a[:, 0])) + 180) % 360 - 180)
    corner = i[(turn > 48) & (np.minimum(np.hypot(*a.T), np.hypot(*b.T)) > 2.2 * s)]
    if not len(corner):
        return ndi.gaussian_filter1d(p, sig, axis=0, mode="wrap")
    out = []
    for k, u in enumerate(corner):
        v = corner[(k + 1) % len(corner)]
        seg = p[u:v + 1] if v > u else np.r_[p[u:], p[:v + 1]]
        if len(seg) > 6:
            t = np.linspace(0, 1, len(seg))[:, None]
            base = seg[0] * (1 - t) + seg[-1] * t
            e = seg - base                      # odd reflection pins both ends
            e = ndi.gaussian_filter1d(np.r_[-e[::-1][:-1], e, -e[::-1][1:]], sig, axis=0)
            seg = base + e[len(seg) - 1:2 * len(seg) - 1]
        out.append(seg[:-1])
    return np.concatenate(out)


def outline(mask, s):
    ys, xs = np.where(mask)
    if not len(ys):
        return ""
    y0, x0 = ys.min(), xs.min()
    pad = int(4 * s) + 4
    f = np.pad(mask[y0:ys.max() + 1, x0:xs.max() + 1], pad).astype(np.float32)
    f = ndi.gaussian_filter(f, .6 * s)
    out = []
    for line in contour_generator(z=f).lines(.5):
        p = soften(line[:-1], s)
        if len(p) < 4:
            continue
        p = np.r_[p, p[:1]]
        half = int(np.hypot(*(p - p[0]).T).argmax())
        p = np.r_[p[:half + 1][simplify(p[:half + 1], .2)], p[half:][simplify(p[half:], .2)][1:-1]]
        p = p - pad + (x0 + .5, y0 + .5)
        out.append("M" + " ".join(f"{x:.1f},{y:.1f}" for x, y in p) + "Z")
    return "".join(out)


def separate(a, inks, s, r, heal, outside, swaps):
    """Give every pixel to its nearest ink, then take out fringes, specks and small lettering."""
    a = ndi.median_filter(a, (3, 3, 1)).astype(np.float32)
    if r.get("descreen"):
        a = ndi.gaussian_filter(a, (r["descreen"], r["descreen"], 0))
    a = lab(a) * np.float32([.8, 1, 1])
    best, out = np.full(a.shape[:2], np.inf, np.float32), np.zeros(a.shape[:2], np.int8)
    for i, ink in enumerate(inks):
        for c in ink["scan"]:
            d = ((a - (lab(rgb(c)) * [.8, 1, 1]).astype(np.float32)) ** 2).sum(-1)
            near = d < best
            best[near], out[near] = d[near], ink["group"]
    for mask, old, new in swaps:
        out[mask & (out == old)] = new
    size = max(1.0, .65 * s)
    n = math.ceil(size)
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    dot = xx ** 2 + yy ** 2 <= size * size + .01
    good = np.zeros(out.shape, bool)
    groups = 1 + max(i["group"] for i in inks)
    mid = slice(int(MID - HUB * MM), int(MID + HUB * MM) + 1)
    y, x = np.mgrid[mid, mid] - MID
    clear = np.hypot(x, y) < HUB * MM
    for i in range(groups):
        m = out == i
        core = ndi.binary_opening(m, dot)
        if not core.any():
            continue
        core = ndi.binary_dilation(core, iterations=int(5 * s), mask=m)
        l, count = ndi.label(core, np.ones((3, 3)))
        area = np.bincount(l.ravel(), minlength=count + 1)
        keep = area >= r.get("specks", .05) * MM * MM
        thin = r.get("small_text", 0)
        if thin:
            # Lettering is both thin and short. Thin but long lines are art.
            thick = ndi.maximum(ndi.distance_transform_edt(core), l, range(count + 1))
            boxes = ndi.find_objects(l)
            long = np.array([True] + [math.hypot(b[0].stop - b[0].start, b[1].stop - b[1].start) > 6 * MM
                                      for b in boxes])
            keep &= long | (2 * thick > thin * MM)
        keep[0] = False
        m = keep[l]
        # The see-through centre is full of reflections. Only solid shapes are art there.
        part = m[mid, mid]
        solid = ndi.distance_transform_edt(ndi.distance_transform_edt(part) <= .3 * MM) <= .4 * MM
        part &= solid | ~clear
        l, count = ndi.label(part)
        inside = np.bincount(l.ravel(), minlength=count + 1) < 8 * MM * MM
        inside[np.unique(l[~clear])] = False
        part &= ~inside[l]
        good |= m
    good &= ~heal & ~outside
    if not good.any():
        sys.exit("Nothing left after cleaning. Check the ink colours against the scan.")
    i = ndi.distance_transform_edt(~good, return_distances=False, return_indices=True)
    out = out[tuple(i)]
    l, _ = ndi.label(heal & ~outside)
    for box in ndi.find_objects(l):
        bridge(out, good, l > 0, box, groups)
    # Past the printed edge, carry on whatever is at the edge.
    i = ndi.distance_transform_edt(outside, return_distances=False, return_indices=True)
    return out[tuple(i)]


def bridge(out, good, heal, box, count):
    """Continue the shapes around a healed area smoothly across it."""
    k, pad = 4, 40
    box = tuple(slice(max(0, b.start - pad), b.stop + pad) for b in box)
    inks, hole = out[box], heal[box]
    known = good[box][::k, ::k]
    v = np.stack([inks[::k, ::k] == i for i in range(count)], -1).astype(np.float32)
    start = v.copy()
    for size in [25] * 25 + [13] * 40 + [7] * 60 + [3] * 80:
        v = ndi.uniform_filter(v, (size, size, 0), mode="nearest")
        v[known] = start[known]
    big = np.stack([ndi.zoom(v[..., i], k, order=1, mode="nearest", grid_mode=True)[:hole.shape[0], :hole.shape[1]]
                    for i in range(count)], -1)
    inks[hole] = big.argmax(-1)[hole]


# ---------------------------------------------------------------- building

def logo(name, x, y, w, colour, inner="#ffffff"):
    t = (LOGOS / f"{name}.svg").read_text()
    vb = re.search(r'viewBox="([^"]+)"', t).group(1)
    _, _, vw, vh = map(float, vb.split())
    body = t[t.index(">") + 1:t.rindex("</svg>")].replace("#111111", colour).replace("#222222", inner)
    return f'<svg x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{w * vh / vw:.1f}" viewBox="{vb}">{body}</svg>'


# family, weight, width and the name of the font file's style
FONTS = {"narrow": ("Noto Sans", 900, "75%", "Condensed Black"), "wide": ("Lato", 900, "100%", "Black"),
         "round": ("DejaVu Sans", 700, "100%", "Bold")}


def lettering(t):
    """Set a line of text so its letters exactly fill the box."""
    if t.get("font", "narrow") not in FONTS:
        sys.exit(f"font should be one of: {', '.join(FONTS)}")
    family, weight, width, style = FONTS[t.get("font", "narrow")]
    file = subprocess.run(["fc-match", "-f", "%{file}", f"{family}:style={style}"], capture_output=True, text=True).stdout
    font = ImageFont.truetype(file, 1000)
    a0, b0, a1, b1 = font.getbbox(t["text"], anchor="ls")
    x0, y0, x1, y1 = (v * MM for v in t["box"])
    lean = math.tan(math.radians(t.get("slant", 0))) * (y1 - y0)
    kx, ky = (x1 - x0 - abs(lean)) / (a1 - a0), (y1 - y0) / (b1 - b0)
    if kx <= 0 or ky <= 0:
        sys.exit(f"The box is too small for the lettering: {json.dumps(t)}")
    shear = -lean / (y1 - y0)
    text = t["text"].replace("&", "&amp;").replace("<", "&lt;")
    matrix = f"matrix(1,0,{shear:.4f},1,{x0 + max(0, -lean) - shear * y1:.2f},0) " \
             f"translate(0,{y1 - b1 * ky:.2f}) scale({kx:.5f},{ky:.5f}) translate({-a0},0)"
    common = f'font-family="{family}" font-weight="{weight}" font-stretch="{width}" font-size="1000" transform="{matrix}"'
    out = ""
    if t.get("outline"):
        c, w = t["outline"]
        out = f'<text {common} fill="{c}" stroke="{c}" stroke-width="{2 * w * MM / math.sqrt(kx * ky):.0f}" ' \
              f'stroke-linejoin="round">{text}</text>'
    return out + f'<text {common} fill="{t["colour"]}">{text}</text>'


def footer(f, copyright, notice, background):
    """Returns the SVG and its bounding box in mm."""
    c, z = f["colour"], f.get("size", 1)
    y0 = f["y"] * MM
    plate = f.get("plate")
    o = []

    def text(y, size, t):
        t = t.replace("&", "&amp;").replace("<", "&lt;")
        o.append(f'<text x="{MID}" y="{y0 + y * z:.1f}" text-anchor="middle" font-family="Nimbus Sans Narrow" '
                 f'font-size="{size * z:.1f}" fill="{c}">{t}</text>')
    left = MID - 430 * z
    o.append(logo("dreamcast-swirl", left, y0, 192 * z, c))
    o.append(logo("dreamcast-word", left + 240 * z, y0 + 33 * z, 620 * z, c))
    text(225, 46, copyright)
    o.append(logo("sega", MID - 141 * z, y0 + 257 * z, 282 * z, c, plate or background))
    y = 354
    for t in notice:
        y += 42
        text(y, 36, t)
    h = (y + 10) * z
    wide = max([430] + [len(t) * 7.6 for t in notice]) * z
    box = [(MID - wide) / MM, f["y"], (MID + wide) / MM, f["y"] + h / MM]
    if plate:
        p = 26 * z
        o.insert(0, f'<rect x="{MID - wide - p:.1f}" y="{y0 - p:.1f}" width="{2 * (wide + p):.1f}" '
                    f'height="{h + 2 * p:.1f}" rx="{p:.1f}" fill="{plate}"/>')
    return "".join(o), box


def build(game):
    """Build the art and report. Returns the list of things that must be fixed."""
    work = ROOT / "work" / game
    r = load(work)
    scan, s = straighten(open_scan(work / r["scan"]), r["disc"], r.get("rotate", 0))
    Image.fromarray(scan).save(work / "straight.png", compress_level=1)
    grid(scan, work / "grid.png")
    bg, edge = r["background"], r.get("edge", SAFE)
    rgb(bg)
    yy, xx = np.mgrid[:N, :N] + .5
    rad = np.hypot(xx - MID, yy - MID) / MM
    outside = rad > edge
    area, heal = union(r["art"]), union(r.get("heal", [])) | (rad < PLASTIC)
    fix, note = [], []

    # Art that reaches the edge carries on to the rim.
    k = np.minimum(1, (edge - .3) / np.maximum(rad, 1))
    area = area[(MID + (yy - MID) * k).astype(int), (MID + (xx - MID) * k).astype(int)]
    prints = list(dict.fromkeys(i["print"].lower() for i in r["inks"]))
    inks = [dict(i, scan=[i["scan"]] if isinstance(i["scan"], str) else i["scan"],
                 group=prints.index(i["print"].lower())) for i in r["inks"]]
    swaps = []
    for x in r.get("swap", []):
        for k in ("from", "to"):
            if str(x.get(k)).lower() not in prints:
                sys.exit(f"swap: {k} should be the print colour of one of the inks: {', '.join(prints)}")
        swaps.append((shape_mask(x), prints.index(x["from"].lower()), prints.index(x["to"].lower())))
    ink_map = separate(scan, inks, s, r, heal, outside, swaps)
    layers = {c: (ink_map == i) & area for i, c in enumerate(prints) if rgb(c) is not None and c != bg.lower()}
    edges = {i["print"].lower(): i["outline"] for i in inks if i.get("outline")}
    o = [f'<rect width="{N}" height="{N}" fill="{bg}"/>']
    for colour, m in sorted(layers.items(), key=lambda x: (x[0] in edges, -x[1].sum())):
        if not m.any():
            continue
        path = outline(m, s)
        if colour in edges:
            c, w = edges[colour]
            rgb(c)
            o.append(f'<path fill="{c}" stroke="{c}" stroke-width="{2 * w * MM:.1f}" stroke-linejoin="round" '
                     f'fill-rule="evenodd" d="{path}"/>')
        o.append(f'<path fill="{colour}" stroke="{colour}" stroke-width=".7" fill-rule="evenodd" d="{path}"/>')
    for x in r.get("cover", []):
        o.append(f'<path fill="{x.get("fill", bg)}" fill-rule="evenodd" d="{shape_path(x)}"/>')
    if r.get("hub"):
        o.append(f'<path fill="{r["hub"]["fill"]}" d="{shape_path({"circle": [60, 60, r["hub"]["r"]]})}"/>')
    for x in r.get("rings", []):
        o.append(f'<circle cx="{MID}" cy="{MID}" r="{x["r"] * MM:.1f}" fill="none" stroke="{x["colour"]}" '
                 f'stroke-width="{x["w"] * MM:.1f}"/>')
    o += [lettering(t) for t in r.get("lettering", [])]
    if r.get("extra"):
        o.append(f'<g transform="scale({MM:.5f})">{r["extra"]}</g>')

    for x in r.get("heal", []):
        share = (shape_mask(x) & (rad < edge)).sum() / (rad < edge).sum()
        if share > .12:
            fix.append(f"This heal area wipes {share:.0%} of the disc. Make it fit tightly around what you want "
                       f"to remove: {json.dumps(x)}")

    # Look at the art without the logos, to see what they would sit on.
    write_svg(work / "disc.svg", o)
    under, _ = sheet.render(work / "disc.svg")

    def place(name, box, colour, plate):
        x0, y0, x1, y1 = box
        if max(math.hypot(x - 60, y - 60) for x in (x0, x1) for y in (y0, y1)) > SAFE:
            fix.append(f"The {name} goes outside the safe zone (green circle). Move it in or make it smaller.")
        dx, dy = max(x0 - 60, 60 - x1, 0), max(y0 - 60, 60 - y1, 0)
        if math.hypot(dx, dy) < HOLE + 1:
            fix.append(f"The {name} runs into the centre hole. Move it.")
        part = under[max(0, int(y0 * MM)):int(y1 * MM), max(0, int(x0 * MM)):int(x1 * MM)].reshape(-1, 3).astype(float)
        if not len(part):
            return
        behind = plate or hexa(np.median(part, 0))
        if not plate and (np.abs(part - np.median(part, 0)).max(1) > 40).mean() > .015:
            fix.append(f"The {name} sits on top of art, in the area x {x0:.0f} to {x1:.0f}, y {y0:.0f} to {y1:.0f}. "
                       f"Move it to a plain area, or clear that area with heal or cover.")
        if contrast(colour, behind) < 2.5:
            fix.append(f"The {name} is hard to read: {colour} on {behind}. Change its colour.")
    c = r.get("cd_logo")
    if c:
        h = c["w"] * 213.33 / 434.67
        o.append(logo("compact-disc", (c["x"] - c["w"] / 2) * MM, (c["y"] - h / 2) * MM, c["w"] * MM, c["colour"]))
        place("CD logo", [c["x"] - c["w"] / 2, c["y"] - h / 2, c["x"] + c["w"] / 2, c["y"] + h / 2], c["colour"], None)
    for t in r.get("lettering", []):
        x0, y0, x1, y1 = t["box"]
        if max(math.hypot(x - 60, y - 60) for x in (x0, x1) for y in (y0, y1)) > SAFE:
            fix.append(f"The lettering {t['text']!r} goes outside the safe zone (green circle).")
    if not isinstance(r["port"], bool):
        fix.append("Find out if the game had an official Dreamcast release, then set port to true or false.")
    if not r["copyright"]:
        fix.append("Fill in the copyright line.")
    f = r["footer"]
    svg, box = footer(f, r["copyright"], NOTES.get(r["port"], ["?"]), bg)
    if not f.get("plate"):      # the SEGA logo is filled with the colour behind it
        x0, y0, x1, y1 = (max(0, int(v * MM)) for v in box)
        svg, box = footer(f, r["copyright"], NOTES.get(r["port"], ["?"]),
                          hexa(np.median(under[y0:y1, x0:x1].reshape(-1, 3), 0)))
    o.append(svg)
    place("footer", box, f["colour"], f.get("plate"))

    write_svg(work / "disc.svg", o)
    art, _ = sheet.render(work / "disc.svg")
    Image.fromarray(art).save(work / "disc.png", compress_level=1)
    pair(scan, art, work / "compare.png", 950)
    black = (art.max(2) < 60)[(rad < 59) & (rad > HOLE + .5)].mean()
    if black > .1:
        fix.append(f"{black:.0%} of the disc is black or nearly black. Print it in a deep but clearly coloured ink "
                   f"that suits the game, like navy #1d2b6e, wine #6e1230 or forest #0e5a3a.")
    if (np.abs(under[(rad > SAFE) & (rad < 59)].astype(float) - rgb(bg)).max(1) > 40).mean() > .01:
        note.append("Art runs past the green circle. Fine for patterns and pictures, not for lettering.")
    print(f"Built work/{game}/disc.svg. Now look at work/{game}/compare.png.")
    print("\n".join([f"CHECK: {x}" for x in fix] + [f"NOTE: {x}" for x in note]))
    if not fix:
        print("All checks passed. The checks can't see everything, so look for leftovers and ragged shapes.")
    return fix


def write_svg(path, parts):
    q = HOLE * MM
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" {MARK} width="120mm" height="120mm" viewBox="0 0 {N} {N}">'
        f'<clipPath id="disc"><path clip-rule="evenodd" d="M0,{MID}a{MID},{MID} 0 1 0 {N},0a{MID},{MID} 0 1 0 -{N},0Z'
        f'M{MID - q:.2f},{MID}a{q:.2f},{q:.2f} 0 1 0 {2 * q:.2f},0a{q:.2f},{q:.2f} 0 1 0 {-2 * q:.2f},0Z"/></clipPath>'
        f'<g clip-path="url(#disc)">' + "\n".join(parts) + "</g></svg>\n")


def pair(a, b, path, size):
    out = Image.new("RGB", (2 * size + 10, size), "white")
    for i, x in enumerate((a, b)):
        out.paste(Image.fromarray(x).resize((size, size), Image.LANCZOS), (i * (size + 10), 0))
    out.save(path)


def load(work):
    try:
        r = json.loads((work / "recipe.json").read_text())
    except FileNotFoundError:
        sys.exit(f"No recipe yet. Run: tools/make-disc.py start {work.name}")
    except json.JSONDecodeError as e:
        sys.exit(f"recipe.json isn't valid JSON: {e}")
    missing = [k for k in ("scan", "port", "copyright", "disc", "background", "inks", "art", "footer") if k not in r]
    if missing:
        sys.exit(f"recipe.json is missing: {', '.join(missing)}")
    if any("mode" in x for x in r["art"]):
        sys.exit("There are no modes. All art is redrawn in solid colours. Remove \"mode\" from art.")
    return r


# ---------------------------------------------------------------- commands

def start(game, scan):
    work = ROOT / "work" / game
    work.mkdir(parents=True, exist_ok=True)
    if scan is None:
        found = sorted(work.glob("scan.*"))
        if not found:
            sys.exit(f"Put the scan in work/{game}/scan.jpg (or .png), or name it on the command line.")
        scan = found[0]
    im = open_scan(scan)
    disc = find_disc(im)
    a, s = straighten(im, disc, 0)
    tilt = guess_tilt(a)
    found = colours(a)
    Image.fromarray(a).save(work / "straight.png", compress_level=1)
    grid(a, work / "grid.png")
    dpi = disc[2] * 2 / 120 * 25.4
    print(f"Scan: {im.width} x {im.height} px, disc at {disc}, about {dpi:.0f} dpi.")
    if dpi < 150:
        print("That is low. Look for a bigger scan: under 150 dpi the art comes out rough.")
    print("Colours, and a spot where you find each:",
          *(f"  {c}  {k:4.0%}  at x {x}, y {y}" for c, k, x, y in found), sep="\n")
    if abs(tilt) >= .3:
        print(f"It may be tilted. If grid.png shows sloping lettering, try \"rotate\": {tilt}")
    path = work / "recipe.json"
    if path.exists():
        print(f"Kept your existing work/{game}/recipe.json.")
        return
    bg = found[0][0]
    light = max(("#ffffff", "#202040"), key=lambda c: contrast(c, bg))
    try:
        name = str(Path(scan).resolve().relative_to(work.resolve()))
    except ValueError:
        name = str(Path(scan).resolve())
    recipe = {
        "scan": name, "port": None, "copyright": "", "disc": disc, "edge": find_edge(a), "rotate": 0, "background": bg,
        "inks": [{"scan": [c], "print": c} for c, *_ in found],
        "art": [{"circle": [60, 60, 60]}], "small_text": 0.4,
        "swap": [], "heal": [], "cover": [], "lettering": [], "hub": None, "rings": [],
        "cd_logo": {"x": 24, "y": 66, "w": 17, "colour": light},
        "footer": {"y": 92, "size": 1, "colour": light, "plate": None},
        "extra": "", "descreen": print_dots(a), "specks": 0.05}
    text = json.dumps(recipe, indent=1, ensure_ascii=False)
    text = re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", text)
    text = re.sub(r"\{\s+((?:[^{}])*?)\s+\}", lambda m: "{" + re.sub(r"\s*\n\s*", " ", m.group(1)) + "}", text)
    json.loads(text)
    path.write_text(text + "\n")
    print(f"Wrote work/{game}/recipe.json. Look at work/{game}/grid.png, edit the recipe, then build.")


def pick(game, x, y):
    work = ROOT / "work" / game
    if not (work / "straight.png").exists():
        sys.exit("Run start first.")
    px, py = round(x * MM), round(y * MM)
    part = np.array(Image.open(work / "straight.png").crop((px - 6, py - 6, px + 7, py + 7))).reshape(-1, 3)
    print(f"{hexa(np.median(part, 0))} at x {x:g}, y {y:g}")


def zoom(game, x, y, size):
    work = ROOT / "work" / game
    if not (work / "disc.png").exists():
        sys.exit("Build first.")
    box = [round(v * MM) for v in (x, y, x + size, y + size)]
    a, b = (np.array(Image.open(work / f).crop(box)) for f in ("straight.png", "disc.png"))
    pair(a, b, work / "zoom.png", 950)
    print(f"Saved work/{game}/zoom.png")


def finish(game):
    work, folder = ROOT / "work" / game, ROOT / game.split("-disc-")[0]
    svg = folder / f"{game}-dreamcast-disc.svg"
    if svg.exists() and MARK not in svg.read_text()[:300]:
        sys.exit(f"{svg.relative_to(ROOT)} was made by hand, so it won't be overwritten. Use another name.")
    if build(game):
        sys.exit("Not saved. Fix the CHECK lines first.")
    folder.mkdir(exist_ok=True)
    svg.write_text((work / "disc.svg").read_text())
    art, _ = sheet.render(svg)
    yy, xx = np.mgrid[:N, :N] + .5
    rad = np.hypot(xx - MID, yy - MID)
    alpha = np.clip(MID - rad, 0, 1) * np.clip(rad - HOLE * MM - .5, 0, 1)
    png = folder / f"{game}-dreamcast-disc-600dpi.png"
    Image.fromarray(np.dstack([art, (alpha * 255).round().astype(np.uint8)])).save(png, dpi=(600, 600), optimize=True)
    print(f"Saved {svg.relative_to(ROOT)}\nSaved {png.relative_to(ROOT)}")
    if "-disc-" in game:
        base = folder.name
        print(f"When both discs are done: ./make-sheet.py {base}-disc-1 {base}-disc-2 -o {base}/{base}-avery-8960.pdf")
        return
    subprocess.run([sys.executable, ROOT / "make-sheet.py", game, "-o", folder / f"{game}-avery-8960.pdf"], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="start | pick | build | zoom | finish")
    for name in ("start", "pick", "build", "zoom", "finish"):
        p = sub.add_parser(name)
        p.add_argument("game")
        if name == "start":
            p.add_argument("scan", nargs="?", type=Path)
        for k in {"zoom": ("x", "y", "size"), "pick": ("x", "y")}.get(name, ()):
            p.add_argument(k, type=float)
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", a.game):
        sys.exit("GAME should look like my-game: lower case letters, numbers and dashes.")
    if a.cmd == "start":
        start(a.game, a.scan)
    elif a.cmd == "pick":
        pick(a.game, a.x, a.y)
    elif a.cmd == "build":
        build(a.game)
    elif a.cmd == "zoom":
        zoom(a.game, a.x, a.y, a.size)
    else:
        finish(a.game)


if __name__ == "__main__":
    main()
