"""Which repository a session works on, for a status line to show.

`rz-workflow context set <repo>` keeps it in <Claude's config folder>/project-context/<session id>, as JSON: team,
folder and main (the main checkout's path). A status line gets the session's ID as session_id in its input. Nothing
else reads the file: /rz:project-context is what makes the session follow the repository.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import Problem, repos, settings

MAX_AGE_DAYS = 30


def folder() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "project-context"


def file() -> Path:
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        raise Problem("no session to set this for: run it with the Bash tool, in a Claude session")
    return folder() / session


def forget_old() -> None:
    """Remove the files of sessions that set theirs long ago."""
    oldest = time.time() - MAX_AGE_DAYS * 86400
    for old in folder().glob("*"):
        try:
            if old.is_file() and old.stat().st_mtime < oldest:
                old.unlink()
        except OSError:
            pass


def main(action: str, name: str | None, start: Path) -> int:
    if (action == "set") != (name is not None):
        raise Problem("usage: rz-workflow context set <repo> | show | clear")
    if action == "set":
        repo = repos.find(name, start)
        settings.write_json(file(), {"team": repo.team, "folder": repo.name, "main": str(repo.path)})
        forget_old()
        print(f"{repo.team} ({repo.name}): {repo.path}")
    elif action == "clear":
        file().unlink(missing_ok=True)
        print("no repository")
    else:
        now = settings.read_json(file())
        print(f"{now['team']} ({now['folder']}): {now['main']}" if now else "no repository")
    return 0
