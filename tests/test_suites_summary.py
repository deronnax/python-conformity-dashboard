import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import test_suites


def raw(runtime, tests, tracebacks=None, status="completed"):
    return {"suite": "django", "project": "Django", "version": "5.2.19", "runtime": runtime, "status": status,
            "duration": 90, "detail": "", "note": "", "tests": tests, "tracebacks": tracebacks or {}}


def quick_watch(process, results, finished, stalled, limit):
    """watch_progress with a limit of 2 s, checked often."""
    return WATCH_PROGRESS(process, results, finished, stalled, limit=2, interval=0.2)


WATCH_PROGRESS = test_suites.watch_progress


class OutcomeTests(unittest.TestCase):
    def test_the_most_severe_outcome_of_a_test_is_kept(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, "results.jsonl")
            lines = [{"id": "a.T.test", "status": "failure", "traceback": "AssertionError: 1 != 2"},
                     {"id": "a.T.test", "status": "error", "traceback": "TypeError: boom"},
                     {"id": "a.T.other", "status": "passed"}]
            path.write_text("\n".join(map(json.dumps, lines)) + "\n{truncated", encoding="utf-8")
            tests, tracebacks = test_suites.read_outcomes(path)
        self.assertEqual(tests, {"a.T.test": "error", "a.T.other": "passed"})
        self.assertEqual(tracebacks["a.T.test"], "TypeError: boom")

    def test_reads_the_app_of_a_test_and_of_a_class_setup(self):
        self.assertEqual(test_suites.app("queries.tests.Queries1Tests.test_ticket"), "queries")
        self.assertEqual(test_suites.app("setUpClass (file_storage.tests.FileLikeObjectTestCase)"), "file_storage")

    def test_the_message_is_the_last_line_without_addresses(self):
        self.assertEqual(test_suites.message("Traceback\n  File x\nTypeError: <obj at 0x7f00ab>\n"),
                         "TypeError: <obj at 0x…>")

    def test_the_output_tail_skips_java_frames(self):
        output = "Ran 10 tests\njava.lang.IllegalStateException: boom\n" + "\tat com.oracle.Frame.call(Frame.java:1)\n" * 500
        self.assertEqual(test_suites.output_tail(output, lines=2), "Ran 10 tests\njava.lang.IllegalStateException: boom")

    def test_a_run_completes_only_with_the_unittest_summary(self):
        tests = {"a.T.one": "passed"}
        finished = "....F\n----\nRan 18196 tests in 215.004s\n\nFAILED (failures=1)\n"
        stopped = ("....EE\nTraceback (most recent call last):\nmultiprocessing.pool.MaybeEncodingError: "
                   "Error sending result\n")
        self.assertEqual(test_suites.final_status("completed", tests, finished), "completed")
        self.assertEqual(test_suites.final_status("completed", tests, stopped), "aborted")
        self.assertEqual(test_suites.final_status("completed", {}, stopped), "blocked")
        self.assertEqual(test_suites.final_status("timeout", tests, stopped), "timeout")

    def test_a_sigterm_keeps_the_outcomes_recorded_so_far(self):
        import signal
        import sys
        import threading
        from unittest import mock

        def prepare(directory):
            tests = directory / "django" / "tests"
            tests.mkdir(parents=True)
            # The suite records one outcome, then sends SIGTERM to the measuring script.
            (tests / "conformity_launcher.py").write_text(
                "import json, os, signal, time\n"
                "with open(os.environ['CONFORMITY_RESULTS'], 'a') as record:\n"
                "    record.write(json.dumps({'id': 'a.T.one', 'status': 'passed'}) + '\\n')\n"
                "print('first test done', flush=True)\n"
                "time.sleep(0.5)  # the script is waiting again: the output above woke it up\n"
                "os.kill(os.getppid(), signal.SIGTERM)\n"
                "time.sleep(60)\n", encoding="utf-8")
            return directory / "django"

        # The system may deliver the signal to any thread. Python runs the handler in the main
        # one, which a signal received elsewhere does not wake: this forces that case.
        done = threading.Event()
        other = threading.Thread(target=done.wait)
        other.start()
        self.addCleanup(other.join)
        self.addCleanup(done.set)
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        self.addCleanup(signal.pthread_sigmask, signal.SIG_SETMASK, mask)
        handler = signal.getsignal(signal.SIGTERM)
        with TemporaryDirectory() as directory, mock.patch.object(test_suites, "prepare_source", prepare):
            raw = test_suites.run("pypy", sys.executable, Path(directory), timeout=20)
        self.assertEqual(raw["status"], "interrupted")
        self.assertEqual(raw["tests"], {"a.T.one": "passed"})
        self.assertIn("first test done", raw["detail"])
        self.assertIn("received SIGTERM after 0 min", raw["detail"])
        self.assertLess(raw["duration"], 10)
        self.assertIs(signal.getsignal(signal.SIGTERM), handler)

    def test_a_timeout_stops_the_suite_and_keeps_all_its_output(self):
        import sys
        from unittest import mock

        def prepare(directory):
            tests = directory / "django" / "tests"
            tests.mkdir(parents=True)
            # The second line comes after the script has waited more than once.
            (tests / "conformity_launcher.py").write_text(
                "import json, os, time\n"
                "with open(os.environ['CONFORMITY_RESULTS'], 'a') as record:\n"
                "    record.write(json.dumps({'id': 'a.T.one', 'status': 'passed'}) + '\\n')\n"
                "print('first line', flush=True)\n"
                "time.sleep(1.5)\n"
                "print('second line', flush=True)\n"
                "time.sleep(60)\n", encoding="utf-8")
            return directory / "django"

        with TemporaryDirectory() as directory, mock.patch.object(test_suites, "prepare_source", prepare):
            raw = test_suites.run("pypy", sys.executable, Path(directory), timeout=4)
        self.assertEqual(raw["status"], "timeout")
        self.assertLess(raw["duration"], 30)
        self.assertEqual(raw["tests"], {"a.T.one": "passed"})
        self.assertEqual(raw["detail"].splitlines()[:2], ["first line", "second line"])

    def test_a_machine_low_on_memory_stops_the_suite_and_keeps_its_outcomes(self):
        import sys
        from unittest import mock

        def prepare(directory):
            tests = directory / "django" / "tests"
            tests.mkdir(parents=True)
            (tests / "conformity_launcher.py").write_text(
                "import json, os, time\n"
                "with open(os.environ['CONFORMITY_RESULTS'], 'a') as record:\n"
                "    record.write(json.dumps({'id': 'a.T.one', 'status': 'passed'}) + '\\n')\n"
                "print('first test done', flush=True)\n"
                "time.sleep(60)\n", encoding="utf-8")
            return directory / "django"

        memory = iter([4000, 300])
        with TemporaryDirectory() as directory, mock.patch.object(test_suites, "prepare_source", prepare), \
                mock.patch.object(test_suites, "available_megabytes", lambda: next(memory, 300)):
            raw = test_suites.run("pypy", sys.executable, Path(directory), timeout=50)
        self.assertEqual(raw["status"], "outOfMemory")
        self.assertEqual(raw["tests"], {"a.T.one": "passed"})
        self.assertIn("first test done", raw["detail"])
        self.assertIn("had 300 MB of memory left after 0 min", raw["detail"])
        self.assertLess(raw["duration"], 30)


    def test_a_suite_without_progress_is_stopped_and_keeps_its_outcomes(self):
        import sys
        from unittest import mock

        # The main process stops on an error without exiting, as GraalPy 25.6's did.
        def prepare(directory):
            tests = directory / "django" / "tests"
            tests.mkdir(parents=True)
            (tests / "conformity_launcher.py").write_text(
                "import json, os, time\n"
                "with open(os.environ['CONFORMITY_RESULTS'], 'a') as record:\n"
                "    record.write(json.dumps({'id': 'a.T.one', 'status': 'passed'}) + '\\n')\n"
                "print('java.lang.ClassCastException: PNone cannot be cast', flush=True)\n"
                "print('\\tat com.oracle.Frame.call(Frame.java:1)', flush=True)\n"
                "print('\\tSuppressed: Attached Guest Language Frames (23)', flush=True)\n"
                "time.sleep(60)\n", encoding="utf-8")
            return directory / "django"

        with TemporaryDirectory() as directory, mock.patch.object(test_suites, "prepare_source", prepare), \
                mock.patch.object(test_suites, "watch_progress", quick_watch):
            raw = test_suites.run("graalpy", sys.executable, Path(directory), timeout=50)
        self.assertEqual(raw["status"], "stalled")
        self.assertEqual(raw["tests"], {"a.T.one": "passed"})
        self.assertLess(raw["duration"], 30)
        detail = raw["detail"].splitlines()
        self.assertEqual(detail[-2], "java.lang.ClassCastException: PNone cannot be cast")
        self.assertEqual(detail[-1], "No test finished during 0 min: the suite was stopped after 0 min.")

    def test_a_suite_that_keeps_finishing_tests_is_not_stopped(self):
        import sys
        from unittest import mock

        def prepare(directory):
            tests = directory / "django" / "tests"
            tests.mkdir(parents=True)
            (tests / "conformity_launcher.py").write_text(
                "import json, os, time\n"
                "for number in range(6):\n"
                "    with open(os.environ['CONFORMITY_RESULTS'], 'a') as record:\n"
                "        record.write(json.dumps({'id': f'a.T.test{number}', 'status': 'passed'}) + '\\n')\n"
                "    time.sleep(1)\n"
                "print('Ran 6 tests in 6.0s')\n", encoding="utf-8")
            return directory / "django"

        with TemporaryDirectory() as directory, mock.patch.object(test_suites, "prepare_source", prepare), \
                mock.patch.object(test_suites, "watch_progress", quick_watch):
            raw = test_suites.run("graalpy", sys.executable, Path(directory), timeout=50)
        self.assertEqual(raw["status"], "completed")
        self.assertEqual(len(raw["tests"]), 6)


class LauncherOptionTests(unittest.TestCase):
    def test_options_are_set_only_where_the_launcher_reads_them(self):
        """GraalPy 24.2 reads GRAAL_PYTHON_ARGS; GraalPy 25 appends it to sys.argv."""
        import os
        import sys
        with TemporaryDirectory() as directory:
            appends = Path(directory, "appends")
            appends.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@" "$GRAAL_PYTHON_ARGS"\n', encoding="utf-8")
            appends.chmod(0o755)
            environment = {"PATH": os.environ["PATH"]}
            self.assertTrue(test_suites.reads_launcher_options(sys.executable, environment, "--option"))
            self.assertFalse(test_suites.reads_launcher_options(str(appends), environment, "--option"))
        self.assertNotIn("GRAAL_PYTHON_ARGS", environment)


class LauncherTests(unittest.TestCase):
    def test_runs_runtests_in_its_own_module(self):
        """The launcher stands in for a missing gc.set_threshold and runs runtests.py as __main__.
        Processes started with spawn run the launcher again, not runtests.py, so they get the no-op too."""
        import subprocess
        import sys
        with TemporaryDirectory() as directory:
            Path(directory, "conformity_launcher.py").write_text(test_suites.LAUNCHER, encoding="utf-8")
            Path(directory, "runtests.py").write_text(
                "import gc, os\nfrom multiprocessing import spawn\ngc.set_threshold(100)\n"
                "if __name__ == '__main__':\n"
                "    print(os.path.basename(spawn.get_preparation_data('worker')['init_main_from_path']))\n",
                encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, "-c", "import gc, runpy; del gc.set_threshold; "
                 "runpy.run_path('conformity_launcher.py', run_name='__main__')"],
                cwd=directory, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.stdout.strip(), "conformity_launcher.py", completed.stderr)


class SummaryTests(unittest.TestCase):
    def test_counts_tests_that_pass_on_cpython_only(self):
        cpython = raw("cpython", {"a.T.one": "passed", "a.T.two": "passed", "b.T.three": "failure", "b.T.four": "passed"},
                      {"b.T.three": "AssertionError: machine"})
        pypy = raw("pypy", {"a.T.one": "error", "a.T.two": "error", "b.T.three": "failure"},
                   {"a.T.one": "TypeError: boom", "a.T.two": "TypeError: boom", "b.T.three": "AssertionError: machine"})
        summary = test_suites.summarize({"cpython": cpython, "pypy": pypy})
        outcome = summary["outcomes"]["pypy"]
        self.assertEqual(summary["tests"], 4)
        self.assertEqual((outcome["differences"], outcome["notRun"]), (2, 1))
        self.assertEqual(outcome["groups"], [{"app": "a", "status": "error", "message": "TypeError: boom", "count": 2,
                                              "examples": ["a.T.one", "a.T.two"], "traceback": "TypeError: boom"}])
        self.assertEqual(summary["outcomes"]["cpython"]["groups"][0]["message"], "AssertionError: machine")

    def test_no_comparison_without_a_completed_cpython_run(self):
        summary = test_suites.summarize({"cpython": raw("cpython", {}, status="timeout"),
                                         "pypy": raw("pypy", {"a.T.one": "error"})})
        self.assertNotIn("differences", summary["outcomes"]["pypy"])

    def test_only_the_largest_groups_are_kept(self):
        tests = {f"app{index}.T.test": "error" for index in range(test_suites.GROUP_LIMIT + 5)}
        tests["app0.T.second"] = "error"
        cpython = raw("cpython", dict.fromkeys(tests, "passed"))
        summary = test_suites.summarize({"cpython": cpython, "pypy": raw("pypy", tests)})
        outcome = summary["outcomes"]["pypy"]
        self.assertEqual(len(outcome["groups"]), test_suites.GROUP_LIMIT)
        self.assertEqual(outcome["groups"][0]["count"], 2)
        self.assertEqual((outcome["hiddenGroups"], outcome["hiddenTests"]), (5, 5))

    def test_loads_the_runs_of_one_version(self):
        with TemporaryDirectory() as directory:
            for name, runtime in (("suite-3.12-cpython", "cpython"), ("suite-3.12-pypy", "pypy"), ("suite-3.11-pypy", "pypy")):
                Path(directory, name).mkdir()
                Path(directory, name, "suite.json").write_text(json.dumps(raw(runtime, {"a.T.one": "passed"})))
            suites = test_suites.load(directory, "3.12")
        self.assertEqual(list(suites[0]["outcomes"]), ["cpython", "pypy"])
        self.assertEqual(test_suites.load(directory, "3.13"), [])
