"""The coordinator's two background watches over its lanes (lanes skill, "Attention highlights").

watch colours each lane's tab: red while it needs the user, orange while it's working (its session has just started, or
the user answered: a new answer in the lane's transcript after the point the hook recorded), blue while it has stopped
but is waiting on one of its own shell commands, not the user, and green once it has landed and is free for more.

While a lane runs its tests, its tab turns blue (unless a permission prompt is waiting) and gets a progress bar: tests
finished out of the total, from <dir>/progress/<lane>.json; without that file it sweeps. With the file, the tab's label
becomes "<issue ID> · <run>/<runs> · <percent>%". The tab's own title formats are saved first (also to
<dir>/progress/<lane>.label.json, so a restart mid-run still has them) and put back exactly when the run ends. A test run
is a process under the lane's Claude whose command line matches lanes.testRuns in the repository's config.json.

closed exits when a lane's tab has closed, so the coordinator can clean it up.

Both need a terminal that can be asked about its tabs and told to change them. That's Konsole, on Linux.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import Problem, terminals
from .lane_state import answered

COLOURS = {"attention": "#c0392b", "working": "#d68910", "shell": "#2f6fd0", "done": "#3b8f5a"}
SWEEP_STEP = 10     # percent per second: one sweep every ten seconds
CLOSED_SECONDS = 5
ISSUE_ID = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")


def terminal():
    found = terminals.detect()
    if found is None or not found.watches:
        raise Problem("this terminal's tabs can't be watched, so lanes get no colours and closed tabs go unnoticed. "
                      "Tell the user when a lane needs them, from attention.log")
    return found


# Processes, from /proc

def process_table():
    """Each process's children and command line."""
    children, commands = {}, {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            with open(f"/proc/{entry.name}/stat", "rb") as f:
                parent = int(f.read().rsplit(b")", 1)[1].split()[1])
            with open(f"/proc/{entry.name}/cmdline", "rb") as f:
                commands[entry.name] = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(str(parent), []).append(entry.name)
    return children, commands


def claude_under(shell: str) -> list[str]:
    if not shell.isdigit():
        return []
    return subprocess.run(["pgrep", "-P", shell, "-x", "claude"], capture_output=True, text=True).stdout.split()


def branch_of(pid: str) -> str:
    try:
        folder = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""
    return subprocess.run(["git", "-C", folder, "branch", "--show-current"], capture_output=True, text=True).stdout.strip()


def descendants(children, pid):
    out, todo = [], list(children.get(pid, []))
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(children.get(p, []))
    return out


def shell_running(table, claude) -> bool:
    """True while the lane's Claude has a shell command running (Claude's Bash runs via shell-snapshots)."""
    children, commands = table
    return any("shell-snapshots" in commands.get(c, "") for pid in claude for c in children.get(pid, []))


def testing(table, claude, pattern) -> bool:
    children, commands = table
    return pattern is not None and any(pattern.search(commands.get(p, ""))
                                       for pid in claude for p in descendants(children, pid))


class Watch:
    def __init__(self, folder: Path, tabs, pattern):
        self.state, self.progress = folder / "state", folder / "progress"
        self.tabs, self.pattern = tabs, pattern
        self.state.mkdir(parents=True, exist_ok=True)
        self.shown = {}     # lane -> (session, what its colour shows)
        self.bars = {}      # lane -> its shell's pid, while its bar is up
        self.labels = {}    # lane -> (session, the tab's own title formats, the label now shown)
        self.tick = 0

    def step(self) -> None:
        table = process_table()
        files = list(self.state.glob("*.json"))
        for file in files:
            try:
                state = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            self.lane(file, state, table)
        here = {file.stem for file in files}
        for lane in [n for n in self.bars if n not in here]:        # cleaned up mid-run
            self.tabs.progress(self.bars.pop(lane), None)
        for lane in [n for n in self.labels if n not in here]:
            self.restore(lane)
        self.tick += 1

    def lane(self, file: Path, state: dict, table) -> None:
        lane, session = file.stem, state["session"]
        prompt = state.get("event") == "notify"     # a permission or a question: its tool result is the answer
        if state["state"] in ("attention", "done") and answered(state["transcript"], state["offset"], prompt):
            state["state"] = "working"
            file.write_text(json.dumps(state), encoding="utf-8")
        if not session:
            return
        shell = self.tabs.shell(session)
        claude = claude_under(shell)
        tests = bool(shell) and testing(table, claude, self.pattern)
        permission = state["state"] == "attention" and prompt
        show = state["state"]
        if tests and not permission:
            show = "shell"      # running its tests: blue, and the bar below shows how far
        elif show == "attention" and not permission and shell_running(table, claude):
            show = "shell"      # stopped, but waiting on its own shell command, not the user
        if self.shown.get(lane) != (session, show):
            self.tabs.colour(session, COLOURS[show])
            self.shown[lane] = (session, show)

        count = self.counted(lane) if tests else None
        if tests:
            self.tabs.progress(shell, count[0] if count else min((self.tick * SWEEP_STEP) % 110, 100))
            self.bars[lane] = shell
        elif lane in self.bars:
            self.tabs.progress(self.bars.pop(lane), None)
        if count:
            if lane not in self.labels:
                self.labels[lane] = (session, self.own_formats(lane, session), None)
            session, own, shown = self.labels[lane]
            name = next((b for b in map(branch_of, claude) if ISSUE_ID.match(b)), lane)
            label = f"{name} · {count[1]}/{count[2]} · {count[0]}%"
            if shown != label:
                self.tabs.set_formats(session, [label, label])
                self.labels[lane] = (session, own, label)
        elif lane in self.labels:
            self.restore(lane)

    def counted(self, lane):
        """(percent, run, runs) from the lane's progress file; None without one."""
        try:
            d = json.loads((self.progress / f"{lane}.json").read_text(encoding="utf-8"))
            if d["total"] <= 0:
                return None
            return max(0, min(100, int(100 * d["done"] / d["total"]))), int(d["run"]), int(d["runs"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def own_formats(self, lane, session):
        """The tab's own title formats from before the label, saved once per run."""
        file = self.progress / f"{lane}.label.json"
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            if saved.get("session") == session:
                return saved["own"]
        except (OSError, ValueError, KeyError):
            pass
        own = self.tabs.formats(session)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"session": session, "own": own}), encoding="utf-8")
        return own

    def restore(self, lane):
        session, own, _ = self.labels.pop(lane)
        self.tabs.set_formats(session, own)
        (self.progress / f"{lane}.label.json").unlink(missing_ok=True)


def watch(repo, folder: Path) -> int:
    pattern = repo.config.get("lanes", {}).get("testRuns")
    try:
        pattern = re.compile(pattern) if pattern else None
    except re.error as error:
        raise Problem(f"lanes.testRuns in {repo.name}'s config.json isn't a regular expression: {error}")
    watching = Watch(folder, terminal(), pattern)
    while True:
        watching.step()
        time.sleep(1)


def newly_closed(folder: Path, open_sessions) -> list[str]:
    """One line for each lane whose tab has closed since the last call, recorded so it's reported once.

    "finished <lane> <branch>": it landed and marked itself free. "unfinished <lane>": it closed before that."""
    if open_sessions is None:       # the terminal couldn't be asked: nothing counts as closed
        return []
    record = folder / "closed-reported"
    reported = set(record.read_text(encoding="utf-8").split()) if record.exists() else set()
    lines = []
    for file in sorted((folder / "state").glob("*.json")):
        if file.stem in reported:
            continue
        try:
            state = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not state.get("session") or state["session"] in open_sessions:
            continue
        if state.get("state") == "done" and state.get("landed"):
            lines.append(f"finished {file.stem} {state.get('landed_branch') or ''}".rstrip())
        else:
            lines.append(f"unfinished {file.stem}")
        reported.add(file.stem)
    if lines:
        record.write_text("".join(f"{lane}\n" for lane in sorted(reported)), encoding="utf-8")
    return lines


def closed(folder: Path) -> int:
    tabs = terminal()
    while True:
        lines = newly_closed(folder, tabs.sessions())
        if lines:
            print("\n".join(lines))
            return 0
        time.sleep(CLOSED_SECONDS)
