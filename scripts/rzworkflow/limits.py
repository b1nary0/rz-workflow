"""Limits around a named command, for test runs: one that hangs or uses too much memory ends, and says what happened.

In config.json, on a command (both are optional):

  "limits": {"stallMinutes": 5, "memoryGB": 6}

stallMinutes: the run is stopped when no test has finished for this long. There's no limit on the total time, so a slow
or busy machine never stops a healthy run. The runner has to report its progress (scripts/runner/test_progress.py,
which it can import): one that doesn't looks as if it hangs.

memoryGB: what the run and everything it starts may use together. Windows and Linux have nothing in common for this, so
it's written twice, in platforms/: a systemd scope (linux_cage.py) and a job object (windows_cage.py). Never RLIMIT_AS:
each thread reserves address space, so Qt couldn't start threads and the run would hang. Where there's no cap, the run
says so and goes on.

Either way the whole process tree ends. The last line says what happened and at which test, and the exit code is the
same on both platforms: 124 stalled, 137 out of memory, 3 crashed. Any other exit code is the command's own.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import Problem, platforms
from .platforms.cage import Cage

STALLED, OUT_OF_MEMORY, CRASHED = 124, 137, 3
PROGRESS = "RZ_TEST_PROGRESS"   # the file test_progress.py reports to
POLL_SECONDS = 1
GB = 1024 ** 3


@dataclass
class Limits:
    stall_minutes: float = 0    # 0: no limit
    memory_gb: float = 0


def parse(where: str, value) -> Limits:
    names = {"stallMinutes": "stall_minutes", "memoryGB": "memory_gb"}
    if not isinstance(value, dict) or not value or set(value) - set(names):
        raise Problem(f"{where}: 'limits' is an object with {' or '.join(names)}")
    for name, number in value.items():
        if isinstance(number, bool) or not isinstance(number, (int, float)) or number <= 0:
            raise Problem(f"{where}: '{name}' is a number above 0")
    return Limits(**{names[name]: number for name, number in value.items()})


def read(file: Path) -> dict:
    try:
        found = json.loads(file.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):       # not there yet, or caught half written
        return {}


def at(progress: dict) -> str:
    """Where the run was."""
    if progress.get("test"):
        place = f"in {progress['test']}"
    elif progress.get("last"):
        place = f"after {progress['last']}"
    else:
        place = "before the first test finished" if not progress.get("done") else "after a test"
    return place + (f" ({progress['done']} of {progress['total']} finished)" if progress.get("total") else "")


def run(arguments: list, top: Path, limits: Limits, env: dict) -> int:
    cage = platforms.part("cage").cage(int(limits.memory_gb * GB))       # 0: no memory cap
    with tempfile.TemporaryDirectory(prefix="rz-test-run-", ignore_cleanup_errors=True) as folder:
        file = Path(folder, "progress.json")
        process = cage.start(arguments, cwd=top, env={**env, PROGRESS: str(file)})
        try:
            stalled, progress = watch(process, cage, file, limits.stall_minutes * 60)
            full = cage.full()
            if stalled or full:
                cage.end()
        except BaseException:       # Ctrl+C
            cage.end()
            raise
        finally:
            cage.close()
        progress = read(file) or progress
    if full:
        return say(f"out of memory: over {limits.memory_gb:g} GB", progress, OUT_OF_MEMORY)
    if stalled:
        return say(f"stopped: no test finished for {limits.stall_minutes:g} minutes", progress, STALLED)
    if crash := cage.crash(process.returncode):
        return say(f"crashed ({crash})", progress, CRASHED)
    return process.returncode


def watch(process, cage: Cage, file: Path, stall_seconds: float) -> tuple:
    """(whether it stalled, the last progress), once the run has ended or has to be."""
    progress, idle, before = {}, 0.0, time.monotonic()
    while True:
        try:
            process.wait(POLL_SECONDS)
            return False, progress
        except subprocess.TimeoutExpired:
            pass
        now = time.monotonic()
        # A long step is the machine's sleep, not the test's: on Windows the clock goes on during it
        idle, before = idle + min(now - before, 5 * POLL_SECONDS), now
        found = read(file)
        if found and found.get("done") != progress.get("done"):
            idle = 0.0
        progress = found or progress
        if cage.full():
            return False, progress
        if stall_seconds and idle >= stall_seconds:
            return True, progress


def say(what: str, progress: dict, code: int) -> int:
    print(f"\n=== {what}, {at(progress)}", flush=True)     # the runner may have stopped in the middle of a line
    return code
