"""What differs between Windows and Linux. Nothing else in the plugin asks which one this is.

Each part is written twice, in linux_<part>.py and windows_<part>.py, with the same names in both (PARTS). The rest of the
plugin gets this platform's with part("<part>"). The two files that run without the plugin, scripts/lane_hook.py and
scripts/runner/test_progress.py, can't use this.
"""
from __future__ import annotations

import importlib
import sys

NAMES = ("windows", "linux")
NAME = "windows" if sys.platform == "win32" else "linux"
PARTS = {
    "cage": ("cage",),              # ends a test run's processes, and caps their memory (cage.py)
    "processes": ("listed", "Watched"),     # every process on this machine, and when one ends (processes.py)
    "terminal": ("TERMINALS",),     # the terminals whose tabs can be opened (terminals.py)
    "system": ("own_variables", "command_line", "status_line", "become_claude"),
}


def part(name: str):
    """This platform's module. It's imported only when it's needed: most of them call their system as they load."""
    return importlib.import_module(f"{__name__}.{NAME}_{name}")
