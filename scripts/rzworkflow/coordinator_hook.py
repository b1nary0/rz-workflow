"""The plugin's own hooks (hooks/hooks.json): the session that runs /rz:coordinate becomes the Lane Coordinator.

A session can't rename itself or add to its own system prompt, but a hook can set its name and put text in its context.
- UserPromptSubmit: when the user types /rz:coordinate, name the session and give it the brief, or say why not.
- SessionStart, after a compaction, /clear or a resume: give the brief again. A compaction summarizes it away, and /clear
  drops it but keeps the name.
The session's name is all there is to remember, and Claude Code passes it in.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import Problem, coordinate, repos

LANE = coordinate.ROLES["lane"]
TYPED = re.compile(r"/(?:rz:)?coordinate(?:\s+(?P<arguments>.*))?", re.DOTALL)


def become(arguments: list[str], title: str | None, folder: Path) -> tuple[bool, str]:
    """(whether the session becomes the Lane Coordinator, what to tell it)."""
    name, roles = (arguments or [None])[0], arguments[1:]
    if name == "list" or (roles and "lane" not in roles):
        return False, f"This session keeps its own name: the {LANE} wasn't asked for."
    try:
        root = repos.find_root(folder)
        if name:
            repos.find(name, folder)
        if folder.resolve() != root.resolve():
            raise Problem(f"it has to start in the folder above the repositories, {root}, and this one started in "
                          f"{folder}")
        if title != LANE and LANE in coordinate.running():
            raise Problem(f"another session named {LANE} is already running")
    except Problem as problem:
        return False, f"This session did not become the {LANE}: {problem}."
    return True, f"This session is now named {LANE}. Its brief:\n\n{coordinate.brief('lane').read_text(encoding='utf-8')}"


def answer(data: dict) -> dict | None:
    """What the hook returns to Claude Code, or None when there's nothing to do."""
    event, title = data.get("hook_event_name"), data.get("session_title")
    output = {"hookEventName": event}
    if event == "UserPromptSubmit":
        typed = TYPED.fullmatch(data.get("prompt", "").strip())
        if not typed:
            return None
        # The folder the session started in. The input's cwd moves with each cd
        folder = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data["cwd"])
        becomes, text = become((typed["arguments"] or "").split(), title, folder)
        if becomes:
            output["sessionTitle"] = LANE
    elif event == "SessionStart" and title == LANE:
        text = f"This session is the {LANE}. Its brief:\n\n{coordinate.brief('lane').read_text(encoding='utf-8')}"
    else:
        return None
    return {"hookSpecificOutput": {**output, "additionalContext": text}}


def main() -> int:
    result = answer(json.loads(sys.stdin.buffer.read().decode("utf-8", "replace")))
    if result:
        print(json.dumps(result))
    return 0
