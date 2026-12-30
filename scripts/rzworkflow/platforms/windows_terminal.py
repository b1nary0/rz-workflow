"""The terminals on Windows (terminals.py says what each one needs)."""
from __future__ import annotations

import contextlib
import shutil
import subprocess
from pathlib import Path

from .. import Problem
from . import windows_tab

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
        return shutil.which("wt") is not None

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
        return windows_tab.open_tabs()

    @staticmethod
    def shell(session: str) -> str:
        return session.rpartition("-")[2]

    @staticmethod
    def colour(session: str, colour: str) -> None:
        windows_tab.change(session, colour=colour)

    @staticmethod
    def formats(session: str) -> list[str]:
        """None to remember: `lane run` knows the tab's own title."""
        return []

    @staticmethod
    def set_formats(session: str, formats: list[str]) -> None:
        windows_tab.change(session, title=formats[0] if formats else None)

    @staticmethod
    def progress(shell: str, percent: int | None) -> None:
        """0-100, or None to hide it. Windows Terminal draws a ring in the tab, not a bar."""
        windows_tab.change(windows_tab.PREFIX + shell, percent=percent)


TERMINALS = (WindowsTerminal,)
