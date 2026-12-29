"""Tests on scratch folders and repositories. They never touch the user's settings, profile, Claude or Linear."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import workflow  # noqa: E402
from rzeworkflow import Problem, archive, coordinate, doctor, repos, settings, shell, terminals  # noqa: E402


def git(*args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.root = self.tmp / "my repos"
        self.root.mkdir()
        self.patch(mock.patch.dict(os.environ, {"RZE_WORKFLOW_HOME": str(self.tmp / "home")}))
        os.environ.pop("RZE_WORKFLOW_DEV", None)
        os.environ.pop("CLAUDECODE", None)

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

    def test_opens_both_in_the_root_pointed_at_the_repository(self):
        self.terminal.open.side_effect = lambda title, *rest: self.up.return_value.add(title)
        code, out = self.run_command("coordinate", "aaa")
        self.assertEqual((code, out.count("started")), (0, 2))
        titles = [c.args[0] for c in self.terminal.open.call_args_list]
        self.assertEqual(titles, ["Lane Coordinator", "Task Coordinator"])
        _, folder, command, _ = self.terminal.open.call_args_list[0].args
        self.assertEqual(folder, self.root)
        self.assertEqual(command[-1], "/rze:project-context AAA")
        self.assertTrue(Path(command[command.index("--append-system-prompt-file") + 1]).is_file())

    def test_skips_one_that_is_running(self):
        self.up.return_value = {"Lane Coordinator", "Task Coordinator"}
        code, out = self.run_command("coordinate", "AAA")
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
        code, out = self.run_command("coordinate", "AAA")
        self.assertEqual((code, out.count("/rze:project-context AAA")), (1, 2))

    def test_here_refuses_inside_claude(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.assertRaisesRegex(Problem, "from a shell"):
            self.run_command("coordinate", "AAA", "here")

    def test_a_new_tab_does_not_inherit_this_session(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "x", "KEEP": "y"}):
            env = coordinate.clean_environment()
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)
        self.assertEqual(env["KEEP"], "y")


class Terminals(Case):
    def test_windows_terminal_escapes_its_separator(self):
        arguments = terminals.WindowsTerminal.arguments("T", Path("a;b"), ["run", "x;y"])
        self.assertIn("a\\;b", arguments)
        self.assertEqual(arguments[-1], "x\\;y")

    def test_the_print_setting_wins(self):
        settings.set_me("terminal", "print")
        self.assertIsNone(terminals.detect())

    def test_konsole_sends_the_command_again_only_when_nothing_started(self):
        for started, sent in (([True], 1), ([False] * 10 + [True], 2)):
            konsole = terminals.Konsole()
            with mock.patch.object(konsole, "call", return_value="7") as call, \
                    mock.patch.object(konsole, "running", side_effect=started), \
                    mock.patch.object(terminals.time, "sleep"), \
                    mock.patch.dict(os.environ, {"KONSOLE_DBUS_WINDOW": "/Windows/1"}):
                konsole.open("Lane", Path("/r"), ["claude", "two words"], {})
            runs = [c.args for c in call.call_args_list if "runCommand" in c.args]
            self.assertEqual(runs, [("/Sessions/7", "runCommand", "claude 'two words'")] * sent)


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


class Shell(Case):
    def use(self, kind, path):
        self.patch(mock.patch.object(shell, "profile", return_value=(kind, path)))
        return path

    def test_installing_twice_then_removing_leaves_the_profile_as_it_was(self):
        for before in (b"# mine\r\nSet-Location C:\\\r\n", b"# mine\n", b""):
            path = self.use("powershell", self.tmp / "profile.ps1")
            path.write_bytes(before)
            shell.install()
            once = path.read_bytes()
            self.assertTrue(shell.installed())
            if before:
                self.assertEqual(b"\r\n" in once, b"\r\n" in before)
            shell.install()
            self.assertEqual(path.read_bytes(), once)
            shell.remove()
            self.assertEqual(path.read_bytes(), before)

    def test_refuses_a_profile_with_its_own_claude(self):
        for line in ("function claude {\n}\n", "claude() { :; }\n", "alias claude='x'\n"):
            path = self.use("bash", self.tmp / "rc")
            path.write_text(line)
            with self.assertRaisesRegex(Problem, "already defines"):
                shell.install()
            self.assertEqual(path.read_text(), line)

    def fake(self):
        """A claude and a launcher that print their arguments."""
        folder = self.tmp / "it's here"
        folder.mkdir()
        show = folder / "show.py"
        show.write_text("import sys; print(sys.argv[1], sys.argv[2:])")
        (folder / "claude").write_text(f"#!/bin/sh\nexec '{Path(sys.executable).as_posix()}' \"$(dirname \"$0\")/show.py\" claude \"$@\"\n")
        (folder / "claude").chmod(0o755)
        (folder / "claude.cmd").write_text(f'@"{sys.executable}" "%~dp0show.py" claude %*\n')
        launch = folder / "launch.py"
        launch.write_text("import sys; print('launch', sys.argv[1:])")
        self.patch(mock.patch.object(shell, "launcher", return_value=launch))
        return folder, {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}

    @unittest.skipUnless(shutil.which("pwsh"), "needs PowerShell 7")
    def test_the_powershell_function(self):
        folder, env = self.fake()
        script = self.tmp / "t.ps1"
        script.write_text(shell.block("powershell") + "claude --coordinate RZG\nclaude mcp add x -- npx -y foo\n"
                          "claude -p 'two words' -- z\nclaude\n", encoding="utf-8")
        out = subprocess.run(["pwsh", "-NoProfile", "-File", str(script)], env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.splitlines(), [
            "launch ['RZG']", "claude ['mcp', 'add', 'x', '--', 'npx', '-y', 'foo']",
            "claude ['-p', 'two words', '--', 'z']", "claude []"], out.stderr)

    @unittest.skipIf(os.name == "nt", "a POSIX shell's own system")
    def test_the_posix_function(self):
        folder, env = self.fake()
        script = shell.block("bash") + "claude --coordinate RZG\nclaude mcp add x -- 'two words'\n"
        for name in filter(shutil.which, ("bash", "zsh")):
            out = subprocess.run([name, "-c", script], env=env, capture_output=True, text=True)
            self.assertEqual(out.stdout.splitlines(),
                             ["launch ['RZG']", "claude ['mcp', 'add', 'x', '--', 'two words']"], out.stderr)


class Setup(Case):
    def test_init_fills_in_the_name_and_never_overwrites(self):
        path = self.repo("New")
        mine = path / ".claude" / "workflow" / "linear.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine")
        self.run_command("init", cwd=path)
        self.assertEqual(mine.read_text(), "mine")
        self.assertIn("Setting up New", (mine.parent / "SETUP.md").read_text())
        self.assertNotIn("{{", "".join(p.read_text() for p in mine.parent.iterdir()))

    def test_doctor_lists_what_is_missing_and_then_nothing(self):
        path = self.repo("One", "AAA", localSettings={"test-repo": {"type": "repository"}})
        self.patch(mock.patch.object(shell, "profile", side_effect=Problem("not here")))
        self.patch(mock.patch.object(doctor.shutil, "which", return_value="/bin/x"))
        self.patch(mock.patch.object(terminals, "detect", return_value=None))
        self.patch(mock.patch.object(settings, "linear_key_file", return_value=self.tmp / "key"))
        code, out = self.run_command("doctor", cwd=path)
        self.assertEqual((code, out.count("TODO")), (1, 5), out)    # root, SETUP.md, key, archiving, test-repo
        settings.set_me("root", str(self.root))
        settings.set_me("approve-archive", "no")
        (self.tmp / "key").write_text("k")
        (path / ".claude" / "workflow" / "SETUP.md").write_text("")
        settings.set_local(repos.load(path), "test-repo", str(self.repo("Other")))
        code, out = self.run_command("doctor", cwd=path)
        self.assertEqual(code, 0, out)

    def test_the_shell_command_is_optional(self):
        with mock.patch.object(shell, "installed", return_value=False):
            checks = {what: good for good, what, _ in doctor.machine(self.root)}
        self.assertIsNone(checks["claude --coordinate"])

    def test_doctor_reports_a_plugin_too_old_for_the_repository(self):
        path = self.repo("One", "AAA", workflowVersion="99.0.0")
        checks = {what: good for good, what, _ in doctor.repository(repos.load(path))}
        self.assertFalse(checks["workflow version"])


class Shipped(unittest.TestCase):
    def test_nothing_shared_names_a_repository_or_a_machine(self):
        for file in [*(ROOT / "skills").rglob("*.md"), *(ROOT / "templates").rglob("*")]:
            if file.is_file():
                found = re.search(r"/home/|C:\\|\bRZ[EG]\b|RZGit|sync-workflow", file.read_text(encoding="utf-8"))
                self.assertIsNone(found, f"{file}: {found}")


if __name__ == "__main__":
    unittest.main()
