"""The limits around a test run (scripts/rzworkflow/limits.py), with small runners that hang, crash or fill the memory."""
import importlib
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_commands import Commands
from tests.test_workflow import ROOT
from rzworkflow import Problem, commands, limits

TEMPLATE = ROOT / "templates" / "repo" / "test_progress.py"
# A runner as the repositories have them: it starts the tests in a second process and outlives them
RUNNER = """import ctypes, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_progress import Progress, exit_code
what = sys.argv[1]
if what != "inside":
    code = subprocess.run([sys.executable, __file__, "inside", what]).returncode
    print("the runner goes on", flush=True)
    sys.exit(exit_code(code) if what != "eat" else 1)
what = sys.argv[2]
if what == "early": time.sleep(60)
with Progress(total=6) as progress:
    for n in range(6):
        progress.start_test(f"Tests.test_{n}")
        if what == "slow": time.sleep(0.8)
        if n == 2 and what == "hang":
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", sys.argv[3] if sys.argv[3:] else ""],
                             start_new_session=True)
            time.sleep(60)
        if n == 2 and what == "crash":
            if sys.platform != "win32":
                import resource
                resource.setrlimit(resource.RLIMIT_CORE, (1, 1))     # 1: no crash report on the desktop
            else:
                import faulthandler
                faulthandler._read_null()     # there ctypes turns a bad read into an OSError
            ctypes.string_at(0)
        if n == 2 and what == "eat":
            kept = []
            while True: kept.append(bytearray(8 << 20))
        progress.step()
    if what.isdigit(): sys.exit(int(what))
"""
STALL = {"stallMinutes": 0.04}     # 2.4 s


def capped():
    if sys.platform == "win32":
        return True
    from rzworkflow.linux_cage import Scope
    return Scope(limits.GB).works()


class Limited(Commands):
    def runner(self, **limited):
        path = self.make(test={"command": ["tools/runner.py"], "limits": limited})
        (path / "tools" / "runner.py").write_text(RUNNER)
        (path / "tools" / "test_progress.py").write_bytes(TEMPLATE.read_bytes())
        return path

    def ends(self, what, code, message, **limited):
        out = self.real("test", what, cwd=self.runner(**limited))
        self.assertEqual((out.returncode, out.stdout.splitlines()[-1:]), (code, [message] if message else []),
                         out.stdout + out.stderr)
        return out


class Runs(Limited):
    def test_a_slow_run_is_not_stopped(self):
        start = time.monotonic()
        self.ends("slow", 0, "the runner goes on", **STALL)
        self.assertGreater(time.monotonic() - start, STALL["stallMinutes"] * 60)

    def test_a_hang_ends_and_names_the_test(self):
        out = self.ends("hang", 124, "=== stopped: no test finished for 0.04 minutes, in Tests.test_2 (2 of 6 finished)", **STALL)
        self.assertNotIn("goes on", out.stdout)

    def test_a_hang_before_the_first_test(self):
        self.ends("early", 124, "=== stopped: no test finished for 0.04 minutes, before the first test finished", **STALL)

    def test_a_crash_is_named_with_its_test(self):
        name = "0xc0000005" if sys.platform == "win32" else "SIGSEGV"
        self.ends("crash", 3, f"=== crashed ({name}), in Tests.test_2 (2 of 6 finished)", **STALL)

    def test_too_much_memory_ends_the_runner_too(self):
        if not capped():
            self.skipTest("no memory cap here")
        out = self.ends("eat", 137, "=== out of memory: over 0.3 GB, in Tests.test_2 (2 of 6 finished)", memoryGB=0.3)
        if sys.platform != "win32":     # there the process may see the refusal before the job is ended
            self.assertNotIn("goes on", out.stdout)

    def test_any_other_exit_code_is_the_runners_own(self):
        for code in (0, 1, 2):
            with self.subTest(code):
                out = self.real("test", str(code), cwd=self.one if hasattr(self, "one") else self.keep())
                self.assertEqual((out.returncode, out.stdout, out.stderr), (code, "the runner goes on\n", ""))

    def keep(self):
        self.one = self.runner(**STALL, memoryGB=1)
        return self.one


class Trees(Limited):
    """What a stopped run started is gone too, even in a session of its own."""

    def check(self, **limited):
        mark, start = self.root / "mark", time.monotonic()
        out = self.real("test", "hang", cwd=self.marked(mark, **limited))
        self.assertEqual(out.returncode, 124, out.stdout + out.stderr)
        # What's left holds the output open, and would have ended by itself after a minute
        self.assertLess(time.monotonic() - start, 30)
        if sys.platform != "win32":
            left = subprocess.run(["pgrep", "-f", str(mark)], capture_output=True, text=True).stdout
            self.assertEqual(left, "")
        return out

    def marked(self, mark, **limited):
        path = self.runner(**limited)
        runner = path / "tools" / "runner.py"
        runner.write_text(RUNNER.replace('sys.argv[3] if sys.argv[3:] else ""', repr(str(mark))))
        return path

    def test_with_a_memory_cap(self):
        self.check(**STALL, memoryGB=1)

    def test_without_one(self):
        self.check(**STALL)

    @unittest.skipIf(sys.platform == "win32", "Windows always has a cap")
    def test_where_there_is_no_systemd_it_says_so_and_goes_on(self):
        with mock.patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS="unix:path=/nowhere", XDG_RUNTIME_DIR="/nowhere"):
            self.assertIn("no memory cap", self.check(**STALL, memoryGB=1).stderr)


class Cages(unittest.TestCase):
    def test_each_platforms_cage_loads_on_both(self):
        """A shared module's change can break the other platform's cage, which nothing here would run."""
        for name in ("linux_cage", "windows_cage"):
            with self.subTest(name):
                self.assertTrue(callable(importlib.import_module(f"rzworkflow.{name}").cage))


class Watching(unittest.TestCase):
    def test_the_machines_sleep_is_not_the_tests(self):
        """One long step on the clock, as after a night's sleep, isn't a stall; many short ones are."""
        def stalls(steps):
            clock = iter([0, *steps])
            process = mock.Mock()
            process.wait.side_effect = [subprocess.TimeoutExpired("x", 1)] * len(steps) + [0]
            with mock.patch.object(limits.time, "monotonic", lambda: next(clock)):
                return limits.watch(process, mock.Mock(**{"full.return_value": False}), Path("nowhere"), 60)[0]
        self.assertFalse(stalls([1, 30000, 30001]))
        self.assertTrue(stalls(range(1, 62)))

    def test_where_it_was(self):
        for progress, text in (({"test": "a", "last": "b", "done": 1, "total": 2}, "in a (1 of 2 finished)"),
                               ({"last": "b", "done": 1, "total": 2}, "after b (1 of 2 finished)"),
                               ({"done": 1, "total": 2}, "after a test (1 of 2 finished)"),
                               ({}, "before the first test finished")):
            self.assertEqual(limits.at(progress), text)


class Config(unittest.TestCase):
    def test_a_mistake_is_named(self):
        for value in ({}, [], 5, {"stall": 5}, {"stallMinutes": 0}, {"memoryGB": "6G"}, {"memoryGB": True}):
            with self.subTest(value), self.assertRaisesRegex(Problem, r"commands\.x in config\.json: '"):
                commands.parse("x", {"command": ["a"], "limits": value})
        self.assertEqual(commands.parse("x", {"command": ["a"], "limits": {"memoryGB": 6}}).limits, limits.Limits(0, 6))


class Reporting(unittest.TestCase):
    """test_progress.py's file for the limits: always up to date, and whole."""

    def test_every_call_is_written_at_once(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location("test_progress_template", TEMPLATE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "p.json")
            with mock.patch.dict(os.environ, {limits.PROGRESS: str(file)}):
                os.environ.pop("LANE_DIR", None)
                with module.Progress(total=3) as progress:
                    for name in ("é" * 300, "🔷" * 300, "short"):     # the second is too long beside the first
                        progress.start_test(name)
                        self.assertTrue(name.startswith(limits.read(file)["test"]))
                        progress.step()
                        self.assertEqual(limits.read(file)["test"], "")
                        self.assertEqual(file.stat().st_size, module.RECORD)
            self.assertEqual(json.loads(file.read_text(encoding="utf-8"))["done"], 3)     # rz-workflow removes it


if __name__ == "__main__":
    unittest.main()
