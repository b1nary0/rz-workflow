"""Finding the repositories that use the workflow, and reading each one's .claude/workflow/config.json.

No path is ever written down: a repository is found from the folder you're in, or beside its neighbours in the root
(the folder that holds them all, where the coordinators run).
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import Problem, settings

CONFIG = Path(".claude", "workflow", "config.json")


@dataclass
class Repo:
    path: Path      # the main checkout
    config: dict

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def team(self) -> str:
        return self.config["linear"]["team"]


def common_dir(path: Path) -> Path | None:
    """The shared .git folder: the same for a main checkout and its worktrees."""
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True).stdout.strip()
    return Path(out).resolve() if out else None


def main_checkout(start: Path) -> Path | None:
    git = common_dir(start)
    return git.parent if git and git.name == ".git" else None


def load(path: Path) -> Repo:
    file = path / CONFIG
    try:
        config = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Problem(f"{path} isn't set up for the workflow: it has no {CONFIG.as_posix()}. "
                      "`rze-workflow init` adds starter files.")
    except ValueError as error:
        raise Problem(f"{file} isn't valid JSON: {error}")
    if not isinstance(config, dict) or not isinstance(config.get("linear"), dict) or not config["linear"].get("team"):
        raise Problem(f"{file} has no linear.team")
    return Repo(path, config)


def in_folder(root: Path) -> list[Repo]:
    # A worktree's .git is a file, so lanes beside the main checkouts aren't counted
    return [load(d) for d in sorted(root.iterdir()) if (d / ".git").is_dir() and (d / CONFIG).is_file()]


def find_root(start: Path) -> Path:
    main = main_checkout(start)
    if main and in_folder(main.parent):     # also from a neighbour that doesn't use the workflow
        return main.parent
    if in_folder(start):
        return start
    saved = settings.load().get("root")
    if saved:
        if not Path(saved).is_dir():
            raise Problem(f"the root folder {saved} is gone. Set it again: rze-workflow me set root <folder>")
        return Path(saved)
    raise Problem("can't tell where your repositories are. Run this from one of them or the folder above them, or "
                  "set it: rze-workflow me set root <folder>")


def find(name: str | None, start: Path) -> Repo:
    """The repository called name (its folder or Linear team, in any case), or the one start is in."""
    if name is None:
        main = main_checkout(start)
        if main is None:
            raise Problem("not in a repository. Name one with --repo.")
        return load(main)
    repos = in_folder(find_root(start))
    found = [r for r in repos if name.lower() in (r.name.lower(), r.team.lower())]
    if len(found) != 1:
        names = ", ".join(f"{r.team} ({r.name})" for r in repos) or "none"
        raise Problem(f"no single repository matches '{name}'. Available: {names}")
    return found[0]
