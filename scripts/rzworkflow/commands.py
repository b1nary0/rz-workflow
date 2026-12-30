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
  "running": [...]      for a command that returns while its app stays open: exits 0 and prints a line that names that
                        session (its process ID, say) while the app is open, or exits 1
  "stop": [...]         closes the app, for `rz-workflow stop`, which only stops what this worktree started
"""
from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import PLUGIN_ROOT, Problem, limits, platforms, repos, settings

STANDARD = ("setup", "build", "test", "run")
RUNNER = PLUGIN_ROOT / "scripts" / "runner"      # what a test runner can import: test_progress.py
OPTIONS = {"command", "none", "exclusive", "running", "stop", "skill", "limits"}


@dataclass
class Command:
    name: str
    lists: dict = field(default_factory=dict)   # platform: argument list
    none: str = ""
    exclusive: bool = False
    running: list | None = None
    stop: list | None = None
    skill: str = ""
    limits: limits.Limits | None = None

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
    if ("running" in value or "stop" in value) and not value.get("exclusive"):
        raise Problem(f"{where}: 'running' and 'stop' are only for an exclusive command")
    if "stop" in value and "running" not in value:
        raise Problem(f"{where}: 'stop' needs 'running', which says whose session it is")
    return Command(name, lists, exclusive=bool(value.get("exclusive")), running=value.get("running"),
                   stop=value.get("stop"), skill=value.get("skill", ""),
                   limits=limits.parse(where, value["limits"]) if "limits" in value else None)


def all_of(config: dict) -> dict:
    found = config.get("commands", {})
    if not isinstance(found, dict):
        raise Problem("commands in config.json must be an object")
    return {name: parse(name, value) for name, value in found.items()}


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
    """This one. A test runner can also import what's in RUNNER, whichever Python it goes on with."""
    if command is None or not (command.name == "test" or command.limits):
        return {**os.environ}
    return {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(RUNNER), os.environ.get("PYTHONPATH"))))}


def start(arguments: list, top: Path, command: Command | None = None) -> int:
    if command and command.limits:
        return limits.run(arguments, top, command.limits, environment(command))
    code = subprocess.run(arguments, cwd=top, env=environment(command)).returncode
    return 128 - code if code < 0 else code     # ended by a signal: as a shell reports it


# Taking turns

class Turn:
    """One exclusive command's turn, for the whole machine.

    The lock is an open SQLite transaction. That works the same on Windows and Linux, and ends by itself if the process
    dies. It's held only while a command runs or is being checked. The file beside it says which worktree has the app
    that stays open afterwards; it counts only while the app itself says it's the same session.
    """

    def __init__(self, team: str, command: Command, top: Path):
        folder = settings.home() / "turns"
        self.command, self.top = command, top
        self.lock, self.note = folder / f"{team}-{command.name}.lock", folder / f"{team}-{command.name}.json"

    @contextlib.contextmanager
    def held(self):
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.lock, timeout=0, isolation_level=None)) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if "locked" not in str(error):
                    raise Problem(f"can't use the lock {self.lock}: {error}")
                raise Problem(f"'{self.command.name}' is busy: {self.holder() or 'another worktree'} is using it. "
                              "Wait for it, and don't stop it.")
            yield

    def holder(self) -> str:
        return settings.read_json(self.note).get("worktree", "")

    def session(self) -> str:
        """The open app's own name for its session, or nothing when it isn't open."""
        if not self.command.running:
            return ""
        out = subprocess.run(resolve(self.command.running, self.top), cwd=self.top, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
        if out.returncode == 1 and not out.stderr.strip():
            return ""
        raise Problem(f"can't tell whether '{self.command.name}' is still open: its 'running' check gave exit code "
                      f"{out.returncode}. {(out.stderr or out.stdout).strip()}")

    def owner(self, session: str) -> str:
        """The worktree that started this session, or nothing if rz-workflow didn't."""
        note = settings.read_json(self.note)
        return note.get("worktree", "") if note.get("session") == session else ""

    def write(self, session: str) -> None:
        settings.write_json(self.note, {"worktree": str(self.top), "session": session})

    def run(self, arguments: list) -> int:
        with self.held():
            session = self.session()
            if session:
                owner = self.owner(session)
                if owner == str(self.top):
                    raise Problem(f"'{self.command.name}' is already open from this worktree ({session})."
                                  + (" Close it first: rz-workflow stop" + self.suffix() if self.command.stop else ""))
                raise Problem(f"'{self.command.name}' is busy: "
                              + (f"{owner} has it open" if owner else "it's open, but rz-workflow didn't start it")
                              + f" ({session}). Wait for it, and don't stop it.")
            self.write("")
            try:
                return start(arguments, self.top, self.command)
            finally:
                session = self.session()
                if session:
                    self.write(session)
                else:
                    self.note.unlink(missing_ok=True)

    def suffix(self) -> str:
        return "" if self.command.name == "run" else f" {self.command.name}"

    def end(self) -> int:
        with self.held():
            session = self.session()
            if not session:
                print(f"'{self.command.name}' isn't open")
                return 0
            owner = self.owner(session)
            if owner != str(self.top):
                raise Problem(f"not stopped: {owner or 'something other than rz-workflow'} started '{self.command.name}' "
                              f"({session}). Only the worktree that started it stops it.")
            code = start(resolve(self.command.stop, self.top), self.top)
            if not self.session():
                self.note.unlink(missing_ok=True)
            return code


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


def main(name: str, repo_name: str | None, extra: list, start_folder: Path) -> int:
    repo, top = here(repo_name, start_folder)
    command = get(repo.config, name)
    if command.none:
        print(f"{name}: nothing to do. {command.none}")
        return 0
    arguments = resolve(command.arguments(), top) + extra
    return Turn(repo.team, command, top).run(arguments) if command.exclusive else start(arguments, top, command)


def stop(name: str, repo_name: str | None, start_folder: Path) -> int:
    repo, top = here(repo_name, start_folder)
    command = get(repo.config, name)
    if not command.stop:
        raise Problem(f"'{name}' has no 'stop' in config.json")
    return Turn(repo.team, command, top).end()


def show(repo_name: str | None, start_folder: Path) -> int:
    repo, _ = here(repo_name, start_folder)
    for name, command in all_of(repo.config).items():
        if command.none:
            what = f"nothing to do. {command.none}"
        else:
            what = " ".join(command.lists.get(platforms.NAME) or [f"(not for {platforms.NAME})"])
            what += " (one at a time)" if command.exclusive else ""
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
