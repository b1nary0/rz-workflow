"""A lane's attention hook (lanes skill, "Attention highlights").

`lane start` copies this file into the lanes folder, so updating the plugin can't break a running lane. It stands alone.
The lane's Claude session runs it from its settings file:
    lane_hook.py <dir> <lane> start     # SessionStart: a new session is working (silent);
                                        # a resume or compaction keeps the recorded state
    lane_hook.py <dir> <lane> stop      # Stop: the lane finished its turn
    lane_hook.py <dir> <lane> notify    # Notification: only permission prompts count
and `rz-workflow lane done` runs it as the last landing step:
    lane_hook.py <dir> <lane> done      # landed, free for more work
It appends one line to <dir>/attention.log and records <dir>/state/<lane>.json, which the watch uses to colour the
lane's tab and to notice when the user has answered.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def last_text(data):
    text = data.get("last_assistant_message") or ""
    if text or not data.get("transcript_path"):
        return text
    try:
        lines = Path(data["transcript_path"]).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("type") == "assistant":
            for part in record.get("message", {}).get("content", []) or []:
                if isinstance(part, dict) and part.get("type") == "text" and part["text"].strip():
                    text = part["text"]
    return text


def branch(folder):
    """The branch checked out in folder; "" when detached or unknown."""
    try:
        return subprocess.run(["git", "-C", folder, "branch", "--show-current"],
                              capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def main():
    root, lane, event = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    state_file = root / "state" / f"{lane}.json"
    data = {}
    if event != "done":     # the hooks pass JSON on stdin; the done command doesn't
        try:
            data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        except ValueError:
            pass
    try:
        previous = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}

    # Landed: set by the done command, and kept until the lane starts another issue's branch (the small-items lane).
    # The branch is read at the first Stop after done, from the session's own folder.
    landed, landed_branch = previous.get("landed", False), previous.get("landed_branch")
    if event == "done":
        landed, landed_branch = True, None
    elif landed and event in ("start", "stop"):
        current = branch(data.get("cwd") or os.getcwd())
        if landed_branch is None:
            landed_branch = current
        if current not in (landed_branch, ""):
            landed, landed_branch = False, None     # on a new issue's branch: an ordinary lane again

    state_name, event_name, what = "attention", event, None
    if event == "done":
        state_name = "done"     # silent: the Stop that ends this turn reports it
    elif event == "start":      # silent
        if data.get("source", "startup") == "startup" or not previous:
            state_name = "working"      # a new session starts on its prompt: orange at once
        else:
            # A resume, a /clear or a compaction doesn't mean the lane is working: Claude Code also compacts idle
            # sessions, and a resumed one waits for the user. Keep what was recorded.
            state_name, event_name = previous.get("state", "working"), previous.get("event", event)
    elif event == "stop":
        text = " ".join(last_text(data).split())[-200:] or "(no text)"
        if landed:
            state_name, what = "done", "free: " + text      # landed: every Stop is free, not waiting
        else:
            what = "waiting for you: " + text
    else:
        message = data.get("message", "")
        kind = data.get("notification_type")
        if kind != "permission_prompt" and (kind or "permission" not in message.lower()):     # no type: go by the words
            return      # idle reminders repeat the stop event
        what = "needs permission: " + message

    transcript = data.get("transcript_path") or previous.get("transcript", "")
    # The tab: `lane run` names it in Windows Terminal, and Konsole names its own
    session = os.environ.get("LANE_TAB") or os.environ.get("KONSOLE_DBUS_SESSION") or previous.get("session", "")
    state = {"session": session,
             "transcript": transcript,
             "offset": os.path.getsize(transcript) if transcript and os.path.exists(transcript) else 0,
             "state": state_name, "event": event_name, "landed": landed, "landed_branch": landed_branch}
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state), encoding="utf-8")
    if what:
        with (root / "attention.log").open("a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%H:%M')} {lane} {what}\n")


if __name__ == "__main__":
    main()
