import contextlib
import io
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import watch_releases
from references import REFERENCES
from watch_releases import Release


def pypy(version, python, stable=True):
    minor = python.rpartition(".")[0]
    return {"pypy_version": version, "python_version": python, "stable": stable,
            "files": [{"filename": f"pypy{minor}-v{version}-{platform}.tar.gz"} for platform in ("linux64", "macos_arm64")]}


def graalpy(tag, *assets, prerelease=False):
    return {"html_url": f"https://example.org/{tag}", "prerelease": prerelease, "draft": False,
            "assets": [{"name": name} for name in assets]}


class WatchReleasesTests(unittest.TestCase):
    def test_reports_a_newer_release_of_a_measured_version(self):
        releases = watch_releases.pypy_releases([pypy("8.9.0", "3.12.99"), pypy("8.10.0", "3.12.99"),
                                                 pypy("9.0.0rc1", "3.12.99", stable=False)])
        self.assertEqual(watch_releases.unmeasured("PyPy", releases, {"3.12": "8.9.0"}),
                         [Release("PyPy", "3.12", "8.10.0", "3.12.99", "8.9.0",
                                  "https://doc.pypy.org/release-v8.10.0.html")])

    def test_reports_a_new_python_version_but_not_one_older_than_the_dashboard(self):
        releases = list(watch_releases.pypy_releases([pypy("8.1.1", "3.13.18"), pypy("7.3.19", "3.10.16"),
                                                      pypy("8.1.1", "2.7.18"), pypy("8.1.1", "3.12.15")]))
        found = watch_releases.unmeasured("PyPy", releases, {"3.12": "8.1.1"})
        self.assertEqual([(release.minor, release.measured) for release in found], [("3.13", None)])

    def test_reads_graalpy_versions_from_its_community_archives(self):
        releases = list(watch_releases.graalpy_releases([
            graalpy("graal-25.7.0", "graalpy3.13-community-25.7.0-linux-amd64.tar.gz",
                    "graalpy3.13-community-25.7.0-linux-amd64.tar.gz.sha256", "graalpy3.13-25.7.0-linux-amd64.tar.gz"),
            graalpy("graal-25.0.5.1", "graalpy-25.0.5.1-linux-amd64.tar.gz"),
            graalpy("dev", "graalpy3.13-community-25.8.0-linux-amd64.tar.gz", prerelease=True)]))
        self.assertEqual(releases, [("3.13", "25.7.0", "3.13", "https://example.org/graal-25.7.0")])

    def test_ignores_rustpython_weekly_builds(self):
        refs = "".join(f"abc\trefs/tags/{tag}\n" for tag in ("0.6.0", "0.10.0", "v0.2.0", "2026-12-21-main-113", "0.10.0^{}"))
        self.assertEqual(watch_releases.rustpython_version(refs), "0.10.0")

    def test_reads_every_measured_release_from_references(self):
        for runtime, pattern in (("pypy", watch_releases.PYPY_ARCHIVE), ("graalpy", watch_releases.GRAALPY_ARCHIVE)):
            found = watch_releases.measured(REFERENCES, runtime, pattern)
            self.assertEqual(set(found), {minor for minor, reference in REFERENCES.items() if runtime in reference.interpreters})
            for minor, version in found.items():
                self.assertIn(version, REFERENCES[minor].interpreters[runtime].url)
                self.assertGreater(watch_releases.number(version), (1,))

    def test_says_when_the_reference_has_to_move(self):
        moved = Release("PyPy", "3.12", "9.0.0", "3.12.99", "8.1.1", "https://example.org")
        self.assertIn("It implements Python 3.12.99: the CPython reference", watch_releases.body(moved))
        same = moved._replace(python=REFERENCES["3.12"].cpython)
        self.assertNotIn("has to move", watch_releases.body(same))
        self.assertIn("Python 3.99 is not measured yet.", watch_releases.body(moved._replace(minor="3.99", measured=None)))
        rust = Release("RustPython", None, "0.7.0", None, "0.6.0", "https://example.org")
        self.assertEqual(watch_releases.title(rust), "RustPython 0.7.0 is out")
        self.assertIn("The dashboard measures RustPython 0.6.0.", watch_releases.body(rust))

    def test_opens_one_issue_per_release(self):
        old = Release("PyPy", "3.12", "9.0.0", "3.12.99", "8.1.1", "https://example.org")
        new = old._replace(version="9.1.0")
        known = SimpleNamespace(stdout=json.dumps([{"title": watch_releases.title(old)}]))
        with mock.patch.object(watch_releases, "find", return_value=[old, new]), \
                mock.patch("sys.argv", ["watch_releases.py", "--open-issues"]), \
                mock.patch.object(watch_releases.subprocess, "run", return_value=known) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            watch_releases.main()
        created = [call.args[0] for call in run.call_args_list if "create" in call.args[0]]
        self.assertEqual([command[command.index("--title") + 1] for command in created], ["PyPy 9.1.0 for Python 3.12 is out"])


if __name__ == "__main__":
    unittest.main()
