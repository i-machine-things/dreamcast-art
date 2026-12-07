#!/usr/bin/env python3
"""Turn a disc scan into printable disc art.

    tools/make-disc.py start GAME [SCAN]    find the disc, list its colours, write a recipe
    tools/make-disc.py build GAME           build the art from the recipe and check it
    tools/make-disc.py zoom GAME X Y SIZE   close-up of a SIZE mm square, X Y is its top left corner
    tools/make-disc.py finish GAME          build, then save the SVG, PNG and Avery PDF in the game's folder

GAME is the folder name, like my-game. For one disc of a set use my-game-disc-1.
SCAN defaults to work/GAME/scan.*. Until "finish", everything stays in work/GAME/:

    grid.png      the straightened scan with a ruler in mm
    compare.png   scan on the left, your art on the right
    zoom.png      the same for the close-up
    recipe.json   what to build. Edit it, build, look, repeat.

Recipe, all positions in mm from the top left of the 120 x 120 mm disc:

    port        true if the game never had an official Dreamcast release, so this is a fan-made
                port. false if it did. This picks the note printed at the bottom.
    copyright   like "©1999 SEGA". Use the line printed on the disc.
    disc        [x, y, radius] of the disc in the scan, in scan pixels. The red circle in
                grid.png should sit on the edge of the disc. Adjust if it doesn't.
    edge        radius in mm where the printing stops and the plastic rim starts. Art that
                reaches it is extended outward from there.
    rotate      degrees to turn the scan clockwise (negative: counter-clockwise) to level it
    background  colour that fills the disc wherever there is no art
    inks        the flat colours in the scan. "scan" lists the colours to look for, "print" is
                the colour to use instead. An ink printed in the background colour disappears.
    art         areas to copy from the scan. Everything outside them becomes background.
                  {"box": [x0, y0, x1, y1], "mode": "flat"}    solid colours, redrawn as shapes
                  {"circle": [x, y, r], "mode": "photo"}       painted or photo art, cleaned up
    heal        areas to fill from their surroundings, for text printed on top of art
    cover       areas to paint over: {"box": [...], "fill": "#rrggbb"}, fill defaults to background
    hub         {"r": 23, "fill": "#rrggbb"} covers the clear plastic centre, or null
    rings       outlines around the disc: [{"r": 55, "w": 0.5, "colour": "#rrggbb"}]
    cd_logo     {"x": centre, "y": centre, "w": width, "colour": "#rrggbb"}, or null
    footer      Dreamcast logo, copyright, SEGA logo and note, centred. "y" is its top edge,
                "size" scales it, "plate" is a colour to put behind it or null. Always printed.
    extra       your own SVG elements, in mm, drawn on top of the art
    descreen    0 to 4, smooths away print dots before tracing
    specks      smallest detail to keep, in square mm
    lift        for photo art: a deep colour to use in place of black, or null

Shapes: "box": [x0, y0, x1, y1]   "circle": [x, y, r]   "poly": [[x, y], ...]
        "ring": [r0, r1]  the band between two radii, around the disc centre
"""
import argparse
import base64
import importlib.util
import io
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

Image.MAX_IMAGE_PIXELS = None
ROOT = Path(__file__).resolve().parent.parent
LOGOS = Path(__file__).resolve().parent / "logos"
N = 2835                # 120 mm at 600 dpi
MM = 600 / 25.4
MID = N / 2
SAFE, HOLE = 56.0, 7.5  # radius in mm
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


def shape_mask(s):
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
        sys.exit(f"Shape needs box, circle, poly or ring: {json.dumps(s)}")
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
    return "M" + " ".join(f"{x * MM:.1f},{y * MM:.1f}" for x, y in s["poly"]) + "Z"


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


def find_disc(im):
    """Fit a circle to the outline of the disc."""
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
    return [round(float(v * k), 1) for v in (s[0] + .5, s[1] + .5, r)]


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


def colours(a, count=9):
    yy, xx = np.mgrid[:N:4, :N:4]
    r = np.hypot(xx - MID, yy - MID) / MM
    px = a[::4, ::4][(r < 56) & (r > 24)]
    strip = Image.fromarray(px[: len(px) // 100 * 100].reshape(100, -1, 3))
    q = strip.quantize(count, Image.Quantize.MEDIANCUT, kmeans=4)
    pal = np.array(q.getpalette()[: 3 * count]).reshape(-1, 3)
    n = np.bincount(np.array(q).ravel(), minlength=len(pal))[: len(pal)]
    out = []                                    # merge near-identical colours
    for i in np.argsort(-n):
        if n[i] < .003 * n.sum():
            continue
        for o in out:
            if np.linalg.norm(lab(pal[i].astype(float)) - lab(o[0])) < 11:
                o[1] += n[i]
                break
        else:
            out.append([pal[i].astype(float), n[i]])
    return [(hexa(c), k / n.sum()) for c, k in sorted(out, key=lambda o: -o[1])]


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
    d.ellipse([40, 40, 40 + 120 * z, 40 + 120 * z], outline=(255, 0, 0, 255), width=2)
    r = SAFE * z
    d.ellipse([m - r, m - r, m + r, m + r], outline=(0, 160, 0, 255), width=2)
    out.save(path)


def fill(a, bad):
    """Fill the bad area smoothly from everything around it."""
    w = (~bad).astype(np.float32)[..., None]
    levels = [(a * w, w)]
    while max(levels[-1][1].shape[:2]) > 2:
        half = []
        for x in levels[-1]:
            x = np.pad(x, ((0, x.shape[0] % 2), (0, x.shape[1] % 2), (0, 0)))
            half.append(x[::2, ::2] + x[1::2, ::2] + x[::2, 1::2] + x[1::2, 1::2])
        levels.append(tuple(half))
    out = None
    for v, w in reversed(levels):
        known = v / np.maximum(w, 1e-6)
        if out is not None:
            up = out.repeat(2, 0).repeat(2, 1)[:v.shape[0], :v.shape[1]]
            known = np.where(w > 0, known, ndi.gaussian_filter(up, (1, 1, 0)))
        out = known
    return out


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


def separate(a, inks, s, descreen, specks, heal):
    """Give every pixel to its nearest ink, then drop fringes and specks."""
    a = ndi.median_filter(a, (3, 3, 1)).astype(np.float32)
    if descreen:
        a = ndi.gaussian_filter(a, (descreen, descreen, 0))
    a = lab(a) * np.float32([.8, 1, 1])
    best, out = np.full(a.shape[:2], np.inf, np.float32), np.zeros(a.shape[:2], np.int8)
    for i, ink in enumerate(inks):
        for c in ink["scan"]:
            d = ((a - (lab(rgb(c)) * [.8, 1, 1]).astype(np.float32)) ** 2).sum(-1)
            near = d < best
            best[near], out[near] = d[near], i
    r = max(1.0, .65 * s)
    n = math.ceil(r)
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    dot = xx ** 2 + yy ** 2 <= r * r + .01
    good = np.zeros(out.shape, bool)
    for i in range(len(inks)):
        m = out == i
        core = ndi.binary_opening(m, dot)
        if core.any():
            core = ndi.binary_dilation(core, iterations=int(5 * s), mask=m)
            l, _ = ndi.label(core)
            big = np.bincount(l.ravel()) >= specks * MM * MM
            big[0] = False
            good |= big[l]
    good &= ~heal
    if not good.any():
        sys.exit("Nothing left after cleaning. Check the ink colours against the scan.")
    i = ndi.distance_transform_edt(~good, return_distances=False, return_indices=True)
    return out[tuple(i)]


# ---------------------------------------------------------------- building

def logo(name, x, y, w, colour, inner="#ffffff"):
    t = (LOGOS / f"{name}.svg").read_text()
    vb = re.search(r'viewBox="([^"]+)"', t).group(1)
    _, _, vw, vh = map(float, vb.split())
    body = t[t.index(">") + 1:t.rindex("</svg>")].replace("#111111", colour).replace("#222222", inner)
    return f'<svg x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{w * vh / vw:.1f}" viewBox="{vb}">{body}</svg>'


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
    work = ROOT / "work" / game
    r = load(work)
    scan, s = straighten(open_scan(work / r["scan"]), r["disc"], r.get("rotate", 0))
    Image.fromarray(scan).save(work / "straight.png", compress_level=1)
    grid(scan, work / "grid.png")
    bg = r["background"]
    rgb(bg)
    flat = [x for x in r["art"] if x.get("mode", "flat") == "flat"]
    photo = [x for x in r["art"] if x.get("mode") == "photo"]
    yy, xx = np.mgrid[:N, :N]
    rad = np.hypot(xx - MID, yy - MID) / MM
    heal = union(r.get("heal", [])) | (rad > r.get("edge", 56))
    busy = np.zeros((N, N), bool)
    o = [f'<rect width="{N}" height="{N}" fill="{bg}"/>']

    if photo:
        a = scan.astype(np.float32)
        a = fill(a, heal)
        m = union(photo)
        busy |= m
        g = r.get("descreen") or 1
        a = ndi.gaussian_filter(ndi.median_filter(a, (3, 3, 1)), (g, g, 0))
        a += .9 * (a - ndi.gaussian_filter(a, (2.2 * g, 2.2 * g, 0)))
        lo, hi = np.percentile(a[m & ~heal & (rad > 23)].max(1), [.5, 99.5])
        a = np.clip((a - lo) / max(hi - lo, 40), 0, 1) * 255
        if r.get("lift"):
            a = 255 - (255 - a) * (255 - rgb(r["lift"]).astype(np.float32)) / 255
        ys, xs = np.where(m)
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        buf = io.BytesIO()
        Image.fromarray(a[y0:y1, x0:x1].round().astype(np.uint8)).save(buf, "JPEG", quality=93, subsampling=0)
        clip = "".join(f'<path d="{shape_path(x)}" clip-rule="evenodd"/>' for x in photo)
        o.append(f'<clipPath id="photo">{clip}</clipPath><g clip-path="url(#photo)"><image x="{x0}" y="{y0}" '
                 f'width="{x1 - x0}" height="{y1 - y0}" href="data:image/jpeg;base64,'
                 f'{base64.b64encode(buf.getvalue()).decode()}"/></g>')

    if flat:
        inks = [dict(i, scan=[i["scan"]] if isinstance(i["scan"], str) else i["scan"]) for i in r["inks"]]
        area = union(flat)
        lab_map = separate(scan, inks, s, r.get("descreen", 0), r.get("specks", .05), heal)
        layers = {}
        for i, ink in enumerate(inks):
            if ink["print"].lower() != bg.lower():
                rgb(ink["print"])
                m = (lab_map == i) & area
                layers[ink["print"]] = layers.get(ink["print"], False) | m
        for colour, m in sorted(layers.items(), key=lambda x: -x[1].sum()):
            if m.any():
                busy |= m
                o.append(f'<path fill="{colour}" stroke="{colour}" stroke-width=".7" fill-rule="evenodd" '
                         f'd="{outline(m, s)}"/>')

    for x in r.get("cover", []):
        o.append(f'<path fill="{x.get("fill", bg)}" fill-rule="evenodd" d="{shape_path(x)}"/>')
        busy &= ~shape_mask(x)
    if r.get("hub"):
        hub = {"circle": [60, 60, r["hub"]["r"]]}
        o.append(f'<path fill="{r["hub"]["fill"]}" d="{shape_path(hub)}"/>')
        busy &= ~shape_mask(hub)
    for x in r.get("rings", []):
        o.append(f'<circle cx="{MID}" cy="{MID}" r="{x["r"] * MM:.1f}" fill="none" stroke="{x["colour"]}" '
                 f'stroke-width="{x["w"] * MM:.1f}"/>')
    if r.get("extra"):
        o.append(f'<g transform="scale({MM:.5f})">{r["extra"]}</g>')

    warn = []

    def place(name, box, colour, behind):
        x0, y0, x1, y1 = box
        if max(math.hypot(x - 60, y - 60) for x in (x0, x1) for y in (y0, y1)) > SAFE:
            warn.append(f"The {name} goes outside the safe zone. Move it in or make it smaller.")
        if x0 < 60 + HOLE + 1 and x1 > 60 - HOLE - 1 and y0 < 60 + HOLE + 1 and y1 > 60 - HOLE - 1:
            warn.append(f"The {name} runs into the centre hole.")
        part = busy[max(0, int(y0 * MM)):int(y1 * MM), max(0, int(x0 * MM)):int(x1 * MM)]
        if behind is None and part.size and part.mean() > .01:
            warn.append(f"The {name} sits on top of art. Move it, or leave that art out.")
        if contrast(colour, behind or bg) < 2.5:
            warn.append(f"The {name} is hard to read against its background. Change its colour.")
    c = r.get("cd_logo")
    if c:
        h = c["w"] * 213.33 / 434.67
        o.append(logo("compact-disc", (c["x"] - c["w"] / 2) * MM, (c["y"] - h / 2) * MM, c["w"] * MM, c["colour"]))
        place("CD logo", [c["x"] - c["w"] / 2, c["y"] - h / 2, c["x"] + c["w"] / 2, c["y"] + h / 2], c["colour"], None)
    if not isinstance(r["port"], bool):
        warn.append("Find out if the game had an official Dreamcast release, then set port to true or false.")
    if not r["copyright"]:
        warn.append("Fill in the copyright line.")
    svg, box = footer(r["footer"], r["copyright"], NOTES.get(r["port"], ["?"]), bg)
    o.append(svg)
    place("footer", box, r["footer"]["colour"], r["footer"].get("plate"))

    q = HOLE * MM
    (work / "disc.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" {MARK} width="120mm" height="120mm" viewBox="0 0 {N} {N}">'
        f'<clipPath id="disc"><path clip-rule="evenodd" d="M0,{MID}a{MID},{MID} 0 1 0 {N},0a{MID},{MID} 0 1 0 -{N},0Z'
        f'M{MID - q:.2f},{MID}a{q:.2f},{q:.2f} 0 1 0 {2 * q:.2f},0a{q:.2f},{q:.2f} 0 1 0 {-2 * q:.2f},0Z"/></clipPath>'
        f'<g clip-path="url(#disc)">' + "\n".join(o) + "</g></svg>\n")
    art, _ = sheet.render(work / "disc.svg")
    Image.fromarray(art).save(work / "disc.png", compress_level=1)
    pair(scan, art, work / "compare.png", 950)

    on = (rad < 59) & (rad > HOLE + .5)
    black = (art.max(2) < 50)[on].mean()
    if black > .1:
        warn.append(f"{black:.0%} of the disc is black. Use a deep colour instead, with print or lift.")
    edge = busy & (rad > SAFE) & (rad < 59)
    if edge.any():
        warn.append("Art runs past the safe zone (green circle). Fine for pictures and backgrounds, "
                    "not for lettering or logos.")
    print(f"Built work/{game}/disc.svg. Now look at work/{game}/compare.png.")
    print("\n".join("CHECK: " + w for w in warn) or "All checks passed.")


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
    print("Colours:", *(f"  {c}  {k:.0%}" for c, k in found), sep="\n")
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
        "scan": name, "port": None, "copyright": "", "disc": disc, "edge": 56, "rotate": 0, "background": bg,
        "inks": [{"scan": [c], "print": c} for c, _ in found],
        "art": [{"circle": [60, 60, 56], "mode": "flat"}],
        "heal": [], "cover": [], "hub": None, "rings": [],
        "cd_logo": {"x": 24, "y": 66, "w": 17, "colour": light},
        "footer": {"y": 92, "size": 1, "colour": light, "plate": None},
        "extra": "", "descreen": 0, "specks": 0.05, "lift": None}
    text = json.dumps(recipe, indent=1, ensure_ascii=False)
    text = re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", text)
    text = re.sub(r"\{\s+((?:[^{}])*?)\s+\}", lambda m: "{" + re.sub(r"\s*\n\s*", " ", m.group(1)) + "}", text)
    json.loads(text)
    path.write_text(text + "\n")
    print(f"Wrote work/{game}/recipe.json. Look at work/{game}/grid.png, edit the recipe, then build.")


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
    r = load(work)
    if not isinstance(r["port"], bool) or not r["copyright"]:
        sys.exit("Set port and copyright in recipe.json first. The note at the bottom depends on them.")
    build(game)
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
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="start | build | zoom | finish")
    for name in ("start", "build", "zoom", "finish"):
        p = sub.add_parser(name)
        p.add_argument("game")
        if name == "start":
            p.add_argument("scan", nargs="?", type=Path)
        if name == "zoom":
            for k in ("x", "y", "size"):
                p.add_argument(k, type=float)
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", a.game):
        sys.exit("GAME should look like my-game: lower case letters, numbers and dashes.")
    if a.cmd == "start":
        start(a.game, a.scan)
    elif a.cmd == "build":
        build(a.game)
    elif a.cmd == "zoom":
        zoom(a.game, a.x, a.y, a.size)
    else:
        finish(a.game)


if __name__ == "__main__":
    main()
