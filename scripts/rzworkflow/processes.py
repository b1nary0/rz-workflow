"""The processes on this machine: who started whom, their names and their command lines, for the lane watch, and whether
this command's Claude is still there, for a command that waits.

Only reading them is written twice, in platforms/. Process IDs are strings.
"""
from __future__ import annotations

import os
from typing import NamedTuple

from . import platforms


class Processes(NamedTuple):
    children: dict      # a process -> the ones it started
    names: dict         # a process -> its program's name, such as "claude"
    commands: dict      # a process -> its command line, "" if it can't be read

    def under(self, pid: str) -> list[str]:
        """Everything pid started, and everything that started. Windows uses the ID of a process that has ended again,
        so its list can go round in circles."""
        out, seen, todo = [], {pid}, list(self.children.get(pid, []))
        while todo:
            p = todo.pop()
            if p not in seen:
                seen.add(p)
                out.append(p)
                todo.extend(self.children.get(p, []))
        return out

    def nearest(self, pid: str, name: str) -> list[str]:
        """The first process with that name on each path down from pid."""
        out, seen, todo = [], {pid}, list(self.children.get(pid, []))
        while todo:
            p = todo.pop()
            if p in seen:
                continue
            seen.add(p)
            if self.names.get(p) == name:
                out.append(p)
            else:
                todo.extend(self.children.get(p, []))
        return out


def running() -> Processes:
    found = Processes({}, {}, {})
    for pid, parent, name, command in platforms.part("processes").listed():
        found.children.setdefault(parent, []).append(pid)
        found.names[pid], found.commands[pid] = name, command
    return found


def own_claude():
    """The Claude session that started this command (its has_ended() says when it's gone), or None outside one.

    Claude names itself in CLAUDE_PID. The parents of this process don't lead to it on Windows: Git Bash's own process
    has ended by then.
    """
    try:
        return platforms.part("processes").Watched(int(os.environ.get("CLAUDE_PID", "")))
    except (ValueError, OSError):
        return None
