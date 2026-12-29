"""Opening a tab that runs a program. Everything that knows about one terminal is here.

Each terminal has a name and open(title, folder, command, env), which raises Problem if the tab can't be opened. The
command must end up running Claude. With changes=True the lane watch will change the tab's title later. Each also has what
the lane watch uses to ask about its tabs and change them: sessions, shell, colour, formats, set_formats and progress.
"""
from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from . import Problem, settings

# Windows Terminal always gives a new tab the focus, and wt can't say which tab had it. Windows' accessibility API can.
# This notes the selected tab of each window and prints "ready". Once a window has a new tab, and that one is selected,
# it selects the noted tab again. No double quotes: it's passed as an argument.
KEEP_TAB = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$selection = [System.Windows.Automation.SelectionItemPattern]::Pattern
function Find-Element($from, $scope, $property, $value) {
    $condition = New-Object System.Windows.Automation.PropertyCondition($property, $value)
    , @($from.FindAll($scope, $condition))
}
function Get-Window {
    Find-Element ([System.Windows.Automation.AutomationElement]::RootElement) 'Children' `
        ([System.Windows.Automation.AutomationElement]::ClassNameProperty) 'CASCADIA_HOSTING_WINDOW_CLASS'
}
function Get-Tab($window) {
    Find-Element $window 'Descendants' ([System.Windows.Automation.AutomationElement]::ControlTypeProperty) `
        ([System.Windows.Automation.ControlType]::TabItem)
}
$noted = foreach ($window in (Get-Window)) {
    $tabs = Get-Tab $window
    $selected = $tabs | Where-Object { $_.GetCurrentPattern($selection).Current.IsSelected } | Select-Object -First 1
    if ($selected) { @{ Window = $window; Count = $tabs.Count; Tab = $selected.GetCurrentPattern($selection) } }
}
'ready'
if (-not $noted) { exit 0 }
$until = (Get-Date).AddSeconds(5)
while ((Get-Date) -lt $until) {
    foreach ($note in $noted) {
        if ((Get-Tab $note.Window).Count -gt $note.Count -and -not $note.Tab.Current.IsSelected) {
            $note.Tab.Select()
            exit 0
        }
    }
    Start-Sleep -Milliseconds 50
}
exit 1
"""


class WindowsTerminal:
    name = "windows-terminal"

    @staticmethod
    def available() -> bool:
        return os.name == "nt" and shutil.which("wt") is not None

    @staticmethod
    def arguments(title: str, folder: Path, command: list[str], changes=False) -> list[str]:
        # -w 0 is the most recently used window, or a new one. A bare ";" would start another wt command.
        fixed = [] if changes else ["--suppressApplicationTitle"]
        parts = ["wt", "-w", "0", "new-tab", "--title", title, *fixed, "-d", str(folder), *command]
        return [part.replace(";", "\\;") for part in parts]

    def open(self, title, folder, command, env, changes=False) -> None:
        arguments = self.arguments(title, folder, command, changes)
        with self.keeping_tab():        # the new tab doesn't take the focus
            result = subprocess.run([shutil.which("wt"), *arguments[1:]], env=env)
            if result.returncode != 0:
                raise Problem(f"Windows Terminal didn't open the tab (exit code {result.returncode})")

    @staticmethod
    @contextlib.contextmanager
    def keeping_tab():
        """Select the tab that's selected now again, once the one opened inside this has taken the focus.

        If that can't be done, the new tab keeps the focus: no reason to fail, since it's open and works.
        """
        powershell = shutil.which("powershell")
        if not powershell:
            yield
            return
        keeper = subprocess.Popen([powershell, "-NoProfile", "-NonInteractive", "-Command", KEEP_TAB],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            keeper.stdout.readline()        # "ready", or nothing if it failed
            yield
            with contextlib.suppress(subprocess.TimeoutExpired):
                keeper.wait(timeout=10)
        finally:
            keeper.kill()
            keeper.wait()
            keeper.stdout.close()

    # For the lane watch. A session is the name windows_tab.py gives a lane's tab, and what stands in for its shell is
    # the `lane run` that draws it.

    @staticmethod
    def sessions() -> set[str] | None:
        """The lanes' open tabs, or None if Windows can't say."""
        from . import windows_tab
        return windows_tab.open_tabs()

    @staticmethod
    def shell(session: str) -> str:
        return session.rpartition("-")[2]

    @staticmethod
    def colour(session: str, colour: str) -> None:
        from . import windows_tab
        windows_tab.change(session, colour=colour)

    @staticmethod
    def formats(session: str) -> list[str]:
        """None to remember: `lane run` knows the tab's own title."""
        return []

    @staticmethod
    def set_formats(session: str, formats: list[str]) -> None:
        from . import windows_tab
        windows_tab.change(session, title=formats[0] if formats else None)

    @staticmethod
    def progress(shell: str, percent: int | None) -> None:
        """0-100, or None to hide it. Windows Terminal draws a ring in the tab, not a bar."""
        from . import windows_tab
        windows_tab.change(windows_tab.PREFIX + shell, percent=percent)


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
                      "Change it: rz-workflow me set terminal auto")
    return None


def command_line(command: list[str]) -> str:
    """The command as the user would type it, in PowerShell on Windows and a POSIX shell elsewhere."""
    if os.name != "nt":
        return shlex.join(command)
    quoted = ["'" + c.replace("'", "''") + "'" if not c or any(ch in c for ch in " ';$`(){}&|<>@#,\"") else c
              for c in command]
    return ("& " if quoted[0].startswith("'") else "") + " ".join(quoted)
