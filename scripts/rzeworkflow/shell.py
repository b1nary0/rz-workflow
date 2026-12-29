"""The `claude --coordinate <repo>` command: a small function in the user's shell profile.

A plugin can't add commands to the user's own shell, so setup does. The function runs launch.py, copied to a fixed
place (~/.config/rze-workflow), because the plugin's own folder changes with each version. launch.py asks Claude where
the plugin is now.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import PLUGIN_ROOT, Problem, settings

BEGIN, END = "# >>> rze-workflow >>>", "# <<< rze-workflow <<<"
BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.S)
OWN_FUNCTION = re.compile(r"^\s*(function\s+(global:)?claude\b|claude\s*\(\)|alias\s+claude=)", re.M | re.I)


def launcher() -> Path:
    return settings.home() / "launch.py"


def profile() -> tuple[str, Path]:
    """The kind of shell, and its profile file."""
    if os.name == "nt":
        pwsh = shutil.which("pwsh")
        if not pwsh:
            raise Problem("claude --coordinate needs PowerShell 7 on Windows. Without it, use /rze:coordinate")
        out = subprocess.run([pwsh, "-NoProfile", "-Command", "$PROFILE.CurrentUserCurrentHost"],
                             capture_output=True, text=True).stdout.strip()
        return "powershell", Path(out)
    shell = Path(os.environ.get("SHELL", "")).name
    if shell == "bash":
        return shell, Path.home() / ".bashrc"
    if shell == "zsh":
        return shell, Path(os.environ.get("ZDOTDIR") or Path.home()) / ".zshrc"
    raise Problem(f"no claude --coordinate for {shell or 'this shell'} yet, only bash, zsh and PowerShell 7. "
                  f"To run it directly: {sys.executable} {launcher()} <repo>")


def block(kind: str) -> str:
    template = (PLUGIN_ROOT / "templates" / "shell" / ("claude.ps1" if kind == "powershell" else "claude.sh"))
    def quote(value):       # inside single quotes
        return str(value).replace("'", "''" if kind == "powershell" else "'\\''")
    text = template.read_text(encoding="utf-8")
    text = text.replace("{{PYTHON}}", quote(sys.executable)).replace("{{LAUNCHER}}", quote(launcher()))
    return f"{BEGIN}\n{text.strip()}\n{END}\n"


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8") if path.exists() else ""


def installed() -> bool:
    kind, path = profile()
    return launcher().exists() and block(kind) in read(path).replace("\r\n", "\n")


def install() -> Path:
    kind, path = profile()
    old = read(path)
    newline = "\r\n" if "\r\n" in old or (not old and os.name == "nt") else "\n"
    rest = BLOCK.sub("", old.replace("\r\n", "\n"))
    if OWN_FUNCTION.search(rest):
        raise Problem(f"{path} already defines its own claude command. Show it to the user: it has to go, or be merged "
                      "by hand, before this one is added")
    settings.write_text(launcher(), (PLUGIN_ROOT / "scripts" / "launch.py").read_text(encoding="utf-8"))
    if rest and not rest.endswith("\n"):
        rest += "\n"
    new = rest + ("\n" if rest and not rest.endswith("\n\n") else "") + block(kind)
    settings.write_text(path, new.replace("\n", newline))
    return path


def remove() -> Path:
    _, path = profile()
    old = read(path)
    if BEGIN in old:
        newline = "\r\n" if "\r\n" in old else "\n"
        rest = BLOCK.sub("", old.replace("\r\n", "\n")).rstrip("\n")
        settings.write_text(path, (rest + "\n" if rest else "").replace("\n", newline))
    launcher().unlink(missing_ok=True)
    return path
