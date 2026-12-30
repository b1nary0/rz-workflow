"""The processes on this machine, for the lane watch: who started whom, their names and their command lines.

Only reading the list is written twice, in platforms/. Process IDs are strings.
"""
from __future__ import annotations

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
