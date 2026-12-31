"""A repository's named commands: setup, build, test, run, and any others it adds.

They come from "commands" in .claude/workflow/config.json. Each is one of:

  ["tools/build.py", "--fast"]          an argument list, the same on Windows and Linux
  {"command": [...], ...}               the same, with the options below
  {"command": {"windows": [...], "linux": [...]}}   only where one list can't serve both
  {"none": "why there's nothing to do"} says so, and succeeds

"limits" in the options ends a test run that hangs or uses too much memory: limits.py. "test", and any command with limits,
can import test_progress.py to report how far it is (scripts/runner/).

A list never goes through a shell, since shells differ. A first item that ends in .py runs with the Python that runs
this, so nobody has to know whether it's python or python3. Commands run from the top of the worktree you're in, with
that worktree's own config.json, so a branch that changes a command uses its own.

An exclusive command takes turns: one at a time on this machine, whichever worktree or clone it's run from.
  "exclusive": true     refuse while another one runs, and name the worktree that has it
  "exclusive": {"turn": "editor", "wait": true}
                        "turn": commands that name the same one share it, so only one of them runs at a time
                        "wait": wait in line instead of refusing (waiting.py)
  "running": [...]      for a command that returns while its app stays open: exits 0 and prints a line that names that
                        session (its process ID, say) while the app is open, or exits 1. If the line ends with "opened
                        by hand", no worktree is taken to have opened it. Before a command starts, the check sees its
                        argument list in RZ_WORKFLOW_STARTS (JSON), if what counts as open depends on it
  "stop": [...]         closes the app and puts back what it left, for its owner's `rz-workflow stop`. RZ_WORKFLOW_APP
                        says whether that app is "open" or "closed". If it's closed, another owner's may be open: this
                        must leave that one alone, and only put things back
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import PLUGIN_ROOT, Problem, limits, platforms, processes, repos, settings, waiting

STANDARD = ("setup", "build", "test", "run")
RUNNER = PLUGIN_ROOT / "scripts" / "runner"      # what a test runner can import: test_progress.py
LOOK_EVERY = 2.0      # seconds, while waiting in line
CHECKS_TO_FAIL = 5    # failed checks in a row, before a command that waits gives up
STOP_PATIENCE = 20.0  # seconds that `stop` waits while the first in line checks whether the app is open
BY_HAND = "opened by hand"      # how a 'running' line ends for an app that no command opened
OPTIONS = {"command", "none", "exclusive", "running", "stop", "skill", "limits"}


@dataclass
class Command:
    name: str
    lists: dict = field(default_factory=dict)   # platform: argument list
    none: str = ""
    exclusive: bool = False
    turn: str = ""          # whose turn it takes: its own name, unless commands share one
    waits: bool = False
    running: list | None = None
    stop: list | None = None
    closer: str = ""        # the command on this turn whose app `stop` closes: itself, or one it shares the turn with
    skill: str = ""
    limits: limits.Limits | None = None

    def __post_init__(self):
        self.turn = self.turn or self.name

    def arguments(self) -> list:
        if platforms.NAME not in self.lists:
            raise Problem(f"'{self.name}' has no command for {platforms.NAME}, only for {', '.join(self.lists)}")
        return self.lists[platforms.NAME]


def is_list(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item for item in value)


def parse(name: str, value) -> Command:
    where = f"commands.{name} in config.json"
    if isinstance(value, list):
        value = {"command": value}
    if not isinstance(value, dict) or ("command" in value) == ("none" in value):
        raise Problem(f"{where} needs an argument list, or an object with either 'command' or 'none'")
    if set(value) - OPTIONS:
        raise Problem(f"{where} has unknown options: {', '.join(sorted(set(value) - OPTIONS))}")
    if "none" in value:
        if not isinstance(value["none"], str) or not value["none"]:
            raise Problem(f"{where}: 'none' says why there's nothing to do")
        return Command(name, none=value["none"])

    command = value["command"]
    lists = command if isinstance(command, dict) else dict.fromkeys(platforms.NAMES, command)
    if not lists or set(lists) - set(platforms.NAMES) or not all(is_list(item) for item in lists.values()):
        raise Problem(f"{where}: 'command' is a list of arguments, or one for each of {' and '.join(platforms.NAMES)}")
    for option in ("running", "stop"):
        if option in value and not is_list(value[option]):
            raise Problem(f"{where}: '{option}' is a list of arguments")
    exclusive = value.get("exclusive", False)
    options = exclusive if isinstance(exclusive, dict) else {}
    if not isinstance(exclusive, (bool, dict)) or set(options) - {"turn", "wait"} \
            or not isinstance(options.get("wait", False), bool) \
            or not re.fullmatch(r"[a-z0-9-]+", str(options.get("turn", "own"))):
        raise Problem(f"{where}: 'exclusive' is true, or an object with 'turn' (a name in small letters) and 'wait' "
                      "(true or false)")
    if ("running" in value or "stop" in value) and exclusive is False:
        raise Problem(f"{where}: 'running' and 'stop' are only for an exclusive command")
    if "stop" in value and "running" not in value:
        raise Problem(f"{where}: 'stop' needs 'running', which says whose session it is")
    return Command(name, lists, exclusive=exclusive is not False, turn=options.get("turn", ""),
                   waits=options.get("wait", False), running=value.get("running"),
                   stop=value.get("stop"), skill=value.get("skill", ""),
                   limits=limits.parse(where, value["limits"]) if "limits" in value else None)


def all_of(config: dict) -> dict:
    found = config.get("commands", {})
    if not isinstance(found, dict):
        raise Problem("commands in config.json must be an object")
    parsed = {name: parse(name, value) for name, value in found.items()}
    first = {}
    for command in parsed.values():     # one that couldn't see the other's app would start beside it
        if command.exclusive and first.setdefault(command.turn, command).running != command.running:
            raise Problem(f"commands.{first[command.turn].name} and commands.{command.name} in config.json share the turn "
                          f"'{command.turn}', so they need the same 'running'")
        command.closer = next((other.name for other in parsed.values() if other.stop and other.turn == command.turn), "")
    return parsed


def get(config: dict, name: str) -> Command:
    found = all_of(config)
    if name not in found:
        raise Problem(f"this repository has no '{name}' command. It has: {', '.join(found) or 'none'}. "
                      f"They're in {repos.CONFIG.as_posix()}.")
    return found[name]


def resolve(arguments: list, top: Path) -> list:
    """The list to start. Raises Problem if its program isn't there."""
    first, rest = arguments[0], arguments[1:]
    if first.endswith(".py") or "/" in first:
        file = top / first
        if not file.is_file():
            raise Problem(f"{file} isn't there")
        return [sys.executable, str(file), *rest] if first.endswith(".py") else [str(file), *rest]
    program = shutil.which(first)
    if program is None:
        raise Problem(f"{first} isn't on PATH")
    return [program, *rest]


def environment(command: Command | None) -> dict:
    """This one. An exclusive command can see that it has its turn. A test runner can also import what's in RUNNER,
    whichever Python it goes on with."""
    if command is None:
        return {**os.environ}
    turn = {"RZ_WORKFLOW_TURN": command.turn} if command.exclusive else {}
    if not (command.name == "test" or command.limits):
        return {**os.environ, **turn}
    return {**os.environ, **turn, "PYTHONPATH": os.pathsep.join(filter(None, (str(RUNNER), os.environ.get("PYTHONPATH"))))}


def start(arguments: list, top: Path, command: Command | None = None, **variables) -> int:
    if command and command.limits:
        return limits.run(arguments, top, command.limits, environment(command))
    code = subprocess.run(arguments, cwd=top, env={**environment(command), **variables}).returncode
    return 128 - code if code < 0 else code     # ended by a signal: as a shell reports it


# Taking turns

class Busy(Problem):
    """Another command has the turn right now."""


class CheckFailed(Problem):
    """The 'running' check couldn't say whether the app is open."""


class Turn:
    """One exclusive command's turn, for the whole machine.

    The lock is an open SQLite transaction. That works the same on Windows and Linux, and ends by itself if the process
    dies. It's held only while a command runs or is being checked. The note beside it says who owns the app that stays
    open afterwards; that counts only while the app itself says it's the same session. Under "left", the note keeps the
    owners whose app has closed without their `stop`, each with its worktree, so they can still clean up after it.

    An owner is the ID given with --owner, or else the worktree.
    """

    def __init__(self, team: str, command: Command, top: Path, owner: str | None = None):
        folder = settings.home() / "turns"
        self.command, self.top, self.owner = command, top, owner or str(top)
        self.lock, self.note = folder / f"{team}-{command.turn}.lock", folder / f"{team}-{command.turn}.json"
        self.line = folder / f"{team}-{command.turn}.line"

    @contextlib.contextmanager
    def held(self, patience: float = 0):
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.lock, timeout=patience, isolation_level=None)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if "locked" not in str(error):
                    raise Problem(f"can't use the lock {self.lock}: {error}")
                raise Busy(f"'{self.command.name}' is busy: {self.user()}. Wait for it, and don't stop it.")
            yield

    def noted(self) -> dict:
        note = settings.read_json(self.note)
        if note.get("worktree"):
            note.setdefault("owner", note["worktree"])      # one from before 0.13.0
        return note

    def holder(self) -> str:
        return self.noted().get("owner", "")

    def since(self) -> str:
        since = settings.read_json(self.note).get("since")
        return f" since {since}" if since else ""

    def user(self) -> str:
        """Who has the lock."""
        return f"{self.holder() or 'somebody else'} is using it{self.since()}"

    def session(self, starts: list | None = None) -> str:
        """The open app's own name for its session, or nothing when it isn't open. starts: the list about to start."""
        if not self.command.running:
            return ""
        out = subprocess.run(resolve(self.command.running, self.top), cwd=self.top, capture_output=True, text=True,
                             encoding="utf-8", errors="replace",
                             env={**os.environ, "RZ_WORKFLOW_STARTS": json.dumps(starts or [])})
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
        if out.returncode == 1 and not out.stderr.strip():
            return ""
        raise CheckFailed(f"can't tell whether '{self.command.name}' is still open: its 'running' check gave exit code "
                          f"{out.returncode}. {(out.stderr or out.stdout).strip()}")

    def owner_of(self, session: str) -> str:
        """Who opened this session, or nothing if rz-workflow didn't. Call it with the lock held."""
        note = self.noted()
        worktree, noted = note.get("worktree", ""), note.get("session")
        # rz-workflow was stopped while the app was opening, so it never noted the session
        if noted == "" and worktree and not session.endswith(BY_HAND) \
                and re.search(re.escape(worktree) + r"(?=[\s,]|$)", session):      # not one whose name only starts like it
            return note["owner"]
        return note["owner"] if noted == session else ""

    def left(self) -> dict:
        """The worktree of each owner whose app has closed, or never opened, without their `stop`."""
        note = self.noted()
        left = note.get("left", {})
        if note.get("owner"):
            left[note["owner"]] = note["worktree"]
        return {owner: worktree for owner, worktree in left.items() if Path(worktree).is_dir()}

    def save(self, left: dict, **opened) -> None:
        """What the note says from now on: who has the app, if anybody, and who still has to clean up."""
        if opened or left:
            settings.write_json(self.note, {**opened, "left": left})
        else:
            settings.patiently(lambda: self.note.unlink(missing_ok=True))

    def write(self, session: str) -> None:
        left = self.left()
        if session:     # opening it there has also put back what the last one in that worktree left
            left = {owner: worktree for owner, worktree in left.items() if worktree != str(self.top)}
        self.save(left, owner=self.owner, worktree=str(self.top), session=session,
                  since=f"{datetime.now():%Y-%m-%d %H:%M}")

    def forget(self) -> None:
        self.save({owner: worktree for owner, worktree in self.left().items() if owner != self.owner})

    def opener(self, session: str) -> str:
        """Who has the app open. Raises Problem if it's this owner, which would wait for itself."""
        owner = self.owner_of(session)
        if owner == self.owner:
            raise Problem(f"'{self.command.name}' is already open for {owner} ({session})."
                          + (" Close it first: rz-workflow stop" + self.suffix() if self.command.closer else ""))
        return (f"{owner} has it open{self.since()}" if owner else "it's open, but rz-workflow didn't start it") + f" ({session})"

    def run(self, arguments: list) -> int:
        if self.command.waits:
            return self.run_in_line(arguments)
        with self.held():
            session = self.session(arguments)
            if session:
                raise Problem(f"'{self.command.name}' is busy: {self.opener(session)}. Wait for it, and don't stop it.")
            return self.start(arguments)

    def start(self, arguments: list, place: waiting.Place | None = None) -> int:
        """Once the lock is held and the app is closed."""
        self.write("")
        if place:       # only now, so the next in line can say who it waits for
            place.leave()
        code = None
        try:
            code = start(arguments, self.top, self.command)
            return code
        finally:
            session = self.session()
            # Somebody can have opened one meanwhile, or just before this one failed to
            if session and not session.endswith(BY_HAND):
                self.write(session)
            elif code != 0 and self.command.closer:
                self.save(self.left())      # it may have left something, for `stop` to put back
            else:
                self.forget()

    def run_in_line(self, arguments: list) -> int:
        claude, said, failed = processes.own_claude(), "", 0
        with waiting.Place(self.line, self.owner) as place:
            while True:
                if claude and claude.has_ended():
                    raise Problem(f"'{self.command.name}' left the line: the Claude session that asked for it has ended")
                ahead, blocked = place.ahead()
                # Not only for the first in line: the one before it may be waiting for this owner's app
                if not ahead or self.holder() == self.owner:
                    try:
                        with self.held():
                            session = self.session(arguments)
                            if session:
                                now = self.opener(session)
                            elif not ahead:
                                return self.start(arguments, place)
                            else:
                                now = blocked
                        failed = 0
                    except Busy:
                        now = self.user()
                    except CheckFailed:     # it can fail once, on a busy machine
                        failed += 1
                        if failed == CHECKS_TO_FAIL:
                            raise
                        now = blocked
                    if not ahead:
                        blocked = now
                        place.say(blocked)
                said = self.tell(ahead, blocked, said)
                time.sleep(LOOK_EVERY)

    def tell(self, ahead: list, blocked: str, said: str) -> str:
        """Says where it is in the line, if that has changed. Returns what it said last."""
        text = f"'{self.command.name}' is waiting: " + (
            f"number {len(ahead) + 1} in line, behind {', '.join(ahead)}" if ahead else "next in line")
        text += f". Now {blocked}." if blocked else "."
        if text != said:
            print(text, flush=True)
            if not said:
                print("It starts by itself when its turn comes, so don't ask again and don't close what's open. Wait in a "
                      "background command: one in the foreground is ended after some minutes, and loses its place.", flush=True)
        return text

    def suffix(self) -> str:
        return ("" if self.owner == str(self.top) else f" --owner {self.owner}") \
            + ("" if self.command.closer == "run" else f" {self.command.closer}")

    def end(self) -> int:
        """Closes this owner's app if it's open, and has the repository put back what it left either way."""
        with self.held(STOP_PATIENCE if self.command.waits else 0):
            session, note = self.session(), self.noted()
            opener = self.owner_of(session) if session else ""
            if session and opener == self.owner:
                code = self.close(note["worktree"], "open")
                if not self.session():
                    self.forget()
                return code
            # One that opened but was never noted could be the one that's open now, so it isn't taken for closed
            is_unsure = session and not session.endswith(BY_HAND) and note.get("owner") == self.owner and not note["session"]
            worktree = self.left().get(self.owner)
            if worktree and not is_unsure:
                print(f"'{self.command.name}' has closed already. Putting back what it left:", flush=True)
                code = self.close(worktree, "closed")
                if code == 0:
                    self.settle(note)
                return code
            if session:
                raise Problem(f"not stopped: {opener or 'something other than rz-workflow'} started '{self.command.name}' "
                              f"({session}). Only its owner stops it.")
            print(f"'{self.command.name}' isn't open")
            return 0

    def close(self, worktree: str, app: str) -> int:
        """In the worktree that opened it: with an ID, `stop` can come from another one."""
        top = Path(worktree)
        return start(resolve(self.command.stop, top), top, RZ_WORKFLOW_APP=app)

    def settle(self, note: dict) -> None:
        """This owner has cleaned up. Whoever has the app open now keeps it."""
        left = {owner: worktree for owner, worktree in note.get("left", {}).items() if owner != self.owner}
        opened = {key: value for key, value in note.items() if key != "left"}
        self.save(left, **({} if note.get("owner") == self.owner else opened))


# The command line

def here(name: str | None, start_folder: Path) -> tuple:
    """The repository, and the top of the worktree to run in: the one you're in, or a named one's main checkout."""
    if name:
        repo = repos.find(name, start_folder)
        return repo, repo.path
    if repos.main_checkout(start_folder) is None:
        raise Problem("not in a repository. Name one: --repo <repo>, right after the command.")
    out = subprocess.run(["git", "-C", str(start_folder), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         encoding="utf-8").stdout.strip()
    top = Path(out).resolve()
    return repos.load(top), top


def turn(repo, command: Command, top: Path, owner: str | None) -> Turn:
    # Not a path, so it can't be taken for a worktree that gave no ID
    if owner is not None and not re.fullmatch(r"[A-Za-z0-9._-]+", owner):
        raise Problem("--owner is an ID of letters, digits, '.', '_' and '-'")
    return Turn(repo.team, command, top, owner)


def main(name: str, repo_name: str | None, extra: list, start_folder: Path, owner: str | None = None) -> int:
    repo, top = here(repo_name, start_folder)
    command = get(repo.config, name)
    if command.none:
        print(f"{name}: nothing to do. {command.none}")
        return 0
    arguments = resolve(command.arguments(), top) + extra
    if command.exclusive:
        return turn(repo, command, top, owner).run(arguments)
    if owner is not None:
        raise Problem(f"'{name}' doesn't take turns, so it has no --owner")
    return start(arguments, top, command)


def stop(name: str, repo_name: str | None, start_folder: Path, owner: str | None = None) -> int:
    repo, top = here(repo_name, start_folder)
    command = get(repo.config, name)
    if not command.stop:
        raise Problem(f"'{name}' has no 'stop' in config.json")
    return turn(repo, command, top, owner).end()


def show(repo_name: str | None, start_folder: Path) -> int:
    repo, _ = here(repo_name, start_folder)
    for name, command in all_of(repo.config).items():
        if command.none:
            what = f"nothing to do. {command.none}"
        else:
            what = " ".join(command.lists.get(platforms.NAME) or [f"(not for {platforms.NAME})"])
            what += f" (one at a time{', waits in line' if command.waits else ''})" if command.exclusive else ""
            what += f"; then follow the repository's skill {command.skill}" if command.skill else ""
        print(f"{name}: {what}")
    return 0


def checks(repo):
    """For doctor: each command can start here, and covers both platforms."""
    try:
        found = all_of(repo.config)
    except Problem as problem:
        yield False, "commands", str(problem)
        return
    missing = [name for name in STANDARD if name not in found]
    if missing:
        yield None, "commands", f"not named in config.json: {', '.join(missing)}"
    for name, command in found.items():
        if command.none:
            yield True, name, f"nothing to do. {command.none}"
            continue
        try:
            for arguments in (command.arguments(), command.running, command.stop):
                if arguments:
                    resolve(arguments, repo.path)
            if command.skill and not (repo.path / ".claude" / "skills" / command.skill / "SKILL.md").is_file():
                raise Problem(f"the repository has no skill called {command.skill}")
            yield True, name, " ".join(command.arguments())
        except Problem as problem:
            yield False, name, str(problem)
        absent = [item for item in platforms.NAMES if item not in command.lists]
        if absent and platforms.NAME not in absent:
            yield None, name, f"has no command for {', '.join(absent)}"
