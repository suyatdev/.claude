#!/usr/bin/env python3
"""Tests for `run` in session-board/collect.py, the one place that starts a program for the board: its own process
group, no standard error, a time limit that kills everything it started, and an end to every wait; and that no read
prints or logs.
Run: /usr/bin/python3 -I session-board/collect_run.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 4 (the table of limits). Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Part 4D; brief: .claude/tmp/sb/4d.md ("run"). This is the second half of collect.test.py, split off so that neither
file passes 800 lines; it has no partner file, so it writes no receipt and is run by hand before a commit that touches
`run`. TEST_ONLY=<part of a name> runs only those tests. A missing collect.py turns the whole suite red.

Every program started here is a fake script from `fake_tool` or this Python; whatever a test starts is killed in
`finally`, also what left the process group. A wait on a process is `os.kill(pid, 0)` until a time is up, never a
fixed sleep.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import errno
import io
import logging
import os
import shutil
import signal
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path; both are appended, never put in front.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import links  # noqa: E402
import collect  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
LIMIT = 2.0  # a child must have started and written its files well before this runs out
GONE_WAIT = 3.0  # how long a killed process may take to disappear
POLL = 0.01
HANG_EXTRA = 3.0  # what a call may take beyond its limit when a grandchild that left the group holds the pipe
PIDS_WAIT = 3.0
NOW = 1798211000
BIG = 300000
# Both children ignore the polite signals, so only SIGKILL removes them. `$0.pids` holds the child's own ID and the
# grandchild's, one line. The grandchild either holds the output pipe, or has let it go, so that the child's exit
# ends the read at once.
GRANDCHILD = 'trap "" TERM HUP INT\nsleep 60 {} &\necho "$$ $!" > "$0.pids"\n'
HOLDS_PIPE, LETS_GO = "", ">/dev/null 2>&1"
INSPECT = ("import os, sys\nnull = os.stat(os.devnull)\n"
           "print(int(os.path.samestat(os.fstat(2), null)), int(os.path.samestat(os.fstat(0), null)),"
           " len(sys.stdin.buffer.read()))\n")
# A grandchild in a session of its own: killing the group does not reach it, and it keeps the output pipe open.
ESCAPE = ('"{py}" -c "import os, sys, time; os.setsid(); open(sys.argv[1], \'w\').write(str(os.getpid())); '
          'time.sleep(60)" "$0.escaped" &\n'
          'i=0\nwhile [ ! -s "$0.escaped" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done\n')


@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-run-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_gone(pid):
    end = time.time() + GONE_WAIT
    while time.time() < end:
        if not alive(pid):
            return True
        time.sleep(POLL)
    return not alive(pid)


def read_ints(path):
    """The whole numbers in `path`, once there are some; the file is written by a child that has already started."""
    end = time.time() + PIDS_WAIT
    while time.time() < end:
        with contextlib.suppress(OSError, ValueError):
            with open(path) as handle:
                numbers = [int(word) for word in handle.read().split()]
            if numbers:
                return numbers
        time.sleep(POLL)
    raise kit.Fail("no process IDs were written to " + os.path.basename(path))


def reap(pids):
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def python(code, *args, **kwargs):
    return collect.run([sys.executable, "-c", code] + list(args), LIMIT, **kwargs)


# ------------------------------------------------------------------ the plan's table

@test("run: a missing program, a failed exit and a time limit give None, and nothing it started is left")
def _none_and_nothing_left():
    with scratch() as root:
        expect(collect.run([J(root, "absent")], LIMIT) is None, "a missing program")
        partial = kit.fake_tool(J(root, "partial"), "echo some output\nexit 1")
        expect(collect.run([partial], LIMIT) is None, "a failed exit gave its output")
        expect(collect.run([kit.fake_tool(J(root, "ok"), "echo fine")], LIMIT) == b"fine\n", "exit 0 gives the output")
        expect(collect.run([kit.fake_tool(J(root, "quiet"), "exit 0")], LIMIT) == b"", "exit 0 with no output is not None")
        for name, hold, tail, seconds in (("fails", LETS_GO, "exit 3", LIMIT), ("fails holding the pipe", HOLDS_PIPE, "exit 3", LIMIT),
                                          ("runs on", HOLDS_PIPE, "wait", LIMIT)):
            path = kit.fake_tool(J(root, name.replace(" ", "-")), GRANDCHILD.format(hold) + tail)
            pids = []
            try:
                began = time.time()
                got = collect.run([path], seconds)
                took = time.time() - began
                pids = read_ints(path + ".pids")
                expect(got is None, name, "gave", got)
                expect(took < seconds + HANG_EXTRA, name, "took", took)
                expect(len(pids) == 2, "the child and its grandchild:", pids)
                for pid in pids:
                    expect(wait_gone(pid), name + ": process", pid, "is still there")
            finally:
                reap(pids)


# ------------------------------------------------------------------ what the table has no row for

@test("run: the program runs in a process group of its own")
def _own_group():
    got = python("import os; print(os.getpid(), os.getpgrp())")
    expect(got is not None, "no answer")
    pid, group = [int(word) for word in got.split()]
    expect(group == pid, "it leads its own group:", pid, group)
    expect(group != os.getpgrp(), "it is in the board's group")


@test("run: standard error goes to /dev/null and standard input is the bytes given, or /dev/null")
def _stderr_and_stdin():
    with scratch() as root:
        leaked, busy = J(root, "stderr"), J(root, "stdin")
        with open(busy, "wb") as handle:
            handle.write(b"the board's own input")
        keep_err, keep_in = os.dup(2), os.dup(0)
        try:
            # the board's own 2 and 0 are files for this call, so a child that inherits one shows it
            with open(leaked, "wb") as sink, open(busy, "rb") as source:
                os.dup2(sink.fileno(), 2)
                os.dup2(source.fileno(), 0)
                try:
                    nothing = python(INSPECT)
                    given = python(INSPECT, stdin=b"hello")
                    loud = python("import sys; sys.stderr.write('noise'); print('out')")
                finally:
                    os.dup2(keep_err, 2)
                    os.dup2(keep_in, 0)
            with open(leaked, "rb") as seen:
                expect(seen.read() == b"", "something reached the board's standard error")
        finally:
            os.close(keep_err)
            os.close(keep_in)
    expect(nothing == b"1 1 0\n", "no stdin: error and input are /dev/null:", nothing)
    expect(given == b"1 0 5\n", "stdin given: the bytes arrive:", given)
    expect(loud == b"out\n", "the output of a program that also writes to stderr:", loud)


@test("run: env adds to the board's own variables, and cwd is the folder given")
def _env_and_cwd():
    before = os.getenv("BOARD_TEST_KEPT")
    os.environ["BOARD_TEST_KEPT"] = "kept"
    try:
        with scratch() as root:
            code = "import os; print(os.getenv('BOARD_TEST_ADDED'), os.getenv('BOARD_TEST_KEPT'), os.getcwd())"
            got = python(code, env={"BOARD_TEST_ADDED": "added"}, cwd=root)
            expect(got == "added kept {}\n".format(root).encode(), got)
            expect(python("import os; print(os.getenv('BOARD_TEST_ADDED'))") == b"None\n", "env leaked into the next call")
    finally:
        if before is None:
            os.environ.pop("BOARD_TEST_KEPT", None)
        else:
            os.environ["BOARD_TEST_KEPT"] = before


@test("run: a folder that is gone and a program that cannot start give None, and never raise")
def _cannot_start():
    with scratch() as root:
        gone = J(root, "gone")
        os.mkdir(gone)
        os.rmdir(gone)
        expect(collect.run([sys.executable, "-c", "print(1)"], LIMIT, cwd=gone) is None, "a folder that is gone")
        plain = J(root, "plain")
        with open(plain, "w") as handle:
            handle.write("#!/bin/sh\necho no\n")
        os.chmod(plain, 0o644)
        expect(collect.run([plain], LIMIT) is None, "not executable")
        expect(collect.run([root], LIMIT) is None, "a folder as the program")
        lost = J(root, "lost")
        with open(lost, "w") as handle:
            handle.write("#!/nonexistent/interpreter\n")
        os.chmod(lost, 0o755)
        expect(collect.run([lost], LIMIT) is None, "a script whose interpreter is missing")


@test("run: output larger than a pipe holds comes back whole")
def _big_output():
    got = python("import sys; sys.stdout.write('x' * {})".format(BIG))
    expect(got is not None and len(got) == BIG, "got", None if got is None else len(got))


@test("run: a grandchild that left the group does not hang it")
def _escaped_grandchild():
    pids = []
    with scratch() as root:
        for name, tail, seconds, may_answer in (("fails", "exit 3", LIMIT, False), ("runs on", "sleep 60", LIMIT, False),
                                                ("exits", "exit 0", LIMIT, True)):
            path = kit.fake_tool(J(root, name), ESCAPE.format(py=sys.executable) + tail)
            try:
                began = time.time()
                got = collect.run([path], seconds)
                took = time.time() - began
                pids = read_ints(path + ".escaped")
                expect(took < seconds + HANG_EXTRA, name + ": it waited for the pipe for", took, "seconds")
                expect(got is None or may_answer, name + ": gave", got)
            finally:
                reap(pids)
            expect(wait_gone(pids[0]), "the test's own cleanup left a process")


@test("nothing is printed or logged, whatever a read does and whatever fails")
def _silent():
    records = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record)

    root_logger = logging.getLogger()
    level, handler = root_logger.level, Catch()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG)
    out, err = io.StringIO(), io.StringIO()
    flat = collect.Tools("/nonexistent/claude", "/nonexistent/gh", "/usr/bin/git")
    try:
        with scratch() as root, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            collect.run([J(root, "absent")], LIMIT)
            collect.run([sys.executable, "-c", "import sys; sys.exit(3)"], LIMIT)
            collect.sessions(flat)
            collect.session_file(root, links.Entry(1, 1, "a", root, "b", None, None, None), NOW)
            collect.read_card(J(root, "absent.md"))
            collect.folder(flat, J(root, "gone"), root)
            collect.trees(flat, J(root, "gone"))
            collect.copies([root], "nothing")
            collect.offered([root])
    finally:
        root_logger.removeHandler(handler)
        root_logger.setLevel(level)
    expect(out.getvalue() == "" and err.getvalue() == "", "printed:", out.getvalue(), err.getvalue())
    expect(records == [], "logged:", [record.getMessage() for record in records])


@test("session files: the <digits>.json of a folder as full paths, sorted; a folder that is not there gives []; nothing is opened")
def _session_files():
    import builtins
    wanted = ("1.json", "22.json", "333.json", "4444.json")
    # Names that are not `<digits>.json`: another ending, a letter, nothing before the dot, a sign, a space, digits that are
    # not ASCII, and a file that is only a neighbour of a good one.
    others = ("4104.key", "x.json", "1x.json", ".json", "5.json.tmp", "-7.json", "1 .json", "\u0663.json", "9.json.bak",
              "json", "notes")
    with scratch() as root:
        for name in ("333.json", "1.json", "4444.json", "22.json") + others:
            with open(J(root, name), "w") as handle:
                handle.write("{}")
        os.mkdir(J(root, "inner"))
        with open(J(root, "inner", "9.json"), "w") as handle:
            handle.write("{}")
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def noted_open(path, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_open(path, *args, **kwargs)

        def noted_os_open(path, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_os_open(path, *args, **kwargs)

        builtins.open, os.open = noted_open, noted_os_open
        try:
            got = collect.session_files(root)
            nothing = collect.session_files(J(root, "absent"))
            plain = collect.session_files(J(root, wanted[0]))
        finally:
            builtins.open, os.open = real_open, real_os_open
        empty = tempfile.mkdtemp(dir=root)
        expect(got == [J(root, name) for name in wanted], "the listing:", got)
        expect(type(got) is list and all(os.path.isabs(path) for path in got), "a list of full paths:", got)
        expect(nothing == [] and plain == [], "a folder that is not there, or a file:", nothing, plain)
        expect(collect.session_files(empty) == [], "an empty folder")
        expect(opened == [], "it opened:", opened)


def _oserror_of(call):
    """The OSError that `call()` lets out, or None if it answered."""
    try:
        call()
    except OSError as caught:
        return caught
    return None


@test("session files: a folder that cannot be listed lets its error out; only a missing folder or a file gives []")
def _session_files_errors():
    with scratch() as root:
        with open(J(root, "1.json"), "w") as handle:
            handle.write("{}")
        for what, path in (("missing", J(root, "absent")), ("missing, with a parent that is missing too", J(root, "absent", "deeper")),
                           ("a file", J(root, "1.json")), ("below a file", J(root, "1.json", "deeper"))):
            expect(collect.session_files(path) == [], what, "should give []")
        locked = J(root, "locked")
        os.mkdir(locked)
        os.chmod(locked, 0)
        try:
            if os.geteuid() == 0:
                raise kit.Skip("root may list any folder")
            caught = _oserror_of(lambda: collect.session_files(locked))
            expect(isinstance(caught, PermissionError), "a folder nobody may list gave", caught)
        finally:
            os.chmod(locked, 0o755)
        real_listdir = os.listdir

        def too_many(path):
            raise OSError(errno.EMFILE, "Too many open files")

        os.listdir = too_many
        try:
            caught = _oserror_of(lambda: collect.session_files(root))
        finally:
            os.listdir = real_listdir
        expect(caught is not None and caught.errno == errno.EMFILE, "too many open files gave", caught)
        expect(collect.session_files(root) == [J(root, "1.json")], "the real listing still works")


def _tree_with(root, name, cards):
    tree = J(root, name)
    os.makedirs(J(tree, collect.FEATURES))
    for card in cards:
        with open(J(tree, collect.FEATURES, card), "w") as handle:
            handle.write("not even a card: only the file name counts")
    return tree


@test("card names: every card name of every worktree by file names alone, nothing opened, none read")
def _card_names():
    import builtins
    with scratch() as root:
        one = _tree_with(root, "one", ["a.md", "b.md", "a.spec.md", ".md", "notes.txt", "c.md.bak", "d.spec.md", "e.MD"])
        two = _tree_with(root, "two", ["b.md", "f.md"])
        bare = J(root, "bare")
        os.makedirs(bare)
        absent = J(root, "absent")
        everywhere = [one, two, bare, absent]
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def noted_open(path, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_open(path, *args, **kwargs)

        def noted_os_open(path, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_os_open(path, *args, **kwargs)

        builtins.open, os.open = noted_open, noted_os_open
        try:
            got = collect.card_names(everywhere)
            single = collect.card_names([two])
            none = collect.card_names([])
            nowhere = collect.card_names([bare, absent])
        finally:
            builtins.open, os.open = real_open, real_os_open
        expect(opened == [], "it opened:", opened)
        expect(type(got) is set and got == {"a", "b", "f"}, "the names of both trees, once each:", got)
        expect(single == {"b", "f"}, "one tree:", single)
        expect(type(none) is set and none == set() and nowhere == set(), "no worktrees, a bare one, one that is gone:", none, nowhere)
        expect(got == set(collect.offered(everywhere)), "the same names as the picker offers:", got, collect.offered(everywhere))


@test("card names: nothing is printed or logged")
def _card_names_silent():
    records = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record)

    root_logger = logging.getLogger()
    level, handler = root_logger.level, Catch()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG)
    out, err = io.StringIO(), io.StringIO()
    try:
        with scratch() as root, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            collect.card_names([_tree_with(root, "one", ["a.md"]), J(root, "absent")])
    finally:
        root_logger.removeHandler(handler)
        root_logger.setLevel(level)
    expect(out.getvalue() == "" and err.getvalue() == "", "printed:", out.getvalue(), err.getvalue())
    expect(records == [], "logged:", [record.getMessage() for record in records])


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("collect_run"))
