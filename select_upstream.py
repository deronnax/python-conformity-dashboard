"""Select CPython test methods for the CPython tests view.

    python select_upstream.py candidates test_typing.py test_json/test_decode.py
        Lists the test methods that every measured version defines under the same class and
        name, leaving out those whose source, or a helper method they call, uses CPython
        internals or the test machine.
    python select_upstream.py check [TEST_ID ...]
        Runs each test, by default every selected one, on the CPython of each version, and
        checks that its source link points to a line. Exits with 1 when one does not pass.

The CPython sources are downloaded once into .cache/sources. The CPython of each version is
python3.11 to python3.14 on the PATH, or the binary given with --python 3.13=/path/to/python.
Run the tool with the newest Python, which parses the sources of every version.
"""

import argparse
import ast
import json
import re
import shutil
import sys
import tempfile
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from corpus import UPSTREAM, method_source
from measure import ROOT, extract_tests, invoke
from references import REFERENCES

SOURCES = ROOT / ".cache" / "sources"
# Source text of tests that depend on CPython internals, on the test machine or on a subprocess.
INTERNALS = re.compile(
    r"cpython_only|_testcapi|_testinternalcapi|_testmultiphase|getrefcount|check_impl_detail|impl_detail|gc\.|"
    r"sys\._|assert_python|script_helper|subprocess|bigmem|requires_resource|bigaddrspace|__sizeof__|"
    r"getsizeof|tracemalloc|_PyLong|refleak|threading_helper|import_helper|skip_if_sanitizer|dis\.|\.co_|"
    r"_opcode|_recursion|recursion_|recursionlimit|time\.sleep|requires_debug|Py_DEBUG|is_wasi|is_emscripten|"
    r"warnings_helper|@support\.|"
    r"@unittest\.skip|expectedFailure|_pylong|sys\.int_info|sys\.float_info|captured_stderr|captured_stdout|"
    r"socket|os\.fork|locale")
# A module that applies one of these at import fails to load without CPython's test modules.
BREAKS_IMPORT = re.compile(r"requires_debug_ranges")
# A call to a helper method of the same class, such as self.check_item(...).
HELPER_CALL = re.compile(r"self\.(\w+)\(")


def sources():
    """The Lib directory of every measured version, holding only its test package."""
    libs = {}
    for minor, reference in REFERENCES.items():
        directory = SOURCES / reference.cpython
        tests = directory / f"Python-{reference.cpython}" / "Lib" / "test"
        if not tests.is_dir():
            directory.mkdir(parents=True, exist_ok=True)
            print(f"Downloading the CPython {reference.cpython} sources", file=sys.stderr)
            extract_tests(None, directory, reference)
            (directory / reference.archive).unlink()
        libs[minor] = tests.parent
    return libs


def methods(path):
    """Test methods of each test case class in a source file, including those inherited from
    classes of the same file, mapped to whether their source avoids CPython internals.
    None when the file does not exist."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except SyntaxError as exc:
        raise SystemExit(f"{path}: {exc}. Run this tool with the newest Python.") from exc
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}

    def lineage(name):
        """The class and its bases defined in the same file, nearest first."""
        found, pending = [], [name]
        while pending:
            current = pending.pop(0)
            if current in classes and classes[current] not in found:
                found.append(classes[current])
                pending.extend(base.id for base in classes[current].bases if isinstance(base, ast.Name))
        return found

    breaks_import = bool(BREAKS_IMPORT.search(ast.unparse(tree)))
    found = {}
    for name in classes:
        chain = lineage(name)
        # Mixins hold tests too, but unittest runs them only through a TestCase subclass.
        if not any("TestCase" in ast.unparse(base) for node in chain for base in node.bases):
            continue
        internal = any(INTERNALS.search(ast.unparse(item)) for node in chain for item in node.decorator_list)
        # The nearest definition of each method wins, as in the class itself.
        defined = {}
        for node in reversed(chain):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    defined[item.name] = ast.unparse(item)

        def uses_internals(source, seen=()):
            """Whether the source, or a helper method it calls, uses CPython internals."""
            if INTERNALS.search(source):
                return True
            return any(helper in defined and helper not in seen and uses_internals(defined[helper], seen + (helper,))
                       for helper in HELPER_CALL.findall(source))

        for method, source in defined.items():
            if method.startswith("test"):
                found[f"{name}.{method}"] = not (breaks_import or internal or uses_internals(source))
    return found


def candidates(files, libs):
    """Test ids defined in every version, in the order of the newest sources, and whether
    each one avoids CPython internals in every version."""
    selected = []
    for name in files:
        relative = Path("test") / name
        found = {minor: methods(lib / relative) for minor, lib in libs.items()}
        missing = [minor for minor, items in found.items() if items is None]
        if missing:
            print(f"{relative} is missing from {', '.join(missing)}", file=sys.stderr)
            continue
        module = ".".join(relative.with_suffix("").parts)
        newest = found[max(found, key=lambda minor: tuple(map(int, minor.split("."))))]
        for method in newest:
            if all(method in items for items in found.values()):
                selected.append((f"{module}.{method}", all(items[method] for items in found.values())))
    return selected


def version_of(python):
    output = invoke(python, "-c", "import platform; print(platform.python_version())", cwd=".")
    return output if isinstance(output, str) else None


def check(test_ids, libs, pythons):
    """Problems of each test id: a version where it does not pass on CPython, or where its
    source link has no line."""
    problems = {test_id: [] for test_id in test_ids}
    for minor, lib in libs.items():
        for test_id in test_ids:
            if method_source(test_id, lib)[1] is None:
                problems[test_id].append(f"{minor}: no source line")
    with tempfile.TemporaryDirectory(prefix="select-upstream-") as cwd, ThreadPoolExecutor(8) as pool:
        jobs = {(test_id, minor): pool.submit(invoke, pythons[minor], str(ROOT / "upstream.py"), str(lib), test_id,
                                               cwd=cwd, timeout=120)
                for minor, lib in libs.items() for test_id in test_ids}
        for (test_id, minor), job in jobs.items():
            observation = job.result()
            try:
                outcome = observation if isinstance(observation, dict) else json.loads(observation)
            except ValueError:
                outcome = {"status": "blocked", "detail": observation}
            if outcome["status"] != "passed":
                last = (outcome["detail"].strip().splitlines() or [""])[-1]
                problems[test_id].append(f"{minor}: {outcome['status']} {last}".rstrip())
    return problems


def interpreters(options):
    pythons = {minor: shutil.which(f"python{minor}") for minor in REFERENCES}
    for option in options:
        minor, _, path = option.partition("=")
        if minor not in REFERENCES or not path:
            raise SystemExit(f"--python expects VERSION=PATH with a version among {', '.join(REFERENCES)}.")
        pythons[minor] = path
    missing = [minor for minor, path in pythons.items() if not path]
    if missing:
        raise SystemExit(f"No CPython found for {', '.join(missing)}. Give one with --python VERSION=PATH.")
    for minor, path in pythons.items():
        found = version_of(path)
        if found != REFERENCES[minor].cpython:
            print(f"Warning: {path} is Python {found}, the reference is {REFERENCES[minor].cpython}.",
                  file=sys.stderr)
    return pythons


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("candidates", help="List the test methods that every version defines")
    listing.add_argument("files", nargs="+", help="Test file relative to Lib/test, such as test_heapq.py")
    listing.add_argument("--all", action="store_true", help="Also list, commented out, the methods that use "
                                                            "CPython internals")
    checking = commands.add_parser("check", help="Run tests on the CPython of each version")
    checking.add_argument("tests", nargs="*", help="Test ids, by default every selected test")
    checking.add_argument("--python", action="append", default=[], metavar="VERSION=PATH",
                          help="CPython binary of a version, such as 3.13=/usr/bin/python3.13")
    args = parser.parse_args()

    libs = sources()
    if args.command == "candidates":
        for test_id, portable in candidates(args.files, libs):
            if portable or args.all:
                print(test_id if portable else f"# {test_id}")
        return 0
    test_ids = args.tests or [test_id for tests in UPSTREAM.values() for test_id in tests]
    problems = check(test_ids, libs, interpreters(args.python))
    for test_id, found in problems.items():
        for problem in found:
            print(f"{test_id}  {problem}")
    failing = sum(1 for found in problems.values() if found)
    print(f"{len(test_ids) - failing}/{len(test_ids)} tests pass on every version with a source line.",
          file=sys.stderr)
    return int(bool(failing))


if __name__ == "__main__":
    sys.exit(main())
