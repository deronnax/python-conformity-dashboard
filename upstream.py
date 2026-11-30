"""Run one selected CPython test using the target interpreter's stdlib."""

import _imp
import contextlib
import importlib.machinery
import io
import json
import sys
import traceback
import unittest


class ReferenceTests:
    """Finds the test package in the CPython sources only. RustPython freezes its own,
    modified copy into the binary, and frozen modules come before sys.path."""

    def __init__(self, root):
        self.root = root

    def find_spec(self, name, path=None, target=None):
        if name == "test":
            return importlib.machinery.PathFinder.find_spec(name, [self.root])
        if name.startswith("test."):
            return importlib.machinery.PathFinder.find_spec(name, path)
        return None


def keep_frozen_stdlib():
    """import_fresh_module turns frozen modules off, to import the source files of the
    standard library. RustPython freezes its whole standard library into the binary and
    has no source files: it keeps its frozen modules, which also run afresh on import."""
    if importlib.machinery.PathFinder.find_spec("os") is None and hasattr(_imp, "_override_frozen_modules_for_tests"):
        _imp._override_frozen_modules_for_tests = lambda override: None


def load_failure(detail):
    """A test module that CPython compiles and the interpreter rejects is a difference,
    not a blocked measurement."""
    lines = detail.strip().splitlines()
    return "error" if lines and lines[-1].startswith("SyntaxError") else "blocked"


def run_test(test_id):
    loader = unittest.TestLoader()
    try:
        suite = loader.loadTestsFromName(test_id)
    except unittest.SkipTest as exc:
        return "skipped", str(exc)
    except Exception:
        detail = traceback.format_exc()
        return load_failure(detail), detail
    if loader.errors:
        detail = "\n".join(loader.errors)
        return load_failure(detail), detail
    if suite.countTestCases() != 1:
        return "blocked", "Expected one test."

    outcome = unittest.TestResult()
    suite.run(outcome)
    if outcome.errors:
        return "error", outcome.errors[0][1]
    if outcome.failures:
        return "different", outcome.failures[0][1]
    if outcome.skipped or outcome.expectedFailures:
        return "skipped", str((outcome.skipped or outcome.expectedFailures)[0][1])
    if outcome.unexpectedSuccesses or outcome.testsRun != 1:
        return "blocked", "The test harness did not confirm execution."
    return "passed", ""


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    sys.meta_path.insert(0, ReferenceTests(sys.argv[1]))
    keep_frozen_stdlib()
    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        status, detail = run_test(sys.argv[2])
    outcome = {"status": status, "detail": detail or log.getvalue()}
    print(json.dumps(outcome))
