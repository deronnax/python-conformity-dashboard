import json
import unittest

import update_cpython
from references import REFERENCES, Archive, Reference


def line(release, digit, flavor="", platform="x86_64-unknown-linux-gnu", tag="20261215"):
    return f"{digit * 64}  cpython-{release}+{tag}-{platform}-{flavor}install_only.tar.gz"


SOURCE = '''
FREETHREADED = cpython_build("3.14.9", "20261021", "{a}",
                             "freethreaded-")
    "3.13": Reference("3.13.17", "{a}", {{
        "cpython": cpython_build("3.13.17", "20261021", "{a}"),
    "3.14": Reference("3.14.9", "{a}", {{
        "cpython": cpython_build("3.14.9", "20261021", "{a}"),
'''


class UpdateCPythonTests(unittest.TestCase):
    def test_only_versions_measured_on_cpython_alone_follow_its_releases(self):
        archive = Archive("https://example.org", "0" * 64)
        references = {"3.13": Reference("3.13.17", "0" * 64, {"cpython": archive, "graalpy": archive}),
                      "3.14": Reference("3.14.9", "0" * 64, {"cpython": archive})}
        self.assertEqual(update_cpython.alone(references), ["3.14"])

    def test_picks_the_newest_final_linux_build(self):
        checksums = "\n".join([line("3.14.9", "a"), line("3.14.11", "b"), line("3.14.11", "c", "freethreaded-"),
                               line("3.14.12", "d", platform="aarch64-apple-darwin"), line("3.15.3", "e"),
                               line("3.14.13rc1", "f"), "1" * 64 + "  cpython-3.14.12+20261215-x86_64-unknown-linux-gnu-debug-full.tar.zst"])
        self.assertEqual(update_cpython.newest_build(checksums, "3.14"),
                         ("3.14.11", {"": "b" * 64, "freethreaded-": "c" * 64}))
        self.assertIsNone(update_cpython.newest_build(checksums, "3.16"))

    def test_reads_the_source_digest(self):
        sbom = {"packages": [{"name": "expat", "checksums": [{"algorithm": "SHA256", "checksumValue": "a"}]},
                             {"name": "CPython", "checksums": [{"algorithm": "SHA256", "checksumValue": "b"}]}]}
        self.assertEqual(update_cpython.source_digest(json.dumps(sbom)), "b")

    def test_rewrites_every_build_of_the_release_and_no_other(self):
        rewritten = update_cpython.rewrite(SOURCE.format(a="a" * 64), "3.14.9", "3.14.11", "20261215",
                                           {"": "b" * 64, "freethreaded-": "c" * 64}, "d" * 64)
        self.assertEqual(rewritten, f'''
FREETHREADED = cpython_build("3.14.11", "20261215", "{"c" * 64}",
                             "freethreaded-")
    "3.13": Reference("3.13.17", "{"a" * 64}", {{
        "cpython": cpython_build("3.13.17", "20261021", "{"a" * 64}"),
    "3.14": Reference("3.14.11", "{"d" * 64}", {{
        "cpython": cpython_build("3.14.11", "20261215", "{"b" * 64}"),
''')

    def test_stops_when_a_flavor_is_missing_or_nothing_matches(self):
        source = SOURCE.format(a="a" * 64)
        with self.assertRaisesRegex(SystemExit, "no freethreaded-build"):
            update_cpython.rewrite(source, "3.14.9", "3.14.11", "20261215", {"": "b" * 64}, "d" * 64)
        with self.assertRaisesRegex(SystemExit, "Unexpected references.py"):
            update_cpython.rewrite(source, "3.14.8", "3.14.11", "20261215", {"": "b" * 64}, "d" * 64)

    def test_references_py_can_be_rewritten(self):
        """The formatting of references.py stays one that the script recognizes."""
        source = (update_cpython.ROOT / "references.py").read_text(encoding="utf-8")
        for minor in update_cpython.alone(REFERENCES):
            rewritten = update_cpython.rewrite(source, REFERENCES[minor].cpython, f"{minor}.99", "20990101",
                                               {"": "b" * 64, "freethreaded-": "c" * 64}, "d" * 64)
            self.assertNotIn(f'"{REFERENCES[minor].cpython}"', rewritten)
            compile(rewritten, "references.py", "exec")


if __name__ == "__main__":
    unittest.main()
