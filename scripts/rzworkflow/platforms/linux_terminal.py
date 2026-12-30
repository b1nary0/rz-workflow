"""The terminals on Linux (terminals.py says what each one needs)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .. import Problem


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

    def running(self, session: str) -> bool:
        """Whether the tab's shell has started Claude."""
        shell = self.call(f"/Sessions/{session}", "processId")
        children = subprocess.run(["pgrep", "-a", "-P", shell], capture_output=True, text=True).stdout
        return any(Path(line.split()[1]).name == "claude" for line in children.splitlines() if len(line.split()) > 1)

    def open(self, title, folder, command, env, changes=False) -> None:     # its titles can always change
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
                if self.running(session):
                    return
        raise Problem(f"Claude didn't start in Konsole's /Sessions/{session}")

    # For the lane watch. A session is "/Sessions/<n>", as KONSOLE_DBUS_SESSION gives it. These never raise: a tab can
    # close at any moment.

    def ask(self, *arguments: str) -> str | None:
        try:
            result = subprocess.run([self.program(), os.environ["KONSOLE_DBUS_SERVICE"], *arguments],
                                    capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.rstrip("\n") if result.returncode == 0 else None

    def sessions(self) -> set[str] | None:
        """The window's open tabs, or None if Konsole can't be asked."""
        out = self.ask(os.environ["KONSOLE_DBUS_WINDOW"], "sessionList")
        return None if out is None else {f"/Sessions/{line.strip()}" for line in out.splitlines() if line.strip()}

    def shell(self, session: str) -> str:
        return (self.ask(session, "processId") or "").strip()

    def colour(self, session: str, colour: str) -> None:
        self.ask(session, "setTabColor", colour)

    def formats(self, session: str) -> list[str]:
        return [self.ask(session, "tabTitleFormat", context) or "" for context in ("0", "1")]

    def set_formats(self, session: str, formats: list[str]) -> None:
        """Konsole shows the change at its next refresh, about 2 s after the tab's last output. Never use D-Bus setTitle 1
        to hurry it: that also overwrites both formats with the literal text, which would lose `%w`."""
        for context, text in enumerate(formats):
            self.ask(session, "setTabTitleFormat", str(context), text)

    @staticmethod
    def progress(shell: str, percent: int | None) -> None:
        """Write Konsole's progress sequence to the tab's terminal: 0-100, or None to hide the bar."""
        try:
            tty = os.readlink(f"/proc/{shell}/fd/0")
            if not tty.startswith("/dev/pts/"):
                return
            text = "\x1b]9;4;0\x07" if percent is None else f"\x1b]9;4;1;{percent}\x07"
            fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY)
            try:
                os.write(fd, text.encode())
            finally:
                os.close(fd)
        except OSError:
            pass


TERMINALS = (Konsole,)
