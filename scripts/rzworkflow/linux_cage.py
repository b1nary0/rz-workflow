"""What limits.py needs from Linux: ending a process tree, and a memory cap from systemd."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
import uuid

from .lane_watch import descendants, process_table
from .limits import Cage


class Tree(Cage):
    """Without a memory cap."""

    def end(self) -> None:
        if self.process.poll() is not None:     # its process ID can be another's by now
            return
        for pid in [*descendants(process_table()[0], str(self.process.pid)), str(self.process.pid)]:
            try:
                os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.process.wait()

    def crash(self, code: int) -> str:
        try:
            return signal.Signals(-code if code < 0 else code - 128).name
        except ValueError:
            return ""


class Scope(Tree):
    """A systemd scope. OOMPolicy=kill ends all of it at the limit. Otherwise only its biggest process dies, and a
    runner that outlives its tests reports an ordinary failure."""

    def __init__(self, limit: int):
        self.unit = f"rz-workflow-{uuid.uuid4().hex}.scope"
        self.options = ["-p", f"MemoryMax={limit}", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=kill"]

    @staticmethod
    def command(*options) -> list:
        return ["systemd-run", "--user", "--scope", "--quiet", *options]

    def works(self) -> bool:
        """False without systemd, without a session of the user's (a container), or on one too old for OOMPolicy."""
        return bool(shutil.which("systemd-run")) and subprocess.run(
            self.command(*self.options, "true"), capture_output=True).returncode == 0

    def start(self, arguments: list, **options) -> subprocess.Popen:
        return super().start(self.command("--unit", self.unit, *self.options, *arguments), **options)

    def end(self) -> None:
        self.kill()
        super().end()

    def kill(self) -> None:
        subprocess.run(["systemctl", "--user", "kill", "--signal=SIGKILL", self.unit], capture_output=True)

    def full(self) -> bool:
        if self.process.poll() != -signal.SIGKILL:      # what OOMPolicy ends it with
            return False
        for _ in range(50):     # systemd notes the reason a moment after the process has gone
            state, result = self.show("ActiveState"), self.show("Result")
            if state not in ("active", "deactivating"):
                return result == "oom-kill"
            time.sleep(0.1)
        return False

    def show(self, name: str) -> str:
        return subprocess.run(["systemctl", "--user", "show", "-p", name, "--value", self.unit], capture_output=True,
                              text=True).stdout.strip()

    def close(self) -> None:
        self.kill()
        # A scope that ran out of memory stays listed as failed until then
        subprocess.run(["systemctl", "--user", "reset-failed", self.unit], capture_output=True)


def cage(limit: int) -> Cage:
    if not limit:
        return Tree()
    scope = Scope(limit)
    if scope.works():
        return scope
    print("no memory cap: it needs systemd 253 or later, with a user session", file=sys.stderr)
    return Tree()
