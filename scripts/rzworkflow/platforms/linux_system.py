"""Small things that Linux does its own way."""
from __future__ import annotations

import os
import shlex


def own_variables() -> set[str]:
    """None to keep: a new tab's shell reads the user's profile again."""
    return set()


def command_line(command: list[str]) -> str:
    """As the user would type it, in a POSIX shell."""
    return shlex.join(command)


def status_line(words: list[str]) -> str:
    """As Claude Code runs it, in a POSIX shell."""
    return shlex.join(words)


def become_claude(command: list[str], title: str) -> int:
    """In a lane's tab: Claude takes this process's place."""
    os.execv(command[0], command)
