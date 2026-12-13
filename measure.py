"""Measure public Python API behavior and generate the static dashboard."""

import argparse
import ast
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from textwrap import dedent, indent
from urllib.request import urlretrieve

from applications import application_results
from benchmarks import BENCHMARKS
from corpus import PROBES, UPSTREAM, source_url
from dashboard import generate
from history import load as load_history
from package_bench import package_results
from performance import summarize
from fetch import executable
from references import DEFAULT, REFERENCES, site_layout


ROOT = Path(__file__).resolve().parent
RUNTIME_NAMES = {"cpython": "CPython", "pypy": "PyPy", "graalpy": "GraalPy", "rustpython": "RustPython",
                 "freethreaded": "CPython 3.14t"}
# RustPython has no C API, so packages with extension modules cannot load on it.
# It is tested only on releases that publish a pure-Python wheel.
PURE_PYTHON_ONLY = {"rustpython"}
# The free-threaded build is not in the PyPI package list: it targets Python 3.14.
NOT_IN_PACKAGES = {"freethreaded"}
# Interpreters that run the CPython tests. RustPython implements another Python
# version; its column says so.
UPSTREAM_RUNTIMES = ("cpython", "pypy", "graalpy", "rustpython")
# sys.implementation.name reported by each runtime id.
IMPLEMENTATIONS = {"freethreaded": "cpython"}


def run(executable, *args, cwd, timeout=30):
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTHON", "RUSTPYTHON"))}
    return subprocess.run([executable, "-I", "-S", "-B", *args], cwd=cwd, env=env, timeout=timeout,
                          capture_output=True, encoding="utf-8", errors="replace")


# Reports the language version apart from the implementation version: PyPy 8.0.1
# implements Python 3.12.15, for example.
DESCRIBE = """
import json, sys
def version(info):
    text = ".".join(str(part) for part in tuple(info)[:3])
    level = getattr(info, "releaselevel", "final")
    if level != "final":
        text += {"alpha": "a", "beta": "b", "candidate": "rc"}.get(level, level) + str(getattr(info, "serial", ""))
    return text
release = version(sys.implementation.version)
try:
    # GraalPy 24 reports its Python version in sys.implementation.version.
    import __graalpython__
    release = __graalpython__.get_graalvm_version()
except (ImportError, AttributeError):
    pass
print(json.dumps({"implementation": sys.implementation.name,
                  "implementationVersion": release,
                  "language": version(sys.version_info), "version": sys.version,
                  "cacheTag": sys.implementation.cache_tag}))
"""


def language_mismatch(language, reference):
    """True when an interpreter implements another minor version than the reference."""
    return language.split(".")[:2] != reference.split(".")[:2]


def identify(executable, runtime, cwd, reference):
    info = run(executable, "-c", DESCRIBE, cwd=cwd)
    try:
        described = json.loads(info.stdout)
    except ValueError:
        described = {}
    name, version = described.get("implementation"), described.get("version")
    if info.returncode or name != IMPLEMENTATIONS.get(runtime, runtime) or not version:
        raise ValueError(f"{executable} is not {RUNTIME_NAMES[runtime]}. {info.stderr.strip()}")
    language = described["language"]
    if runtime in ("cpython", "pypy") and language != reference.cpython:
        raise ValueError(f"{RUNTIME_NAMES[runtime]} must target Python {reference.cpython}, got {language}.")
    if runtime == "graalpy" and language_mismatch(language, reference.cpython):
        raise ValueError(f"GraalPy must target Python {reference.minor}, got {language}.")
    if runtime == "freethreaded" and "free-threading build" not in version:
        raise ValueError(f"{executable} is not a free-threaded CPython build.")
    return {"id": runtime, "name": RUNTIME_NAMES[runtime], "version": version,
            "implementation": name, "implementationVersion": described["implementationVersion"],
            "language": described["language"], "cacheTag": described.get("cacheTag"),
            "crossVersion": language_mismatch(language, reference.cpython)}


def extract_tests(archive, directory, reference):
    if not archive:
        archive = directory / reference.archive
        urlretrieve(reference.archive_url, archive)
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != reference.archive_sha256:
        raise ValueError(f"The digest of {archive} does not match the official archive.")
    test_path = f"Python-{reference.cpython}/Lib/test"
    with tarfile.open(archive) as source:
        members = [item for item in source.getmembers() if item.name.startswith(test_path + "/")]
        source.extractall(directory, members, filter="data")
    guard_harness(directory / test_path)
    # Keep the other contents of CPython's Lib off the target's import path.
    return directory / test_path


def replace_once(path, original, replacement):
    source = path.read_text(encoding="utf-8")
    if source.count(original) != 1:
        raise ValueError(f"Unexpected test harness: {original!r} should appear once in {path}.")
    path.write_text(source.replace(original, replacement), encoding="utf-8")


# Stands in for _opcode when the interpreter has no specializing compiler.
OPCODE_GUARD = """
try:
    import _opcode
except ImportError:
    class _opcode:
        ENABLE_SPECIALIZATION = ENABLE_SPECIALIZATION_FT = False
"""
INLINE_VALUES_GUARD = """
try:
    from _testinternalcapi import has_inline_values
except ImportError:
    has_inline_values = None
"""


def guard_harness(tests):
    """Keep CPython-only modules that CPython's test harness imports from blocking every test."""
    # The package initializer sets up a CPython-only backend even when the
    # selected tests only need PyTest. CTest already skips an absent backend.
    accelerator_setup = "cjson.JSONDecodeError = cjson.decoder.JSONDecodeError = json.JSONDecodeError"
    replace_once(tests / "test_json" / "__init__.py", accelerator_setup,
                 "if cjson is not None:\n    " + accelerator_setup)
    # From Python 3.13, test.support imports _opcode, the internals of CPython's
    # compiler, only to skip the tests that require its specializing interpreter.
    # GraalPy has no _opcode, so no test would load: those tests are skipped instead.
    support = tests / "support" / "__init__.py"
    if "\nimport _opcode\n" in support.read_text(encoding="utf-8"):
        replace_once(support, "\nimport _opcode\n", OPCODE_GUARD)
    # From Python 3.13, test_class imports a helper of CPython's test build for its
    # tests of the object layout, which are not selected.
    test_class = tests / "test_class.py"
    inline_values = "\nfrom _testinternalcapi import has_inline_values\n"
    if inline_values in test_class.read_text(encoding="utf-8"):
        replace_once(test_class, inline_values, INLINE_VALUES_GUARD)


def result(status, detail=""):
    return {"status": status, "detail": detail}


# Text that only appears when the interpreter itself fails, below the Python level.
INTERNAL_FAILURES = ("java.lang.", "com.oracle.truffle.", "Fatal Python error", "RPython traceback",
                     "panicked at")


def internal_failure(text):
    return any(marker in text for marker in INTERNAL_FAILURES)


def invoke(executable, *args, cwd, timeout=30):
    try:
        completed = run(executable, *args, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return result("timeout", f"The process exceeded {timeout} seconds.")
    except OSError as exc:
        return result("blocked", str(exc))
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        # A host exception or a fatal error is a failure of the interpreter, not of the
        # measurement. Any other exit stays blocked: the cause is unknown.
        if completed.returncode < 0:
            status = "crash"
        elif internal_failure(detail):
            status = "internalError"
        else:
            status = "blocked"
        if detail:
            return result(status, detail)
        return result(status, f"Exit code {completed.returncode}")
    return completed.stdout.strip()


def observe(executable, probe, cwd):
    module, *attributes = probe.api.split(".")
    expected_exception = ""
    exception_type = "None"
    if probe.expected.startswith("exception: "):
        expected_exception = probe.expected.removeprefix("exception: ")
        owner, _, name = expected_exception.rpartition(".")
        namespace = "module" if owner else "__import__('builtins')"
        exception_type = f"getattr({namespace}, {name!r}, None)"
    preparation = indent(dedent(probe.setup).strip(), "            ")
    code = f"""
try:
    module = __import__({module!r})
except ImportError as exc:
    print('missing', {module!r}, str(exc))
else:
    try:
        api = module
        for attribute in {attributes!r}:
            api = getattr(api, attribute)
    except AttributeError:
        print('missing', {probe.api!r})
    else:
        try:
{preparation}
            value = {probe.expression}
        except Exception as exc:
            expected = {exception_type}
            if expected is not None and isinstance(exc, expected):
                print('exception', {expected_exception!r})
            else:
                print('unexpected-exception', type(exc).__name__)
        else:
            print('value', type(value).__name__, repr(value))
"""
    output = invoke(executable, "-c", code, cwd=cwd)
    if isinstance(output, dict):
        return output
    kind, _, payload = output.partition(" ")
    if kind in ("missing", "blocked"):
        return result(kind, payload)
    if kind == "exception":
        return f"exception: {payload}"
    if kind == "unexpected-exception":
        return f"unexpected exception: {payload}"
    if kind == "value":
        value_type, _, value = payload.partition(" ")
        try:
            return f"{value_type}: {ast.literal_eval(value)!r}"
        except (ValueError, SyntaxError):
            pass
    return result("blocked", f"Unreadable process output: {output}")


def comparisons(executables, cwd, lib=None, reference=REFERENCES[DEFAULT]):
    rows = []
    for probe in PROBES:
        baseline = observe(executables["cpython"], probe, cwd)
        outcomes = {}
        for runtime, executable in executables.items():
            observation = baseline if runtime == "cpython" else observe(executable, probe, cwd)
            if isinstance(observation, dict):
                outcome = observation
            elif baseline != probe.expected:
                status = "blocked" if runtime == "cpython" else "unverified"
                outcome = result(status, f"Expected by the corpus: {probe.expected}\nObserved: {observation}")
            else:
                outcome = result("passed" if observation == baseline else "different", observation)
            outcomes[runtime] = outcome
        snippet = "\n".join(part for part in (dedent(probe.setup).strip(), probe.expression) if part)
        snippet = snippet.replace("api(", probe.api + "(").replace("module.", probe.module + ".")
        rows.append({"id": probe.id, "module": probe.module, "api": probe.api, "title": probe.title,
                     "contract": probe.contract, "contractSource": probe.contract_source(reference),
                     "code": f"import {probe.module}\n\n{snippet}", "source": source_url(probe.upstream, lib, reference),
                     "sourceTest": probe.upstream, "outcomes": outcomes})
    return rows


def thread_results(executables, cwd):
    """Measure CPU-bound thread scaling. A failed measurement keeps its status instead of a speedup."""
    measured = {}
    for runtime, executable in executables.items():
        observation = invoke(executable, str(ROOT / "threads.py"), cwd=cwd, timeout=120)
        try:
            measured[runtime] = observation if isinstance(observation, dict) else json.loads(observation)
        except ValueError:
            measured[runtime] = result("blocked", observation)
    return measured


def benchmark_results(executables, cwd):
    """Time each benchmark in its own process and check its answer against CPython's."""
    rows = []
    for name, (_, title) in BENCHMARKS.items():
        measured = {}
        for runtime, executable in executables.items():
            observation = invoke(executable, str(ROOT / "benchmarks.py"), name, cwd=cwd, timeout=240)
            try:
                measured[runtime] = observation if isinstance(observation, dict) else json.loads(observation)
            except ValueError:
                measured[runtime] = result("blocked", observation)
        expected = measured["cpython"].get("result")
        outcomes = {}
        for runtime, observed in measured.items():
            if "samples" not in observed:
                outcomes[runtime] = observed
            elif expected is None:
                outcomes[runtime] = result("unverified", f"The CPython reference did not finish.\nObserved: {observed['result']}")
            elif observed["result"] != expected:
                outcomes[runtime] = result("different", f"Expected: {expected}\nObserved: {observed['result']}")
            else:
                outcomes[runtime] = {"status": "passed", "detail": "", "first": observed["first"],
                                     **summarize(observed["samples"])}
        rows.append({"id": name, "title": title, "outcomes": outcomes})
    return rows


# The last line of a test module that does not load because a module lacks a name.
MISSING_NAME = re.compile(r"ImportError: cannot import name '(?P<name>\w+)' from '(?P<module>[\w.]+)'"
                          r"|AttributeError: module '(?P<owner>[\w.]+)' has no attribute '(?P<attribute>\w+)'")


def version_gap(outcome, runtime, language, reference, reference_python, cwd):
    """Explanation when a test module does not load because the interpreter implements another
    Python version, or ships the standard library of another release of the same version.
    None for any other blocked measurement."""
    if outcome["status"] != "blocked" or not language:
        return None
    name = RUNTIME_NAMES[runtime]
    if language_mismatch(language, reference.cpython):
        return (f"{name} implements Python {language}. This test module, written for Python {reference.minor}, "
                f"does not load there.")
    lines = outcome["detail"].strip().splitlines()
    match = MISSING_NAME.match(lines[-1]) if lines and language != reference.cpython else None
    if not match:
        return None
    module = match["module"] or match["owner"]
    attribute = match["name"] or match["attribute"]
    if module.split(".")[0] == "test":
        return None
    # Only a name that the reference defines in Python code: a missing name in a module
    # written in C or Rust is a gap of the interpreter itself.
    check = (f"import {module} as module; "
             f"print(hasattr(module, {attribute!r}) and module.__file__.endswith('.py'))")
    if invoke(reference_python, "-c", check, cwd=cwd) != "True":
        return None
    return (f"The test imports {module}.{attribute}, which the Python {reference.cpython} standard library "
            f"defines in Python code. {name} ships the standard library of Python {language}, which lacks it.")


def upstream_outcome(executable, tests, method, cwd):
    """Run one CPython test in a directory of its own: the tests write their temporary files,
    named after test.support.os_helper.TESTFN, in the current directory."""
    directory = tempfile.mkdtemp(prefix="upstream-", dir=cwd)
    try:
        observation = invoke(executable, str(ROOT / "upstream.py"), str(tests.parent.absolute()), method,
                             cwd=directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    try:
        return observation if isinstance(observation, dict) else json.loads(observation)
    except ValueError:
        return result("blocked", observation)


def upstream_results(executables, tests, cwd, reference=REFERENCES[DEFAULT], languages=None):
    """Run the selected CPython test methods on the interpreters that target the same Python version,
    one process per test and interpreter, as many at a time as the machine has cores.
    languages maps each interpreter to the Python version it implements."""
    languages = languages or {}
    runtimes = [runtime for runtime in UPSTREAM_RUNTIMES if runtime in executables]
    selected = [(module, method) for module, methods in UPSTREAM.items() for method in methods]
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
        jobs = {(method, runtime): pool.submit(upstream_outcome, executables[runtime], tests, method, cwd)
                for _, method in selected for runtime in runtimes}
    rows = []
    for module, method in selected:
        outcomes = {runtime: jobs[(method, runtime)].result() for runtime in runtimes}
        for runtime in runtimes[1:]:
            note = version_gap(outcomes[runtime], runtime, languages.get(runtime), reference,
                               executables["cpython"], cwd)
            if note:
                outcomes[runtime] = result("versionGap", f"{note}\n\n{outcomes[runtime]['detail']}")
        if outcomes["cpython"]["status"] != "passed":
            for runtime in runtimes[1:]:
                observed = outcomes[runtime]
                outcomes[runtime] = result("unverified", f"Observed status: {observed['status']}\n{observed['detail']}")
        rows.append({"id": method, "module": module, "title": method.split(".")[-1],
                     "source": source_url(method, tests.parent, reference), "sourceTest": method, "outcomes": outcomes})
    return rows


def timed(phase, function, *args):
    """Call function, writing how long it took to the log: the step summary only gets the totals."""
    start = time.monotonic()
    try:
        return function(*args)
    finally:
        print(f"{phase}: {time.monotonic() - start:.0f} s", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", choices=REFERENCES, default=DEFAULT,
                        help="Python version to measure. Every interpreter must implement it, except the "
                             "free-threaded build and RustPython")
    parser.add_argument("--cpython", default=sys.executable, help="Reference CPython binary of that version")
    parser.add_argument("--pypy", help="PyPy binary implementing that version")
    parser.add_argument("--graalpy", help="Standalone GraalPy binary. Added to the shared cases when given.")
    parser.add_argument("--rustpython", help="RustPython binary. Tested on packages with a pure-Python wheel only.")
    parser.add_argument("--freethreaded", help="Free-threaded CPython 3.14 binary. Added to every view but the packages when given.")
    parser.add_argument("--runtimes", type=Path,
                        help="Measure every interpreter fetch.py downloaded into this directory, "
                             "in addition to the binaries given above")
    parser.add_argument("--history", type=Path, action="append", default=[],
                        help="history.json from an earlier run, extended by this one. Repeatable: only "
                             "entries measured against the same Python version are kept")
    parser.add_argument("--benchmarks", action="store_true", help="Time compute kernels and standard library workloads")
    parser.add_argument("--applications", action="store_true", help="Run the Django, Bottle, NumPy, attrs, Click and Markdown scenarios in a temporary directory")
    parser.add_argument("--packages", action="store_true", help="Install and import the 50 most downloaded PyPI projects")
    parser.add_argument("--source", type=Path, help="Official CPython source archive of that version, downloaded when omitted")
    parser.add_argument("--output", type=Path, default=ROOT / "dist", help="Directory of the generated site")
    args = parser.parse_args()
    reference = REFERENCES[args.reference]

    try:
        executables = {}
        for runtime in RUNTIME_NAMES:
            downloaded = executable(runtime, reference.minor, args.runtimes) if args.runtimes else None
            if runtime != "cpython" and not getattr(args, runtime) and downloaded and downloaded.exists():
                setattr(args, runtime, str(downloaded))
            command = getattr(args, runtime)
            if command:
                path = shutil.which(command)
                if not path:
                    raise ValueError(f"Binary not found: {command}")
                executables[runtime] = os.path.abspath(path)

        with tempfile.TemporaryDirectory(prefix="python-conformity-") as temp:
            directory = Path(temp)
            runtimes = [identify(path, runtime, directory, reference) for runtime, path in executables.items()]
            for runtime, threads in timed("threads", thread_results, executables, directory).items():
                next(item for item in runtimes if item["id"] == runtime)["threads"] = threads
            benchmarks = timed("benchmarks", benchmark_results, executables, directory) if args.benchmarks else []
            tests = extract_tests(args.source, directory, reference)
            report = {
                "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "platform": f"{platform.system()} {platform.release()} · {platform.machine()}",
                "reference": reference.cpython,
                "notes": list(reference.notes),
                "runtimes": runtimes,
                "common": timed("common", comparisons, executables, directory, tests.parent, reference),
                "upstream": timed("upstream", upstream_results, executables, tests, directory, reference,
                                  {item["id"]: item["language"] for item in runtimes}),
                "benchmarks": benchmarks,
                "applications": timed("applications", application_results, executables, directory, invoke,
                                       reference.numpy) if args.applications else [],
                "packages": timed("packages", package_results,
                                  {runtime: path for runtime, path in executables.items() if runtime not in NOT_IN_PACKAGES},
                                  directory, reference.ranking, PURE_PYTHON_ONLY) if args.packages else None,
            }
            previous = [entry for path in args.history for entry in load_history(path)
                        if not language_mismatch(entry.get("reference", ""), reference.cpython)]
            generate(report, args.output, previous, site=site_layout(reference))
    except (OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError) as exc:
        parser.exit(1, f"Measurement aborted: {exc}\n")

    print(f"{len(report['common'])} shared cases · {len(report['upstream'])} upstream tests · {args.output / 'index.html'}")
    for suite in ("common", "upstream", "applications"):
        for runtime in executables:
            outcomes = [row["outcomes"][runtime]["status"] for row in report[suite] if runtime in row["outcomes"]]
            if outcomes:
                print(f"{suite} / {runtime}: {outcomes.count('passed')}/{len(outcomes)} passed")
    if report["packages"]:
        for runtime in report["packages"]["items"][0]["outcomes"]:
            counts = {}
            for package in report["packages"]["items"]:
                status = package["outcomes"][runtime]["status"]
                counts[status] = counts.get(status, 0) + 1
            print(f"packages / {runtime}: {counts}")
    # A selected test whose method the sources no longer define where expected links to a whole file.
    unlinked = [row["id"] for row in report["upstream"] if "#L" not in row["source"]]
    for test_id in unlinked:
        print(f"No source line for {test_id}: update the selection with select_upstream.py.")
    return int(bool(unlinked) or any(row["outcomes"]["cpython"]["status"] != "passed"
                                     for suite in ("common", "upstream") for row in report[suite]))


if __name__ == "__main__":
    sys.exit(main())
