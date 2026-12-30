"""Landing a worktree's commits (landing.py), and the version step (version.py), for real in scratch repositories."""
import io
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from unittest import mock

from tests.test_workflow import ROOT, Case, git
from rzworkflow import Problem, commands, doctor, repos, version

VERSION = {"file": "app.py", "pattern": r'^version = "(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)"$'}
# Notes each run, and fails or moves the base when a file beside the repositories says so
CHECK = """import subprocess, sys
from pathlib import Path
top = Path(__file__).resolve().parents[1]
root = top.parent
with open(root / "ran", "a") as log: log.write(sys.argv[1] + "\\n")
if (root / ("fail-" + sys.argv[1])).exists(): sys.exit(4)
if (root / "move").exists():
    (root / "move").unlink()
    subprocess.run(["git", "-C", str(root / "One"), "commit", "-q", "--allow-empty", "-m", "moved"], check=True)
if (root / "leave").exists(): (top / "left.txt").write_text("x")
"""


def out(folder, *arguments):
    return subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True, text=True).stdout.strip()


class Landings(Case):
    config = {"version": VERSION}
    more = {}

    def setUp(self):
        super().setUp()
        self.patch(mock.patch.dict(os.environ, {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                                                for what, value in (("NAME", "t"), ("EMAIL", "t@example.com"))}))
        named = {name: ["tools/check.py", name] for name in ("build", "test")}
        self.main = self.repo("One", "AAA", commands={**named, **self.more}, **self.config)
        (self.main / "tools").mkdir()
        (self.main / "tools" / "check.py").write_text(CHECK)
        (self.main / "app.py").write_text('version = "1.2.3"\nname = "one"\n')
        self.save(self.main, "app")
        remote = self.tmp / "remote.git"
        git("init", "-q", "--bare", "-b", "main", str(remote))
        git("-C", str(self.main), "remote", "add", "origin", str(remote))
        git("-C", str(self.main), "push", "-q", "-u", "origin", "main")
        self.pushed = out(self.main, "rev-parse", "main")
        self.lane = self.worktree("AAA-1")

    def worktree(self, name):
        lane = self.root / f"One-{name}"
        git("-C", str(self.main), "worktree", "add", "-q", "-b", name, str(lane))
        return lane

    def save(self, folder, message, **files):
        for name, text in files.items():
            (folder / f"{name}.txt").write_text(text)
        git("-C", str(folder), "add", ".")
        git("-C", str(folder), "commit", "-q", "-m", message)

    def land(self, *arguments, lane=None):
        return self.run_command("lane", "land", "--base", "main", *arguments, cwd=lane or self.lane)

    def refused(self, error, lane=None):
        """It says why, and neither the base nor what's pushed has moved."""
        before = out(self.main, "rev-parse", "main")
        with self.assertRaisesRegex(Problem, error):
            self.land(lane=lane)
        self.assertEqual(out(self.main, "rev-parse", "main"), before)

    def ran(self):
        file = self.root / "ran"
        return file.read_text().split() if file.exists() else []

    def version(self, folder=None):
        return version.to_string(version.load(folder or self.main).read())


class Landing(Landings):
    def test_it_lands_after_the_checks_and_pushes_nothing(self):
        self.save(self.lane, "one", a="a")
        code, text = self.land()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.ran(), ["build", "test"])
        self.assertEqual(out(self.main, "rev-parse", "main"), out(self.lane, "rev-parse", "HEAD"))
        self.assertTrue((self.main / "a.txt").exists())
        self.assertEqual(out(self.main, "rev-parse", "origin/main"), self.pushed)
        self.assertIn("landed on main, not pushed", text)

    def test_it_rebases_onto_a_base_that_moved_before(self):
        self.save(self.lane, "one", a="a")
        self.save(self.main, "other", b="b")
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(out(self.main, "log", "--format=%s", "-2").split("\n"), ["one", "other"])

    def test_a_conflict_leaves_the_branch_as_it_was(self):
        self.save(self.lane, "one", a="mine")
        self.save(self.main, "other", a="theirs")
        before = out(self.lane, "rev-parse", "HEAD")
        self.refused(r"conflicts in a\.txt\. It's undone")
        self.assertEqual(out(self.lane, "rev-parse", "HEAD"), before)
        self.assertEqual(out(self.lane, "branch", "--show-current"), "AAA-1")
        self.assertEqual(self.ran(), [])

    def test_a_failed_check_lands_nothing(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        (self.root / "fail-build").touch()
        self.refused("'build' failed with exit code 4")
        self.assertEqual(self.ran(), ["build"])         # and the tests don't start
        self.assertEqual(self.version(self.lane), "1.2.3")
        (self.root / "fail-build").unlink()
        self.assertEqual(self.land()[0], 0)

    def test_a_base_that_moves_during_the_checks(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        (self.root / "move").touch()
        with self.assertRaisesRegex(Problem, "main moved during the checks. Land again"):
            self.land()
        self.assertEqual(out(self.main, "log", "-1", "--format=%s"), "moved")
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(out(self.main, "log", "-1", "--format=%s"), "one")
        self.assertEqual(self.version(), "1.2.4")       # once, not twice

    def test_the_users_uncommitted_files(self):
        self.save(self.lane, "one", a="a")
        (self.main / "app.py").write_text("the user's\n")
        (self.main / "untracked.txt").write_text("the user's\n")
        self.assertEqual(self.land()[0], 0)             # no overlap: they stay as they are
        self.assertEqual((self.main / "app.py").read_text(), "the user's\n")
        self.save(self.lane, "two", untracked="mine")
        self.refused(r"uncommitted changes to files this lands: untracked\.txt")
        self.assertEqual((self.main / "untracked.txt").read_text(), "the user's\n")
        self.assertEqual(self.ran(), ["build", "test"])     # it stopped before the checks

    def test_a_file_the_user_renamed(self):
        self.save(self.main, "more", old="1\n2\n3\n")
        lane = self.worktree("AAA-2")
        self.save(lane, "two", old="1\n2\n4\n")
        git("-C", str(self.main), "mv", "old.txt", "new.txt")
        self.refused(r"files this lands: old\.txt", lane)

    def test_what_cant_land(self):
        self.refused("nothing to land")
        (self.lane / "forgotten.txt").touch()
        self.refused(r"uncommitted files here: forgotten\.txt")
        (self.lane / "forgotten.txt").unlink()
        self.save(self.lane, "one", a="a")
        self.refused("this is the main checkout", self.main)
        git("-C", str(self.main), "switch", "-q", "-c", "other")
        self.refused("the main checkout is on other, not on main")
        git("-C", str(self.lane), "switch", "-q", "--detach")
        self.refused("isn't on a branch")
        with self.assertRaisesRegex(Problem, "--base"):
            self.run_command("lane", "land", cwd=self.lane)

    def test_files_the_checks_leave_behind(self):
        self.save(self.lane, "one", a="a")
        (self.root / "leave").touch()
        self.refused(r"the checks left changed files: left\.txt")

    def test_one_landing_at_a_time(self):
        self.save(self.lane, "one", a="a")
        turn = commands.Turn("AAA", commands.Command("land"), self.root / "One-AAA-9")
        with turn.held():
            turn.write("")
            self.refused("'land' is busy: .*One-AAA-9 is using it")
        self.assertEqual(self.land()[0], 0)
        self.assertFalse(turn.note.exists())

    def test_a_dry_run_changes_nothing(self):
        self.save(self.lane, "one\n\nBump: minor", a="a")
        self.save(self.main, "other", b="b")
        before = [out(folder, "rev-parse", "HEAD") for folder in (self.main, self.lane)]
        code, text = self.land("--dry-run")
        self.assertEqual(code, 0)
        for part in (" one\n", "main has 1 new commit(s)", "checks: build, test", "version: 1.2.3 -> 1.3.0 (minor)"):
            self.assertIn(part, text)
        self.assertEqual([out(folder, "rev-parse", "HEAD") for folder in (self.main, self.lane)], before)
        self.assertEqual(self.ran(), [])


class LandingVersion(Landings):
    def test_the_version_goes_into_the_commit_and_the_build_runs_again(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(self.version(), "1.2.4")
        self.assertEqual(out(self.main, "log", "--format=%s", f"{self.pushed}..main"), "one")
        self.assertEqual(self.ran(), ["build", "test", "build"])

    def test_it_changes_once_for_each_push(self):
        for name, bump, expected in (("AAA-2", "patch", "1.2.4"), ("AAA-3", "patch", "1.2.4"), ("AAA-4", "minor", "1.3.0"),
                                     ("AAA-5", "patch", "1.3.0")):
            lane = self.worktree(name)
            self.save(lane, f"{name}\n\nBump: {bump}", **{name[-1]: name})
            self.assertEqual(self.land(lane=lane)[0], 0)
            self.assertEqual(self.version(), expected)
        git("-C", str(self.main), "push", "-q")
        lane = self.worktree("AAA-6")
        self.save(lane, "six\n\nBump: patch", six="6")
        self.assertEqual(self.land(lane=lane)[0], 0)
        self.assertEqual(self.version(), "1.3.1")

    def test_a_bundle_bumps_once_by_its_largest(self):
        for name, bump in (("a", "patch"), ("b", "minor"), ("c", "patch")):
            self.save(self.lane, f"{name}\n\nBump: {bump}", **{name: name})
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(self.version(), "1.3.0")
        self.assertEqual(out(self.main, "log", "--format=%s", "--reverse", f"{self.pushed}..main").split("\n"), ["a", "b", "c"])

    def test_a_dry_run_counts_what_the_base_has_waiting(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        self.save(self.main, "other\n\nBump: minor", b="b")
        self.assertIn("version: 1.2.3 -> 1.3.0 (minor)", self.land("--dry-run")[1])

    def test_a_mistake_stops_it_before_the_checks(self):
        self.save(self.lane, "one\n\nBump: big", a="a")
        self.refused("'Bump: big' isn't minor, patch or none")
        self.assertEqual(self.ran(), [])

    def test_a_base_that_was_never_pushed(self):
        git("-C", str(self.main), "branch", "--unset-upstream")
        self.save(self.lane, "one\n\nBump: patch", a="a")
        self.refused("main has no upstream")


class OwnVersionCommand(Landings):
    more = {"version": [sys.executable.replace("\\", "/"), "-c",
                        "import subprocess, sys; from pathlib import Path; Path('own.txt').write_text(' '.join(sys.argv[1:]));"
                        "subprocess.run('git add own.txt', shell=True); subprocess.run('git commit -q --amend --no-edit', shell=True)"]}

    def test_it_replaces_the_shared_step(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        with mock.patch.object(commands, "resolve", lambda arguments, top: arguments if arguments[1:2] == ["-c"] else
                               [sys.executable, str(top / arguments[0]), *arguments[1:]]):
            self.assertEqual(self.land()[0], 0)
        self.assertEqual((self.main / "own.txt").read_text(), "--base main")
        self.assertEqual(self.version(), "1.2.3")
        self.assertEqual(self.ran(), ["build", "test", "build"])

    def test_a_dry_run_says_so(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        self.assertIn("version: set by the repository's own 'version' command", self.land("--dry-run")[1])


class NoVersion(Landings):
    config = {"landing": {"checks": ["test"]}}

    def test_a_repository_without_one_and_its_own_checks(self):
        self.save(self.lane, "one\n\nBump: patch", a="a")
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(self.ran(), ["test"])


class Version(Landings):
    def test_the_pattern_has_to_match_once(self):
        for text in ("", 'version = "1.2.3"\nversion = "1.2.3"\n'):
            with self.assertRaisesRegex(version.VersionError, "times, not once"):
                version.load(self.main).parse(text)

    def test_three_lines(self):
        found = version.Version(self.main, {"file": "x", "pattern":
                                            r"a = (?P<major>\d+);\s+b = (?P<minor>\d+);\s+c = (?P<patch>\d+);"})
        text = "a = 0;\r\n\tb = 10;\r\n\tc = 7;\r\n"
        self.assertEqual(found.parse(text), (0, 10, 7))
        self.assertEqual(found.with_numbers(text, (1, 0, 11)), "a = 1;\r\n\tb = 0;\r\n\tc = 11;\r\n")

    def test_windows_line_ends_stay_as_they_are(self):
        self.save(self.main, "x\n\nBump: patch", a="a")
        (self.main / "app.py").write_bytes(b'version = "1.2.3"\r\nname = "one"\r\nlast\n')
        self.save(self.main, "line ends")
        self.assertIn("1.2.3 -> 1.2.4", version.load(self.main).sync())
        self.assertEqual((self.main / "app.py").read_bytes(), b'version = "1.2.4"\r\nname = "one"\r\nlast\n')

    def test_a_mistake_in_config_json(self):
        for config, error in (([], "object"), ({"file": "x"}, "needs"), ({**VERSION, "colour": "x"}, "object"),
                              ({"file": "x", "pattern": "("}, "regular"), ({"file": "x", "pattern": "x"}, "groups")):
            with self.assertRaisesRegex(version.VersionError, error):
                version.Version(self.main, config)

    def copy(self, *arguments, stdin="", cwd=None):
        (self.main / "tools" / "version.py").write_bytes((ROOT / "scripts" / "rzworkflow" / "version.py").read_bytes())
        return subprocess.run([sys.executable, str(self.main / "tools" / "version.py"), *arguments], input=stdin,
                              cwd=cwd or self.tmp, capture_output=True, text=True)

    def test_a_copy_runs_by_itself_from_any_folder(self):
        self.assertEqual(self.copy("read").stdout, "1.2.3\n")

    def test_a_push_below_the_pending_version_is_refused(self):
        self.save(self.main, "by hand\n\nBump: patch", a="a")
        tip = out(self.main, "rev-parse", "main")
        line = f"refs/heads/main {tip} refs/heads/main {self.pushed}\n"
        result = self.copy("check", "origin", "url", stdin=line)
        self.assertEqual(result.returncode, 1)
        self.assertIn("main needs version 1.2.4 (1.2.3 + patch), but carries 1.2.3", result.stderr)
        self.assertIn("Run 'python3 tools/version.py sync'", result.stderr)
        self.assertEqual(self.copy("sync").returncode, 0)
        line = line.replace(tip, out(self.main, "rev-parse", "main"))
        self.assertEqual(self.copy("check", "origin", "url", stdin=line).returncode, 0)

    def test_merge_keeps_the_higher_version_and_both_changes(self):
        files = []
        for name, text in (("base", '1.2.3"\nname = "one"\n\n\n\nend\n'), ("ours", '1.2.4"\nname = "one"\n\n\n\nEND\n'),
                           ("theirs", '1.3.0"\nname = "two"\n\n\n\nend\n')):
            files.append(self.tmp / name)
            files[-1].write_text(f'version = "{text}')
        self.assertEqual(self.copy("merge", *map(str, files)).returncode, 0)
        self.assertEqual(files[1].read_text(), 'version = "1.3.0"\nname = "two"\n\n\n\nEND\n')

    def test_sync_leaves_a_higher_version_and_a_pushed_commit(self):
        self.save(self.main, "x\n\nBump: patch", a="a")
        (self.main / "app.py").write_text('version = "2.0.0"\n')
        self.save(self.main, "milestone")
        self.assertIn("stays 2.0.0 (above", version.load(self.main).sync(amend=True))

    def test_sync_never_amends_a_pushed_commit(self):
        self.save(self.main, "x\n\nBump: patch", a="a")
        git("-C", str(self.main), "push", "-q", "origin", "main:elsewhere")
        with self.assertRaisesRegex(version.VersionError, "already on a remote"):
            version.load(self.main).sync(amend=True)
        self.assertEqual(self.version(), "1.2.3")

    def test_the_command(self):
        code, text = self.run_command("version", "read", cwd=self.lane)
        self.assertEqual((code, text), (0, "1.2.3\n"))
        with redirect_stderr(io.StringIO()) as error:
            self.assertEqual(self.run_command("version", "sync", "--base", "nope", cwd=self.lane)[0], 1)
        self.assertIn("nope has no upstream", error.getvalue())

    def test_doctor_reports_a_copy_that_differs(self):
        config = {"version": {**VERSION, "copy": "tools/version.py"}}
        repo = repos.Repo(self.main, {**repos.load(self.main).config, **config})
        def state():
            return {what: good for good, what, _ in doctor.version_and_copies(repo)}
        self.assertEqual(state(), {"version": True, "tools/version.py": False})         # missing
        self.copy("read")
        self.assertEqual(state(), {"version": True})
        with open(self.main / "tools" / "version.py", "a") as file:
            file.write("# changed\n")
        shutil.copy(ROOT / "scripts" / "runner" / "test_progress.py", self.main / ".claude" / "workflow")
        self.assertEqual(state(), {"version": True, "tools/version.py": False,
                                   ".claude/workflow/test_progress.py": None})      # only a note: it does no harm


if __name__ == "__main__":
    unittest.main()
