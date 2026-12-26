#!/usr/bin/env python3
"""Tests for session-board/store.py on a disk that fails half way: the order of the calls that save a file, a state
file that is set aside while the save after it fails, and the health line in an empty log.
Run: /usr/bin/python3 -I session-board/store_failures.test.py        (and again with Homebrew python3.14)

A second file because store.test.py is at the size limit for one file. Its stand-ins for os functions call the real
ones except where a test needs the failure, and `patched` puts each back in `finally`. No receipt is written here: it
belongs to store.test.py. A power cut itself is not tested, only the order of the calls and what a failing call leaves.
Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import errno
import os
import pathlib
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
# `-I` keeps this script's folder off sys.path; it is appended, never put in front.
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
import store  # noqa: E402

expect = kit.expect
test = kit.test

NOW = 1798052400
LATER = NOW + 100
DAMAGED = b"damaged state, not json"
J = os.path.join


# ------------------------------------------------------------------ builders
def clock():
    return NOW + 0.4


@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-failures-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@contextlib.contextmanager
def patched(owner, name, value):
    before = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, before)


def read_bytes(path):
    return pathlib.Path(path).read_bytes()


def put(path, data, perm=0o600):
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, perm)


def lines(folder, name="board.log"):
    return read_bytes(J(folder, name)).decode("utf-8").splitlines()


def kinds(folder):
    return [line.split(" ")[1] for line in lines(folder)]


def fields(line):
    return dict(item.split("=", 1) for item in line.split(" ")[2:])


def fails(call):
    try:
        call()
    except OSError as error:
        return error


def new_folder(root, name="state"):
    os.makedirs(J(root, name), 0o700)
    return J(root, name)


def spy(events, name):
    """A stand-in that calls the real function and records (name, the file number for os.open, else the first argument)."""
    real = getattr(os, name)

    def stand_in(*args):
        result = real(*args)
        if name != "open" or str(args[0]).endswith(".tmp"):
            events.append((name, result if name == "open" else args[0]))
        return result
    return stand_in


def refuses(name, error, only=lambda path: True):
    """A stand-in for os.open or os.chmod that raises `error` for a path that `only` accepts."""
    real = getattr(os, name)

    def stand_in(path, *rest, **named):
        if only(str(path)):
            raise error
        return real(path, *rest, **named)
    return stand_in


def broken_write(fd, data):
    raise OSError(errno.EIO, "write failed")


def known_marks(root, name):
    """A folder and its Log, which has written the marks a=1 b=0."""
    folder = new_folder(root, name)
    log = store.Log(folder, clock)
    log.health(a=True, b=False)
    return folder, log


def settled(folder, stand_in):
    """load_state on a damaged state.json while the save of the fresh state fails, then again on a working disk."""
    put(J(folder, "state.json"), DAMAGED)
    with stand_in:
        first = store.load_state(folder, NOW)
    expect(first == store.fresh(NOW), "the fresh state is still returned", first)
    expect(os.path.lexists(J(folder, "state.json")) and read_bytes(J(folder, "state.json")) == DAMAGED,
           "the damaged file stands at state.json again", os.listdir(folder))
    second = store.load_state(folder, LATER)
    expect(second == store.fresh(LATER), "a working disk sets it aside as usual", second)
    expect(read_bytes(J(folder, "state.json.bad")) == DAMAGED, ".bad holds the old bytes", os.listdir(folder))


# ------------------------------------------------------------------ files
@test("files: a save hands the temporary file's bytes to the disk before the rename, and a failed sync leaves the old file")
def _():
    with scratch() as root:
        folder = new_folder(root)
        put(J(folder, "state.json"), b"old bytes")
        events = []
        with patched(os, "open", spy(events, "open")), patched(os, "write", spy(events, "write")), \
                patched(os, "fsync", spy(events, "fsync")), patched(os, "replace", spy(events, "replace")):
            store.save_state(folder, store.fresh(NOW))
        fd = events[0][1]
        writes = [i for i, event in enumerate(events) if event == ("write", fd)]
        syncs = [i for i, event in enumerate(events) if event == ("fsync", fd)]
        renames = [i for i, event in enumerate(events) if event[0] == "replace" and event[1].endswith(".tmp")]
        expect(syncs, "os.fsync is called on the temporary file's own number", events)
        expect(writes and renames and max(writes) < syncs[0] < renames[0], "write, then fsync, then the rename", events)
        put(J(folder, "state.json"), b"old bytes")
        with patched(os, "fsync", refuses("fsync", OSError(errno.EIO, "sync failed"))):
            error = fails(lambda: store.save_state(folder, store.fresh(NOW + 1)))
        expect(error is not None and error.errno == errno.EIO, "save_state raises the error of the sync", error)
        expect(read_bytes(J(folder, "state.json")) == b"old bytes", "the old state.json stays byte for byte")
        expect(os.listdir(folder) == ["state.json"], "no temporary file is left", os.listdir(folder))


@test("files: an error from os.close closes the number once, and the old file stays")
def _():
    with scratch() as root:
        folder = new_folder(root)
        put(J(folder, "state.json"), b"old bytes")
        opened, closes = [], []
        real_close = os.close

        def close_(fd):
            if not opened or fd != opened[0][1]:
                return real_close(fd)
            closes.append(fd)
            if len(closes) == 1:
                real_close(fd)  # the number really is closed, and the call still reports an error
                raise OSError(errno.EIO, "close failed")
            raise OSError(errno.EBADF, "closed a second time")  # not passed on: it could hit a new owner of the number

        with patched(os, "open", spy(opened, "open")), patched(os, "close", close_):
            error = fails(lambda: store.save_state(folder, store.fresh(NOW)))
        expect(len(closes) == 1, "the temporary file's number is closed once", len(closes))
        expect(error is not None and error.errno == errno.EIO, "the error of the first close comes out", error)
        expect(read_bytes(J(folder, "state.json")) == b"old bytes", "the old state.json stays")
        expect(os.listdir(folder) == ["state.json"], "the temporary file is removed", os.listdir(folder))


# ------------------------------------------------------------------ state
@test("state: a save that fails after the damaged file was set aside puts it back, then a working disk sets it aside")
def _():
    full = OSError(errno.ENOSPC, "no space")
    with scratch() as root:
        problems = []
        for name, stand_in in (("open", refuses("open", full, lambda path: path.endswith(".tmp"))),
                               ("write", broken_write)):
            try:
                settled(new_folder(root, name), patched(os, name, stand_in))
            except kit.Fail as failed:
                problems.append("os.{} fails: {}".format(name, failed))
        expect(not problems, "; ".join(problems))


@test("state: a chmod that fails on the set-aside file still saves the fresh state, so the notice survives a restart")
def _():
    with scratch() as root:
        folder = new_folder(root)
        put(J(folder, "state.json"), DAMAGED)
        with patched(os, "chmod", refuses("chmod", OSError(errno.EPERM, "no chmod"), lambda path: path.endswith(".bad"))):
            store.load_state(folder, NOW)
        second = store.load_state(folder, LATER)
        expect(read_bytes(J(folder, "state.json.bad")) == DAMAGED, ".bad holds the old bytes", os.listdir(folder))
        expect(second["reset_at"] == NOW, "the notice is there at the next load_state", second["reset_at"])


@test("state: a state.json that is a link is set aside without changing the file it points to")
def _():
    with scratch() as root:
        target = J(new_folder(root, "outside"), "damaged.json")
        put(target, DAMAGED, 0o644)
        folder = new_folder(root)
        os.symlink(target, J(folder, "state.json"))
        result = store.load_state(folder, NOW)
        expect(result == store.fresh(NOW), "a fresh state is returned", result)
        expect("state.json.bad" in os.listdir(folder), "the link was set aside", os.listdir(folder))
        mode = os.stat(target).st_mode & 0o777
        expect(mode == 0o644 and read_bytes(target) == DAMAGED, "the file outside is as it was", oct(mode))


# ------------------------------------------------------------------ log
@test("log: a line into a board.log that was deleted or is empty begins with the known marks")
def _():
    with scratch() as root:
        folder, log = known_marks(root, "state")
        os.unlink(J(folder, "board.log"))
        log.line("read", n=1)
        expect(kinds(folder) == ["health", "read"], "deleted by hand", lines(folder))
        expect(fields(lines(folder)[0]) == {"a": "1", "b": "0"}, "the known marks", lines(folder))
        put(J(folder, "board.log"), b"")
        log.line("read", n=2)
        expect(kinds(folder) == ["health", "read"] and fields(lines(folder)[1]) == {"n": "2"}, "empty file", lines(folder))


@test("log: a rename that worked and a write after it that failed leave the next line with the known marks in front")
def _():
    with scratch() as root:
        folder, log = known_marks(root, "state")
        size = os.path.getsize(J(folder, "board.log"))
        refused = refuses("open", OSError(errno.EIO, "no"), lambda path: path.endswith("board.log"))
        with patched(store, "LOG_LIMIT", size + 5), patched(os, "open", refused):
            log.line("read", n=1)
        expect(not os.path.exists(J(folder, "board.log")), "the rename worked and nothing was written", os.listdir(folder))
        log.line("read", n=2)
        expect(kinds(folder) == ["health", "read"], "the new log begins with the marks", lines(folder))
        expect(fields(lines(folder)[0]) == {"a": "1", "b": "0"} and fields(lines(folder)[1]) == {"n": "2"}, lines(folder))


@test("log: a log with no known marks gets only its own line, also when board.log is gone")
def _():
    with scratch() as root:
        folder = new_folder(root)
        log = store.Log(folder, clock)
        log.line("read", n=1)
        os.unlink(J(folder, "board.log"))
        log.line("read", n=2)
        expect(kinds(folder) == ["read"] and fields(lines(folder)[0]) == {"n": "2"}, lines(folder))


@test("log: a health line put in front of a line and written whole counts as written, a part of it does not")
def _():
    real_write = os.write
    with scratch() as root:
        # A write that was cut short does not count: the marks are written again by the next health call.
        folder, log = known_marks(root, "partial")
        with patched(os, "write", broken_write):
            log.health(c=True)
        size = os.path.getsize(J(folder, "board.log"))
        with patched(store, "LOG_LIMIT", size + 5), patched(os, "write", lambda fd, data: real_write(fd, data[:7])):
            log.line("read", n=1)
        log.health(c=True)
        expect(lines(folder)[-1].endswith("health a=1 b=0 c=1"), "a part of the line is not a written line", lines(folder))
        folder, log = known_marks(root, "whole")
        with patched(os, "write", broken_write):
            log.health(c=True)
        size = os.path.getsize(J(folder, "board.log"))
        with patched(store, "LOG_LIMIT", size + 5):
            log.line("read", n=1)
        written = lines(folder)
        expect(kinds(folder) == ["health", "read"] and fields(written[0]) == {"a": "1", "b": "0", "c": "1"}, written)
        log.health(c=True)
        expect(lines(folder) == written, "the same marks again write nothing", lines(folder))


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    sys.exit(kit.main("store_failures"))
