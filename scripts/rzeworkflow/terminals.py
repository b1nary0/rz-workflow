"""Opening a tab that runs a program. Everything that knows about one terminal is here.

Each terminal has a name and open(title, folder, command, env). open raises Problem if the tab can't be opened.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from . import Problem, settings


class WindowsTerminal:
    name = "windows-terminal"

    @staticmethod
    def available() -> bool:
        return os.name == "nt" and shutil.which("wt") is not None

    @staticmethod
    def arguments(title: str, folder: Path, command: list[str]) -> list[str]:
        # -w 0 is the most recently used window, or a new one. A bare ";" would start another wt command.
        parts = ["wt", "-w", "0", "new-tab", "--title", title, "--suppressApplicationTitle", "-d", str(folder), *command]
        return [part.replace(";", "\\;") for part in parts]

    def open(self, title, folder, command, env) -> None:
        arguments = self.arguments(title, folder, command)
        result = subprocess.run([shutil.which("wt"), *arguments[1:]], env=env)
        if result.returncode != 0:
            raise Problem(f"Windows Terminal didn't open the tab (exit code {result.returncode})")


class Konsole:
    """Konsole's D-Bus API. It needs "Enable the security sensitive parts of the DBus API" turned on."""
    name = "konsole"

    @staticmethod
    def program() -> str | None:
        return next((p for p in ("qdbus-qt6", "qdbus6", "qdbus") if shutil.which(p)), None)

    @classmethod
    def available(cls) -> bool:
        return bool(os.environ.get("KONSOLE_DBUS_SERVICE") and os.environ.get("KONSOLE_DBUS_WINDOW") and cls.program())

    def call(self, *arguments: str) -> str:
        result = subprocess.run([self.program(), os.environ["KONSOLE_DBUS_SERVICE"], *arguments],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise Problem(f"Konsole refused {' '.join(arguments[:2])}: {result.stderr.strip()}")
        return result.stdout.strip()

    def running(self, session: str, program: str) -> bool:
        shell = self.call(f"/Sessions/{session}", "processId")
        children = subprocess.run(["pgrep", "-a", "-P", shell], capture_output=True, text=True).stdout
        return any(Path(line.split()[1]).name == program for line in children.splitlines() if len(line.split()) > 1)

    def open(self, title, folder, command, env) -> None:
        window = os.environ["KONSOLE_DBUS_WINDOW"]
        here = self.call(window, "currentSession")
        session = self.call(window, "newSession", "", str(folder))
        self.call(window, "setCurrentSession", here)        # the new tab doesn't take the focus
        for context in ("0", "1"):
            self.call(f"/Sessions/{session}", "setTabTitleFormat", context, title)
        self.call(f"/Sessions/{session}", "setTitle", "1", title)
        # A command sent before the tab's shell is ready is lost, so check, and send it once more. Wait long enough
        # first: a second copy typed into a program that was only slow to start would land in its prompt.
        time.sleep(1)
        for _ in range(2):
            self.call(f"/Sessions/{session}", "runCommand", shlex.join(command))
            for _ in range(10):
                time.sleep(1)
                if self.running(session, Path(command[0]).name):
                    return
        raise Problem(f"nothing started in Konsole's /Sessions/{session}")


ALL = (WindowsTerminal, Konsole)


def detect():
    """The terminal to use, or None to print the commands instead."""
    wanted = settings.load().get("terminal", "auto")
    if wanted == "print":
        return None
    for terminal in ALL:
        if wanted in ("auto", terminal.name) and terminal.available():
            return terminal()
    if wanted != "auto":
        raise Problem(f"your terminal setting is {wanted}, which isn't available here. "
                      "Change it: rze-workflow me set terminal auto")
    return None


def command_line(command: list[str]) -> str:
    """The command as the user would type it, in PowerShell on Windows and a POSIX shell elsewhere."""
    if os.name != "nt":
        return shlex.join(command)
    quoted = ["'" + c.replace("'", "''") + "'" if not c or any(ch in c for ch in " ';$`(){}&|<>@#,\"") else c
              for c in command]
    return ("& " if quoted[0].startswith("'") else "") + " ".join(quoted)
