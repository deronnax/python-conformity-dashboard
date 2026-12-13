import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import corpus
import measure
from references import DEFAULT, REFERENCES


class ContractTests(unittest.TestCase):
    def test_every_case_has_a_known_contract(self):
        for probe in corpus.PROBES:
            with self.subTest(probe=probe.id):
                self.assertIn(probe.contract, corpus.CONTRACT_KINDS)

    def test_documented_cases_link_to_the_reference_documentation(self):
        for probe in corpus.PROBES:
            if probe.contract == "stdlib_spec":
                with self.subTest(probe=probe.id):
                    for minor, reference in REFERENCES.items():
                        url = probe.contract_source(reference)
                        self.assertTrue(url.startswith(f"https://docs.python.org/{minor}/library/"))
                        self.assertIn("#", url)

    def test_language_cases_link_to_the_language_reference(self):
        for probe in corpus.PROBES:
            if probe.contract == "language_spec":
                with self.subTest(probe=probe.id):
                    for minor, reference in REFERENCES.items():
                        url = probe.contract_source(reference)
                        self.assertTrue(url.startswith(f"https://docs.python.org/{minor}/reference/"), url)
                        self.assertIn("#", url)

    def test_every_case_has_its_own_id(self):
        # The id is the row's anchor on the page.
        ids = [probe.id for probe in corpus.PROBES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_classification_names_only_existing_cases(self):
        self.assertEqual(set(corpus.CONTRACTS) - {probe.id for probe in corpus.PROBES}, set())

    def test_the_mmap_buffer_case_cites_no_upstream_test(self):
        # MmapTests.test_context_manager never creates a memoryview.
        probe = next(probe for probe in corpus.PROBES if probe.id == "mmap-memoryview")
        self.assertIsNone(probe.upstream)
        self.assertEqual(probe.contract, "cpython_behavior")
        self.assertIsNone(corpus.source_url(probe.upstream))



class SourceLinkTests(unittest.TestCase):
    def test_links_point_to_the_method_line_including_inherited_ones(self):
        with TemporaryDirectory() as lib:
            module = Path(lib, "test", "test_demo.py")
            module.parent.mkdir()
            module.write_text("class Base:\n    def test_one(self):\n        pass\n\n"
                              "class Child(Base):\n    pass\n", encoding="utf-8")
            url = corpus.source_url("test.test_demo.Child.test_one", lib)
            self.assertTrue(url.endswith("/Lib/test/test_demo.py#L2"))
            self.assertIn(f"/v{REFERENCES[DEFAULT].cpython}/", url)
            older = corpus.source_url("test.test_demo.Child.test_one", lib, REFERENCES["3.11"])
            self.assertIn("/v3.11.17/", older)
            self.assertFalse(corpus.source_url("test.test_demo.Child.test_missing", lib).endswith("#L2"))

    def test_a_package_test_module_links_to_its_init(self):
        with TemporaryDirectory() as lib:
            package = Path(lib, "test", "test_demo")
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("class Demo:\n    def test_one(self):\n        pass\n",
                                                 encoding="utf-8")
            url = corpus.source_url("test.test_demo.Demo.test_one", lib)
            self.assertTrue(url.endswith("/Lib/test/test_demo/__init__.py#L2"))

    def test_links_follow_base_classes_imported_from_another_test_module(self):
        with TemporaryDirectory() as lib:
            Path(lib, "test").mkdir()
            Path(lib, "test", "tester.py").write_text("class Abstract:\n    pass\n\n"
                                                      "class Mixin(Abstract):\n    def test_one(self):\n        pass\n",
                                                      encoding="utf-8")
            Path(lib, "test", "test_demo.py").write_text("from test.tester import Mixin\nfrom test import tester\n\n"
                                                         "class ByName(Mixin):\n    pass\n\n"
                                                         "class ByModule(tester.Abstract, tester.Mixin):\n    pass\n",
                                                         encoding="utf-8")
            for cls in ("ByName", "ByModule"):
                with self.subTest(cls=cls):
                    url = corpus.source_url(f"test.test_demo.{cls}.test_one", lib)
                    self.assertTrue(url.endswith("/Lib/test/tester.py#L5"), url)
            self.assertTrue(corpus.source_url("test.test_demo.ByName.test_missing", lib).endswith("/test_demo.py"))

    def test_links_fall_back_to_the_file_without_sources(self):
        self.assertTrue(corpus.source_url("test.test_demo.Child.test_one").endswith("/Lib/test/test_demo.py"))


class UpstreamSelectionTests(unittest.TestCase):
    def test_each_test_is_selected_once(self):
        # The test id is the row's anchor on the page.
        tests = [test for methods in corpus.UPSTREAM.values() for test in methods]
        self.assertEqual(len(tests), len(set(tests)))
        for test in tests:
            with self.subTest(test=test):
                self.assertTrue(test.startswith("test."))
                self.assertGreaterEqual(test.count("."), 3)

def completed(returncode, stderr="", stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


class FailureClassificationTests(unittest.TestCase):
    def invoke(self, process):
        with mock.patch.object(measure, "run", return_value=process):
            return measure.invoke("python", "-c", "pass", cwd=".")

    def test_a_host_exception_is_an_internal_interpreter_error(self):
        trace = "java.lang.ClassCastException: com.oracle.truffle.api.strings.TruffleString cannot be cast"
        self.assertEqual(self.invoke(completed(1, trace))["status"], "internalError")

    def test_a_signal_is_a_crash(self):
        self.assertEqual(self.invoke(completed(-11))["status"], "crash")

    def test_an_unexplained_exit_stays_blocked(self):
        outcome = self.invoke(completed(1, "Traceback (most recent call last):\nOSError: no space left"))
        self.assertEqual(outcome["status"], "blocked")

    def test_output_is_returned_on_success(self):
        self.assertEqual(self.invoke(completed(0, stdout="value int 6\n")), "value int 6")


class VersionTests(unittest.TestCase):
    def test_only_another_minor_version_is_a_cross_version_comparison(self):
        self.assertFalse(measure.language_mismatch("3.12.8", "3.12.15"))
        self.assertFalse(measure.language_mismatch("3.11.7", "3.11.17"))
        self.assertTrue(measure.language_mismatch("3.14.9", "3.12.15"))
        self.assertTrue(measure.language_mismatch("3.14.0a0", "3.12.15"))



class ReferenceTests(unittest.TestCase):
    def test_each_version_has_its_ranking_and_archive(self):
        for minor, reference in REFERENCES.items():
            with self.subTest(version=minor):
                self.assertEqual(reference.minor, minor)
                self.assertTrue(reference.ranking.is_file())
                self.assertIn(f"/{reference.cpython}/Python-{reference.cpython}.tar.xz", reference.archive_url)
                self.assertIn("cpython", reference.numpy)

    def test_the_default_version_is_at_the_root(self):
        layout = measure.site_layout(REFERENCES["3.12"])
        self.assertEqual(layout["current"], "3.12")
        self.assertEqual(layout["versions"], [("3.11", "3.11/"), ("3.12", ""), ("3.13", "3.13/"), ("3.14", "3.14/")])
        self.assertEqual(DEFAULT, "3.12")

    def test_the_free_threaded_build_is_left_out_of_the_packages(self):
        self.assertEqual(measure.NOT_IN_PACKAGES, {"freethreaded"})
        self.assertIn("rustpython", measure.PURE_PYTHON_ONLY)

    def test_the_missing_interpreters_are_noted(self):
        self.assertEqual(REFERENCES["3.12"].notes, ())
        self.assertEqual(REFERENCES["3.11"].notes, ())
        self.assertEqual(REFERENCES["3.13"].notes, ("noPypy313",))
        self.assertEqual(REFERENCES["3.14"].notes, ("noPypy314",))

    def test_every_version_has_a_ranking(self):
        for reference in REFERENCES.values():
            self.assertTrue(reference.ranking.is_file(), reference.minor)


if __name__ == "__main__":
    unittest.main()
