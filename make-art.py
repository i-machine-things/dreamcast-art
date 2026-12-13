#!/usr/bin/env python3
"""Have an AI agent make the disc art for a game.

    ./make-art.py                                       open a window to start it from
    ./make-art.py "Crazy Taxi"
    ./make-art.py "Crazy Taxi" "Crazy Taxi 2"           one after the other
    ./make-art.py --model haiku --effort low "Crazy Taxi"     cheaper, rougher
    ./make-art.py "Crazy Taxi" --scan ~/Pictures/crazy-taxi.jpg      use this scan

It uses Opus 5.5 on high effort unless you say otherwise.

The agent finds a scan, or uses the one you give it with --scan (a file or a link), cleans it up and makes the disc SVG in output/GAME/. You see
each step as it happens. Press Ctrl+C to stop it. To print it, use make-sheet.py.

Its instructions are in .claude/agents/disc-artist.md. It runs without asking for approval,
but it can only use the art tools, search the web, read this repo, and edit work/ and
README.md. It can't commit or push. The full log of each run is saved in work/logs/.
Each job starts with an empty work/: what an earlier job left there goes to the Trash. Only one
make-art.py can run at a time.
"""
import argparse
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK, OUTPUT = ROOT / "work", ROOT / "output"
KEEP = {"logs", "previews", ".scans", ".lock"}     # run logs, caches of the window and find-scan.py, the lock
TOOLS = "Bash,Read,Write,Edit,WebSearch,WebFetch"    # all the agent gets
MODELS = {"Opus 5.5": "claude-opus-5-5", "Fable 5.2": "claude-fable-5-2", "Sonnet 5.5": "claude-sonnet-5-5",
          "Haiku 5.5": "claude-haiku-5-5"}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
MODEL, EFFORT = "claude-opus-5-5", "high"     # used unless you say otherwise
PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}


def check_scan(scan):
    """A link as it is, or the full path of a picture file. Exits if it's neither."""
    if scan.startswith(("http://", "https://")):
        return scan
    path = Path(scan).expanduser().resolve()
    if not path.is_file():
        sys.exit(f"Can't find the scan {scan}")
    if path.suffix.lower() not in PICTURES:
        sys.exit(f"The scan should be a JPEG, PNG, WebP or TIFF picture, not {path.name}")
    return str(path)


def hand_over(scan, data):
    """Where the agent finds the scan. A file goes into work/, because the agent can only read files
    in this repo, and work/ was just emptied. data is the file, read before that."""
    if not data:
        return scan
    copy = WORK / ("given-scan" + Path(scan).suffix.lower())
    copy.write_bytes(data)
    return str(copy.relative_to(ROOT))
ALLOWED = [
    f"Read(/{ROOT}/**)", "WebSearch", "WebFetch",
    f"Edit(/{ROOT}/work/**)", f"Edit(/{ROOT}/README.md)",
    "Bash(tools/find-scan.py *)", "Bash(tools/make-disc.py *)",
]
# Claude Code lets some read-only Bash commands run without asking, and the rules above don't limit
# the files a command opens, so a hook checks every call too: only the two art tools in Bash, and
# only files in this repo.
GUARD = {"hooks": {"PreToolUse": [{"matcher": "Bash|Read|Write|Edit", "hooks": [
    {"type": "command", "command": f'"{sys.executable}" "{ROOT / "tools" / "agent-guard.py"}"'}]}]}}


def outputs():
    return {p: p.stat().st_mtime_ns for p in OUTPUT.glob("*/*-dreamcast-disc.svg")}


def made_by_this_job(before, job):
    """SVGs this job's agent saved. make-disc.py finish leaves the job's id and the SVG's time in work/GAME/.job;
    a finish run by hand removes it, and saving over the SVG again changes its time. Both are read under the
    disc's lock, so a make-disc.py still running on that disc can't change them halfway."""
    found = []
    for d in WORK.iterdir():
        if d.name in KEEP or not d.is_dir():
            continue
        svg = OUTPUT / d.name.split("-disc-")[0] / f"{d.name}-dreamcast-disc.svg"
        with open(d / ".lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_SH)
            try:
                mark = (d / ".job").read_text()
                saved = svg.stat().st_mtime_ns
            except FileNotFoundError:     # not saved by this job, or not at all
                continue
        if mark == f"{job} {saved}" and before.get(svg) != saved:
            found.append(svg)
    return sorted(found)


def lock():
    """Only one make-art.py at a time: each job empties work/, which would wreck another run."""
    WORK.mkdir(exist_ok=True)
    held = open(WORK / ".lock", "w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Another make-art.py is already running. Wait for it to finish, or stop it first.")
    return held


def describe(tool, args):
    """One line about what the agent is doing."""
    what = next((str(args[k]) for k in ("command", "query", "url", "file_path") if args.get(k)), "")
    what = " ".join(what.replace(f"{ROOT}/", "").split())
    return f"  {tool}: {what if len(what) < 110 else what[:107] + '...'}"


def status(text=""):
    """A line that keeps replacing itself, so you can see it's alive during long silences."""
    if sys.stdout.isatty() or os.environ.get("MAKE_ART_STATUS"):     # set by the window
        print(f"\r\033[K{text}", end="", flush=True)


def clear_work():
    """Start each job with an empty work/, so the agent can't pick up an earlier job's files.
    They go to the Trash, so you can still get them back. If the Trash won't take them, the job
    doesn't start: nothing is ever deleted."""
    WORK.mkdir(exist_ok=True)
    for old in sorted(p for p in WORK.iterdir() if p.name not in KEEP):
        try:
            done = subprocess.run(["gio", "trash", str(old)], capture_output=True, text=True)
        except FileNotFoundError:
            sys.exit("Can't empty work/: the gio command isn't installed. Install it (it comes with GLib, "
                     f"package libglib2.0-bin on Debian), or move {old.relative_to(ROOT)} out of work/ yourself.")
        if done.returncode != 0:
            sys.exit(f"Can't move {old.relative_to(ROOT)} to the Trash: {done.stderr.strip() or 'gio trash failed'}\n"
                     "Move it out of work/ yourself, then start again.")


def stream(p, log):
    """Print the agent's progress as it runs, and return its final result message."""
    result = None
    with log.open("w") as f:
        for line in p.stdout:
            f.write(line)
            try:
                msg = json.loads(line)
            except ValueError:
                print(line.rstrip())
                continue
            if msg.get("subtype") == "thinking_tokens":
                status(f"  Thinking... {msg.get('estimated_tokens', 0):,} tokens")
            elif msg.get("type") == "assistant":
                status()
                for part in msg["message"]["content"]:
                    if part["type"] == "text" and part["text"].strip():
                        print(part["text"].strip(), flush=True)
                    elif part["type"] == "tool_use":
                        print(describe(part["name"], part["input"]), flush=True)
                        status("  Working...")
            elif msg.get("type") == "result":
                status()
                result = msg
    return result


def run(game, model, effort, scan=None):
    """Returns True if the agent finished and made new files."""
    # Read a scan file now: it may be in work/, which is about to be emptied.
    data = Path(scan).read_bytes() if scan and not scan.startswith(("http://", "https://")) else None
    clear_work()
    logs = WORK / "logs"
    logs.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", game.lower()).strip("-")
    now = time.strftime("%Y-%m-%d-%H%M%S")
    log = logs / f"{now}-{slug}.jsonl"

    before, began = outputs(), time.time()
    job = f"{os.getpid()}-{time.time_ns()}"     # make-disc.py finish marks what it saves with this
    print(f"\n=== {game} ({model}, {effort} effort) ===")
    if scan:
        print(f"  Scan: {scan if data is None else Path(scan).name}")
    ask = f"Make the disc art for this game: {game}"
    if scan:
        ask += f"\nUse this scan of the disc: {hand_over(scan, data)}"
    cmd = ["claude", "-p", ask, "--agent", "disc-artist",
           "--model", model, "--effort", effort, "--permission-mode", "dontAsk", "--max-turns", "150",
           "--strict-mcp-config", "--setting-sources", "project", "--output-format", "stream-json", "--verbose",
           "--tools", TOOLS, "--settings", json.dumps(GUARD), "--allowedTools", *ALLOWED]
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, env={**os.environ, "MAKE_ART_JOB": job})
    except FileNotFoundError:
        sys.exit("Claude Code isn't installed, or isn't on your PATH.")

    try:
        result = stream(p, log)
        p.wait()
    except KeyboardInterrupt:
        p.terminate()
        p.wait()
        sys.exit("\nStopped.")
    finally:
        if p.poll() is None:
            p.terminate()     # never leave the agent running by itself

    made = made_by_this_job(before, job)
    ok = bool(result) and not result.get("is_error") and bool(made)
    print(f"\n--- {game}: {'done' if ok else 'NOT finished'} after {(time.time() - began) / 60:.0f} min ---")
    for f in made:
        print(f"  {f.relative_to(ROOT)}")
    if not ok:
        why = (result or {}).get("subtype", "no result")
        print(f"  The agent stopped early or made no files ({why}). Log: {log.relative_to(ROOT)}")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game", nargs="*", help="name of the game, in quotes")
    ap.add_argument("--model", default=MODEL, help=", ".join(MODELS.values()))
    ap.add_argument("--effort", default=EFFORT, choices=EFFORTS)
    ap.add_argument("--scan", help="a scan of the disc to use, as a file or a link (one game only)")
    a = ap.parse_args()
    if a.scan and len(a.game) != 1:
        ap.error("--scan goes with one game")
    scan = check_scan(a.scan) if a.scan else None
    OUTPUT.mkdir(exist_ok=True)
    if not a.game:
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import window
        except ImportError as e:
            sys.exit(f"Can't open the window ({e}). Install it with: sudo apt install python3-pyside6.qtwidgets")
        sys.exit(window.run(tab=1))
    signal.signal(signal.SIGTERM, signal.default_int_handler)     # stop the agent too, like Ctrl+C
    with lock():
        done = [run(g, a.model, a.effort, scan) for g in a.game]
    sys.exit(0 if all(done) else 1)


if __name__ == "__main__":
    main()
