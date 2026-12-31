"""What belongs to a person or a machine, never to a repository.

  me     ~/.config/rz-workflow/settings.json   this person's choices, for every repository
  local  <root>/<folder>.local.json             this machine's values for one repository, beside its main checkout.
                                                Its keys come from localSettings in that repository's config.json.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from . import Problem

TERMINALS = ("auto", "konsole", "windows-terminal", "print")
ME = {
    "root": "the folder that holds your repositories, where the coordinators run",
    "terminal": f"how tabs are opened: {', '.join(TERMINALS)} (default: auto)",
    "linear-key-file": "the file that holds your Linear API key (default: ~/.config/linear-api-key)",
    "approve-archive": "yes lets Claude archive closed Linear issues without asking each time (default: no)",
}


def home() -> Path:
    return Path(os.environ.get("RZ_WORKFLOW_HOME") or Path.home() / ".config" / "rz-workflow")


def claude_home() -> Path:
    """Claude Code's own folder for this person."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def patiently(action):
    """Windows refuses to replace or remove a file at the moment another process reads it, so those are tried again."""
    for _ in range(40):
        try:
            return action()
        except PermissionError:
            time.sleep(0.025)
    return action()


def read_json(path: Path) -> dict:
    try:
        return json.loads(patiently(lambda: path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise Problem(f"{path} isn't valid JSON: fix or remove it, then set the values again")


def write_text(path: Path, text: str) -> None:
    """Replace the file in one step. A link (dotfiles are often linked) stays a link."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    if path.exists():
        os.chmod(tmp, path.stat().st_mode)
    patiently(lambda: os.replace(tmp, path))


def write_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# me

def me_file() -> Path:
    return home() / "settings.json"


def load() -> dict:
    return read_json(me_file())


def set_me(key: str, value: str) -> str:
    if key not in ME:
        raise Problem(f"unknown setting '{key}'. Settings: {', '.join(ME)}")
    if key == "root":
        value = str(existing_folder(value))
    elif key == "terminal" and value not in TERMINALS:
        raise Problem(f"terminal is one of: {', '.join(TERMINALS)}")
    elif key == "approve-archive" and value not in ("yes", "no"):
        raise Problem("approve-archive is yes or no")
    elif key == "linear-key-file":
        path = Path(value).expanduser()
        if not path.is_file():
            raise Problem(f"no such file: {path}")
        value = str(path)
    write_json(me_file(), {**load(), key: value})
    return value


def linear_key_file() -> Path:
    return Path(load().get("linear-key-file") or Path.home() / ".config" / "linear-api-key")


def existing_folder(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise Problem(f"not a folder: {path}")
    return path


# local

def local_file(repo) -> Path:
    return repo.path.parent / f"{repo.name}.local.json"


def local_keys(repo) -> dict:
    return repo.config.get("localSettings", {})


def stored_name(repo, key: str) -> str:
    if key not in local_keys(repo):
        raise Problem(f"{repo.name} has no local setting '{key}'. It has: {', '.join(local_keys(repo)) or 'none'}")
    return key.replace("-", "_")


def get_local(repo, key: str) -> str:
    value = read_json(local_file(repo)).get(stored_name(repo, key))
    how = f"Ask the user for it, then run: rz-workflow local set {key} <value> --repo {repo.name}"
    if not value:
        raise Problem(f"{key} isn't set for {repo.name}. {how}")
    if local_keys(repo)[key].get("type") in ("folder", "repository") and not Path(value).is_dir():
        raise Problem(f"{key} is {value}, which no longer exists. {how}")
    return value


def set_local(repo, key: str, value: str) -> str:
    from .repos import common_dir
    name = stored_name(repo, key)
    kind = local_keys(repo)[key].get("type", "text")
    if kind in ("folder", "repository"):
        value = str(existing_folder(value))
    if kind == "repository":
        theirs = common_dir(Path(value))
        if theirs is None:
            raise Problem(f"not a git repository: {value}")
        if theirs == common_dir(repo.path):
            raise Problem(f"{value} is {repo.name} itself: {key} must be another repository")
    file = local_file(repo)
    write_json(file, {**read_json(file), name: value})
    return value
