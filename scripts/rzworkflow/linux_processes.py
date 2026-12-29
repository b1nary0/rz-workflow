"""What processes.py needs from Linux: /proc."""
from __future__ import annotations

import os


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
