#!/usr/bin/env python3
"""Find a disc scan on the Internet Archive.

    tools/find-scan.py "my game"                   list disc images
    tools/find-scan.py "my game" --get 2 my-game   save number 2 as work/my-game/scan.*

Only images are listed or downloaded, never games.
"""
import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WORK = Path(__file__).resolve().parent.parent / "work"
API = "https://archive.org"
IMAGE = re.compile(r"\.(png|jpe?g|tiff?|webp)$", re.I)
DISC = re.compile(r"dis[ck]|label|gd-?rom|(?<![a-z])cd(?![a-z])", re.I)
SKIP = re.compile(r"_thumb|__ia|spine|matrix|data.?side|dis[ck][ _-]*back", re.I)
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("title")
    ap.add_argument("--get", nargs=2, metavar=("NUMBER", "GAME"))
    a = ap.parse_args()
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
    out = WORK / a.get[1] / ("scan" + Path(f["name"]).suffix.lower())
    out.parent.mkdir(parents=True, exist_ok=True)
    with fetch(f"{API}/download/{f['id']}/{urllib.parse.quote(f['name'])}") as r, out.open("wb") as w:
        while chunk := r.read(1 << 20):
            w.write(chunk)
    print(f"Saved {out}\nSource: {API}/details/{f['id']}")


if __name__ == "__main__":
    main()
