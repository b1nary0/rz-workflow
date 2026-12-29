"""claude --coordinate <repo>: finds the installed rz plugin and runs its coordinator launcher.

`rz-workflow shell install` copies this to ~/.config/rz-workflow. Don't edit that copy: installing replaces it.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def plugin_root():
    if os.environ.get("RZ_WORKFLOW_DEV"):
        return Path(os.environ["RZ_WORKFLOW_DEV"])
    claude = shutil.which("claude")
    if not claude:
        sys.exit("claude isn't on PATH")
    result = subprocess.run([claude, "plugin", "list", "--json"], capture_output=True, text=True, encoding="utf-8",
                            stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        sys.exit(f"claude plugin list failed: {result.stderr.strip()}")
    for plugin in json.loads(result.stdout):
        if plugin["id"].startswith("rz@") and plugin.get("enabled") and plugin.get("installPath"):
            return Path(plugin["installPath"])
    sys.exit("The rz plugin isn't installed for every folder. Run:\n"
             "  claude plugin install rz --marketplace b1nary0/rz-workflow")


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: claude --coordinate <repo>   (list shows the repositories)")
    name = sys.argv[1]
    arguments = [name] if name == "list" else [name, "here"]
    return subprocess.call([sys.executable, str(plugin_root() / "scripts" / "workflow.py"), "coordinate", *arguments])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
