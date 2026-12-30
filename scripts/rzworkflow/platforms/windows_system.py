"""Small things that Windows does its own way."""
from __future__ import annotations

import os
import re
import subprocess
import winreg

from . import windows_tab


def own_variables() -> set[str]:
    """The names of the variables the user or the machine has set for good, in capitals."""
    own = set()
    for hive, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        with winreg.OpenKey(hive, key) as opened:
            own |= {winreg.EnumValue(opened, i)[0].upper() for i in range(winreg.QueryInfoKey(opened)[1])}
    return own


def command_line(command: list[str]) -> str:
    """As the user would type it, in PowerShell."""
    quoted = ["'" + c.replace("'", "''") + "'" if not c or any(ch in c for ch in " ';$`(){}&|<>@#,\"") else c
              for c in command]
    return ("& " if quoted[0].startswith("'") else "") + " ".join(quoted)


def status_line(words: list[str]) -> str:
    """As Claude Code runs it: in Git Bash, or in PowerShell without it. Git Bash drops backslashes."""
    words = [word.replace("\\", "/") for word in words]
    python, copy = (bool(re.search(r"[^\w:/.~-]", word)) for word in words)     # which need quotes
    if python:
        # PowerShell takes a line that starts with a quoted path as text. This form runs in both, but starts slower.
        quoted = " ".join("'" + word.replace("'", "''") + "'" for word in words)
        return f'powershell -NoProfile -Command "& {quoted}"'
    return f'{words[0]} "{words[1]}"' if copy else " ".join(words)


def become_claude(command: list[str], title: str) -> int:
    """In a lane's tab: this stays Claude's parent, and draws what the lane watch asks for (windows_tab.py)."""
    with windows_tab.drawn(title) as tab:
        # Claude's own titles would replace the ones drawn here
        env = {**os.environ, "LANE_TAB": tab, "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1"} if tab else None
        return subprocess.call(command, env=env)
