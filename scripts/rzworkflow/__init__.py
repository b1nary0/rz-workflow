"""The shared workflow's scripts. workflow.py, one folder up, is the way in."""
import json
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


class Problem(Exception):
    """Something the user has to fix. Its message says what, and how."""


def plugin_version() -> str:
    return json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def version_tuple(text: str) -> tuple:
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        raise Problem(f"'{text}' isn't a version like 0.1.0")
