"""RZ's status line, for those who want it: `rz-workflow statusline install` and `remove`.

A plugin can't supply the status line, so this sets statusLine in the user's Claude settings. It runs a copy of
scripts/statusline.py in ~/.config/rz-workflow, because the plugin's own folder changes with each version.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

from . import PLUGIN_ROOT, Problem, settings

SOURCE = PLUGIN_ROOT / "scripts" / "statusline.py"


def script() -> Path:
    return settings.home() / "statusline.py"


def previous() -> Path:
    """The status line RZ's replaced, for remove to put back."""
    return settings.home() / "statusline-before.json"


def claude_settings() -> Path:
    return settings.claude_home() / "settings.json"


def command() -> str:
    words = [sys.executable, str(script())]
    if os.name == "nt":
        # Claude Code runs this in Git Bash, or in PowerShell without it. Git Bash drops backslashes.
        words = [word.replace("\\", "/") for word in words]
        python, copy = (bool(re.search(r"[^\w:/.~-]", word)) for word in words)     # which need quotes
        if python:
            # PowerShell takes a line that starts with a quoted path as text. This form runs in both, but starts slower.
            quoted = " ".join("'" + word.replace("'", "''") + "'" for word in words)
            return f'powershell -NoProfile -Command "& {quoted}"'
        return f'{words[0]} "{words[1]}"' if copy else " ".join(words)
    return shlex.join(words)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def is_ours(line) -> bool:
    command_line = str((line or {}).get("command", "")).replace("\\", "/")
    path = script().as_posix()
    # As it is, or with a ' in it escaped by command(): for PowerShell, or for a POSIX shell.
    return any(form in command_line for form in (path, path.replace("'", "''"), shlex.quote(path)))


def state() -> tuple[bool | None, str]:
    """For doctor. It's optional, so it's never something to do."""
    line = settings.read_json(claude_settings()).get("statusLine")
    if not line:
        return None, "none. Optional: rz-workflow statusline install"
    if not is_ours(line):
        return None, f"your own ({line.get('command')})"
    if line.get("command") != command() or not script().exists() or read(script()) != read(SOURCE):
        return None, "RZ's, but out of date: rz-workflow statusline install"
    return True, "RZ's"


def install(replace: bool) -> Path:
    file = claude_settings()
    data = settings.read_json(file)
    old = data.get("statusLine")
    if old and not is_ours(old):
        if not replace:
            raise Problem(f"{file} already has a status line: {old.get('command')}\nNothing changed. If the user "
                          "wants RZ's instead, add --replace. `rz-workflow statusline remove` puts the old one back")
        settings.write_json(previous(), old)
    elif not old:
        previous().unlink(missing_ok=True)
    settings.write_text(script(), read(SOURCE))
    kept = old if is_ours(old) else {}      # such as padding, if they added it
    settings.write_json(file, {**data, "statusLine": {**kept, "type": "command", "command": command()}})
    return file


def remove() -> Path:
    file = claude_settings()
    data = settings.read_json(file)
    if not is_ours(data.get("statusLine")):
        raise Problem(f"{file} doesn't use RZ's status line. Nothing changed")
    old = settings.read_json(previous())
    if old:
        data["statusLine"] = old
    else:
        del data["statusLine"]
    settings.write_json(file, data)
    script().unlink(missing_ok=True)
    previous().unlink(missing_ok=True)
    return file
