"""`rz-workflow lane land --base <branch>`: puts this worktree's commits on the base, the branch the main checkout is on.

Everything that can go wrong comes before the base moves, and the base moves in one step that git does whole or not at
all: a fast-forward. It never pushes, never forces, and never commits in the main checkout.

  1. look: the main checkout is on the base, the worktree is clean, there's something to land, and none of it overlaps
     the user's uncommitted files in the main checkout
  2. rebase onto the base. A conflict undoes the rebase, so the branch is as it was
  3. the checks: "landing": {"checks": [...]} in config.json names the commands to run, in order. Without it, build and
     test, where the repository has them
  4. the version: version.py's sync, if config.json has a "version". A repository with a `version` command of its own
     gets that instead, with --base <branch>: it may change the last commit. Either way the build runs again if it did
  5. fast-forward the base

One landing at a time in each repository, so a base can't move under a landing that's running its checks.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import Problem, commands, repos, settings, version
from .lanes import base_of, git

DEFAULT_CHECKS = ("build", "test")


def lines(folder: Path, *arguments: str) -> list[str]:
    """A git command that ends its items with NUL, so no file name is quoted."""
    out = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise Problem(f"git {' '.join(arguments)}: {out.stderr.strip()}")
    return [item for item in out.stdout.split("\0") if item]


def uncommitted(folder: Path) -> list[str]:
    """Changed and untracked files. A rename counts with both its names."""
    found, items = [], iter(lines(folder, "status", "--porcelain", "-z", "--untracked-files=all"))
    for item in items:
        found.append(item[3:])
        if "R" in item[:2] or "C" in item[:2]:
            found.append(next(items))
    return found


def some(names: list[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


class Landing:
    def __init__(self, start: Path, base: str):
        self.repo, self.top = commands.here(None, start)
        self.main, self.base = repos.main_checkout(self.top), base
        self.named = commands.all_of(self.repo.config)

    def checks(self) -> list[str]:
        value = self.repo.config.get("landing", {})
        if not isinstance(value, dict) or set(value) - {"checks"} or not isinstance(value.get("checks", []), list):
            raise Problem("'landing' in config.json is an object with 'checks', a list of command names")
        names = value.get("checks", [name for name in DEFAULT_CHECKS if name in self.named])
        for name in names:
            if name not in self.named:
                raise Problem(f"'landing' in config.json names '{name}', which isn't one of the repository's commands")
        return names

    def version(self) -> version.Version | None:
        try:
            return None if "version" in self.named else version.load(self.top)
        except version.VersionError as error:
            raise Problem(str(error))

    def look(self) -> list[str]:
        """The commits to land, oldest first. Raises Problem if they can't land as things are. Changes nothing."""
        if self.top == self.main:
            raise Problem("this is the main checkout. What's committed here is on its branch already: only a worktree's "
                          "branch lands")
        self.branch = git(self.top, "branch", "--show-current")
        if not self.branch:
            raise Problem(f"{self.top} isn't on a branch. Is a rebase or merge unfinished? Finish or abort it first")
        self.still_on_base()
        left = uncommitted(self.top)
        if left:
            raise Problem(f"uncommitted files here: {some(left)}. Commit them if they belong to the change, or move "
                          "them away: the checks have to run on exactly what lands")
        commits = git(self.top, "log", "--reverse", "--format=%h %s", f"{self.base}..HEAD").splitlines()
        if not commits:
            raise Problem(f"nothing to land: {self.branch} has no commits that {self.base} doesn't have")
        changed = lines(self.top, "diff", "--name-only", "--no-renames", "-z", f"{self.base}...HEAD")
        overlap = sorted(set(changed) & set(uncommitted(self.main)))
        if overlap:
            raise Problem(f"the main checkout has uncommitted changes to files this lands: {some(overlap)}. They're the "
                          "user's: ask, and don't touch them")
        self.checks()
        return commits

    def still_on_base(self) -> None:
        now = base_of(repos.Repo(self.main, self.repo.config))
        if now != self.base:
            raise Problem(f"the main checkout is on {now}, not on {self.base}. Ask the user where this should land")

    def pending(self) -> str:
        """What the version would become."""
        found = self.version()
        if found is None:
            return "set by the repository's own 'version' command" if "version" in self.named else "none here"
        try:
            now = found.read()
            _, target, bumps = found.pending(found.unpushed(self.base))
        except (version.VersionError, OSError) as error:
            raise Problem(f"the version: {error}")
        if target is None or target <= now:
            return f"stays {version.to_string(now)}"
        return f"{version.to_string(now)} -> {version.to_string(target)} ({version.largest(bumps)})"

    def plan(self) -> int:
        commits, behind = self.look(), git(self.top, "rev-list", "--count", f"HEAD..{self.base}")
        print(f"would land on {self.base}, in {self.main}:")
        for commit in commits:
            print(f"  {commit}")
        print("rebase: " + (f"yes, {self.base} has {behind} new commit(s)" if behind != "0" else "not needed"))
        print(f"checks: {', '.join(self.checks()) or 'none'}")
        print(f"version: {self.pending()}")
        return 0

    def rebase(self) -> None:
        before = git(self.top, "rev-parse", "HEAD")
        result = subprocess.run(["git", "-C", str(self.top), "rebase", self.base], capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        if result.returncode == 0:
            return
        conflicts = lines(self.top, "diff", "--name-only", "--diff-filter=U", "-z")
        if not git(self.top, "branch", "--show-current"):       # stopped halfway
            git(self.top, "rebase", "--abort")
        same = git(self.top, "rev-parse", "HEAD") == before
        raise Problem(f"nothing landed: the rebase onto {self.base} "
                      + (f"conflicts in {some(conflicts)}. " if conflicts else f"failed: {result.stderr.strip()}. ")
                      + (f"It's undone: {self.branch} is as it was. " if same else f"{self.branch} was {before}. ")
                      + f"Run `git rebase {self.base}` yourself, resolve it, and land again")

    def run(self, name: str) -> None:
        print(f"== {name}", flush=True)
        code = commands.main(name, None, [], self.top)
        if code:
            raise Problem(f"nothing landed: '{name}' failed with exit code {code}. {self.branch} is rebased onto "
                          f"{self.base}. Fix it, amend the commit, and land again")

    def set_version(self) -> None:
        before = git(self.top, "rev-parse", "HEAD")
        if "version" in self.named:
            print("== version", flush=True)
            code = commands.main("version", None, ["--base", self.base], self.top)
            if code:
                raise Problem(f"nothing landed: 'version' failed with exit code {code}")
        else:
            found = self.version()
            if found is None:
                return
            for note in found.notes():
                print(f"note: {note}")
            try:
                print(f"== version: {found.sync(self.base, amend=True)}", flush=True)
            except (version.VersionError, OSError) as error:
                raise Problem(f"nothing landed: the version: {error}")
        if git(self.top, "rev-parse", "HEAD") != before and "build" in self.checks():
            self.run("build")

    def land(self) -> int:
        turn = commands.Turn(self.repo.team, commands.Command("land"), self.top)
        with turn.held():
            turn.write("")
            try:
                self.look()
                self.pending()      # a version that can't be set stops it now, not after the checks
                self.rebase()
                for name in self.checks():
                    self.run(name)
                self.set_version()
                left = uncommitted(self.top)
                if left:
                    raise Problem(f"nothing landed: the checks left changed files: {some(left)}. Commit them if they "
                                  "belong to the change, or restore them, and land again")
                self.fast_forward()
            finally:
                turn.note.unlink(missing_ok=True)
        return 0

    def fast_forward(self) -> None:
        self.still_on_base()
        before = git(self.main, "rev-parse", "HEAD")
        try:
            git(self.main, "merge", "-q", "--ff-only", self.branch)
        except Problem as problem:
            moved = subprocess.run(["git", "-C", str(self.top), "merge-base", "--is-ancestor", before, "HEAD"]).returncode
            raise Problem("nothing landed: " + (f"{self.base} moved during the checks. Land again" if moved else
                                                f"git refused the fast-forward, so ask the user. {problem}"))
        print(f"== landed on {self.base}, not pushed:")
        for commit in git(self.main, "log", "--reverse", "--format=%h %s", f"{before}..HEAD").splitlines():
            print(f"  {commit}")


def main(start: Path, base: str | None, dry_run: bool) -> int:
    if not base:
        raise Problem("say which branch this lands on: --base <branch>, the one the main checkout was on when the work "
                      "started")
    landing = Landing(start, base)
    return landing.plan() if dry_run else landing.land()
