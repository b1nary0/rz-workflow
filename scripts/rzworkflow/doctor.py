"""What's set up on this machine and what isn't. It changes nothing."""
from __future__ import annotations

import re
import shutil

from . import PLUGIN_ROOT, Problem, commands, lanes, plugin_version, repos, settings, shell, statusline, terminals, version, version_tuple


STAGES = ("1. Build", "2. Tests", "3. Compare with base", "4. Real launch", "5. Mutation checks", "6. Other platforms",
          "7. Report")      # the headings the verify skill looks for in verify.md


def machine(start):
    for tool in ("git", "claude"):
        found = shutil.which(tool)
        yield bool(found), tool, found or "not on PATH"

    try:
        terminal = terminals.detect()
        yield True, "terminal", terminal.name if terminal else "no tabs here: commands are printed for you to run"
    except Problem as problem:
        yield False, "terminal", str(problem)

    root = settings.load().get("root")
    try:
        yield bool(root), "root", root or f"not set; {repos.find_root(start)} looks right: rz-workflow me set root <folder>"
    except Problem as problem:
        yield False, "root", str(problem)

    try:
        done = shell.installed()
        yield done or None, "claude --coordinate", "installed" if done else "optional: rz-workflow shell install"
    except Problem as problem:
        yield None, "claude --coordinate", str(problem)

    try:
        good, detail = statusline.state()
        yield good, "status line", detail
    except Problem as problem:
        yield False, "status line", str(problem)


def repository(repo, worktree=None):
    """worktree: where commands run from, if it isn't the main checkout"""
    need, have = repo.config.get("workflowVersion", "0"), plugin_version()
    enough = version_tuple(need) <= version_tuple(have)
    yield enough, "workflow version", f"{have}" + ("" if enough else f", but {repo.name} needs {need}: update the plugin")

    guide = repo.path / ".claude" / "workflow" / "SETUP.md"
    yield guide.is_file(), "SETUP.md", "its own steps are in it" if guide.is_file() else f"missing: {guide}"

    for name, needs, about in (("verify.md", STAGES, "a section for each stage"),
                               ("commit.md", (), "the commit's form and the version's rules")):
        file = guide.with_name(name)
        if not file.is_file():
            yield False, name, f"missing: {file}"
            continue
        found = re.findall(r"^## (.+?)\s*$", file.read_text(encoding="utf-8"), flags=re.M)
        missing = [heading for heading in needs if heading not in found]
        yield not missing, name, f"no section called {', '.join(missing)}" if missing else about

    if "lanes" in repo.config:
        try:
            lanes.sections(repo)
            yield True, "lane.md", "lanes can start"
        except Problem as problem:
            yield False, "lane.md", str(problem)

    yield from commands.checks(worktree or repo)
    yield from version_and_copies(worktree or repo)

    if repo.config["linear"].get("archiveSweep"):
        key, approved = settings.linear_key_file(), settings.load().get("approve-archive")
        yield key.is_file(), "Linear API key", str(key) if key.is_file() else f"no file at {key}"
        yield approved is not None, "archiving", {"yes": "approved", "no": "asks each time"}.get(
            approved, "not decided: rz-workflow me set approve-archive yes|no")

    for key, about in settings.local_keys(repo).items():
        try:
            yield True, key, settings.get_local(repo, key)
        except Problem as problem:
            yield False, key, f"{problem} ({about.get('about', '')})"


def version_and_copies(repo):
    copies = [(PLUGIN_ROOT / "templates" / "repo" / "test_progress.py", ".claude/workflow/test_progress.py", False)]
    try:
        found = version.load(repo.path)
        if found:
            yield True, "version", f"{version.to_string(found.read())}, in {found.file}"
            copy = repo.config["version"].get("copy")
            copies += [(PLUGIN_ROOT / "scripts" / "rzworkflow" / "version.py", copy, True)] if copy else []
    except (version.VersionError, OSError) as error:
        yield False, "version", str(error)
    for ours, name, needed in copies:
        theirs = repo.path / name
        if not theirs.is_file():
            if needed:
                yield False, name, f"missing: copy {ours}"
        elif theirs.read_text(encoding="utf-8") != ours.read_text(encoding="utf-8"):    # as text: line ends may differ
            yield False, name, f"differs from the plugin's. Copy {ours}, or update the plugin if the copy is newer"


def main(name, start) -> int:
    sections = [("This machine", machine(start))]
    try:
        repo = repos.find(name, start)
        sections.append((f"{repo.name} (Linear team {repo.team})", repository(repo, commands.here(name, start)[0])))
    except Problem as problem:
        if name:
            raise
        print(f"Checking the machine only: {problem}\n")
    missing = 0
    for title, checks in sections:
        print(title)
        for good, what, detail in checks:
            missing += good is False
            print(f"  {'ok  ' if good else 'note' if good is None else 'TODO'}  {what}: {detail}")
    print(f"\n{missing} to do." if missing else "\nAll set.")
    return 1 if missing else 0
