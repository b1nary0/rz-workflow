"""Opening a tab that runs a program, in the terminal this person uses.

Each terminal is a class in platforms/linux_terminal.py or platforms/windows_terminal.py, listed in TERMINALS there. It has
a name, available() and open(title, folder, command, env), which raises Problem if the tab can't be opened. The command
must end up running Claude. With changes=True the lane watch will change the tab's title later. Each also has what the
lane watch uses to ask about its tabs and change them: sessions, shell, colour, formats, set_formats and progress.
"""
from __future__ import annotations

from . import Problem, platforms, settings


def detect():
    """The terminal to use, or None to print the commands instead."""
    wanted = settings.load().get("terminal", "auto")
    if wanted == "print":
        return None
    for terminal in platforms.part("terminal").TERMINALS:
        if wanted in ("auto", terminal.name) and terminal.available():
            return terminal()
    if wanted != "auto":
        raise Problem(f"your terminal setting is {wanted}, which isn't available here. "
                      "Change it: rz-workflow me set terminal auto")
    return None


def command_line(command: list[str]) -> str:
    """The command as the user would type it."""
    return platforms.part("system").command_line(command)
