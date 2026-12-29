"""Starting the coordinators: Claude sessions in the root folder, each pointed at one repository.

Each gets its role's name, so other sessions can message it, its brief in the system prompt, so the role survives
compaction, and /rz:project-context as its first message. One that's already running is left alone.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import PLUGIN_ROOT, Problem, repos, terminals

ROLES = {"lane": "Lane Coordinator", "task": "Task Coordinator"}
START_SECONDS = 45
# What Claude Code sets for the commands it runs, besides CLAUDE*: no colours, no editor, no Git sign-in prompts
SET_BY_CLAUDE = {"AI_AGENT", "NO_COLOR", "GIT_EDITOR", "GIT_ASKPASS", "GIT_TERMINAL_PROMPT"}


def claude() -> str:
    path = shutil.which("claude")
    if not path:
        raise Problem("claude isn't on PATH")
    return path


def command(role: str, team: str) -> list[str]:
    brief = PLUGIN_ROOT / "skills" / "coordinate" / f"{role}-coordinator.md"
    # RZ_WORKFLOW_DEV: a checkout of this repository to use instead of the installed plugin
    dev = ["--plugin-dir", os.environ["RZ_WORKFLOW_DEV"]] if os.environ.get("RZ_WORKFLOW_DEV") else []
    return [claude(), *dev, "--name", ROLES[role], "--append-system-prompt-file", str(brief),
            f"/rz:project-context {team}"]


def running() -> set[str]:
    result = subprocess.run([claude(), "agents", "--json"], capture_output=True, text=True, encoding="utf-8",
                            stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        raise Problem(f"can't tell which coordinators are running: claude agents --json: {result.stderr.strip()}")
    return {session.get("name") for session in json.loads(result.stdout)}


def clean_environment() -> dict:
    """This environment without what the calling Claude session put in it, which a new tab could inherit: its identity,
    and the settings meant for its own commands.

    Variables the user set for themselves stay. On Windows those are the ones in the registry; elsewhere a new tab's
    shell reads the user's profile again.
    """
    own = set()
    if os.name == "nt":
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            with winreg.OpenKey(hive, key) as opened:
                own |= {winreg.EnumValue(opened, i)[0].upper() for i in range(winreg.QueryInfoKey(opened)[1])}
    drop = SET_BY_CLAUDE if os.environ.get("CLAUDECODE") else set()
    return {k: v for k, v in os.environ.items()
            if k.upper() in own or not (k.upper().startswith("CLAUDE") or k.upper() in drop)}


def wait_for(name: str) -> bool:
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        if name in running():
            return True
        time.sleep(1)
    return False


def open_roles(repo, root: Path, roles: list[str], dry_run: bool) -> bool:
    """Open each role that isn't running. True if all of them are running at the end."""
    terminal, up, good = terminals.detect(), running(), True
    for role in roles:
        name, line = ROLES[role], command(role, repo.team)
        by_hand = f"  cd {terminals.command_line([str(root)]).removeprefix('& ')}\n  {terminals.command_line(line)}"
        if name in up:
            print(f"already running: {name}")
        elif dry_run:
            print(f"would open {name} for {repo.team} ({terminal.name if terminal else 'by hand'}):\n{by_hand}")
        elif terminal is None:
            good = False
            print(f"can't open tabs in this terminal. For the {name}, open one and run:\n{by_hand}")
        else:
            try:
                terminal.open(name, root, line, clean_environment())
                if not wait_for(name):
                    raise Problem(f"not running after {START_SECONDS} s. Look at its tab first")
                print(f"started {name} for {repo.team}")
            except Problem as problem:
                good = False
                print(f"failed {name}: {problem}. To start it by hand:\n{by_hand}")
    return good


def here(repo, root: Path, dry_run: bool) -> int:
    """Open the Task Coordinator, and become the Lane Coordinator in this terminal."""
    if not dry_run:
        if os.environ.get("CLAUDECODE"):
            raise Problem("'here' starts Claude in this terminal, so run it from a shell, not from a Claude session")
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise Problem("'here' starts Claude in this terminal, so it has to be run in one")
    good = open_roles(repo, root, ["task"], dry_run)
    if ROLES["lane"] in running():
        print(f"already running: {ROLES['lane']}, so nothing starts here")
        return 0 if good else 1
    line = command("lane", repo.team)
    if dry_run:
        print(f"would run here, in {root}:\n  {terminals.command_line(line)}")
        return 0
    if not good:
        input(f"Press Enter to start the {ROLES['lane']} here. ")    # Claude's screen would hide the message
    if os.name == "nt":     # exec on Windows gives the prompt back while the program still runs
        return subprocess.call(line, cwd=root)
    os.chdir(root)
    os.execv(line[0], line)


def main(name: str, roles: list[str], start: Path, dry_run: bool) -> int:
    root = repos.find_root(start)
    if name == "list":
        for repo in repos.in_folder(root):
            print(f"{repo.team} ({repo.name}): {repo.path}")
        return 0
    repo = repos.find(name, start)
    if roles == ["here"]:
        return here(repo, root, dry_run)
    roles = list(dict.fromkeys(roles or ROLES))
    if any(role not in ROLES for role in roles):
        raise Problem(f"a role is {' or '.join(ROLES)}, or 'here' on its own")
    return 0 if open_roles(repo, root, roles, dry_run) else 1
