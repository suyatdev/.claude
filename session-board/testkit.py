"""Shared kit for the session-board suites (stage.test.py, order.test.py and the ones after them): the
@test registry, expect(), a runner that ends with `<label>: N passed, M failed`, the receipt call and a
temporary home folder, the recorded answers (`fixture`), fake programs (`fake_tool`) and a fixture git repo (`Repo`).
Not a test file itself.

TEST_ONLY=<part of a name> runs only the tests whose name holds that text. A TEST_ONLY run that matches
nothing is red, and a TEST_ONLY run never writes a receipt.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs. Standard library only.
"""

import contextlib
import json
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


# ------------------------------------------------------------------ recorded answers, fake programs, a fixture repo

FIXTURES = os.path.join(_HERE, "fixtures")
SCRIPT_MODE = 0o755
GIT = "/usr/bin/git"
GIT_TIME_LIMIT = 60
# This Mac has a git hook of its own and a global config, so a fixture repo never reads either.
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_AUTHOR_NAME": "Board Test", "GIT_AUTHOR_EMAIL": "board@example.com",
           "GIT_COMMITTER_NAME": "Board Test", "GIT_COMMITTER_EMAIL": "board@example.com"}
# Left over from a hook that runs the suite: any of these would point git at the wrong repository.
GIT_STRAY = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")


def fixture(name):
    """A recorded answer, session-board/fixtures/<name>.json, parsed afresh on every call so a test may change its copy."""
    if not name or os.path.basename(name) != name:
        raise ValueError("a fixture is named without a folder: {!r}".format(name))
    with open(os.path.join(FIXTURES, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)


def fake_tool(path, body):
    """An executable `/bin/sh` script at `path` that runs `body`; returns `path`. A fake that records what it got
    writes it to a file beside itself, named after "$0"."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as script:
        script.write("#!/bin/sh\n" + body.rstrip("\n") + "\n")
    os.chmod(path, SCRIPT_MODE)
    return path


class Repo:
    """A throwaway git setup in a new temporary folder: a bare `origin.git`, a main checkout `watched repo` on `main`
    that is pushed there (so `origin/main` exists), and worktrees beside them. `Repo(origin=False)` has no remote.

    Use it as a context manager. For its length the process environment carries what the fixture needs (`GIT_ENV`),
    so the product's own git calls, which add to the board's environment, get it too; the old values come back, and
    the folder goes, on the way out, also when the test failed. Every path it hands back is a real path."""

    def __init__(self, origin=True):
        self.has_origin = origin
        self.root = None
        self.main = None
        self.origin = None
        self._before = {}

    def __enter__(self):
        names = list(GIT_ENV) + list(GIT_STRAY)
        self._before = {name: os.environ.get(name) for name in names}
        try:
            for name in GIT_STRAY:
                os.environ.pop(name, None)
            os.environ.update(GIT_ENV)
            self._build()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_exc):
        for name, value in self._before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        if self.root:
            shutil.rmtree(self.root, ignore_errors=True)

    def _build(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="board-repo-"))
        self.main = os.path.join(self.root, "watched repo")
        os.mkdir(self.main)
        self.git(self.main, "init", "-b", "main")
        self.write(self.main, "README", "a repo for the tests\n")
        self.commit(self.main, "first")
        if self.has_origin:
            self.origin = os.path.join(self.root, "origin.git")
            self.git(self.root, "init", "--bare", "-b", "main", self.origin)
            self.git(self.main, "remote", "add", "origin", self.origin)
            self.git(self.main, "push", "-u", "origin", "main")

    def git(self, cwd, *args):
        """Runs git in `cwd` and returns its output; a failing call raises, naming the subcommand only."""
        proc = subprocess.run([GIT] + list(args), cwd=cwd, capture_output=True, text=True, timeout=GIT_TIME_LIMIT)
        if proc.returncode != 0:
            raise RuntimeError("git {} failed with exit {}".format(args[0], proc.returncode))
        return proc.stdout

    def write(self, tree, rel, content):
        """Writes `content` (text or bytes) to `rel` inside `tree`, making the folders on the way."""
        path = os.path.join(tree, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as out:
            out.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def commit(self, tree, message="change"):
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-m", message)

    def publish(self):
        """Commits what the main checkout holds and pushes it, so new worktrees start from it."""
        self.commit(self.main, "publish")
        if self.has_origin:
            self.git(self.main, "push", "origin", "main")

    def worktree(self, name, branch=None):
        """A new worktree `trees/<name>` that starts from `origin/main` (from `main` without a remote), on a new
        `branch`, or on no branch at all when `branch` is None."""
        path = os.path.join(self.root, "trees", name)
        base = "origin/main" if self.has_origin else "main"
        if branch is None:
            self.git(self.main, "worktree", "add", "--detach", path, base)
        else:
            self.git(self.main, "worktree", "add", "-b", branch, path, base)
        return os.path.realpath(path)


# ------------------------------------------------------------------ the spec's example object

SPEC_PATH = os.path.join(os.path.dirname(_HERE), "docs", "features", "session-board.md")
SPEC_OBJECT_MARK = "all that may ever reach a browser"
JSON_FENCE = "```json"
FENCE = "```"


def spec_object(text=None):
    """The `json` block that follows the words "all that may ever reach a browser" (Contract 6), parsed afresh. `text`
    is the spec's text; None reads the spec file. A spec without that block is an error, never an empty object."""
    if text is None:
        with open(SPEC_PATH, encoding="utf-8") as handle:
            text = handle.read()
    mark = text.find(SPEC_OBJECT_MARK)
    if mark < 0:
        raise ValueError("the spec does not hold the words {!r}".format(SPEC_OBJECT_MARK))
    fence = text.find(JSON_FENCE, mark)
    line_end = text.find("\n", fence) if fence >= 0 else -1
    if line_end < 0:
        raise ValueError("no json block follows those words")
    close = text.find("\n" + FENCE, line_end)
    if close < 0:
        raise ValueError("the json block is not closed")
    parsed = json.loads(text[line_end + 1:close])
    if type(parsed) is not dict or not parsed:
        raise ValueError("the json block is not an object with keys")
    return parsed


def __getattr__(name):
    """`kit.SPEC_OBJECT` reads the spec when it is used, not when this file is imported, so a suite that never asks
    for it does not depend on it. Each use is a new copy that a test may change."""
    if name == "SPEC_OBJECT":
        return spec_object()
    raise AttributeError("module {!r} has no attribute {!r}".format(__name__, name))
