#!/usr/bin/env python3
"""
Boilerplate: drive Claude Code from a wrapper script.

The pattern, in five parts:
  1. Scope what the agent is allowed to touch (the real security boundary).
  2. Build the `claude` CLI command — model, agent, tool allowlist, output format.
  3. Launch it as a subprocess, non-interactively.
  4. Stream its stdout line-by-line, parsing the --output-format stream-json events.
  5. Decide "did it finish" from the agent's own result, not just the exit code,
     and make sure it's never left running if the script is interrupted.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# --- 1. What the agent is allowed to touch ---------------------------------
# Scope this as tightly as the task allows. Prompts and instructions are
# advisory; this list is the actual boundary the CLI enforces.
ALLOWED_TOOLS = [
    f"Read(/{ROOT}/**)",
    f"Edit(/{ROOT}/work/**)",
    "Bash(tools/my-tool.py *)",
]


def build_command(task: str, agent: str, model: str, effort: str) -> list[str]:
    """The claude CLI invocation. Swap `task` / `agent` for your use case."""
    return [
        "claude", "-p", task,
        "--agent", agent,                 # must match a file in .claude/agents/
        "--model", model,
        "--effort", effort,
        "--permission-mode", "dontAsk",   # run unattended -- no approval prompts
        "--max-turns", "150",             # hard ceiling so a stuck agent can't loop forever
        "--strict-mcp-config",
        "--setting-sources", "project",   # only read this repo's .claude/ config, not global
        "--output-format", "stream-json", # emit one JSON event per line on stdout
        "--verbose",
        "--allowedTools", *ALLOWED_TOOLS,
    ]


def stream_events(proc: subprocess.Popen, log_path: Path) -> dict | None:
    """
    Read stream-json events from the agent as they arrive, and return the
    final `result` event (or None if the agent never produced one).

    Event shapes you'll see on stdout, one JSON object per line:
      {"subtype": "thinking_tokens", "estimated_tokens": N}   -- model is thinking
      {"type": "assistant", "message": {"content": [...]}}    -- text / tool_use parts
      {"type": "result", "is_error": bool, "subtype": "..."}  -- final outcome
    Any line that isn't valid JSON is passed through as plain output.
    """
    result = None
    with log_path.open("w") as log:
        for line in proc.stdout:
            log.write(line)   # keep the full raw transcript regardless of what we print
            try:
                event = json.loads(line)
            except ValueError:
                print(line.rstrip())
                continue

            if event.get("subtype") == "thinking_tokens":
                print(f"  thinking... ({event.get('estimated_tokens', 0):,} tokens)", end="\r")
            elif event.get("type") == "assistant":
                for part in event["message"]["content"]:
                    if part["type"] == "text" and part["text"].strip():
                        print(part["text"].strip())
                    elif part["type"] == "tool_use":
                        print(f"  tool: {part['name']} {part.get('input', {})}")
            elif event.get("type") == "result":
                result = event
    return result


def run(task: str, agent: str, model: str, effort: str, log_path: Path) -> bool:
    """Launch the agent, stream its output, and report whether it succeeded."""
    cmd = build_command(task, agent, model, effort)
    try:
        proc = subprocess.Popen(
            cmd, cwd=ROOT,
            stdin=subprocess.DEVNULL,          # never let it wait on input
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
    except FileNotFoundError:
        sys.exit("Claude Code isn't installed, or isn't on your PATH.")

    # Make sure the agent never outlives this script.
    try:
        result = stream_events(proc, log_path)
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait()
        sys.exit("\nStopped.")
    finally:
        if proc.poll() is None:
            proc.terminate()

    # "Finished" means the agent reported success, not just exit code 0.
    ok = bool(result) and not result.get("is_error")
    print(f"\n{'done' if ok else 'did not finish'}: {result.get('subtype') if result else 'no result'}")
    return ok


if __name__ == "__main__":
    run(
        task="Describe the task here.",
        agent="your-subagent-name",
        model="claude-sonnet-5",
        effort="medium",
        log_path=Path("agent-run.jsonl"),
    )
