"""What processes.py needs from Linux: /proc."""
from __future__ import annotations

import os
import select


class Watched:
    """A process, for telling when it ends. Its file descriptor stays its own, also when another process gets its ID."""

    def __init__(self, pid: int):
        self.poll = select.poll()
        self.poll.register(os.pidfd_open(pid), select.POLLIN)

    def has_ended(self) -> bool:
        return bool(self.poll.poll(0))


def listed():
    """(ID, its parent's, name, command line) of each process."""
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            with open(f"/proc/{entry.name}/stat", "rb") as f:
                before, after = f.read().rsplit(b")", 1)     # "<ID> (<name>) <state> <parent> ..."
            with open(f"/proc/{entry.name}/cmdline", "rb") as f:
                command = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
            yield entry.name, str(int(after.split()[1])), before.split(b"(", 1)[1].decode(errors="replace"), command
        except (OSError, ValueError, IndexError):
            continue
