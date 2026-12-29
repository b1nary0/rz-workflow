"""Starting the coordinators: Claude sessions in the root folder, each pointed at one repository.

Each gets its role's name, so other sessions can message it, its brief in the system prompt, so the role survives
compaction, and /rz:project-context as its first message. One that's already running is left alone.

Usually only the Task Coordinator opens this way: the session that runs /rz:coordinate becomes the Lane Coordinator
itself (coordinator_hook.py).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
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


def brief(role: str) -> Path:
    return PLUGIN_ROOT / "skills" / "coordinate" / f"{role}-coordinator.md"


def command(role: str, team: str) -> list[str]:
    # RZ_WORKFLOW_DEV: a checkout of this repository to use instead of the installed plugin
    dev = ["--plugin-dir", os.environ["RZ_WORKFLOW_DEV"]] if os.environ.get("RZ_WORKFLOW_DEV") else []
    return [claude(), *dev, "--name", ROLES[role], "--append-system-prompt-file", str(brief(role)),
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


def main(name: str, roles: list[str], start: Path, dry_run: bool) -> int:
    root = repos.find_root(start)
    if name == "list":
        for repo in repos.in_folder(root):
            print(f"{repo.team} ({repo.name}): {repo.path}")
        return 0
    repo = repos.find(name, start)
    roles = list(dict.fromkeys(roles or ["task"]))
    if any(role not in ROLES for role in roles):
        raise Problem(f"a role is {' or '.join(ROLES)}")
    return 0 if open_roles(repo, root, roles, dry_run) else 1
