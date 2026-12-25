"""Move the CPython references that no other interpreter is measured against to their newest release.

    python3 update_cpython.py

PyPy and GraalPy ship the standard library of a given CPython release, so a version they are
measured on changes its reference on purpose, by hand. A version measured with CPython alone, plus
the interpreters of another Python version, has no such constraint. When python-build-standalone
has a newer release of it, this script rewrites references.py and README.md and prints the version,
such as 3.14. It prints nothing when every reference is up to date.
"""

import json
import re
import sys
from urllib.request import urlopen

from references import REFERENCES, ROOT

# The tag of the newest python-build-standalone release, kept on a branch of its own.
LATEST = "https://raw.githubusercontent.com/astral-sh/python-build-standalone/latest-release/latest-release.json"
# The software bill of materials published next to each CPython source archive holds its digest.
SBOM = "https://www.python.org/ftp/python/{release}/Python-{release}.tar.xz.spdx.json"


def download(url):
    with urlopen(url, timeout=120) as response:
        return response.read().decode("utf-8")


def alone(references):
    """The versions measured on CPython only."""
    return [minor for minor, reference in references.items() if set(reference.interpreters) == {"cpython"}]


def number(release):
    return tuple(map(int, release.split(".")))


def newest_build(checksums, minor):
    """The newest final release of that version in a SHA256SUMS file, with the digest of each
    flavor of its Linux x86-64 build. None when the file has no such build."""
    builds = {}
    pattern = re.compile(rf"([0-9a-f]{{64}})  cpython-({re.escape(minor)}\.\d+)\+\d+-x86_64-unknown-linux-gnu-"
                         r"(freethreaded-)?install_only\.tar\.gz")
    for line in checksums.splitlines():
        if match := pattern.fullmatch(line):
            sha256, release, flavor = match.groups(default="")
            builds.setdefault(release, {})[flavor] = sha256
    return max(builds.items(), key=lambda build: number(build[0]), default=None)


def source_digest(sbom):
    """The SHA-256 of the source archive that a CPython bill of materials describes."""
    package = next(package for package in json.loads(sbom)["packages"] if package["name"] == "CPython")
    return next(checksum["checksumValue"] for checksum in package["checksums"] if checksum["algorithm"] == "SHA256")


def rewrite(source, old, new, date, digests, archive_sha256):
    """references.py with every build and the source archive of release old replaced by those of new."""
    def build(match):
        flavor = match["flavor"] or ""
        if flavor not in digests:
            raise SystemExit(f"python-build-standalone {date} has no {flavor}build of CPython {new}.")
        rest = match[0][match.end("sha") - match.start():]
        return f'cpython_build("{new}", "{date}", "{digests[flavor]}{rest}'

    release = re.escape(old)
    source, builds = re.subn(rf'cpython_build\("{release}", "\d+", "(?P<sha>[0-9a-f]{{64}})"(?:,\s+"(?P<flavor>\w+-)")?\)',
                             build, source)
    source, archives = re.subn(rf'Reference\("{release}", "[0-9a-f]{{64}}"', f'Reference("{new}", "{archive_sha256}"',
                               source)
    if not builds or archives != 1:
        raise SystemExit(f"Unexpected references.py: {builds} builds and {archives} source archives of CPython {old}.")
    return source


def main():
    date = json.loads(download(LATEST))["tag"]
    checksums = download(f"https://github.com/astral-sh/python-build-standalone/releases/download/{date}/SHA256SUMS")
    for minor in alone(REFERENCES):
        old = REFERENCES[minor].cpython
        found = newest_build(checksums, minor)
        if not found or number(found[0]) <= number(old):
            print(f"CPython {old} is up to date.", file=sys.stderr)
            continue
        new, digests = found
        references, readme = ROOT / "references.py", ROOT / "README.md"
        references.write_text(rewrite(references.read_text(encoding="utf-8"), old, new, date, digests,
                                      source_digest(download(SBOM.format(release=new)))), encoding="utf-8")
        readme.write_text(re.sub(rf"(?<![\d.]){re.escape(old)}(?!\d)", new, readme.read_text(encoding="utf-8")),
                          encoding="utf-8")
        print(f"CPython {old} -> {new}", file=sys.stderr)
        print(minor)


if __name__ == "__main__":
    main()
