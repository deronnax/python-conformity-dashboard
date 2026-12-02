import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import measure
import upstream
from references import REFERENCES


def reply(status, detail=""):
    return json.dumps({"status": status, "detail": detail})


class UpstreamTests(unittest.TestCase):
    def run_upstream(self, answers, executables):
        def invoke(executable, script, tests, method, cwd):
            return answers[executable]
        with mock.patch.object(measure, "UPSTREAM", {"json": ("test.test_json.Demo.test_one",)}), \
                mock.patch.object(measure, "invoke", invoke):
            return measure.upstream_results(executables, Path("tests-root/test"), ".")[0]["outcomes"]

    def test_runs_on_every_measured_interpreter_but_the_free_threaded_build(self):
        executables = {"cpython": "cpython", "pypy": "pypy", "graalpy": "graalpy", "rustpython": "rustpython",
                       "freethreaded": "freethreaded"}
        answers = {name: reply("passed") for name in executables}
        outcomes = self.run_upstream(answers, executables)
        self.assertEqual(set(outcomes), {"cpython", "pypy", "graalpy", "rustpython"})

    def test_a_failing_reference_makes_the_other_results_unverified(self):
        executables = {"cpython": "cpython", "pypy": "pypy", "graalpy": "graalpy"}
        answers = {"cpython": reply("error", "boom"), "pypy": reply("passed"), "graalpy": reply("different", "x")}
        outcomes = self.run_upstream(answers, executables)
        self.assertEqual(outcomes["cpython"]["status"], "error")
        self.assertEqual(outcomes["pypy"]["status"], "unverified")
        self.assertEqual(outcomes["graalpy"]["status"], "unverified")

    def test_each_test_runs_in_a_directory_of_its_own(self):
        directories = []

        def invoke(executable, script, tests, method, cwd):
            directories.append(Path(cwd))
            self.assertTrue(Path(cwd).is_dir())
            return reply("passed")
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(measure, "UPSTREAM", {"json": ("test.test_json.Demo.test_one", "test.test_json.Demo.test_two")}), \
                mock.patch.object(measure, "invoke", invoke):
            measure.upstream_results({"cpython": "cpython", "pypy": "pypy"}, Path("tests-root/test"), root)
            self.assertEqual(len(set(directories)), 4)
            self.assertTrue(all(directory.parent == Path(root) for directory in directories))
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_works_without_graalpy(self):
        executables = {"cpython": "cpython", "pypy": "pypy"}
        outcomes = self.run_upstream({"cpython": reply("passed"), "pypy": reply("different", "x")}, executables)
        self.assertEqual(outcomes["pypy"]["status"], "different")
        self.assertNotIn("graalpy", outcomes)


class VersionGapTests(unittest.TestCase):
    MISSING = ("Traceback (most recent call last):\n"
               "ImportError: cannot import name 'ALLOW_MISSING' from 'posixpath' (/graalpy/lib/posixpath.py)")

    def gap(self, detail, language, defined="True", status="blocked"):
        checks = []

        def invoke(executable, flag, code, cwd):
            checks.append(code)
            return defined
        with mock.patch.object(measure, "invoke", invoke):
            note = measure.version_gap({"status": status, "detail": detail}, "graalpy", language,
                                       REFERENCES["3.11"], "cpython", ".")
        return note, checks

    def test_a_name_missing_from_an_older_python_module_is_a_version_gap(self):
        note, checks = self.gap(self.MISSING, "3.11.7")
        self.assertIn("posixpath.ALLOW_MISSING", note)
        self.assertIn("3.11.7", note)
        self.assertIn("import posixpath as module", checks[0])

    def test_a_missing_attribute_of_a_module_is_checked_too(self):
        note, _ = self.gap("AttributeError: module 'configparser' has no attribute 'LegacyInterpolation'. "
                           "Did you mean: 'BasicInterpolation'?", "3.11.7")
        self.assertIn("configparser.LegacyInterpolation", note)

    def test_a_name_the_reference_defines_in_native_code_stays_blocked(self):
        note, checks = self.gap(self.MISSING, "3.11.7", defined="False")
        self.assertIsNone(note)
        self.assertEqual(len(checks), 1)

    def test_the_same_release_or_another_cause_stays_blocked(self):
        self.assertEqual(self.gap(self.MISSING, "3.11.17"), (None, []))
        self.assertEqual(self.gap("OSError: no space left", "3.11.7"), (None, []))
        self.assertEqual(self.gap("ImportError: cannot import name 'x' from 'test.support'", "3.11.7"), (None, []))
        self.assertEqual(self.gap(self.MISSING, "3.11.7", status="error"), (None, []))

    def test_another_minor_version_explains_any_load_failure(self):
        note, checks = self.gap("NameError: name '__annotations__' is not defined", "3.14.0a0")
        self.assertIn("implements Python 3.14.0a0", note)
        self.assertEqual(checks, [])

    def test_the_results_carry_the_explanation_and_the_traceback(self):
        def invoke(executable, *args, cwd):
            if args[0] == "-c":
                return "True"
            return reply("passed") if executable == "cpython" else reply("blocked", self.MISSING)
        with mock.patch.object(measure, "UPSTREAM", {"json": ("test.test_json.Demo.test_one",)}), \
                mock.patch.object(measure, "invoke", invoke):
            outcomes = measure.upstream_results({"cpython": "cpython", "graalpy": "graalpy"}, Path("tests-root/test"),
                                                ".", REFERENCES["3.11"], {"graalpy": "3.11.7"})[0]["outcomes"]
        self.assertEqual(outcomes["graalpy"]["status"], "versionGap")
        self.assertTrue(outcomes["graalpy"]["detail"].endswith(self.MISSING))


class HarnessGuardTests(unittest.TestCase):
    JSON_SETUP = "cjson.JSONDecodeError = cjson.decoder.JSONDecodeError = json.JSONDecodeError\n"

    def harness(self, directory, support, test_class=""):
        tests = Path(directory)
        (tests / "test_json").mkdir()
        (tests / "support").mkdir()
        (tests / "test_json" / "__init__.py").write_text(self.JSON_SETUP, encoding="utf-8")
        (tests / "support" / "__init__.py").write_text(support, encoding="utf-8")
        (tests / "test_class.py").write_text(test_class, encoding="utf-8")
        measure.guard_harness(tests)
        return tests

    def load(self, path, modules):
        namespace = {}
        with mock.patch.dict("sys.modules", modules):
            exec(path.read_text(encoding="utf-8"), namespace)
        return namespace

    def test_support_loads_without_opcode(self):
        with tempfile.TemporaryDirectory() as directory:
            tests = self.harness(directory, "import sys\nimport _opcode\nimport os\n")
            namespace = self.load(tests / "support" / "__init__.py", {"_opcode": None})
            self.assertFalse(namespace["_opcode"].ENABLE_SPECIALIZATION)
            self.assertFalse(namespace["_opcode"].ENABLE_SPECIALIZATION_FT)

    def test_support_keeps_the_real_opcode(self):
        with tempfile.TemporaryDirectory() as directory:
            tests = self.harness(directory, "import sys\nimport _opcode\nimport os\n")
            real = types.SimpleNamespace(ENABLE_SPECIALIZATION=True)
            namespace = self.load(tests / "support" / "__init__.py", {"_opcode": real})
            self.assertIs(namespace["_opcode"], real)

    def test_test_class_loads_without_testinternalcapi(self):
        source = "import unittest\nfrom _testinternalcapi import has_inline_values\nX = 1\n"
        with tempfile.TemporaryDirectory() as directory:
            tests = self.harness(directory, "import sys\n", source)
            namespace = self.load(tests / "test_class.py", {"_testinternalcapi": None})
            self.assertIsNone(namespace["has_inline_values"])
            self.assertEqual(namespace["X"], 1)

    def test_versions_without_these_imports_are_left_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            tests = self.harness(directory, "import sys\n")
            self.assertEqual((tests / "support" / "__init__.py").read_text(encoding="utf-8"), "import sys\n")
            self.assertIn("if cjson is not None:", (tests / "test_json" / "__init__.py").read_text(encoding="utf-8"))


class ReferenceTestsTests(unittest.TestCase):
    def test_the_test_package_comes_from_the_cpython_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "test"
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "test_json.py").write_text("", encoding="utf-8")
            finder = upstream.ReferenceTests(directory)
            self.assertEqual(Path(finder.find_spec("test").origin), package / "__init__.py")
            self.assertEqual(Path(finder.find_spec("test.test_json", [str(package)]).origin), package / "test_json.py")
            self.assertIsNone(finder.find_spec("json"))
            self.assertIsNone(finder.find_spec("testing"))


class FrozenStdlibTests(unittest.TestCase):
    def override(self, stdlib_on_disk):
        fake = types.SimpleNamespace(_override_frozen_modules_for_tests=lambda override: "original")
        spec = object() if stdlib_on_disk else None
        with mock.patch.object(upstream, "_imp", fake), \
                mock.patch("importlib.machinery.PathFinder.find_spec", return_value=spec):
            upstream.keep_frozen_stdlib()
        return fake._override_frozen_modules_for_tests(-1)

    def test_a_frozen_only_stdlib_stays_importable(self):
        self.assertIsNone(self.override(stdlib_on_disk=False))

    def test_a_stdlib_on_disk_is_left_alone(self):
        self.assertEqual(self.override(stdlib_on_disk=True), "original")


class LoadFailureTests(unittest.TestCase):
    def test_a_module_the_interpreter_cannot_compile_is_an_error(self):
        detail = ("Failed to import test module: test_configparser\nTraceback (most recent call last):\n"
                  "SyntaxError: (unicode error) 'unicodeescape' codec can't decode bytes: unknown Unicode character name")
        self.assertEqual(upstream.load_failure(detail), "error")

    def test_a_missing_module_blocks_the_measurement(self):
        detail = "Failed to import test module: test_json\nModuleNotFoundError: No module named '_opcode'\n"
        self.assertEqual(upstream.load_failure(detail), "blocked")


if __name__ == "__main__":
    unittest.main()
