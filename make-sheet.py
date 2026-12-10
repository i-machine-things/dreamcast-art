#!/usr/bin/env python3
"""Put two discs on one Avery 8960 label sheet.

    ./make-sheet.py                              open a window to pick the discs
    ./make-sheet.py --list                       list the discs
    ./make-sheet.py sonic-cd jet-grind-radio     one of each
    ./make-sheet.py sonic-cd                     two copies
    ./make-sheet.py skies-of-arcadia             both discs of a two-disc set
    ./make-sheet.py a.svg b.svg -o out.pdf       any 120 mm disc SVGs

Always drawn fresh from the disc SVGs, so it includes any edits made to them.
The first disc goes on top. Sheets are saved in sheets/ unless -o is given.
Needs Firefox, python3-numpy and python3-pil. The window also needs python3-pyside6.qtwidgets.
"""
import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"                # the disc art, one folder per game
SUFFIX = "-dreamcast-disc.svg"

# Sheet layout, see template/avery-8960-template.pdf
DPI = 600
MM = DPI / 25.4
PAGE_W, PAGE_H = 5100, 6600             # US Letter
CENTRES = [(2550, 1800), (2550, 4800)]  # 4.25 in across, 3.0 and 8.0 in down
ART = 2835                              # 120 mm disc art
OVERSCAN = 62.0                         # radius in mm the background is extended to
HOLE_OVERSCAN = 5.0                     # radius in mm it is extended to inside the hole


def discs():
    return {p.name[: -len(SUFFIX)]: p for p in sorted(OUTPUT.glob("*/*" + SUFFIX))}


def parts(name):
    """The discs of a multi-disc set."""
    return [n for n in discs() if n.startswith(name.rstrip("/") + "-disc-")]


def find(name):
    """Turn a disc name or SVG path into a path."""
    known = discs()
    name = name.rstrip("/")
    if name in known:
        return name, known[name]
    if name.lower().endswith(".svg"):
        path = Path(name)
        if path.is_file():
            return path.name.removesuffix(SUFFIX).removesuffix(".svg"), path
        sys.exit(f"No such file: {name}")
    if parts(name):
        sys.exit(f"{name} has more than one disc. Pick from: {', '.join(parts(name))}")
    sys.exit(f"Unknown disc: {name}\nAvailable: {', '.join(known)}")


def render(svg, blank_ok=False):
    """Render a disc SVG with Firefox. Returns the pixels and the art scale.
    blank_ok allows an all-white result, for art that is still being built."""
    try:
        ET.parse(svg)
    except ET.ParseError as e:
        sys.exit(f"{svg.name} is broken: {e}")
    with svg.open(encoding="utf-8") as f:
        head = f.read(2000)
    # Art with a ring close to the disc edge asks to be pulled in a little.
    m = re.search(r'data-label-scale="([\d.]+)"', head)
    scale = float(m.group(1)) if m else 1.0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "profile").mkdir()
        (tmp / "profile/user.js").write_text('user_pref("layout.css.devPixelsPerPx", "1.0");\n')
        size = ART * scale
        (tmp / "page.html").write_text(
            "<!doctype html><style>html,body{margin:0;background:#fff;overflow:hidden}"
            f"img{{position:absolute;left:{(ART - size) / 2}px;top:{(ART - size) / 2}px;"
            f"width:{size}px;height:{size}px}}</style>"
            f'<img decoding="sync" src="{svg.resolve().as_uri()}">')
        shot = tmp / "shot.png"
        try:
            run = subprocess.run(
                ["firefox", "--headless", "--no-remote", "--profile", str(tmp / "profile"),
                 "--window-size", f"{ART},{ART}", "--screenshot", str(shot),
                 (tmp / "page.html").as_uri()],
                capture_output=True, text=True, timeout=180)
        except FileNotFoundError:
            sys.exit("Firefox is needed to render the SVGs.")
        except subprocess.TimeoutExpired:
            sys.exit(f"Firefox took too long to render {svg}")
        if not shot.exists():
            sys.exit(f"Firefox could not render {svg}\n{run.stderr}")
        art = np.array(Image.open(shot).convert("RGB"))
    if art.shape[:2] != (ART, ART):
        sys.exit(f"Unexpected render size {art.shape[1]}x{art.shape[0]} for {svg}")
    if (art == 255).all() and not blank_ok:
        sys.exit(f"{svg} rendered blank")
    return art, scale


def place(page, art, scale, cx, cy):
    """Draw a disc on the page, repeating its edge colour as overscan."""
    n = int(OVERSCAN * MM) + 2
    y, x = np.mgrid[-n:n + 1, -n:n + 1].astype(float)
    r = np.maximum(np.hypot(x, y), 1e-3)
    mid = (ART - 1) / 2

    def sample(radius):
        k = radius / r
        return art[np.rint(y * k + mid).astype(int), np.rint(x * k + mid).astype(int)]

    # Art that stops short of the hole (Sonic CD) keeps its white centre.
    a = np.linspace(0, 2 * np.pi, 360)
    inner = 8 * scale * MM
    ring = art[np.rint(mid + inner * np.sin(a)).astype(int),
               np.rint(mid + inner * np.cos(a)).astype(int)]
    to_hole = not (ring == 255).all()

    out = sample(np.clip(r, inner if to_hole else 0, 59.3 * scale * MM))
    cover = np.clip(OVERSCAN * MM - r + 0.5, 0, 1)
    if to_hole:
        cover *= np.clip(r - HOLE_OVERSCAN * MM + 0.5, 0, 1)
    cover = cover[..., None]
    area = page[cy - n:cy + n + 1, cx - n:cx + n + 1]
    area[:] = np.rint(out * cover + area * (1 - cover)).astype(np.uint8)


def write_pdf(path, page):
    """One lossless full-page image, set to print without scaling."""
    diff = page.copy()
    diff[:, 1:] = page[:, 1:] - page[:, :-1]
    rows = np.concatenate([np.ones((PAGE_H, 1), np.uint8), diff.reshape(PAGE_H, -1)], axis=1)
    data = zlib.compress(rows.tobytes(), 9)
    draw = b"q 612 0 0 792 0 0 cm /I Do Q"
    objects = [
        b"<</Type/Catalog/Pages 2 0 R/ViewerPreferences<</PrintScaling/None>>>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
        b"/Resources<</XObject<</I 5 0 R>>>>/Contents 4 0 R>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(draw), draw),
        b"<</Type/XObject/Subtype/Image/Width %d/Height %d/ColorSpace/DeviceRGB"
        b"/BitsPerComponent 8/Filter/FlateDecode/DecodeParms<</Predictor 15/Colors 3"
        b"/BitsPerComponent 8/Columns %d>>/Length %d>>stream\n" % (PAGE_W, PAGE_H, PAGE_W, len(data))
        + data + b"\nendstream",
    ]
    pdf, offsets = b"%PDF-1.6\n", []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    start = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf)


def make(picks, out=None):
    """Make the sheet from one or two (name, SVG) picks. Returns the path of the PDF."""
    if len(picks) == 1:
        picks = picks * 2
    out = out or ROOT / "sheets" / f"{picks[0][0]}+{picks[1][0]}-avery-8960.pdf"
    page = np.full((PAGE_H, PAGE_W, 3), 255, np.uint8)
    rendered = {}
    for (name, svg), (cx, cy) in zip(picks, CENTRES):
        if svg not in rendered:
            print(f"Rendering {name}...")
            rendered[svg] = render(svg)
        place(page, *rendered[svg], cx, cy)
    write_pdf(out, page)
    print(f"Saved {out}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("disc", nargs="*", help="disc name or SVG file (one or two)")
    ap.add_argument("-o", "--output", type=Path, help="PDF to write")
    ap.add_argument("--list", action="store_true", help="list the discs")
    args = ap.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    if args.list:
        print("Discs:", *discs(), sep="\n  ")
        return
    if not args.disc:
        if args.output:
            ap.error("name the discs to use with -o")
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import window
        except ImportError as e:
            sys.exit(f"Can't open the window ({e}). Install it with: sudo apt install python3-pyside6.qtwidgets")
        sys.exit(window.run())
    if len(args.disc) > 2:
        ap.error("a sheet holds two discs")
    if len(args.disc) == 1 and len(parts(args.disc[0])) == 2:
        args.disc = parts(args.disc[0])
    make([find(d) for d in args.disc], args.output)


if __name__ == "__main__":
    main()
