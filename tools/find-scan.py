#!/usr/bin/env python3
"""Find a disc scan on the Internet Archive.

    tools/find-scan.py "my game"                   list disc images
    tools/find-scan.py "my game" --get 2 my-game   save number 2 as work/my-game/scan.*

For pictures elsewhere on the web:

    tools/find-scan.py --url ADDRESS my-game       a picture: save it as work/my-game/scan.*
                                                   a web page: list the pictures on it
    tools/find-scan.py --url ADDRESS my-game --as emblem
                                                   save it as work/my-game/emblem.* instead, to use
                                                   as a logo or picture in the recipe. SVG works too.

Only images are listed or downloaded, never games.
"""
import argparse
import fcntl
import html
import io
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

WORK = Path(__file__).resolve().parent.parent / "work"
API = "https://archive.org"
IMAGE = re.compile(r"\.(png|jpe?g|tiff?|webp)$", re.I)
DISC = re.compile(r"dis[ck]|label|gd-?rom|(?<![a-z])cd(?![a-z])", re.I)
SKIP = re.compile(r"_thumb|__ia|spine|matrix|data.?side|dis[ck][ _-]*back", re.I)
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
TAKEN = {"scan", "straight", "grid", "compare", "zoom", "disc", "photo", "recipe"}     # files of make-disc.py
OTHER = re.compile(r"playstation|\bps[123x]\b|xbox|game ?cube|\bgcn?\b|\bpsp\b|\bwii\b|\bpc\b|saturn|\bps2", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "disc-art"})
    return urllib.request.urlopen(req, timeout=40)


def images(item):
    """Disc images in one archive item."""
    ident, title = item
    try:
        files = json.load(fetch(f"{API}/metadata/{ident}")).get("files", [])
    except Exception:
        return []
    out = {}
    for f in files:
        name, size = f["name"], int(f.get("size") or 0)
        if not IMAGE.search(name) or not DISC.search(name) or SKIP.search(name) or size < 100_000:
            continue
        # A huge TIFF usually has a full-size JPEG next to it. Keep the smaller one.
        stem = IMAGE.sub("", name)
        if size < 60e6 and (stem not in out or f.get("source") == "original"):
            out[stem] = (name, size)
    return [{"id": ident, "title": title, "name": n, "size": s} for n, s in out.values()]


def search(title):
    words = " AND ".join(re.findall(r"[a-z0-9]+", title.lower()))
    items = {}
    for q in (f"title:({words}) AND dreamcast AND (scan OR scans OR disc)",
              f"title:({words}) AND mediatype:(image OR texts)",
              f"title:({words}) AND dreamcast"):
        url = f"{API}/advancedsearch.php?" + urllib.parse.urlencode(
            {"q": q, "fl[]": ["identifier", "title"], "rows": 50, "output": "json"}, doseq=True)
        for d in json.load(fetch(url))["response"]["docs"]:
            items.setdefault(d["identifier"], str(d.get("title", "")))
    with ThreadPoolExecutor(8) as pool:
        found = [f for group in pool.map(images, items.items()) for f in group]

    def rank(f):
        text = f"{f['title']} {f['name']} {f['id']}"
        return not OTHER.search(text), "dreamcast" in text.lower(), f["size"]
    return sorted(found, key=rank, reverse=True)[:30]


def save(data, game, name="scan"):
    """Check that it really is a picture, then save it in the game's work folder."""
    if not NAME.fullmatch(game) or not NAME.fullmatch(name):
        sys.exit("Names should look like my-game: lower case letters, numbers and dashes.")
    if name in TAKEN - {"scan"}:
        sys.exit(f"{name} is already used for something else. Pick another name.")
    if name != "scan" and b"<svg" in data[:5000]:
        try:
            if not ET.fromstring(data).tag.endswith("svg"):
                raise ValueError
        except (ET.ParseError, ValueError):
            sys.exit("That SVG is broken. Look for another one, or a PNG.")
        ext, size = ".svg", "a drawing that stays sharp at any size"
    else:
        try:
            im = Image.open(io.BytesIO(data))
            im.verify()
        except Exception:
            sys.exit("That isn't a picture." if b"<svg" not in data[:5000] else "A scan can't be an SVG. Add --as.")
        ext = {"JPEG": ".jpg", "PNG": ".png", "TIFF": ".tif", "WEBP": ".webp"}.get(im.format)
        if not ext:
            sys.exit(f"Can't use {im.format} pictures. Find a JPEG or PNG.")
        size = f"{im.width} x {im.height} pixels"
    folder = WORK / game
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{name}{ext}"
    # Two saves of the same name, say a JPEG and a PNG, take turns, or each could delete the other's
    # file. The old scan stays until the new one is safely written.
    with open(folder / f".{name}.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=f".{name}-", suffix=f"{ext}.new", delete=False) as f:
            temp = Path(f.name)
        try:
            temp.write_bytes(data)
            temp.chmod(0o644)     # NamedTemporaryFile makes it private
            os.replace(temp, out)
        finally:
            temp.unlink(missing_ok=True)
        for old in folder.glob(f"{name}.*"):
            if old != out:
                old.unlink(missing_ok=True)
    print(f"Saved {out.relative_to(WORK.parent)}, {size}")


def from_web(url, game, name):
    if not url.startswith(("http://", "https://")):
        sys.exit("The address should start with http:// or https://")
    try:
        with fetch(url) as r:
            kind, url, data = r.headers.get_content_type(), r.url, r.read(80_000_000)
    except Exception as e:
        sys.exit(f"Couldn't open it: {e}")
    if kind != "text/html":
        save(data, game, name)
        return
    text = html.unescape(data.decode("utf-8", "replace"))
    found = re.findall(r"""["'(\s,]([^"'()\s,<>]+\.(?:jpe?g|png|webp|tiff?|svg)(?:\?[^"'()\s,<>]*)?)""", text, re.I)
    if name == "scan":
        found = [f for f in found if not re.search(r"\.svg(\?|$)", f, re.I)]
    links = list(dict.fromkeys(urllib.parse.urljoin(url, f.replace("\\/", "/")) for f in found))
    links.sort(key=lambda u: not DISC.search(u.rsplit("/", 1)[-1]))
    print("\n".join(["That's a web page. Pictures on it:"] + links[:40]) if links else "No pictures on that page.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("title", nargs="?")
    ap.add_argument("--get", nargs=2, metavar=("NUMBER", "GAME"))
    ap.add_argument("--url", nargs=2, metavar=("ADDRESS", "GAME"))
    ap.add_argument("--as", metavar="NAME", dest="name", default="scan")
    a = ap.parse_args()
    if a.url:
        from_web(*a.url, a.name)
        return
    if not a.title:
        ap.error("give the name of the game")
    cache = WORK / ".scans" / (re.sub(r"\W+", "-", a.title.lower()) + ".json")
    if a.get and cache.exists():
        found = json.loads(cache.read_text())
    else:
        found = search(a.title)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(found))
    if not found:
        sys.exit("No disc images found here. Search the web for a scan or a straight-on photo of the disc.")
    if not a.get:
        for i, f in enumerate(found, 1):
            print(f"{i:2}. {f['name']}  ({f['size'] / 1e6:.1f} MB)\n      {f['title'][:90]}\n      {API}/details/{f['id']}")
        return
    n = int(a.get[0])
    if not 1 <= n <= len(found):
        sys.exit(f"Pick a number from 1 to {len(found)}")
    f = found[n - 1]
    with fetch(f"{API}/download/{f['id']}/{urllib.parse.quote(f['name'])}") as r:
        save(r.read(), a.get[1])
    print(f"Source: {API}/details/{f['id']}")


if __name__ == "__main__":
    main()
