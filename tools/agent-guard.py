#!/usr/bin/env python3
"""Claude Code hook for the disc-artist agent: lets it run the two art tools and nothing else in Bash.

make-art.py sets it up. Claude Code passes each Bash call as JSON on stdin. Exit code 2 blocks the call
and shows the message to the agent.
"""
import json
import shlex
import sys

TOOLS = {"tools/find-scan.py", "tools/make-disc.py"}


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
    return bool(words) and words[0] in TOOLS and not any(set(w) <= set("();<>|&") for w in words)


def main():
    try:
        command = json.load(sys.stdin)["tool_input"]["command"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        print("Blocked: couldn't read the command.", file=sys.stderr)
        sys.exit(2)
    if not allowed(command):
        print("Blocked. Only tools/find-scan.py and tools/make-disc.py can run, one command at a time, "
              "without pipes, redirects or other shell syntax.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
