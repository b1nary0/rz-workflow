"""What limits.py needs from each platform."""
from __future__ import annotations

import subprocess


class Cage:
    """Starts the command, and can end everything it started. This is all that a platform adds to limits.py:
    linux_cage.py and windows_cage.py each have one."""

    def start(self, arguments: list, **options) -> subprocess.Popen:
        self.process = subprocess.Popen(arguments, **options)
        return self.process

    def end(self) -> None:
        """Ends the whole process tree, if the run is still going."""
        raise NotImplementedError

    def full(self) -> bool:
        """Whether it went over its memory. Asked while it runs, and once more after it has ended."""
        return False

    def crash(self, code: int) -> str:
        """What ended a process that didn't end by itself, or nothing. test_progress.py's exit_code passes it on."""
        raise NotImplementedError

    def close(self) -> None:
        """Ends what the run left behind, as far as the platform can tell."""
