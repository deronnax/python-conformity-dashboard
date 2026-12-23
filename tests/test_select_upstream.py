import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import select_upstream

SOURCE = """import unittest

class Mixin:
    def test_shared(self):
        pass

    def test_internal(self):
        support.check_impl_detail()

class Concrete(Mixin, unittest.TestCase):
    def test_own(self):
        pass
{extra}
"""


class CandidateTests(unittest.TestCase):
    def libs(self, directory, extras):
        libs = {}
        for minor, extra in extras.items():
            lib = Path(directory, minor)
            (lib / "test").mkdir(parents=True)
            (lib / "test" / "test_demo.py").write_text(SOURCE.format(extra=extra), encoding="utf-8")
            libs[minor] = lib
        return libs

    def test_lists_methods_of_test_cases_defined_in_every_version(self):
        newer = "\n    def test_new(self):\n        pass\n"
        with TemporaryDirectory() as directory:
            libs = self.libs(directory, {"3.11": "", "3.14": newer})
            found = dict(select_upstream.candidates(["test_demo.py"], libs))
        self.assertEqual(found, {"test.test_demo.Concrete.test_shared": True,
                                 "test.test_demo.Concrete.test_internal": False,
                                 "test.test_demo.Concrete.test_own": True})

    def test_a_helper_that_uses_internals_makes_its_callers_internal(self):
        extra = ("\n    def check(self):\n        return sys.getrefcount(self)\n"
                 "\n    def test_indirect(self):\n        self.check()\n")
        with TemporaryDirectory() as directory:
            found = dict(select_upstream.candidates(["test_demo.py"], self.libs(directory, {"3.11": extra})))
        self.assertFalse(found["test.test_demo.Concrete.test_indirect"])
        self.assertTrue(found["test.test_demo.Concrete.test_own"])

    def test_a_message_that_mentions_recursion_is_not_an_internal(self):
        extra = ("\n    def check(self):\n        raise RuntimeError('infinite recursion encountered')\n"
                 "\n    def test_message(self):\n        self.check()\n"
                 "\n    def test_limit(self):\n        sys.setrecursionlimit(100)\n"
                 "\n    def test_depth(self):\n        with support.infinite_recursion():\n            pass\n")
        with TemporaryDirectory() as directory:
            found = dict(select_upstream.candidates(["test_demo.py"], self.libs(directory, {"3.11": extra})))
        self.assertTrue(found["test.test_demo.Concrete.test_message"])
        self.assertFalse(found["test.test_demo.Concrete.test_limit"])
        self.assertFalse(found["test.test_demo.Concrete.test_depth"])

    def test_a_module_that_applies_an_internal_decorator_at_import_gives_no_portable_test(self):
        extra = "\n    @requires_debug_ranges()\n    def test_ranges(self):\n        pass\n"
        with TemporaryDirectory() as directory:
            found = dict(select_upstream.candidates(["test_demo.py"], self.libs(directory, {"3.11": extra})))
        self.assertEqual(set(found.values()), {False})

    def test_a_file_missing_from_a_version_gives_no_candidate(self):
        with TemporaryDirectory() as directory:
            libs = self.libs(directory, {"3.11": ""})
            libs["3.12"] = Path(directory, "empty")
            self.assertEqual(select_upstream.candidates(["test_demo.py"], libs), [])


if __name__ == "__main__":
    unittest.main()
