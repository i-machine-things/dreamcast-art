#!/usr/bin/env python3
"""Claude Code hook for the disc-artist agent: keeps it inside this repo.

Bash can run the two art tools and nothing else, with every path inside the repo. Read can open
files in the repo. Write and Edit can change files in work/ and README.md.

make-art.py sets it up. Claude Code passes each tool call as JSON on stdin. Exit code 2 blocks the
call and shows the message to the agent.
"""
import json
import os
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = {"tools/find-scan.py", "tools/make-disc.py"}


def real(path):
    return Path(os.path.realpath(ROOT / path))     # follows links and ..; an absolute path replaces ROOT


def inside(path, folder):
    """True if path is folder or anything in it."""
    return not path.startswith("~") and (real(path) == real(folder) or real(folder) in real(path).parents)


def allowed(command):
    """One call of an art tool. Quoted text may hold anything except expansions, which run even in quotes."""
    if any(c in command for c in "`$\\\n\r"):
        return False
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""     # bash keeps a # inside a word, as in a URL, so it mustn't hide the rest
        words = list(lexer)
    except ValueError:
        return False
    # Unquoted ; & | < > ( ) come out as words of their own.
    if not words or words[0] not in TOOLS or any(set(w) <= set("();<>|&") for w in words):
        return False
    # Anything that looks like a file, such as a scan for make-disc.py start, has to be in the repo.
    # Only an option like --as=x is split at =. A link stays whole: its query may hold = and /.
    args = [w.split("=", 1)[1] if w.startswith("-") and "=" in w else w for w in words[1:]]
    return all(inside(a, ROOT) for a in args
               if not a.startswith(("http://", "https://")) and ("/" in a or a.startswith((".", "~"))))


def check(tool, args):
    """None if the call may go ahead, otherwise why not."""
    if tool == "Bash":
        if not allowed(str(args.get("command", "")).strip()):
            return ("Only tools/find-scan.py and tools/make-disc.py can run, one command at a time, "
                    "without pipes, redirects or other shell syntax, and only with files in this repo.")
    elif tool == "Read":
        if not inside(str(args.get("file_path", "")), ROOT):
            return "You can only read files in this repo."
    elif tool in ("Write", "Edit"):
        path = str(args.get("file_path", ""))
        if not (real(path) == real(ROOT / "README.md") or real(ROOT / "work") in real(path).parents):
            return "You can only change files in work/ and README.md."
    return None


def main():
    try:
        call = json.load(sys.stdin)
        why = check(call["tool_name"], call["tool_input"])
    except (ValueError, KeyError, TypeError, AttributeError):
        why = "couldn't read the tool call."
    if why:
        print(f"Blocked: {why}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
