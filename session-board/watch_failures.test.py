#!/usr/bin/env python3
"""Tests for session-board/watch.py, second suite: what the watcher does when something goes wrong, that is a system call
that is refused, a callback that raises and a thread that has died, and what its docstring promises about stop.
Run: /usr/bin/python3 -I session-board/watch_failures.test.py        (and again with Homebrew python3.14)

This is a second file because watch.test.py has no room left under 800 lines. It has its own few builders and writes no
receipt: the receipt belongs to watch.test.py. TEST_ONLY=<part of a name> runs only those tests. Like watch.test.py it is a
timing suite: "within 1 second" is a wait on a Condition that ends as soon as the ring is there, "no ring" waits 0.5 seconds.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
# `-I` keeps this script's folder off sys.path; it is appended, never put in front.
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
import watch  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
RING_WAIT = 1.0
QUIET = 0.5
CALL_WAIT = 3.0


# ------------------------------------------------------------------ builders
class Bell:
    """What one Watcher rang. With `raises` set, the first path ring is noted and then raises, which ends the thread."""

    def __init__(self, raises=False):
        self.cond = threading.Condition()
        self.paths, self.pids, self.threads = [], [], []
        self.raises = raises

    def on_path(self, path):
        with self.cond:
            self.paths.append(path)
            self.threads.append(threading.current_thread())
            self.cond.notify_all()
            doomed, self.raises = self.raises, False
        if doomed:
            raise RuntimeError("a callback that must not raise")

    def on_exit(self, pid):
        with self.cond:
            self.pids.append(pid)
            self.cond.notify_all()

    def wait(self, ready):
        with self.cond:
            return self.cond.wait_for(ready, RING_WAIT)


def within(call, secs=CALL_WAIT):
    """Runs call() in a thread so that a deadlock fails this test instead of hanging the suite."""
    box = []

    def run():
        try:
            box.append((True, call()))
        except BaseException as err:  # handed back to the caller below
            box.append((False, err))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(secs)
    expect(box, "the call did not return within", secs, "seconds")
    if not box[0][0]:
        raise box[0][1]
    return box[0][1]


@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-watch-failures-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@contextlib.contextmanager
def quiet_threads():
    """Keeps the traceback of a thread that dies on purpose off the screen."""
    real = threading.excepthook
    threading.excepthook = lambda _args: None
    try:
        yield
    finally:
        threading.excepthook = real


@contextlib.contextmanager
def sleeper():
    child = subprocess.Popen(["/bin/sleep", "60"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        yield child
    finally:
        child.kill()
        child.wait()


@contextlib.contextmanager
def watch_running():
    bell = Bell()
    w = watch.Watcher(bell.on_path, bell.on_exit)
    w.start()
    try:
        yield w, bell
    finally:
        within(w.stop)


class Refusing:
    """Stands in for the watcher's queue: every `control` call is refused as a permission error."""

    def control(self, *_args):
        raise PermissionError(1, "Operation not permitted")


def write(path, text="x"):
    with open(path, "w") as handle:
        handle.write(text)


def fds():
    return len(os.listdir("/dev/fd"))


def kill_thread(w, bell, path):
    """Watches `path`, changes it, and returns once the callback has raised and the watcher's thread has ended."""
    expect(w.set_paths({path}) == {path}, "the file is not watched")
    write(path, "again")
    expect(bell.wait(lambda: bell.threads), "no ring for the change that ends the thread")
    bell.threads[0].join(CALL_WAIT)
    expect(not bell.threads[0].is_alive(), "the thread did not end")


# ------------------------------------------------------------------ the tests
@test("processes: an error other than a vanished process is raised")
def _():
    with watch_running() as (w, bell), sleeper() as child:
        real = w._kq
        w._kq = Refusing()
        try:
            try:
                w.set_pids({child.pid})
            except PermissionError:
                pass
            else:
                expect(False, "a refused watch raised nothing")
        finally:
            w._kq = real
        time.sleep(QUIET)
        expect(bell.pids == [], "a refused process was read as a gone one:", bell.pids)
        within(lambda: w.set_pids({child.pid}))
        child.kill()
        expect(bell.wait(lambda: child.pid in bell.pids), "the process that ended did not ring")
        time.sleep(QUIET)
        expect(bell.pids == [child.pid], "rings", bell.pids)


@test("set_paths: after the watcher's thread has died, nothing is watched")
def _():
    with scratch() as root, quiet_threads():
        a, b = J(root, "a"), J(root, "b")
        write(a)
        write(b)
        bell = Bell(raises=True)
        w = watch.Watcher(bell.on_path, bell.on_exit)
        w.start()
        try:
            kill_thread(w, bell, a)
            before = fds()
            answer = within(lambda: w.set_paths({a, b}))
            expect(answer == set(), "a dead watcher answered", answer)
            expect(fds() == before, "files open before", before, "after", fds())
        finally:
            within(w.stop)


@test("life: stop and start after a dead thread begin afresh")
def _():
    with scratch() as root, quiet_threads():
        a = J(root, "a")
        write(a)
        base = fds()
        bell = Bell(raises=True)
        w = watch.Watcher(bell.on_path, bell.on_exit)
        w.start()
        try:
            kill_thread(w, bell, a)
            within(w.stop)
            w.start()
            expect(within(lambda: w.set_paths({a})) == {a}, "a restarted watcher does not hold the file")
            mark = len(bell.paths)
            time.sleep(0.3)
            write(a, "once more")
            expect(bell.wait(lambda: len(bell.paths) > mark), "no ring after the restart")
            expect(bell.threads[-1].is_alive(), "the new thread is not running")
        finally:
            within(w.stop)
        expect(fds() == base, "files open before the first start", base, "after the last stop", fds())


@test("docs: the Watcher says that stop must not be called under a lock that a callback takes")
def _():
    doc = (watch.Watcher.__doc__ or "").lower()
    expect("lock" in doc and "callback takes" in doc, "docstring:", doc)


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    sys.exit(kit.main("watch_failures"))
