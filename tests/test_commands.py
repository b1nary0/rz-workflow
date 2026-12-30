"""A repository's named commands (scripts/rzworkflow/commands.py), run for real in scratch repositories."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_workflow import ROOT, Case, git
from rzworkflow import Problem, commands, platforms, repos

ECHO = "import json, os, sys\nprint(json.dumps([os.getcwd(), sys.argv[1:]]))\nsys.exit(int(os.environ.get('CODE', 0)))\n"
# An app that stays open after the command that opened it: a file beside the repositories, for the whole "machine"
APP = """import sys, uuid
from pathlib import Path
state = Path(__file__).resolve().parents[2] / "app-is-open"
what = sys.argv[1]
if what == "open":
    if "fail" in sys.argv: sys.exit(7)
    state.write_text(uuid.uuid4().hex)
elif what == "running":
    if not state.exists(): sys.exit(1)
    print("session " + state.read_text())
elif what == "close":
    state.unlink()
elif what == "broken":
    sys.exit("no display")
"""
# Runs until it's told to finish or its folder is gone, or for half a minute at most. The folder is deleted right after
# "finish" is made, so it can miss that
WAIT = """import sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[2]
print("on", flush=True)
end = time.monotonic() + (0 if "quick" in sys.argv else 30)
while time.monotonic() < end and root.exists() and not (root / "finish").exists():
    time.sleep(0.05)
"""
RUN = {"command": ["tools/app.py", "open"], "exclusive": True, "running": ["tools/app.py", "running"],
       "stop": ["tools/app.py", "close"]}


class Commands(Case):
    def make(self, **named):
        path = self.repo("One", "AAA", commands=named)
        (path / "tools").mkdir()
        (path / "tools" / "echo.py").write_text(ECHO)
        (path / "tools" / "app.py").write_text(APP)
        git("-C", str(path), "add", ".")
        git("-C", str(path), "commit", "-q", "-m", "tools")
        return path

    def worktree(self, path, name="AAA-1"):
        lane = self.root / f"One-{name}"
        git("-C", str(path), "worktree", "add", "-q", "-b", name, str(lane))
        return lane

    def real(self, *arguments, cwd, **env):
        """Through the real command line, so the command's own output is seen."""
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), *arguments], cwd=cwd,
                              capture_output=True, text=True, encoding="utf-8", env={**os.environ, **env})


class Starting(Commands):
    def test_arguments_and_the_exit_code_pass_through_unchanged(self):
        path = self.make(test=["tools/echo.py", "--fixed"])
        out = self.real("test", "--runs", "2", "-v", "a b", "*Undo*", "--repo", "x", cwd=path, CODE="5")
        self.assertEqual(json.loads(out.stdout), [str(path), ["--fixed", "--runs", "2", "-v", "a b", "*Undo*", "--repo", "x"]])
        self.assertEqual(out.returncode, 5)

    def test_it_runs_at_the_top_of_the_worktree_with_its_own_config(self):
        path = self.make(test=["tools/echo.py", "main"])
        lane = self.worktree(path)
        config = json.loads((lane / repos.CONFIG).read_text())
        config["commands"]["test"] = ["tools/echo.py", "lane"]
        (lane / repos.CONFIG).write_text(json.dumps(config))
        self.assertEqual(json.loads(self.real("test", cwd=lane / "tools").stdout), [str(lane), ["lane"]])
        self.assertEqual(json.loads(self.real("test", "--repo", "AAA", cwd=self.root).stdout), [str(path), ["main"]])

    def test_other_names_and_the_list(self):
        path = self.make(burn=["tools/echo.py", "assets"], build={"none": "Python."}, run={**RUN, "skill": "drive"})
        self.assertEqual(json.loads(self.real("do", "burn", "--fast", cwd=path).stdout)[1], ["assets", "--fast"])
        code, out = self.run_command("do", cwd=path)
        self.assertEqual((code, out), (0, "burn: tools/echo.py assets\nbuild: nothing to do. Python.\n"
                                          "run: tools/app.py open (one at a time); then follow the repository's skill drive\n"))

    def test_nothing_to_do_succeeds_but_a_missing_name_or_program_does_not(self):
        path = self.make(build={"none": "Python."}, test=["tools/gone.py"], run=["no-such-program-anywhere"])
        self.assertEqual(self.run_command("build", cwd=path), (0, "build: nothing to do. Python.\n"))
        for name, message in (("setup", "no 'setup' command. It has: build, test, run"), ("test", "gone.py isn't there"),
                              ("run", "isn't on PATH")):
            with self.assertRaisesRegex(Problem, message):
                self.run_command(name, cwd=path)

    def test_one_list_serves_both_platforms(self):
        for system in platforms.NAMES:
            with mock.patch.object(platforms, "NAME", system):
                self.assertEqual(commands.parse("x", ["a.py", "b"]).arguments(), ["a.py", "b"])

    def test_a_list_for_each_platform(self):
        both = commands.parse("x", {"command": {"windows": ["w"], "linux": ["l"]}})
        one = commands.parse("x", {"command": {"windows": ["w"]}})
        with mock.patch.object(platforms, "NAME", "windows"):
            self.assertEqual((both.arguments(), one.arguments()), (["w"], ["w"]))
        with mock.patch.object(platforms, "NAME", "linux"):
            self.assertEqual(both.arguments(), ["l"])
            with self.assertRaisesRegex(Problem, "no command for linux, only for windows"):
                one.arguments()

    def test_a_mistake_in_the_config_is_named(self):
        for value in ("make -j8", [], ["a", 1], {}, {"none": ""}, {"command": ["a"], "none": "b"}, {"command": {"mac": ["a"]}},
                      {"command": ["a"], "exclusve": True}, {"command": ["a"], "running": ["b"]},
                      {"command": ["a"], "exclusive": True, "stop": ["b"]}):
            with self.subTest(value), self.assertRaisesRegex(Problem, r"commands\.x in config\.json"):
                commands.parse("x", value)


class Turns(Commands):
    def setUp(self):
        super().setUp()
        self.one = self.make(run=RUN, slow={"command": ["tools/wait.py"], "exclusive": True},
                             broken={**RUN, "running": ["tools/app.py", "broken"]})
        self.two = self.worktree(self.one)
        self.state = self.root / "app-is-open"

    def test_a_second_worktree_is_refused_and_told_who_has_it(self):
        self.assertEqual(self.run_command("run", cwd=self.one)[0], 0)
        before = self.state.read_text()
        for action in ("run", "stop"):
            with self.assertRaises(Problem) as caught:
                self.run_command(action, cwd=self.two)
            self.assertIn(str(self.one), str(caught.exception))
        self.assertEqual(self.state.read_text(), before)
        with self.assertRaisesRegex(Problem, "already open from this worktree.*rz-workflow stop"):
            self.run_command("run", cwd=self.one)
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.run_command("run", cwd=self.two)[0], 0)

    def test_an_app_closed_another_way_frees_the_turn(self):
        self.run_command("run", cwd=self.one)
        self.state.unlink()
        self.assertEqual(self.run_command("stop", cwd=self.one), (0, "'run' isn't open\n"))
        self.assertEqual(self.run_command("run", cwd=self.two)[0], 0)

    def test_a_session_someone_else_opened_is_never_stopped(self):
        self.run_command("run", cwd=self.one)
        self.state.write_text("opened by hand")     # after the first was closed: the note still names this worktree
        for action, message in (("run", "rz-workflow didn't start it"), ("stop", "not stopped: something other than")):
            with self.assertRaisesRegex(Problem, message):
                self.run_command(action, cwd=self.one)
        self.assertEqual(self.state.read_text(), "opened by hand")

    def test_a_failed_start_leaves_the_turn_free(self):
        self.assertEqual(self.run_command("run", "fail", cwd=self.one)[0], 7)
        self.assertEqual(self.run_command("run", cwd=self.two)[0], 0)

    def test_a_check_that_fails_is_not_taken_for_closed(self):
        with self.assertRaisesRegex(Problem, "can't tell whether 'broken' is still open.*no display"):
            self.run_command("do", "broken", cwd=self.one)
        self.assertFalse(self.state.exists())

    def test_the_lock_holds_while_it_runs_and_ends_with_its_process(self):
        for path in (self.one, self.two):
            (path / "tools" / "wait.py").write_text(WAIT)
        self.addCleanup((self.root / "finish").touch)       # it outlives the process that's killed below
        script = str(ROOT / "scripts" / "workflow.py")
        first = subprocess.Popen([sys.executable, script, "do", "slow"], cwd=self.one, stdout=subprocess.PIPE, text=True)
        self.addCleanup(first.stdout.close)
        try:
            self.assertEqual(first.stdout.readline(), "on\n")
            with self.assertRaises(Problem) as caught:
                self.run_command("do", "slow", "quick", cwd=self.two)
            self.assertIn(f"busy: {self.one} is using it", str(caught.exception))
        finally:
            first.kill()        # as a crash would: nothing gets to tidy up
            first.wait()
        deadline = time.monotonic() + 5
        while True:
            try:
                self.assertEqual(self.run_command("do", "slow", "quick", cwd=self.two)[0], 0)
                break
            except Problem:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)


class Doctor(Commands):
    def checks(self, path):
        return [(good, what, detail) for good, what, detail in commands.checks(repos.load(path))]

    def test_it_says_what_cannot_start_and_what_covers_one_platform(self):
        this = platforms.NAME
        other = next(p for p in platforms.NAMES if p != this)
        path = self.make(setup=["tools/echo.py"], build={"none": "Python."}, test=["tools/gone.py"],
                         run={"command": {this: ["tools/echo.py"]}, "skill": "drive"}, only={"command": {this: ["git"]}},
                         theirs={"command": {other: ["git"]}})
        found = [(good, what) for good, what, _ in self.checks(path)]
        self.assertEqual(found, [(True, "setup"), (True, "build"), (False, "test"), (False, "run"), (None, "run"),
                                 (True, "only"), (None, "only"), (False, "theirs")])
        skill = path / ".claude" / "skills" / "drive"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("")
        self.assertIn((True, "run"), [(good, what) for good, what, _ in self.checks(path)])

    def test_in_a_worktree_it_checks_that_worktrees_commands(self):
        path = self.make(test=["tools/echo.py"])
        lane = self.worktree(path)
        (lane / "tools" / "echo.py").unlink()
        self.assertIn("TODO  test:", self.run_command("doctor", cwd=lane)[1])
        self.assertIn("ok    test:", self.run_command("doctor", cwd=path)[1])

    def test_a_repository_without_commands_is_only_noted(self):
        self.assertEqual(self.checks(self.repo("Plain", "BBB")),
                         [(None, "commands", "not named in config.json: setup, build, test, run")])

    def test_a_broken_config_is_reported_not_raised(self):
        self.assertEqual([good for good, _, _ in self.checks(self.make(run="make"))], [False])


class Bash(Commands):
    @unittest.skipUnless(os.name == "nt" or shutil.which("sh"), "no sh")
    def test_through_the_plugins_own_command(self):
        """bin/rz-workflow, as Claude's Bash tool runs it: options and wildcards arrive as written."""
        path = self.make(test=["tools/echo.py"])
        shell = "sh"
        if os.name == "nt":     # Git's own, not the first one on PATH, which can be WSL's
            top = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
            shell = str(next(p for p in (parent / "bin" / "sh.exe" for parent in Path(top).parents)
                             if p.is_file()))
        out = subprocess.run([shell, (ROOT / "bin" / "rz-workflow").as_posix(), "test", "--runs", "1", "*Undo*"], cwd=path,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((out.returncode, json.loads(out.stdout or "[0,0]")[1]), (0, ["--runs", "1", "*Undo*"]), out.stderr)

    @unittest.skipUnless(os.name == "nt", "for PowerShell and cmd")
    def test_from_powershell_and_cmd(self):
        """bin/rz-workflow.cmd, by its name alone: the same options arrive, and so does the exit code."""
        path = self.make(test=["tools/echo.py"])
        env = {**os.environ, "PATH": f"{ROOT / 'bin'}{os.pathsep}{os.environ['PATH']}", "CODE": "5"}
        shells = [[name, "-NoProfile", "-Command", "rz-workflow test --runs 1 '*Undo (a)*'; exit $LASTEXITCODE"]
                  for name in ("pwsh", "powershell") if shutil.which(name)]
        for run in [*shells, 'cmd /d /c rz-workflow test --runs 1 "*Undo (a)*"']:
            with self.subTest(run):
                out = subprocess.run(run, cwd=path, env=env, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual((out.returncode, json.loads(out.stdout or "[0,0]")[1]),
                                 (5, ["--runs", "1", "*Undo (a)*"]), out.stderr)


class Runner(Commands):
    def test_only_a_test_run_can_import_the_progress_helper(self):
        """It's added to a PYTHONPATH that's there already, and other commands don't get it."""
        path = self.make(test=["tools/find.py"], build=["tools/find.py"])
        (path / "tools" / "find.py").write_text(
            "import importlib.util, os\nprint(bool(importlib.util.find_spec('test_progress')), "
            "'mine' in os.environ['PYTHONPATH'].split(os.pathsep))\n")
        for name, found in (("test", "True True"), ("build", "False True")):
            self.assertEqual(self.real(name, cwd=path, PYTHONPATH="mine").stdout.strip(), found)


if __name__ == "__main__":
    unittest.main()
