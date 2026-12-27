import json
import os
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import test_suites


class RemoteTestResult(unittest.TestResult):
    """The part of Django's class that the runner extends: it raises when an error cannot be pickled."""

    def __init__(self):
        super().__init__()
        self.events = []

    def _confirm_picklable(self, obj):
        pickle.loads(pickle.dumps(obj))

    def _exc_info_to_string(self, err, test):
        return ""

    def record(self, name, *args):
        self._confirm_picklable(args)
        self.events.append((name, *args))

    def addError(self, test, err):
        self.record("addError", err)

    def addFailure(self, test, err):
        self.record("addFailure", err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.record("addSubTest", subtest.description, err)


class Sample(unittest.TestCase):
    def runTest(self):
        pass


def raised(exception):
    try:
        raise exception
    except type(exception):
        kind, value, _ = sys.exc_info()
        # A traceback is only picklable with tblib, which the suite installs.
        return kind, value, None


class RunnerTests(unittest.TestCase):
    def setUp(self):
        fake = types.ModuleType("django.test.runner")
        fake.RemoteTestResult = RemoteTestResult
        for name in ("DiscoverRunner", "ParallelTestSuite", "RemoteTestRunner"):
            setattr(fake, name, type(name, (), {}))
        modules = {"django": types.ModuleType("django"), "django.test": types.ModuleType("django.test"),
                   "django.test.runner": fake}
        self.runner = types.ModuleType("conformity_runner")
        patch = mock.patch.dict(sys.modules, {**modules, "conformity_runner": self.runner})
        patch.start()
        self.addCleanup(patch.stop)
        exec(compile(test_suites.RUNNER, "conformity_runner.py", "exec"), self.runner.__dict__)

    def replay(self, events):
        """What the main process records for the events of a worker."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.jsonl"
            with mock.patch.dict(os.environ, CONFORMITY_RESULTS=str(path)):
                result = self.runner.RecordingResult(unittest.runner._WritelnDecorator(open(os.devnull, "w")), False, 1)
            for name, *args in pickle.loads(pickle.dumps(events)):
                getattr(result, name)(Sample(), *args)
            result.record.close()
            result.stream.close()
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_the_runner_uses_the_portable_result(self):
        self.assertIs(self.runner.RecordingRunner.parallel_test_suite.runner_class.resultclass, self.runner.PortableResult)

    def test_an_exception_that_cannot_be_pickled_keeps_its_status_and_traceback(self):
        result = self.runner.PortableResult()
        result.addError(Sample(), raised(ValueError("broken", lambda: None)))
        result.addFailure(Sample(), raised(AssertionError("wrong", lambda: None)))
        error, failure = self.replay(result.events)
        self.assertEqual((error["status"], failure["status"]), ("error", "failure"))
        self.assertTrue(error["traceback"].splitlines()[-1].startswith("ValueError: ('broken'"), error)
        self.assertTrue(failure["traceback"].splitlines()[-1].startswith("AssertionError: ('wrong'"), failure)

    def test_the_main_process_never_rebuilds_the_exception(self):
        result = self.runner.PortableResult()
        result.addError(Sample(), raised(ValueError("plain")))
        (_, (kind, value, traceback)), = result.events
        self.assertEqual((kind, type(value), traceback), (self.runner.ReportedError, self.runner.ReportedError, None))
        self.assertEqual(self.replay(result.events)[0]["traceback"].splitlines()[-1], "ValueError: plain")

    def test_a_failing_subtest_is_reported_on_its_test(self):
        result = self.runner.PortableResult()
        subtest = types.SimpleNamespace(description="value=1", value=lambda: None)
        result.addSubTest(Sample(), subtest, raised(AssertionError("wrong")))
        result.addSubTest(Sample(), subtest, raised(ValueError("broken", lambda: None)))
        self.assertEqual([entry["status"] for entry in self.replay(result.events)], ["failure", "error"])


if __name__ == "__main__":
    unittest.main()
