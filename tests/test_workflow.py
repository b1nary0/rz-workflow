"""Tests on scratch folders and repositories. They never touch the user's settings, profile, Claude or Linear."""
import ast
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import workflow  # noqa: E402
from rzworkflow import Problem, archive, context, coordinate, coordinator_hook, doctor, lane_watch, lanes, platforms, processes, repos, settings, statusline, terminals  # noqa: E402
from rzworkflow.platforms import linux_system, linux_terminal  # noqa: E402

WINDOWS = unittest.skipUnless(os.name == "nt", "Windows Terminal")


def git(*args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.root = self.tmp / "my repos"
        self.root.mkdir()
        self.patch(mock.patch.dict(os.environ, {"RZ_WORKFLOW_HOME": str(self.tmp / "home"),
                                                "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}))
        os.environ.pop("RZ_WORKFLOW_DEV", None)
        os.environ.pop("CLAUDECODE", None)
        os.environ.pop("LANE_TAB", None)
        os.environ.pop("WT_SESSION", None)      # or a test could redraw the tab the tests run in

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def repo(self, name, team=None, **config):
        path = self.root / name
        git("init", "-q", "-b", "main", str(path))
        git("-C", str(path), "commit", "-q", "--allow-empty", "-m", "init")
        if team:
            file = path / repos.CONFIG
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps({"linear": {"workspace": "w", "team": team, "archiveSweep": True}, **config}))
            git("-C", str(path), "add", ".")
            git("-C", str(path), "commit", "-q", "-m", "config")
        return path

    def run_command(self, *arguments, cwd=None):
        out, before = io.StringIO(), Path.cwd()
        os.chdir(cwd or self.root)
        try:
            with contextlib.redirect_stdout(out):
                code = workflow.run(list(arguments))
        finally:
            os.chdir(before)
        return code, out.getvalue()


class Finding(Case):
    def setUp(self):
        super().setUp()
        self.one, self.two = self.repo("One", "AAA"), self.repo("Two", "BBB")
        self.repo("Plain")
        self.lane = self.root / "One-AAA-1"
        git("-C", str(self.one), "worktree", "add", "-q", "-b", "AAA-1", str(self.lane))

    def test_lists_repositories_but_not_worktrees_or_others(self):
        self.assertEqual([r.name for r in repos.in_folder(self.root)], ["One", "Two"])

    def test_the_root_is_found_from_a_repository_a_worktree_and_the_root(self):
        for start in (self.one / ".claude", self.lane, self.root):
            self.assertEqual(repos.find_root(start), self.root)

    def test_elsewhere_the_root_comes_from_the_setting(self):
        with self.assertRaisesRegex(Problem, "me set root"):
            repos.find_root(self.tmp)
        settings.set_me("root", str(self.root))
        self.assertEqual(repos.find_root(self.tmp), self.root)

    def test_finds_by_team_or_folder_in_any_case(self):
        self.assertEqual(repos.find("bbb", self.one).path, self.two)
        self.assertEqual(repos.find("ONE", self.root).path, self.one)
        with self.assertRaisesRegex(Problem, r"Available: AAA \(One\), BBB \(Two\)"):
            repos.find("nope", self.root)

    def test_without_a_name_a_worktree_means_its_main_checkout(self):
        self.assertEqual(repos.find(None, self.lane).path, self.one)

    def test_a_broken_config_is_named(self):
        (self.two / repos.CONFIG).write_text("{")
        with self.assertRaisesRegex(Problem, "isn't valid JSON"):
            repos.find("AAA", self.root)


class Context(Case):
    def setUp(self):
        super().setUp()
        self.one = self.repo("One", "AAA")
        self.repo("Two", "BBB")
        self.patch(mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
                                                "CLAUDE_CODE_SESSION_ID": "abc-1"}))
        self.file = self.tmp / "claude" / "project-context" / "abc-1"

    def test_set_show_and_clear(self):
        self.assertEqual(self.run_command("context", "show"), (0, "no repository\n"))
        self.run_command("context", "set", "two")
        self.assertEqual(self.run_command("context", "set", "aaa"), (0, f"AAA (One): {self.one}\n"))
        self.assertEqual(json.loads(self.file.read_text()), {"team": "AAA", "folder": "One", "main": str(self.one)})
        self.assertEqual(self.run_command("context", "show"), (0, f"AAA (One): {self.one}\n"))
        self.run_command("context", "clear")
        self.run_command("context", "clear")
        self.assertFalse(self.file.exists())

    def test_an_unknown_repository_changes_nothing(self):
        self.run_command("context", "set", "AAA")
        with self.assertRaisesRegex(Problem, r"AAA \(One\), BBB \(Two\)"):
            self.run_command("context", "set", "CCC")
        self.assertIn("AAA", self.file.read_text())

    def test_only_old_sessions_are_forgotten(self):
        self.run_command("context", "set", "AAA")
        old, recent = self.file.with_name("old"), self.file.with_name("recent")
        for file, days in ((old, context.MAX_AGE_DAYS + 1), (recent, context.MAX_AGE_DAYS - 1)):
            file.write_text("{}")
            when = file.stat().st_mtime - days * 86400
            os.utime(file, (when, when))
        self.run_command("context", "set", "AAA")
        self.assertEqual((old.exists(), recent.exists(), self.file.exists()), (False, True, True))

    def test_outside_a_session_it_says_so(self):
        for session in ("", "../elsewhere"):
            os.environ["CLAUDE_CODE_SESSION_ID"] = session
            with self.assertRaisesRegex(Problem, "in a Claude session"):
                self.run_command("context", "set", "AAA")


class Settings(Case):
    def setUp(self):
        super().setUp()
        self.path = self.repo("One", "AAA", localSettings={"test-repo": {"type": "repository", "about": "big"}})
        self.other = self.repo("Other")
        self.one = repos.load(self.path)

    def test_a_local_setting_is_kept_beside_the_main_checkout(self):
        self.run_command("local", "set", "test-repo", str(self.other), cwd=self.path)
        self.assertEqual(json.loads((self.root / "One.local.json").read_text()), {"test_repo": str(self.other)})
        self.assertEqual(self.run_command("local", "get", "test-repo", "--repo", "AAA")[1].strip(), str(self.other))

    def test_a_missing_or_moved_value_says_how_to_set_it(self):
        with self.assertRaisesRegex(Problem, "local set test-repo"):
            settings.get_local(self.one, "test-repo")
        settings.write_json(settings.local_file(self.one), {"test_repo": str(self.tmp / "gone")})
        with self.assertRaisesRegex(Problem, "no longer exists"):
            settings.get_local(self.one, "test-repo")

    def test_a_test_repository_must_be_another_repository(self):
        with self.assertRaisesRegex(Problem, "itself"):
            settings.set_local(self.one, "test-repo", str(self.path))
        with self.assertRaisesRegex(Problem, "not a git repository"):
            settings.set_local(self.one, "test-repo", str(self.root))

    def test_personal_values_are_checked(self):
        for key, value in (("terminal", "xterm"), ("approve-archive", "true"), ("root", "/no/such"), ("nope", "1")):
            with self.assertRaises(Problem):
                settings.set_me(key, value)
        self.assertFalse(settings.me_file().exists())


class Coordinators(Case):
    def setUp(self):
        super().setUp()
        self.one = self.repo("One", "AAA")
        self.patch(mock.patch.object(coordinate, "claude", lambda: "claude"))
        self.up = self.patch(mock.patch.object(coordinate, "running", return_value=set()))
        self.terminal = mock.Mock()
        self.terminal.name = "fake"
        self.detect = self.patch(mock.patch.object(terminals, "detect", return_value=self.terminal))

    def test_opens_the_task_coordinator_alone_by_default(self):
        self.terminal.open.side_effect = lambda title, *rest: self.up.return_value.add(title)
        self.assertEqual(self.run_command("coordinate", "AAA"), (0, "started Task Coordinator for AAA\n"))

    def test_opens_both_in_the_root_pointed_at_the_repository(self):
        self.terminal.open.side_effect = lambda title, *rest: self.up.return_value.add(title)
        code, out = self.run_command("coordinate", "aaa", "lane", "task")
        self.assertEqual((code, out.count("started")), (0, 2))
        titles = [c.args[0] for c in self.terminal.open.call_args_list]
        self.assertEqual(titles, ["Lane Coordinator", "Task Coordinator"])
        _, folder, command, _ = self.terminal.open.call_args_list[0].args
        self.assertEqual(folder, self.root)
        self.assertEqual(command[-1], "/rz:project-context AAA")
        self.assertTrue(Path(command[command.index("--append-system-prompt-file") + 1]).is_file())

    def test_skips_one_that_is_running(self):
        self.up.return_value = {"Lane Coordinator", "Task Coordinator"}
        code, out = self.run_command("coordinate", "AAA", "lane", "task")
        self.assertEqual((code, out.count("already running")), (0, 2))
        self.terminal.open.assert_not_called()

    def test_one_that_never_starts_is_a_failure_with_its_command(self):
        with mock.patch.object(coordinate, "START_SECONDS", 0):
            code, out = self.run_command("coordinate", "AAA", "task")
        self.assertEqual(code, 1)
        self.assertIn("failed Task Coordinator", out)
        self.assertIn("--append-system-prompt-file", out)

    def test_without_a_terminal_the_commands_are_printed(self):
        self.detect.return_value = None
        code, out = self.run_command("coordinate", "AAA", "lane", "task")
        self.assertEqual((code, out.count("/rz:project-context AAA")), (1, 2))

    def test_a_new_tab_does_not_inherit_this_session(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "x", "KEEP": "y"}):
            env = coordinate.clean_environment()
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)
        self.assertEqual(env["KEEP"], "y")

    def test_a_new_tab_gets_its_colours_and_editor_back(self):
        for inside, kept in ((True, False), (False, True)):     # outside Claude, NO_COLOR is the user's own choice
            with mock.patch.dict(os.environ, {"NO_COLOR": "1", "GIT_EDITOR": "true"}):
                os.environ.pop("CLAUDECODE", None)
                if inside:
                    os.environ["CLAUDECODE"] = "1"
                env = coordinate.clean_environment()
            self.assertEqual(("NO_COLOR" in env, "GIT_EDITOR" in env), (kept, kept))


class CoordinatorHook(Case):
    """The session that runs /rz:coordinate becomes the Lane Coordinator."""

    def setUp(self):
        super().setUp()
        self.one = self.repo("One", "AAA")
        self.up = self.patch(mock.patch.object(coordinate, "running", return_value={"Task Coordinator"}))
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def ask(self, prompt, folder=None, **more):
        """(the new name or None, the text for Claude or None)."""
        result = coordinator_hook.answer({"hook_event_name": "UserPromptSubmit", "prompt": prompt,
                                          "cwd": str(folder or self.root), **more})
        output = result["hookSpecificOutput"] if result else {}
        return output.get("sessionTitle"), output.get("additionalContext")

    def test_the_typed_command_names_the_session_and_gives_the_brief(self):
        for prompt in ("/rz:coordinate AAA", " /rz:coordinate one\n", "/coordinate AAA", "/rz:coordinate",
                       "/rz:coordinate AAA lane"):
            title, text = self.ask(prompt)
            self.assertEqual(title, "Lane Coordinator", prompt)
            self.assertIn("# Your role: Lane Coordinator", text)

    def test_other_prompts_are_left_alone(self):
        for prompt in ("run /rz:coordinate AAA", "/rz:coordinates", "coordinate this", "/other:coordinate AAA", ""):
            self.assertEqual(self.ask(prompt), (None, None), prompt)
        self.up.assert_not_called()

    def test_it_keeps_its_name_when_the_role_was_not_asked_for(self):
        for prompt in ("/rz:coordinate list", "/rz:coordinate AAA task"):
            title, text = self.ask(prompt)
            self.assertIsNone(title)
            self.assertIn("keeps its own name", text)

    def test_it_says_why_it_did_not_become_the_coordinator(self):
        self.assertRegex(self.ask("/rz:coordinate CCC")[1], r"did not become .*Available: AAA \(One\)")
        self.assertRegex(self.ask("/rz:coordinate AAA", self.one)[1], "did not become .*folder above the repositories")
        self.up.return_value = {"Lane Coordinator"}
        title, text = self.ask("/rz:coordinate AAA")
        self.assertIsNone(title)
        self.assertRegex(text, "did not become .*already running")

    def test_the_coordinator_itself_can_run_it_again(self):
        self.up.return_value = {"Lane Coordinator"}
        self.assertEqual(self.ask("/rz:coordinate AAA", session_title="Lane Coordinator")[0], "Lane Coordinator")

    def test_the_folder_is_where_the_session_started(self):
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.root)}):
            self.assertEqual(self.ask("/rz:coordinate AAA", self.one)[0], "Lane Coordinator")

    def test_only_the_coordinator_gets_the_brief_back_after_a_compaction(self):
        start = {"hook_event_name": "SessionStart", "source": "compact"}
        for title, back in (("Lane Coordinator", True), ("Task Coordinator", False), (None, False)):
            result = coordinator_hook.answer({**start, "session_title": title})
            self.assertEqual(result is not None, back, title)
        self.assertIn("# Your role", coordinator_hook.answer({**start, "session_title": "Lane Coordinator"})
                      ["hookSpecificOutput"]["additionalContext"])

    def test_the_text_fits_in_what_a_hook_may_return(self):
        self.assertLess(len(self.ask("/rz:coordinate AAA")[1]), 10_000)

    @unittest.skipUnless(shutil.which("sh"), "needs sh")
    def test_the_shipped_hooks_run(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]

        def run(event, **data):
            command = hooks[event][0]["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", ROOT.as_posix())
            done = subprocess.run(["sh", "-c", command], input=json.dumps({"hook_event_name": event, **data}),
                                  capture_output=True, text=True, encoding="utf-8")
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return done.stdout

        self.assertEqual(run("UserPromptSubmit", prompt="hello", cwd=str(self.root)), "")
        self.assertIn("did not become", run("UserPromptSubmit", prompt="/rz:coordinate CCC", cwd=str(self.root)))
        self.assertEqual(run("SessionStart", session_title="mine"), "")
        self.assertIn("# Your role", run("SessionStart", session_title="Lane Coordinator"))


class Terminals(Case):
    @property
    def windows(self):
        from rzworkflow.platforms import windows_terminal
        return windows_terminal

    @WINDOWS
    def test_windows_terminal_escapes_its_separator(self):
        arguments = self.windows.WindowsTerminal.arguments("T", Path("a;b"), ["run", "x;y"])
        self.assertIn("a\\;b", arguments)
        self.assertEqual(arguments[-1], "x\\;y")

    @WINDOWS
    def test_windows_terminal_lets_only_a_lanes_title_change(self):
        for changes in (False, True):
            arguments = self.windows.WindowsTerminal.arguments("T", Path("a"), ["run"], changes)
            self.assertEqual("--suppressApplicationTitle" in arguments, not changes)

    @WINDOWS
    def test_windows_terminal_notes_the_tab_before_it_opens_one(self):
        steps, keeper = [], mock.Mock()
        keeper.stdout.readline.side_effect = lambda: steps.append("noted")
        keeper.wait.side_effect = lambda timeout=None: steps.append("selected again") if timeout else None
        for code in (0, 1):
            steps.clear()
            with mock.patch.object(self.windows.shutil, "which", side_effect=lambda name: name), \
                    mock.patch.object(self.windows.subprocess, "Popen", return_value=keeper), \
                    mock.patch.object(self.windows.subprocess, "run") as run:
                run.side_effect = lambda *a, **k: steps.append("opened") or mock.Mock(returncode=code)
                if code:
                    self.assertRaises(Problem, self.windows.WindowsTerminal().open, "T", Path("a"), ["run"], {})
                else:
                    self.windows.WindowsTerminal().open("T", Path("a"), ["run"], {})
            self.assertEqual(steps, ["noted", "opened"] + ([] if code else ["selected again"]))
            keeper.kill.assert_called()

    @WINDOWS
    def test_windows_terminal_opens_the_tab_even_if_it_cannot_keep_the_focus(self):
        keeper = mock.Mock()
        keeper.stdout.readline.return_value = b""
        keeper.wait.side_effect = [subprocess.TimeoutExpired("powershell", 10), 1]
        for powershell in ("powershell", None):
            with mock.patch.object(self.windows.shutil, "which", side_effect={"wt": "wt", "powershell": powershell}.get), \
                    mock.patch.object(self.windows.subprocess, "Popen", return_value=keeper), \
                    mock.patch.object(self.windows.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                self.windows.WindowsTerminal().open("T", Path("a"), ["run"], {})
            run.assert_called_once()

    def test_the_print_setting_wins(self):
        settings.set_me("terminal", "print")
        self.assertIsNone(terminals.detect())

    def test_konsole_sends_the_command_again_only_when_nothing_started(self):
        for started, sent in (([True], 1), ([False] * 10 + [True], 2)):
            konsole = linux_terminal.Konsole()
            with mock.patch.object(konsole, "call", return_value="7") as call, \
                    mock.patch.object(konsole, "running", side_effect=started), \
                    mock.patch.object(linux_terminal.time, "sleep"), \
                    mock.patch.dict(os.environ, {"KONSOLE_DBUS_WINDOW": "/Windows/1"}):
                konsole.open("Lane", Path("/r"), ["claude", "two words"], {})
            runs = [c.args for c in call.call_args_list if "runCommand" in c.args]
            self.assertEqual(runs, [("/Sessions/7", "runCommand", "claude 'two words'")] * sent)


class Lanes(Case):
    def setUp(self):
        super().setUp()
        self.path = self.repo("One", "AAA", lanes={"testRuns": "run_tests"})
        self.lane_md = self.path / lanes.LANE_MD
        self.write("## About\n\nA test project.\n\n## Commit\n\n- Title it `{{LANE}}: x`.\n  - nested\n")
        self.dir = self.tmp / "lanes dir"
        self.wt = self.root / "One-AAA-1"
        self.up = self.patch(mock.patch.object(coordinate, "running", return_value=set()))
        self.terminal = mock.Mock()
        self.terminal.open.side_effect = lambda title, *rest, changes: self.up.return_value.add(title)
        self.patch(mock.patch.object(terminals, "detect", return_value=self.terminal))

    def write(self, text):
        self.lane_md.write_text(text)
        git("-C", str(self.path), "add", ".")
        git("-C", str(self.path), "commit", "-q", "--allow-empty", "-m", "lane.md")

    def lane(self, *arguments):
        return self.run_command("lane", *arguments, "--dir", str(self.dir), cwd=self.path)

    def prompt(self, *arguments):
        return self.lane("start", *arguments, "--dry-run")[1]

    def test_the_prompt_combines_the_shared_text_the_repositorys_and_the_users(self):
        settings.write_text(settings.home() / "rules.md", "- Be brief.\n")
        text = self.prompt("aaa-1", "--title", "Do it", "--others", "- AAA-2, x", "--notes", "Use blue.")
        for part in ("Your issue: AAA-1, Do it.", "A test project.", "   - Title it `AAA-1: x`.\n     - nested\n",
                     "- AAA-2, x", "Use blue.", "- Be brief.", f"Your worktree is {self.wt.as_posix()}", "`main`",
                     "Nothing to set up."):
            self.assertIn(part, text)
        self.assertNotIn("{{", text)
        self.assertNotIn("Small-items", text)
        self.assertFalse(self.wt.exists() or self.dir.exists())

    def test_every_section_has_a_place_in_the_prompt(self):
        self.write("".join(f"## {h}\n\n- marks {h}\n\n" for h in lanes.SECTIONS))
        text = self.prompt("AAA-1")
        for heading in lanes.SECTIONS:
            self.assertEqual(text.count(f"- marks {heading}\n"), 1, heading)

    def test_a_mistake_in_lane_md_is_refused(self):
        for text, error in (("## Comit\n\nx\n", "no section called 'Comit'"), ("## Rules\n\n{{NOPE}}\n", "NOPE")):
            self.write(text)
            with self.assertRaisesRegex(Problem, error):
                self.prompt("AAA-1")

    def test_the_starter_file_works(self):
        self.write((ROOT / "templates" / "repo" / "lane.md").read_text())
        self.assertNotIn("<!--", self.prompt("AAA-1"))

    def test_only_this_teams_issues(self):
        for name in ("BBB-1", "AAA", "AAA-1; rm"):
            with self.assertRaisesRegex(Problem, "isn't an issue"):
                self.prompt(name)

    def test_start_makes_the_worktree_and_opens_its_tab(self):
        code, out = self.lane("start", "AAA-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(lanes.git(self.wt, "branch", "--show-current"), "AAA-1")
        title, folder, command, _ = self.terminal.open.call_args.args
        self.assertEqual((title, folder), ("AAA-1", self.wt))
        with mock.patch.object(coordinate, "claude", return_value="claude"), \
                mock.patch.object(platforms.part("system"), "become_claude", return_value=0) as become:
            workflow.run(command[2:])
        ran = become.call_args.args[0]
        self.assertEqual(ran[1:3], ["--name", "AAA-1"])
        self.assertIn("You are lane AAA-1", ran[-1])

    def test_on_linux_claude_takes_the_tabs_process(self):
        with mock.patch.object(linux_system.os, "execv") as execv:
            linux_system.become_claude(["/bin/claude", "--name", "AAA-1"], "AAA-1")
        execv.assert_called_once_with("/bin/claude", ["/bin/claude", "--name", "AAA-1"])

    @WINDOWS
    def test_in_windows_terminal_the_session_knows_its_tab_and_leaves_the_title_alone(self):
        from rzworkflow.platforms import windows_system, windows_tab
        self.lane("start", "AAA-1")
        for tab in ("rz-lane-tab-7", None):
            with mock.patch.object(coordinate, "claude", return_value="claude"), \
                    mock.patch.object(windows_tab, "drawn", return_value=contextlib.nullcontext(tab)), \
                    mock.patch.object(windows_system.subprocess, "call", return_value=0) as call:
                lanes.run(self.dir, "AAA-1", "AAA-1")
            env = call.call_args.kwargs["env"]
            if tab:
                self.assertEqual((env["LANE_TAB"], env["CLAUDE_CODE_DISABLE_TERMINAL_TITLE"]), (tab, "1"))
            else:
                self.assertIsNone(env)      # another terminal: nothing changes

    def test_a_lane_that_lost_its_tab_can_start_again(self):
        self.lane("start", "AAA-1")
        with self.assertRaisesRegex(Problem, "already running"):
            self.lane("start", "AAA-1")
        self.up.return_value.clear()
        (self.dir / "closed-reported").write_text("AAA-1\nAAA-2\n")
        self.assertIn("kept", self.lane("start", "AAA-1")[1])
        self.assertEqual((self.dir / "closed-reported").read_text(), "AAA-2\n")

    def test_the_small_lane_starts_on_its_first_issue(self):
        self.lane("start", "--small", "AAA-3", "AAA-4", "--title", "c", "--title", "d")
        self.assertEqual(lanes.git(self.root / "One-small", "branch", "--show-current"), "AAA-3")
        text = (self.dir / "small.md").read_text()
        self.assertIn("in this order: AAA-3, AAA-4.", text)
        self.assertIn("AAA-3, c; AAA-4, d", text)
        self.assertEqual(self.terminal.open.call_args.args[0], "AAA-small")

    def test_clean_removes_a_landed_lane_and_only_that(self):
        self.lane("start", "AAA-1")
        with self.assertRaisesRegex(Problem, "still running"):
            self.lane("clean", "AAA-1")
        self.up.return_value.clear()
        git("-C", str(self.wt), "commit", "-q", "--allow-empty", "-m", "work")
        with self.assertRaisesRegex(Problem, "haven't landed"):
            self.lane("clean", "AAA-1")
        git("-C", str(self.path), "merge", "-q", "--ff-only", "AAA-1")
        (self.wt / "left").write_text("x")
        with self.assertRaisesRegex(Problem, "worktree remove"):
            self.lane("clean", "AAA-1")
        self.assertTrue((self.dir / "AAA-1.md").exists())
        (self.wt / "left").unlink()
        self.lane("clean", "AAA-1")
        self.assertFalse(self.wt.exists() or (self.dir / "AAA-1.md").exists())
        self.assertEqual(lanes.git(self.path, "branch", "--list", "AAA-1"), "")


class Hook(Case):
    """The hook as Claude Code runs it: the command in the settings file, with JSON on stdin."""
    def setUp(self):
        super().setUp()
        self.dir = self.tmp / "lanes dir"
        self.dir.mkdir()
        shutil.copy(ROOT / "scripts" / "lane_hook.py", self.dir)
        self.hooks = lanes.session_settings(self.dir, "AAA-1")
        self.where = self.repo("One")

    def fire(self, event, **data):
        command = self.hooks["hooks"][event][0]["hooks"][0]["command"]
        env = {**os.environ, "KONSOLE_DBUS_SESSION": "/Sessions/4",
               "MSYS2_ENV_CONV_EXCL": "KONSOLE_DBUS_SESSION"}     # or Git Bash rewrites it as a path
        # A POSIX shell runs it; without one here, split it the way one would
        run = ["sh", "-c", command] if shutil.which("sh") else __import__("shlex").split(command)
        subprocess.run(run, input=json.dumps({"cwd": str(self.where), **data}, ensure_ascii=False).encode(), env=env,
                       check=True)
        return self.state()

    def state(self):
        return json.loads((self.dir / "state" / "AAA-1.json").read_text())

    def test_a_lanes_life(self):
        self.assertEqual(self.fire("SessionStart", source="startup")["state"], "working")
        state = self.fire("Stop", last_assistant_message="Which colour → blue?")
        self.assertEqual((state["state"], state["session"]), ("attention", "/Sessions/4"))
        self.assertEqual(self.fire("SessionStart", source="compact")["state"], "attention")
        self.fire("Notification", message="Claude is waiting for your input")
        self.assertEqual(self.state()["event"], "stop")
        self.assertEqual(self.fire("Notification", message="Claude needs your permission")["event"], "notify")
        with mock.patch.dict(os.environ, self.hooks["env"]):
            self.assertEqual(lanes.done(), 0)
        self.assertEqual(self.state()["state"], "done")
        self.assertEqual(self.fire("Stop", last_assistant_message="Landed.")["state"], "done")
        git("-C", str(self.where), "switch", "-q", "-c", "AAA-2")
        self.assertEqual(self.fire("Stop", last_assistant_message="Next?")["state"], "attention")
        log = (self.dir / "attention.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line[6:] for line in log], [
            "AAA-1 waiting for you: Which colour → blue?", "AAA-1 needs permission: Claude needs your permission",
            "AAA-1 free: Landed.", "AAA-1 waiting for you: Next?"])

    def test_the_notifications_type_decides_not_its_words(self):
        self.fire("Stop", last_assistant_message="Next?")
        idle = self.fire("Notification", notification_type="idle_prompt", message="Waiting: is there permission to go on?")
        self.assertEqual(idle["event"], "stop")
        asked = self.fire("Notification", notification_type="permission_prompt", message="Claude has a question")
        self.assertEqual(asked["event"], "notify")

    def test_a_tab_that_lane_run_named_is_recorded(self):
        with mock.patch.dict(os.environ, {"LANE_TAB": "rz-lane-tab-7"}):
            self.assertEqual(self.fire("SessionStart", source="startup")["session"], "rz-lane-tab-7")

    def test_done_outside_a_lane_does_nothing(self):
        os.environ.pop("LANE_DIR", None)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(lanes.done(), 0)


class Watching(Case):
    def setUp(self):
        super().setUp()
        self.tabs = mock.Mock()
        self.tabs.shell.return_value = "10"
        self.tabs.formats.return_value = ["%w", "%n"]
        self.commands = {}
        self.patch(mock.patch.object(processes, "running", lambda: processes.Processes(
            {"10": ["11"], "11": list(self.commands)}, {"11": "claude"}, self.commands)))
        self.patch(mock.patch.object(lane_watch, "branch_of", return_value="AAA-9"))
        self.watch = lane_watch.Watch(self.tmp, self.tabs, re.compile("run_tests"), lambda lane: self.tmp / lane)
        self.transcript = self.tmp / "t.jsonl"
        self.transcript.write_text("")

    def record(self, state, event="stop", lane="AAA-1", **more):
        (self.tmp / "state" / f"{lane}.json").write_text(json.dumps(
            {"session": "/Sessions/4", "transcript": str(self.transcript), "offset": 0, "state": state, "event": event,
             **more}))

    def colour(self):
        self.tabs.colour.reset_mock()
        self.watch.step()
        names = {v: k for k, v in lane_watch.COLOURS.items()}
        return [names[c.args[1]] for c in self.tabs.colour.call_args_list]

    def answer(self, content, **more):
        self.transcript.write_text(json.dumps({"type": "user", "message": {"content": content}, **more}) + "\n")

    def test_colours_follow_the_state_and_change_only_when_it_does(self):
        self.record("working", "start")
        self.assertEqual(self.colour(), ["working"])
        self.record("attention")
        self.assertEqual(self.colour(), ["attention"])
        self.assertEqual(self.colour(), [])
        self.answer([{"type": "tool_result"}])
        self.assertEqual(self.colour(), [])
        self.answer("go on")
        self.assertEqual(self.colour(), ["working"])

    def test_a_tool_result_answers_a_permission_prompt(self):
        self.record("attention", "notify")
        self.assertEqual(self.colour(), ["attention"])
        self.answer([{"type": "tool_result"}])
        self.assertEqual(self.colour(), ["working"])

    def test_waiting_on_its_own_shell_is_blue_but_a_permission_prompt_stays_red(self):
        for command in ("bash shell-snapshots/x", "pwsh.exe -NoProfile -NonInteractive -EncodedCommand dAB"):
            self.commands["12"] = command
            self.record("attention")
            self.assertEqual(self.colour(), ["shell"])
            self.record("attention", "notify")
            self.assertEqual(self.colour(), ["attention"])

    def test_a_test_run_shows_its_progress_and_then_puts_the_tab_back(self):
        self.commands["12"] = "python run_tests.py"
        self.record("working", "start")
        (self.tmp / "progress").mkdir()
        (self.tmp / "progress" / "AAA-1.json").write_text(json.dumps({"done": 5, "total": 20, "run": 1, "runs": 2}))
        self.assertEqual(self.colour(), ["shell"])
        self.tabs.progress.assert_called_with("10", 25)
        self.tabs.set_formats.assert_called_once_with("/Sessions/4", ["AAA-9 · 1/2 · 25%"] * 2)
        del self.commands["12"]
        self.assertEqual(self.colour(), ["working"])
        self.tabs.progress.assert_called_with("10", None)
        self.tabs.set_formats.assert_called_with("/Sessions/4", ["%w", "%n"])
        self.assertFalse((self.tmp / "progress" / "AAA-1.label.json").exists())

    def test_a_lane_cleaned_up_mid_run_gets_its_bar_and_label_removed(self):
        self.test_a_test_run_shows_its_progress_and_then_puts_the_tab_back()
        self.commands["12"] = "run_tests"
        self.watch.step()
        (self.tmp / "state" / "AAA-1.json").unlink()
        self.watch.step()
        self.assertEqual((self.watch.bars, self.watch.labels), ({}, {}))

    def test_a_closed_tab_is_reported_once(self):
        self.record("done", landed=True, landed_branch="AAA-1")
        self.record("attention", lane="AAA-2")
        self.assertEqual(lane_watch.newly_closed(self.tmp, {"/Sessions/4"}), [])
        self.assertEqual(lane_watch.newly_closed(self.tmp, None), [])
        self.assertEqual(lane_watch.newly_closed(self.tmp, set()), ["finished AAA-1 AAA-1", "unfinished AAA-2"])
        self.assertEqual(lane_watch.newly_closed(self.tmp, set()), [])

    def test_a_terminal_that_cannot_be_watched_says_so(self):
        with mock.patch.object(terminals, "detect", return_value=None), self.assertRaisesRegex(Problem, "watched"):
            lane_watch.terminal()


class RunningProcesses(Case):
    def test_the_real_list(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "a marker"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        found, me, pid = processes.running(), str(os.getpid()), str(child.pid)
        self.assertIn(pid, found.children[me])
        self.assertIn(pid, found.under(me))
        self.assertIn("a marker", found.commands[pid])
        self.assertEqual(found.nearest(me, found.names[pid]), [pid])
        self.assertIn("python", found.names[pid].lower())

    def test_the_nearest_claude_is_the_lanes_not_one_it_started(self):
        found = processes.Processes({"1": ["2", "3"], "2": ["4"], "4": ["5"]}, {"4": "claude", "5": "claude"}, {})
        self.assertEqual(found.nearest("1", "claude"), ["4"])
        self.assertEqual(found.nearest("", "claude"), [])

    def test_a_list_that_goes_round_in_circles_ends(self):
        found = processes.Processes({"0": ["0", "1"], "1": ["2"], "2": ["0", "1"]}, {}, {})
        self.assertEqual(sorted(found.under("0")), ["1", "2"])
        self.assertEqual(found.nearest("0", "claude"), [])


@WINDOWS
class WindowsTab(Case):
    def setUp(self):
        super().setUp()
        from rzworkflow.platforms import windows_tab
        self.module = windows_tab

    def test_only_a_colour_a_percentage_and_a_title_reach_the_tab(self):
        for look, text in (({"colour": "#c0392b"}, "\x1b]4;264;rgb:c0/39/2b\x1b\\"),
                           ({"percent": 41}, "\x1b]9;4;1;41\x07"), ({"percent": 900}, "\x1b]9;4;1;100\x07"),
                           ({"percent": None}, "\x1b]9;4;0\x07"), ({"title": "A · 1/2"}, "\x1b]0;A · 1/2\x07"),
                           ({"title": None}, "\x1b]0;AAA-1\x07"), ({"title": "a\x07\x1b]b"}, "\x1b]0;a]b\x07"),
                           ({"other": "\x1b[2J"}, "")):
            self.assertEqual(self.module.sequences(look, "AAA-1"), text)

    def test_the_watchs_changes_arrive_and_nonsense_is_survived(self):
        # A pipe of this test's own, with a stand-in for the tab's console
        number = f"{os.getpid()}0000"
        tab, drawn, arrived = self.module.PREFIX + number, [], threading.Semaphore(0)
        listener = self.module.Listener(self.module.PIPES + tab, "AF_PIPE")
        self.patch(mock.patch.object(self.module, "draw", lambda _, text: (drawn.append(text), arrived.release())))
        threading.Thread(target=self.module.serve, args=(listener, None, "AAA-1"), daemon=True).start()
        terminal = platforms.part("terminal").WindowsTerminal()
        self.assertIn(tab, terminal.sessions())
        self.assertEqual(terminal.shell(tab), number)
        self.module.change(tab, colour="red; or worse")
        terminal.colour(tab, "#3b8f5a")
        terminal.progress(number, 7)
        terminal.set_formats(tab, ["AAA-1 · 1/1 · 7%"] * 2)
        terminal.set_formats(tab, terminal.formats(tab))
        for _ in range(4):
            self.assertTrue(arrived.acquire(timeout=10), drawn)
        self.assertEqual(drawn, ["\x1b]4;264;rgb:3b/8f/5a\x1b\\", "\x1b]9;4;1;7\x07", "\x1b]0;AAA-1 · 1/1 · 7%\x07",
                                 "\x1b]0;AAA-1\x07"])

    def test_a_tab_that_has_closed_is_no_error(self):
        self.module.change(self.module.PREFIX + "0", percent=1)
        self.assertNotIn(self.module.PREFIX + "0", self.module.open_tabs())

    def test_outside_windows_terminal_nothing_is_drawn(self):
        with self.module.drawn("AAA-1") as tab:
            self.assertIsNone(tab)


class TestProgress(Case):
    def test_a_runner_reports_only_inside_a_lane(self):
        code = ("import sys, pathlib; sys.path.insert(0, sys.argv[1])\n"
                "from test_progress import Progress\n"
                "with Progress(total=4, runs=2) as p:\n"
                "    p.start_run(2); p.step(3); p.write(force=True)\n"
                "    print(p.path and p.path.read_text())\n")
        run = [sys.executable, "-c", code, str(ROOT / "scripts" / "runner")]
        env = {k: v for k, v in os.environ.items() if k not in ("LANE_DIR", "LANE_NAME")}
        self.assertEqual(subprocess.run(run, env=env, capture_output=True, text=True).stdout.strip(), "None")
        out = subprocess.run(run, env={**env, "LANE_DIR": str(self.tmp), "LANE_NAME": "AAA-1"}, capture_output=True,
                             text=True).stdout
        self.assertLess({"done": 3, "total": 4, "run": 2, "runs": 2}.items(), json.loads(out).items())
        self.assertEqual(list((self.tmp / "progress").iterdir()), [])


class Archiving(Case):
    @staticmethod
    def issue(name, state, parent=None, children=(), archived=None):
        return {"id": name, "identifier": name, "archivedAt": archived, "state": {"type": state},
                "parent": parent and {"identifier": parent[0], "state": {"type": parent[1]}},
                "children": {"nodes": [{"id": c, "identifier": c, "archivedAt": None, "state": {"type": "started"}}
                                       for c in children]}}

    def test_the_rule(self):
        rows = [self.issue("P", "completed", children=["C"]), self.issue("C", "started", ("P", "completed")),
                self.issue("OPEN", "started"), self.issue("WAITS", "completed", ("Q", "started")),
                self.issue("X", "canceled"), self.issue("OLD", "completed", archived="2026")]
        names = [r["identifier"] for r in archive.choose(rows)]
        self.assertEqual(sorted(names), ["C", "P", "X"])
        self.assertLess(names.index("C"), names.index("P"))

    def test_nothing_is_archived_without_this_persons_approval(self):
        path = self.repo("One", "AAA")
        with mock.patch.object(archive, "gql") as gql:
            for answer in (None, "no"):
                if answer:
                    settings.set_me("approve-archive", answer)
                with self.assertRaisesRegex(Problem, "hasn't approved"):
                    self.run_command("archive", cwd=path)
            gql.assert_not_called()


class StatusLine(Case):
    def show(self, **data):
        result = subprocess.run([sys.executable, str(statusline.SOURCE)], input=json.dumps(data).encode(),
                                capture_output=True, check=True)
        return re.sub(r"\033\[\d+m", "", result.stdout.decode()).strip()

    def settings(self, **data):
        file = statusline.claude_settings()
        if data:
            settings.write_json(file, data)
        return json.loads(file.read_text(encoding="utf-8"))

    def test_every_part(self):
        repo = self.repo("One", "AAA")
        settings.write_json(context.folder() / "s1", {"team": "AAA", "folder": "One", "main": str(repo)})
        resets = 1800000000
        self.assertEqual(
            self.show(session_id="s1", model={"display_name": "Opus"}, effort={"level": "high"},
                      workspace={"current_dir": str(self.root)},
                      context_window={"total_input_tokens": 123456, "context_window_size": 1000000, "used_percentage": 12},
                      rate_limits={"five_hour": {"used_percentage": 72.9, "resets_at": resets}}),
            "AAA | Opus | high | main | ctx 123.4k/1M (12%) | session 72%, resets "
            f"{datetime.fromtimestamp(resets):%H:%M}")

    def test_missing_parts_are_left_out(self):
        self.assertEqual(self.show(), "")
        self.assertEqual(self.show(session_id="../x", model={"display_name": "Opus"}, rate_limits=None,
                                   context_window={"total_input_tokens": 0, "used_percentage": None}), "Opus | ctx 0")

    def test_a_folder_in_a_repository_shows_its_own_branch(self):
        one, two = self.repo("One", "AAA"), self.repo("Two")
        git("-C", str(two), "switch", "-q", "-c", "other")
        settings.write_json(context.folder() / "s1", {"team": "AAA", "folder": "One", "main": str(one)})
        self.assertEqual(self.show(session_id="s1", cwd=str(two)), "AAA | other")
        git("-C", str(two), "switch", "-q", "--detach")
        self.assertEqual(self.show(session_id="s1", cwd=str(two)), "AAA")

    def test_install_and_remove_leave_the_other_settings_alone(self):
        self.settings(theme="dark \u2014 mine")
        self.run_command("statusline", "install")
        self.run_command("statusline", "install")
        self.assertEqual(self.settings()["statusLine"], {"type": "command", "command": statusline.command()})
        self.assertIn("\u2014", statusline.claude_settings().read_text(encoding="utf-8"))
        self.assertEqual(statusline.state(), (True, "RZ's"))
        self.run_command("statusline", "remove")
        self.assertEqual(self.settings(), {"theme": "dark \u2014 mine"})
        self.assertFalse(statusline.script().exists())

    def test_your_own_is_replaced_only_when_asked_and_comes_back(self):
        mine = {"type": "command", "command": "bash mine.sh", "padding": 1}
        self.settings(statusLine=mine)
        with self.assertRaisesRegex(Problem, "bash mine.sh"):
            self.run_command("statusline", "install")
        with self.assertRaisesRegex(Problem, "Nothing changed"):
            self.run_command("statusline", "remove")
        self.assertEqual(self.settings(), {"statusLine": mine})
        self.assertFalse(statusline.script().exists())
        self.assertIsNone(statusline.state()[0])
        self.run_command("statusline", "install", "--replace")
        self.run_command("statusline", "install")       # an update keeps the one to put back
        self.assertTrue(statusline.is_ours(self.settings()["statusLine"]))
        self.run_command("statusline", "remove")
        self.assertEqual(self.settings(), {"statusLine": mine})

    def test_an_old_copy_is_noticed(self):
        statusline.install(False)
        statusline.script().write_text("old", encoding="utf-8")
        self.assertRegex(statusline.state()[1], "out of date")
        statusline.install(False)
        self.assertTrue(statusline.state()[0])

    def shells(self):
        """The ones Claude Code may run the command in, as the start of a command line."""
        if os.name != "nt":
            return [[path, "-c"] for path in [shutil.which("bash")] if path]
        # Not the bash on PATH, which can be WSL's. Git's own is in the folder above its mingw64/libexec/git-core.
        core = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
        bash = Path(core).parents[2] / "bin" / "bash.exe"
        found = [[str(bash), "-c"]] if bash.exists() else []
        return found + [[path, "-NoProfile", "-Command"] for path in map(shutil.which, ("pwsh", "powershell")) if path]

    def check_the_installed_command_runs(self, home):
        shells = self.shells()
        if not shells:
            self.skipTest("no shell")
        with mock.patch.dict(os.environ, {"RZ_WORKFLOW_HOME": str(self.tmp / home)}):
            statusline.install(False)
            self.assertEqual(statusline.state(), (True, "RZ's"))
            command = self.settings()["statusLine"]["command"]
            for words in shells:
                with self.subTest(shell=words[0], command=command):
                    result = subprocess.run([*words, command], input='{"model": {"display_name": "Op\u00fcs"}}'.encode(),
                                            capture_output=True)
                    self.assertIn("Op\u00fcs".encode(), result.stdout, result.stderr)
            statusline.remove()

    def test_the_installed_command_runs(self):
        for home in ("home", "my home"):
            self.check_the_installed_command_runs(home)

    def test_it_runs_when_the_path_to_python_needs_quotes(self):
        for name in ("my python", "o'python"):
            folder = self.tmp / name
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)], check=True)
            python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            with mock.patch.object(sys, "executable", str(python)):
                for home in ("home", "my home", "o'home"):
                    self.check_the_installed_command_runs(home)


class Setup(Case):
    def test_init_fills_in_the_name_and_never_overwrites(self):
        path = self.repo("New")
        mine = path / ".claude" / "workflow" / "linear.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine")
        self.run_command("init", cwd=path)
        self.assertEqual(mine.read_text(), "mine")
        self.assertIn("Setting up New", (mine.parent / "SETUP.md").read_text())
        self.assertNotRegex("".join(p.read_text(encoding="utf-8") for p in mine.parent.iterdir()), r"{{(REPO|VERSION)}}")

    def test_doctor_lists_what_is_missing_and_then_nothing(self):
        path = self.repo("One", "AAA", localSettings={"test-repo": {"type": "repository"}})
        self.patch(mock.patch.object(doctor.shutil, "which", return_value="/bin/x"))
        self.patch(mock.patch.object(terminals, "detect", return_value=None))
        self.patch(mock.patch.object(settings, "linear_key_file", return_value=self.tmp / "key"))
        code, out = self.run_command("doctor", cwd=path)
        self.assertEqual((code, out.count("TODO")), (1, 7), out)    # root, three files, key, archiving, test-repo
        settings.set_me("root", str(self.root))
        settings.set_me("approve-archive", "no")
        (self.tmp / "key").write_text("k")
        for name in ("SETUP.md", "verify.md", "commit.md"):
            shutil.copy(ROOT / "templates" / "repo" / name, path / ".claude" / "workflow")
        settings.set_local(repos.load(path), "test-repo", str(self.repo("Other")))
        code, out = self.run_command("doctor", cwd=path)
        self.assertEqual(code, 0, out)

    def test_doctor_names_a_missing_stage(self):
        path = self.repo("One", "AAA")
        text = (ROOT / "templates" / "repo" / "verify.md").read_text(encoding="utf-8")
        (path / ".claude" / "workflow" / "verify.md").write_text(text.replace("## 5. Mutation checks", "## 5. Mutants"))
        checks = {what: (good, detail) for good, what, detail in doctor.repository(repos.load(path))}
        self.assertEqual(checks["verify.md"], (False, "no section called 5. Mutation checks"))

    def test_the_verify_skill_and_doctor_name_the_same_stages(self):
        skill = (ROOT / "skills" / "verify" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(tuple(re.findall(r"^## (\d\. .+)$", skill, flags=re.M)), doctor.STAGES)

    def test_doctor_reports_a_plugin_too_old_for_the_repository(self):
        path = self.repo("One", "AAA", workflowVersion="99.0.0")
        checks = {what: good for good, what, _ in doctor.repository(repos.load(path))}
        self.assertFalse(checks["workflow version"])


class Platforms(unittest.TestCase):
    """Both platforms' files, read rather than run: neither system can run the other's."""
    FOLDER = Path(platforms.__file__).parent

    def names(self, tree):
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                yield node.name
            elif isinstance(node, ast.Assign):
                yield from (target.id for target in node.targets if isinstance(target, ast.Name))

    def test_every_part_is_there_for_both(self):
        for part, needed in platforms.PARTS.items():
            for name in platforms.NAMES:
                with self.subTest(part=part, platform=name):
                    tree = ast.parse((self.FOLDER / f"{name}_{part}.py").read_text(encoding="utf-8"))
                    self.assertLessEqual(set(needed), set(self.names(tree)))

    def test_what_they_import_from_the_plugin_exists(self):
        """A change to a shared module can break the other platform's file, which nothing here would run."""
        for file in self.FOLDER.glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.ImportFrom) or not node.level:
                    continue
                folder = self.FOLDER if node.level == 1 else self.FOLDER.parent
                source = folder / (f"{node.module}.py" if node.module else "__init__.py")
                there = set(self.names(ast.parse(source.read_text(encoding="utf-8"))))
                for alias in node.names:
                    with self.subTest(file=file.name, imports=alias.name):
                        self.assertTrue(alias.name in there or (not node.module and (folder / f"{alias.name}.py").exists()))

    def test_nothing_else_asks_which_platform_it_is(self):
        for file in (ROOT / "scripts" / "rzworkflow").glob("*.py"):
            self.assertNotRegex(file.read_text(encoding="utf-8"), r"sys\.platform|os\.name|import (winreg|msvcrt)", file.name)


class Shipped(unittest.TestCase):
    def test_nothing_shared_names_a_repository_or_a_machine(self):
        for file in [*(ROOT / "skills").rglob("*.md"), *(ROOT / "templates").rglob("*")]:
            if file.is_file() and file.suffix != ".pyc":
                found = re.search(r"/home/|C:\\|\bRZ[EG]\b|RZGit|sync-workflow", file.read_text(encoding="utf-8"))
                self.assertIsNone(found, f"{file}: {found}")


if __name__ == "__main__":
    unittest.main()
