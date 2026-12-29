"""RZ's status line for Claude Code: repository | model | effort | branch | context used | session usage.

`rz-workflow statusline install` copies this to ~/.config/rz-workflow. Don't edit that copy: installing replaces it.
It stands alone, so updating the plugin can't break it. Claude Code passes the session as JSON on stdin and shows what
this prints.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN = (f"\033[{n}m" for n in range(31, 37))


def get(data, *keys):
    """data[key][key]..., or None where any of it is missing."""
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def short(tokens):
    """1234 as 1.2k, 1000000 as 1M. Rounded down."""
    for size, suffix in ((1_000_000, "M"), (1_000, "k")):
        if tokens >= size:
            tenths = int(tokens * 10 // size)
            return f"{tenths // 10}{f'.{tenths % 10}' if tenths % 10 else ''}{suffix}"
    return str(int(tokens))


def context_used(data):
    tokens, size, percent = (get(data, "context_window", key)
                             for key in ("total_input_tokens", "context_window_size", "used_percentage"))
    if tokens is None:
        return None
    return (f"ctx {short(tokens)}" + (f"/{short(size)}" if size else "")
            + (f" ({percent:g}%)" if percent is not None else ""))


def session_usage(data):
    """The plan's 5-hour limit, "Current session" in /usage. Not there with an API key, Bedrock or Vertex."""
    percent, resets = (get(data, "rate_limits", "five_hour", key) for key in ("used_percentage", "resets_at"))
    if percent is None:
        return None
    colour = RED if percent >= 90 else YELLOW if percent >= 70 else BLUE
    text = f"session {int(percent)}%"
    if resets is not None:      # seconds since 1970
        text += f", resets {datetime.fromtimestamp(resets):%H:%M}"
    return colour + text


def project_context(data):
    """The repository /rz:project-context set for this session."""
    session = get(data, "session_id") or ""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        return {}
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        return json.loads((home / "project-context" / session).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def branch(folder):
    """The branch checked out in folder. "" when detached, None outside a repository."""
    if not folder:
        return None
    try:
        result = subprocess.run(["git", "-C", folder, "--no-optional-locks", "branch", "--show-current"],
                                capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def line(data):
    context = project_context(data)
    current = branch(get(data, "workspace", "current_dir") or get(data, "cwd"))
    if current is None:     # a coordinator, in the folder above the repositories
        current = branch(get(context, "main"))
    parts = [(BOLD, get(context, "team")),
             (CYAN, get(data, "model", "display_name")),
             (YELLOW, get(data, "effort", "level")),
             (GREEN, current),
             (MAGENTA, context_used(data)),
             ("", session_usage(data))]
    return f"{DIM} | {RESET}".join(f"{colour}{text}{RESET}" for colour, text in parts if text)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(line(json.loads(sys.stdin.buffer.read().decode("utf-8"))))
