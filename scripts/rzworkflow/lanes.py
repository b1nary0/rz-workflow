"""Starting, running and cleaning up lanes: one issue, one worktree, one tab, one Claude session.

The lanes folder (--dir, in the coordinator's scratchpad) holds, for each lane:
  <lane>.md, settings-<lane>.json     its prompt and its session's settings (the attention hooks)
  state/<lane>.json                   what the hooks recorded
  progress/<lane>.json                its test run's progress, written by the repository's test runner
and attention.log, closed-reported and a copy of lane_hook.py, shared by all of them.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import PLUGIN_ROOT, Problem, coordinate, settings, terminals

SMALL = "small"
LANE_MD = Path(".claude", "workflow", "lane.md")
# The headings a repository's lane.md may have, and what the prompt says without one
SECTIONS = {
    "About": "",
    "Setting up the worktree": "Nothing to set up.",
    "Read first": "",
    "Review and plan": "",
    "Build": "",
    "Report": "",
    "Commit": "",
    "Before landing": "",
    "After landing": "",
    "Rules": "",
}


def git(folder: Path, *arguments: str) -> str:
    result = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise Problem(f"git {' '.join(arguments)}: {result.stderr.strip()}")
    return result.stdout.strip()


def worktree(repo, lane: str) -> Path:
    return repo.path.parent / f"{repo.name}-{lane}"


def title(repo, lane: str) -> str:
    return f"{repo.team}-{SMALL}" if lane == SMALL else lane


def issue(repo, text: str) -> str:
    text = text.upper()
    if not re.fullmatch(re.escape(repo.team.upper()) + r"-\d+", text):
        raise Problem(f"'{text}' isn't an issue of team {repo.team}")
    return text


def base_of(repo) -> str:
    branch = git(repo.path, "branch", "--show-current")
    if not branch:
        raise Problem(f"{repo.path} isn't on a branch, so lanes have no base to land on")
    return branch


# The prompt

def sections(repo) -> dict[str, str]:
    file = repo.path / LANE_MD
    if not file.is_file():
        raise Problem(f"{repo.name} has no {LANE_MD.as_posix()}, which its lanes need. `rz-workflow init` adds one")
    text = re.sub(r"<!--.*?-->", "", file.read_text(encoding="utf-8"), flags=re.S)
    found = dict(SECTIONS)
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        if heading.strip() not in SECTIONS:
            raise Problem(f"{file}: no section called '{heading.strip()}'. Sections: {', '.join(SECTIONS)}")
        found[heading.strip()] = body.strip() or SECTIONS[heading.strip()]
    return found


def prompt(repo, lane: str, issues: list[tuple[str, str]], base: str, others: str, depends: str, notes: str) -> str:
    template = PLUGIN_ROOT / "templates"
    text = (template / "lane-prompt.md").read_text(encoding="utf-8")
    for heading, body in sections(repo).items():
        slot = "{{" + heading.upper() + "}}"
        if not body:
            text = re.sub(r"^[ \t]*" + re.escape(slot) + r"\n", "", text, flags=re.M)
            continue
        # A section inside a numbered step keeps the step's indentation
        text = re.sub(r"^([ \t]*)" + re.escape(slot),
                      lambda m: "\n".join(m[1] + line if line else "" for line in body.splitlines()), text, flags=re.M)
    small = ""
    if lane == SMALL:
        small = (template / "small-lane.md").read_text(encoding="utf-8").strip().replace(
            "{{ORDER}}", ", ".join(name for name, _ in issues))
    rules = settings.home() / "rules.md"
    values = {
        "SMALL_LANE": small,
        "MY_RULES": rules.read_text(encoding="utf-8").strip() if rules.is_file() else "",
        "ISSUE": "; ".join(f"{name}, {about}" if about else name for name, about in issues),
        "OTHER_LANES": others or "None.", "DEPENDS": depends or "None.", "NOTES": notes,
        "LANE": lane, "BASE": base, "TEAM": repo.team, "REPO": repo.name,
        "MAIN": repo.path.as_posix(), "WORKTREE": worktree(repo, lane).as_posix(),
    }
    for name, value in values.items():
        text = text.replace("{{" + name + "}}", value)
    left = re.search(r"\{\{[A-Z ]+\}\}", text)
    if left:
        raise Problem(f"the lane prompt has an unknown placeholder, {left[0]} (from {LANE_MD.as_posix()}?)")
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def session_settings(folder: Path, lane: str) -> dict:
    def hook(event):
        # Claude Code runs hooks in a POSIX shell, on Windows too, so forward slashes
        command = [Path(sys.executable).as_posix(), (folder / "lane_hook.py").as_posix(), folder.as_posix(), lane, event]
        return [{"hooks": [{"type": "command", "command": shlex.join(command)}]}]
    return {"env": {"LANE_DIR": folder.as_posix(), "LANE_NAME": lane},
            "hooks": {"SessionStart": hook("start"), "Stop": hook("stop"), "Notification": hook("notify")}}


# The commands

def start(repo, folder: Path, names: list[str], small=False, about=(), others="", depends="", notes="",
          dry_run=False) -> int:
    names = [issue(repo, name) for name in names]
    if len(names) != 1 and not small:
        raise Problem("start one lane at a time, or give several issues with --small")
    if about and len(about) != len(names):
        raise Problem("give one --title for each issue, in the same order, or none")
    lane, base = SMALL if small else names[0], base_of(repo)
    text = prompt(repo, lane, list(zip(names, about or [""] * len(names))), base, others, depends, notes)
    if dry_run:
        print(text, end="")
        return 0
    if title(repo, lane) in coordinate.running():
        raise Problem(f"{title(repo, lane)} is already running")

    where = worktree(repo, lane)
    if where.exists():
        current = git(where, "branch", "--show-current")
        if current != names[0]:
            raise Problem(f"{where} already exists, on {current or 'no branch'}. Look at it before starting this lane")
        print(f"kept {where}, on {names[0]}")
    else:
        git(repo.path, "worktree", "add", "-q", "-b", names[0], str(where), base)
        print(f"created {where}, on {names[0]} from {base}")

    (folder / "state").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PLUGIN_ROOT / "scripts" / "lane_hook.py", folder / "lane_hook.py")
    settings.write_text(folder / f"{lane}.md", text)
    settings.write_json(folder / f"settings-{lane}.json", session_settings(folder, lane))
    forget_closed(folder, lane)

    # The tab runs `lane run`, not Claude itself: the prompt is too long to pass through every terminal
    command = [sys.executable, str(PLUGIN_ROOT / "scripts" / "workflow.py"), "lane", "run", lane,
               "--dir", str(folder), "--title", title(repo, lane)]
    by_hand = f"  cd {terminals.command_line([str(where)]).removeprefix('& ')}\n  {terminals.command_line(command)}"
    terminal = terminals.detect()
    if terminal is None:
        print(f"can't open tabs in this terminal. Open one and run:\n{by_hand}")
        return 1
    try:
        terminal.open(title(repo, lane), where, command, coordinate.clean_environment(), changes=True)
        if not coordinate.wait_for(title(repo, lane)):
            raise Problem("Claude isn't running yet. Look at its tab: it may be asking whether to trust the folder")
    except Problem as problem:
        print(f"failed {title(repo, lane)}: {problem}. To start it by hand:\n{by_hand}")
        return 1
    print(f"started {title(repo, lane)}, landing on {base}")
    return 0


def run(folder: Path, lane: str, name: str) -> int:
    """In the lane's tab: become its Claude session."""
    text = (folder / f"{lane}.md").read_text(encoding="utf-8")
    claude = coordinate.claude()
    dev = ["--plugin-dir", os.environ["RZ_WORKFLOW_DEV"]] if os.environ.get("RZ_WORKFLOW_DEV") else []
    command = [claude, *dev, "--name", name, "--settings", str(folder / f"settings-{lane}.json"), text]
    if os.name == "nt":
        from . import windows_tab
        with windows_tab.drawn(name) as tab:
            # Claude's own titles would replace the ones drawn here
            env = {**os.environ, "LANE_TAB": tab, "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1"} if tab else None
            return subprocess.call(command, env=env)
    os.execv(claude, command)


def done() -> int:
    """In the lane's session: it has landed, and is free for more work."""
    folder, lane = os.environ.get("LANE_DIR"), os.environ.get("LANE_NAME")
    if not folder or not lane:
        print("not in a lane that was started with the hooks: nothing to mark")
        return 0
    return subprocess.call([sys.executable, str(Path(folder, "lane_hook.py")), folder, lane, "done"])


def forget_closed(folder: Path, lane: str) -> None:
    file = folder / "closed-reported"
    if file.exists():
        left = [line for line in file.read_text(encoding="utf-8").splitlines() if line and line != lane]
        file.write_text("".join(f"{line}\n" for line in left), encoding="utf-8")


def clean(repo, folder: Path, lane: str) -> int:
    """Remove a finished lane. Git refuses to remove uncommitted or unlanded work, and nothing here forces it."""
    lane = SMALL if lane.lower() in (SMALL, title(repo, SMALL).lower()) else issue(repo, lane)
    if title(repo, lane) in coordinate.running():
        raise Problem(f"{title(repo, lane)}'s Claude session is still running. The user closes it first")
    where = worktree(repo, lane)
    if where.exists():
        branch = git(where, "branch", "--show-current")
        if branch and git(repo.path, "rev-list", "--count", f"{base_of(repo)}..{branch}") != "0":
            raise Problem(f"{branch} has commits that haven't landed on {base_of(repo)}. Nothing was removed; ask the user")
        git(repo.path, "worktree", "remove", str(where))
        print(f"removed {where}")
        if branch:
            git(repo.path, "branch", "-d", branch)
            print(f"deleted branch {branch}")
    for file in (folder / f"{lane}.md", folder / f"settings-{lane}.json", folder / "state" / f"{lane}.json",
                 folder / "progress" / f"{lane}.json"):
        file.unlink(missing_ok=True)
    forget_closed(folder, lane)
    return 0
