"""Find the PyPy, GraalPy and RustPython releases that the dashboard does not measure yet.

    python3 watch_releases.py                # print them
    python3 watch_releases.py --open-issues  # open a GitHub issue for each, once

A release counts when it is newer than the one in references.py for the same Python version, or
when it brings the interpreter to a Python version it was not measured on. Development builds and
release candidates do not count. An issue is recognized by its title, open or closed, so closing
one without updating the interpreter is enough to ignore that release.
"""

import argparse
import json
import os
import re
import subprocess
from collections import namedtuple
from urllib.request import Request, urlopen

from references import REFERENCES, RUSTPYTHON_SOURCE

PYPY = "https://downloads.python.org/pypy/versions.json"
GRAALPY = "https://api.github.com/repos/oracle/graalpython/releases?per_page=50"
RUSTPYTHON = "https://github.com/RustPython/RustPython"
# The name of each archive holds the Python version and the release: pypy3.12-v8.1.1-linux64.tar.gz.
# GraalPy's archives name the Python version since GraalPy 25.1, and its releases for older Python
# versions are not watched.
PYPY_ARCHIVE = re.compile(r"pypy(3\.\d+)-v([\d.]+)-linux64\.tar\.\w+")
GRAALPY_ARCHIVE = re.compile(r"graalpy(3\.\d+)-community-([\d.]+)-linux-amd64\.tar\.gz")

# minor is None for RustPython, measured with every version. measured is None when no release of
# that interpreter is measured on that Python version.
Release = namedtuple("Release", "name minor version python measured link")


def number(version):
    return tuple(map(int, version.split(".")))


def download(url):
    headers = {"User-Agent": "python-conformity-dashboard"}
    # Without a token, GitHub's API answers few requests from the shared addresses of its runners.
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    with urlopen(Request(url, headers=headers), timeout=120) as response:
        return json.load(response)


def newest(releases):
    """The newest (version, Python version, link) of each Python minor version."""
    found = {}
    for minor, version, python, link in releases:
        if minor not in found or number(version) > number(found[minor][0]):
            found[minor] = (version, python, link)
    return found


def pypy_releases(versions):
    for release in versions:
        for item in release["files"] if release["stable"] else ():
            if match := PYPY_ARCHIVE.fullmatch(item["filename"]):
                minor, version = match.groups()
                yield minor, version, release["python_version"], f"https://doc.pypy.org/release-v{version}.html"


def graalpy_releases(releases):
    for release in releases:
        for asset in () if release["prerelease"] or release["draft"] else release["assets"]:
            if match := GRAALPY_ARCHIVE.fullmatch(asset["name"]):
                minor, version = match.groups()
                yield minor, version, minor, release["html_url"]


def rustpython_version(refs):
    """The newest release tag in the output of git ls-remote --tags. The weekly builds have dated tags."""
    tags = re.findall(r"refs/tags/(\d+\.\d+\.\d+)$", refs, re.MULTILINE)
    return max(tags, key=number)


def measured(references, runtime, pattern):
    """The release of that interpreter measured on each Python version."""
    found = {}
    for minor, reference in references.items():
        if archive := reference.interpreters.get(runtime):
            name = archive.url.rpartition("/")[2]
            match = pattern.fullmatch(name)
            # The archive of GraalPy 24.2 does not name the Python version.
            found[minor] = match[2] if match else re.search(r"-v?(\d[\d.]*\d)-", name)[1]
    return found


def unmeasured(name, releases, current):
    """The releases newer than the current ones. A Python version older than every measured one is
    left out: the dashboard dropped it."""
    oldest = min(map(number, REFERENCES))
    return [Release(name, minor, version, python, current.get(minor), link)
            for minor, (version, python, link) in sorted(newest(releases).items(), key=lambda item: number(item[0]))
            if number(minor) >= oldest and (minor not in current or number(version) > number(current[minor]))]


def find():
    found = unmeasured("PyPy", pypy_releases(download(PYPY)), measured(REFERENCES, "pypy", PYPY_ARCHIVE))
    found += unmeasured("GraalPy", graalpy_releases(download(GRAALPY)),
                        measured(REFERENCES, "graalpy", GRAALPY_ARCHIVE))
    refs = subprocess.run(["git", "ls-remote", "--tags", RUSTPYTHON], capture_output=True, text=True, check=True,
                          timeout=120).stdout
    version, current = rustpython_version(refs), re.search(r"/([\d.]+)\.tar\.gz$", RUSTPYTHON_SOURCE.url)[1]
    if number(version) > number(current):
        found.append(Release("RustPython", None, version, None, current, f"{RUSTPYTHON}/releases/tag/{version}"))
    return found


def title(release):
    return f"{release.name} {release.version}" + (f" for Python {release.minor}" if release.minor else "") + " is out"


def body(release):
    lines = [f"[{release.name} {release.version}]({release.link}) is out. " +
             (f"The dashboard measures {release.name} {release.measured}." if release.measured else
              f"The dashboard measures no {release.name} on Python {release.minor}.")]
    reference = REFERENCES.get(release.minor)
    if release.minor and not reference:
        lines.append(f"Python {release.minor} is not measured yet.")
    elif reference and release.name == "PyPy" and release.python != reference.cpython:
        # measure.py rejects a PyPy that implements another release than the reference.
        lines.append(f"It implements Python {release.python}: the CPython reference, {reference.cpython}, has to "
                     "move with it.")
    lines.append("To measure it, update `references.py` and the README, then run the Python Conformity workflow on "
                 "the branch. Close this issue to ignore the release.")
    return "\n\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--open-issues", action="store_true", help="Open an issue for each release that has none, with gh")
    arguments = parser.parse_args()
    releases = find()
    known = set()
    if arguments.open_issues and releases:
        issues = subprocess.run(["gh", "issue", "list", "--state", "all", "--limit", "1000", "--json", "title"],
                                capture_output=True, text=True, check=True).stdout
        known = {issue["title"] for issue in json.loads(issues)}
    for release in releases:
        print(f"{title(release)}{' (known)' if title(release) in known else ''}")
        if arguments.open_issues and title(release) not in known:
            subprocess.run(["gh", "issue", "create", "--title", title(release), "--body", body(release)], check=True)
    if not releases:
        print("Every release is measured.")


if __name__ == "__main__":
    main()
