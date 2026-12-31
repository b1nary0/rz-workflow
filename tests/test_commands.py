"""A repository's named commands (scripts/rzworkflow/commands.py), run for real in scratch repositories."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_workflow import ROOT, Case, git
from rzworkflow import Problem, commands, platforms, repos, settings

ECHO = "import json, os, sys\nprint(json.dumps([os.getcwd(), sys.argv[1:]]))\nsys.exit(int(os.environ.get('CODE', 0)))\n"
# An app that stays open after the command that opened it: a file beside the repositories, for the whole "machine"
APP = """import os, sys, uuid
from pathlib import Path
state = Path(__file__).resolve().parents[2] / "app-is-open"
what = sys.argv[1]
if what == "open":
    if "fail" in sys.argv: sys.exit(7)
    state.write_text(uuid.uuid4().hex)
elif what == "running":
    failures = state.parent / "failures"
    if failures.exists() and int(failures.read_text()):
        failures.write_text(str(int(failures.read_text()) - 1))
        sys.exit("a passing failure")
    if "beside-nobody" in os.environ["RZ_WORKFLOW_STARTS"] and (state.parent / "theirs").exists():
        print("theirs, opened by hand")
        sys.exit()
    if not state.exists(): sys.exit(1)
    print("session " + state.read_text())
elif what == "close":
    if os.environ["RZ_WORKFLOW_APP"] == "open": state.unlink()
    with (state.parent / "tidied").open("a") as f: f.write(f"{Path.cwd().name} {os.environ['RZ_WORKFLOW_APP']}\\n")
    if (state.parent / "stuck").exists(): sys.exit(3)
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

    def test_any_name_will_do(self):
        path = self.make(**{"burn_assets": ["tools/echo.py"], "Test.fast": {"command": ["tools/echo.py"], "exclusive": True}})
        for name in ("burn_assets", "Test.fast"):
            self.assertEqual(self.real("do", name, cwd=path).returncode, 0)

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
                      {"command": ["a"], "exclusive": True, "stop": ["b"]}, {"command": ["a"], "exclusive": "editor"},
                      {"command": ["a"], "exclusive": {"waits": True}}, {"command": ["a"], "exclusive": {"wait": "yes"}},
                      {"command": ["a"], "exclusive": {"turn": "../x"}}):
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
        with self.assertRaisesRegex(Problem, "already open for .*rz-workflow stop"):
            self.run_command("run", cwd=self.one)
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.run_command("run", cwd=self.two)[0], 0)

    def test_an_app_closed_another_way_frees_the_turn(self):
        self.run_command("run", cwd=self.one)
        self.state.unlink()
        self.assertEqual(self.run_command("stop", cwd=self.two), (0, "'run' isn't open\n"))
        self.assertFalse((self.root / "tidied").exists())
        self.assertEqual(self.run_command("stop", cwd=self.one),
                         (0, "'run' has closed already. Putting back what it left:\n"))
        self.assertEqual((self.root / "tidied").read_text(), "One closed\n")
        self.assertEqual(self.run_command("stop", cwd=self.one), (0, "'run' isn't open\n"))      # only once
        self.assertEqual(self.run_command("run", cwd=self.two)[0], 0)

    def test_a_session_someone_else_opened_is_never_stopped(self):
        self.run_command("run", cwd=self.one)
        self.state.write_text("opened by hand")     # after the first was closed: the note still names this worktree
        with self.assertRaisesRegex(Problem, "rz-workflow didn't start it"):
            self.run_command("run", cwd=self.one)
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)      # only puts back what the first one left
        self.assertEqual((self.root / "tidied").read_text(), "One closed\n")
        with self.assertRaisesRegex(Problem, "not stopped: something other than"):
            self.run_command("stop", cwd=self.one)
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


# The real command line, looking more often than every 2 s
WAITER = """import runpy, sys
sys.path.insert(0, sys.argv[1])
from rzworkflow import commands
commands.LOOK_EVERY = 0.1
sys.argv = [sys.argv[1] + "/workflow.py", *sys.argv[2:]]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Line(Commands):
    """Commands that wait. Each waiter is a process of its own, as each lane's is."""
    def setUp(self):
        super().setUp()
        shared = {"turn": "app", "wait": True}
        self.one = self.make(run={**RUN, "exclusive": shared},
                             long={"command": ["tools/wait.py"], "exclusive": shared, "running": RUN["running"]})
        (self.one / "tools" / "wait.py").write_text(WAIT + "import os; print('turn', os.environ['RZ_WORKFLOW_TURN'])\n")
        git("-C", str(self.one), "add", ".")
        git("-C", str(self.one), "commit", "-q", "-m", "wait")
        self.two, self.three = self.worktree(self.one, "AAA-2"), self.worktree(self.one, "AAA-3")
        self.state = self.root / "app-is-open"

    def wait_in(self, worktree, *arguments, **env):
        """A process that waits, and a function for what it has said so far."""
        file = self.tmp / f"said-{len(list(self.tmp.glob('said-*')))}"
        with file.open("wb") as out:
            process = subprocess.Popen([sys.executable, "-c", WAITER, str(ROOT / "scripts"), *(arguments or ("run",))],
                                       cwd=worktree, stdout=out, stderr=subprocess.STDOUT,
                                       env={**os.environ, "CLAUDE_PID": "", **env})
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process, lambda: file.read_text(encoding="utf-8")

    def until(self, what, detail=lambda: ""):
        end = time.monotonic() + 20
        while not what():
            self.assertLess(time.monotonic(), end, f"it didn't happen in 20 s. {detail()}")
            time.sleep(0.05)

    def line_up(self, *worktrees):
        """Each waits before the next one asks."""
        found = []
        for worktree in worktrees:
            process, said = self.wait_in(worktree)
            self.until(lambda: "is waiting" in said(), said)
            found.append((process, said))
        return found

    def test_each_starts_by_itself_in_the_order_they_asked(self):
        self.run_command("run", cwd=self.one)
        (two, said_two), (three, said_three) = self.line_up(self.two, self.three)
        self.assertIn(f"next in line. Now {self.one} has it open since 2", said_two())
        self.assertIn(f"number 2 in line, behind {self.two}. Now {self.one} has it open since 2", said_three())
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertEqual(two.wait(20), 0)
        self.until(lambda: f"next in line. Now {self.two} has it open" in said_three(), said_three)
        self.assertIsNone(three.poll())
        self.assertEqual(self.run_command("stop", cwd=self.two)[0], 0)
        self.assertEqual(three.wait(20), 0)
        with self.assertRaisesRegex(Problem, "not stopped: .*AAA-3 started"):
            self.run_command("stop", cwd=self.one)
        self.assertEqual(self.run_command("stop", cwd=self.three)[0], 0)
        # Its own session is known again after the others had their turns
        self.assertEqual(self.run_command("run", cwd=self.one), (0, ""))
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertFalse(self.state.exists())

    def test_one_that_is_killed_leaves_the_line(self):
        self.run_command("run", cwd=self.one)
        (two, _), (three, said) = self.line_up(self.two, self.three)
        two.kill()
        self.until(lambda: "next in line" in said(), said)
        self.run_command("stop", cwd=self.one)
        self.assertEqual(three.wait(20), 0)

    def test_one_whose_claude_has_ended_leaves_the_line(self):
        self.run_command("run", cwd=self.one)
        claude = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(claude.wait)
        self.addCleanup(claude.kill)
        two, said = self.wait_in(self.two, CLAUDE_PID=str(claude.pid))
        self.until(lambda: "is waiting" in said(), said)
        claude.kill()
        self.assertEqual(two.wait(20), 2)
        self.assertIn("the Claude session that asked for it has ended", said())
        before = self.state.read_text()
        self.run_command("stop", cwd=self.one)
        self.assertEqual(self.run_command("run", cwd=self.three), (0, ""))
        self.assertNotEqual(self.state.read_text(), before)

    def test_it_waits_for_an_app_opened_by_hand(self):
        self.state.write_text("by hand")
        [(two, said)] = self.line_up(self.two)
        self.assertIn("next in line. Now it's open, but rz-workflow didn't start it (session by hand)", said())
        self.assertEqual(self.state.read_text(), "by hand")
        self.state.unlink()
        self.assertEqual(two.wait(20), 0)

    def test_a_worktree_never_waits_for_itself(self):
        self.run_command("run", cwd=self.one)
        self.line_up(self.two)
        # Behind the second worktree, which waits for this one: both would wait for ever
        for worktree, message in ((self.one, "already open for "), (self.two, "already waiting in line")):
            process, said = self.wait_in(worktree)
            self.assertEqual(process.wait(20), 2)
            self.assertIn(message, said())

    def test_commands_that_share_a_turn_wait_for_each_other(self):
        long, said_long = self.wait_in(self.one, "do", "long")
        self.until(lambda: "on\n" in said_long(), said_long)
        [(two, said)] = self.line_up(self.two)
        self.assertIn(f"next in line. Now {self.one} is using it since 2", said())
        self.assertFalse(self.state.exists())
        (self.root / "finish").touch()
        self.assertEqual((long.wait(20), two.wait(20)), (0, 0))
        self.assertIn("turn app", said_long())
        third, said = self.wait_in(self.three, "do", "long", "quick")
        self.until(lambda: "is waiting" in said(), said)
        self.run_command("stop", cwd=self.two)
        self.assertEqual(third.wait(20), 0)

    def test_an_app_opened_by_hand_meanwhile_is_not_taken_for_its_own(self):
        long, said = self.wait_in(self.one, "do", "long")
        self.until(lambda: "on\n" in said(), said)
        self.state.write_text("9 opened by hand")
        (self.root / "finish").touch()
        self.assertEqual(long.wait(20), 0)
        [(one, said)] = self.line_up(self.one)
        self.assertIn("rz-workflow didn't start it (session 9 opened by hand)", said())
        self.state.unlink()
        self.assertEqual(one.wait(20), 0)

    def test_one_stopped_while_its_app_opened_still_owns_it(self):
        note = {"worktree": str(self.one), "session": ""}
        settings.write_json(settings.home() / "turns" / "AAA-app.json", note)
        self.state.write_text(f"9 in {self.one}")
        [(two, said)] = self.line_up(self.two)
        self.assertIn(f"Now {self.one} has it open", said())
        self.state.write_text(f"9 in {self.one}-more")      # another worktree, whose name starts the same
        with self.assertRaisesRegex(Problem, "something other than rz-workflow"):
            self.run_command("stop", cwd=self.one)
        self.state.write_text(f"9 in {self.one}, started 10:00")
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertEqual(two.wait(20), 0)

    def tidied(self):
        """What `stop` was run for since the last call: the worktree, and whether its app was still open."""
        file = self.root / "tidied"
        found = file.read_text().splitlines() if file.exists() else []
        file.unlink(missing_ok=True)
        return found

    def test_stop_cleans_up_when_somebody_else_has_opened_one_since(self):
        self.run_command("run", cwd=self.one)
        self.state.unlink()
        self.run_command("run", cwd=self.two)
        opened = self.state.read_text()
        (self.root / "stuck").touch()
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 3)      # it can be tried again
        (self.root / "stuck").unlink()
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertEqual(self.tidied(), ["One closed"] * 2)
        self.assertEqual(self.state.read_text(), opened)
        with self.assertRaisesRegex(Problem, "not stopped: .*AAA-2 started"):
            self.run_command("stop", cwd=self.one)
        self.assertEqual(self.run_command("stop", cwd=self.two)[0], 0)
        self.assertEqual(self.tidied(), ["One-AAA-2 open"])
        self.assertFalse(self.state.exists())

    def test_an_id_owns_its_app_from_any_worktree(self):
        self.assertEqual(self.run_command("run", "--owner", "A-1", cwd=self.one)[0], 0)
        with self.assertRaisesRegex(Problem, "not stopped: A-1 started"):       # the same worktree, but not the owner
            self.run_command("stop", cwd=self.one)
        with self.assertRaisesRegex(Problem, "not stopped: A-1 started"):
            self.run_command("stop", "--owner", "A-2", cwd=self.one)
        waiter, said = self.wait_in(self.one, "run", "--owner", "A-2")
        self.until(lambda: "Now A-1 has it open" in said(), said)
        self.assertEqual(self.run_command("stop", "--owner", "A-1", cwd=self.two)[0], 0)
        self.assertEqual(self.tidied(), ["One open"])       # where it was opened
        self.assertEqual(waiter.wait(20), 0)
        self.assertEqual(self.run_command("stop", "--owner", "A-2", cwd=self.one)[0], 0)
        for owner in ("", "a b", "C:/dev"):
            with self.assertRaisesRegex(Problem, "--owner is an ID"):
                self.run_command("run", "--owner", owner, cwd=self.one)

    def test_what_another_left_in_the_same_worktree_is_put_back_by_opening_it_again(self):
        self.run_command("run", "--owner", "A-1", cwd=self.one)
        self.state.unlink()
        self.run_command("run", "--owner", "A-2", cwd=self.one)
        with self.assertRaisesRegex(Problem, "not stopped: A-2 started"):   # or it would undo A-2's
            self.run_command("stop", "--owner", "A-1", cwd=self.one)
        self.assertEqual(self.tidied(), [])

    def test_one_that_failed_to_open_can_be_cleaned_up_after(self):
        self.assertEqual(self.run_command("run", "fail", cwd=self.one)[0], 7)
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)
        self.assertEqual(self.tidied(), ["One closed"])

    def test_a_note_from_an_older_version_still_names_its_owner(self):
        self.state.write_text("9")
        settings.write_json(settings.home() / "turns" / "AAA-app.json", {"worktree": str(self.one), "session": "session 9"})
        with self.assertRaisesRegex(Problem, "not stopped: .*One started"):
            self.run_command("stop", cwd=self.two)
        self.assertEqual(self.run_command("stop", cwd=self.one)[0], 0)

    def test_a_worktree_that_is_gone_has_nothing_to_clean_up(self):
        self.run_command("run", "--owner", "A-2", cwd=self.two)
        self.state.unlink()
        git("-C", str(self.one), "worktree", "remove", "--force", str(self.two))
        self.assertEqual(self.run_command("stop", "--owner", "A-2", cwd=self.one), (0, "'run' isn't open\n"))

    def test_a_check_that_fails_now_and_then_does_not_cost_its_place(self):
        (self.root / "failures").write_text("3")
        process, said = self.wait_in(self.one)
        self.assertEqual(process.wait(20), 0, said())
        self.run_command("stop", cwd=self.one)
        (self.root / "failures").write_text("99")
        process, said = self.wait_in(self.one)
        self.assertEqual(process.wait(20), 2)
        self.assertIn("a passing failure", said())

    def test_the_check_knows_what_is_about_to_start(self):
        (self.root / "theirs").touch()
        self.assertEqual(self.run_command("run", cwd=self.one)[0], 0)
        self.run_command("stop", cwd=self.one)
        process, said = self.wait_in(self.one, "run", "beside-nobody")
        self.until(lambda: "is waiting" in said(), said)
        self.assertIn("rz-workflow didn't start it (theirs, opened by hand)", said())
        (self.root / "theirs").unlink()
        self.assertEqual(process.wait(20), 0)

    def test_a_command_without_a_stop_names_the_one_that_has_it(self):
        self.run_command("run", cwd=self.one)
        process, said = self.wait_in(self.one, "do", "long")
        self.assertEqual(process.wait(20), 2)
        self.assertIn("already open for ", said())
        self.assertIn("Close it first: rz-workflow stop\n", said())

    def test_a_note_that_is_being_read_is_still_replaced(self):
        file = self.tmp / "note.json"
        settings.write_json(file, {"a": 1})
        reader = file.open()
        threading.Timer(0.2, reader.close).start()
        settings.write_json(file, {"a": 2})
        self.assertEqual(settings.read_json(file), {"a": 2})

    def test_commands_that_share_a_turn_need_the_same_check(self):
        config = {"commands": {"run": RUN, "long": {"command": ["a"], "exclusive": {"turn": "run"}}}}
        with self.assertRaisesRegex(Problem, r"commands\.run and commands\.long .* need the same 'running'"):
            commands.all_of(config)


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
