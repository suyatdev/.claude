"""Shared kit for the session-board suites (stage.test.py, order.test.py and the ones after them): the
@test registry, expect(), a runner that ends with `<label>: N passed, M failed`, the receipt call and a
temporary home folder. Not a test file itself.

TEST_ONLY=<part of a name> runs only the tests whose name holds that text. A TEST_ONLY run that matches
nothing is red, and a TEST_ONLY run never writes a receipt.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs. Standard library only.
"""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
ONLY_VAR = "TEST_ONLY"
NOT_STAGED_NOTICE = "not staged yet: no receipt"
# Words the marker writer (hooks/lib/write-test-marker.py) uses for a suite whose files git does not know yet:
# a test file that is not in the index fails its `ls-files`; a tracked test without a tracked partner is skipped.
WRITER_UNTRACKED_TEST = "did not match any file(s) known to git"
WRITER_UNTRACKED_SUBJECT = "marker skipped"
WRITER_TIME_LIMIT = 60

_TESTS = []  # (name, fn) in definition order


class Fail(Exception):
    """A test's own verdict: the condition it expected did not hold."""


class Skip(Exception):
    """A test that cannot run here; counted apart, and not a failure."""


def expect(cond, *detail):
    if cond:
        return
    raise Fail(" ".join(str(part) for part in detail) if detail else "expectation failed")


def test(name):
    def register(fn):
        if any(known == name for known, _fn in _TESTS):
            raise ValueError("two tests are named {!r}".format(name))
        _TESTS.append((name, fn))
        return fn
    return register


def _run_one(name, fn):
    """Returns "pass", "fail" or "skip"; an unexpected exception is a failed test, not the end of the suite."""
    try:
        fn()
    except Skip as skipped:
        print("skip -- {}\n    {}".format(name, skipped))
        return "skip"
    except Fail as failed:
        print("FAIL -- {}\n    {}".format(name, failed))
        return "fail"
    except SystemExit as leaving:  # a test that ends the program would otherwise end the suite with no summary
        print("FAIL -- {}\n    the test called sys.exit({!r})".format(name, leaving.code))
        return "fail"
    except Exception:  # an unexpected error is red for this test only
        print("FAIL -- {}\n    raised:\n{}".format(name, _indent(traceback.format_exc())))
        return "fail"
    print("ok   -- {}".format(name))
    return "pass"


def _indent(text):
    return "\n".join("      " + line for line in text.rstrip().splitlines())


def main(label):
    only = os.getenv(ONLY_VAR)
    chosen = [(name, fn) for name, fn in _TESTS if not only or only in name]
    counts = {"pass": 0, "fail": 0, "skip": 0}
    if not _TESTS:
        print("FAIL -- no test is registered")
        counts["fail"] += 1
    elif not chosen:
        print("FAIL -- {}={!r} matches no test".format(ONLY_VAR, only))
        counts["fail"] += 1
    for name, fn in chosen:
        counts[_run_one(name, fn)] += 1
    print("\n{}: {} skipped".format(label, counts["skip"]))
    print("{}: {} passed, {} failed".format(label, counts["pass"], counts["fail"]))
    return 1 if counts["fail"] else 0


def _repo_root():
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE, capture_output=True, text=True,
                          timeout=WRITER_TIME_LIMIT)
    if proc.returncode != 0:
        raise SystemExit("receipt: not inside a git repository: {}".format(proc.stderr.strip()))
    return proc.stdout.strip()


def receipt(writer, suite):
    """Run the marker writer from the repo root for `suite`. A suite git does not know yet is no failure."""
    if os.getenv(ONLY_VAR):
        print("{} run: no receipt".format(ONLY_VAR))
        return
    root = _repo_root()
    writer_path = writer if os.path.isabs(writer) else os.path.join(root, writer)
    proc = subprocess.run([sys.executable, "-I", writer_path, os.path.abspath(suite)], cwd=root,
                          capture_output=True, text=True, timeout=WRITER_TIME_LIMIT)
    untracked = (proc.returncode == 1 and WRITER_UNTRACKED_TEST in proc.stderr) or \
                (proc.returncode == 0 and WRITER_UNTRACKED_SUBJECT in proc.stderr)
    if untracked:
        print(NOT_STAGED_NOTICE)
        return
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit("receipt: the marker writer failed with exit {}".format(proc.returncode))
    print("receipt written for {}".format(os.path.basename(suite)))


@contextlib.contextmanager
def home():
    """An empty temporary home folder, with HOME pointing at it; removed, and HOME put back, afterwards."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="board-home-"))
    before = os.getenv("HOME")
    os.environ["HOME"] = folder
    try:
        yield folder
    finally:
        if before is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = before
        shutil.rmtree(folder, ignore_errors=True)
