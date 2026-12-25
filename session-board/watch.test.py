#!/usr/bin/env python3
"""Tests for session-board/watch.py: the bell that rings when a watched file or folder changes or a watched process ends.
Run: /usr/bin/python3 -I session-board/watch.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 4 and "Bell and reads". Plan:
docs/superpowers/plans/2026-12-24-session-board.md, Part 4C. Names follow the plan's table; the ones with no row there
carry the same style of name. TEST_ONLY=<part of a name> runs only those; such a run never writes a receipt. A missing
watch.py turns the whole suite red (ModuleNotFoundError).

This is a timing suite. "Within 1 second" is a wait on a Condition that ends as soon as the ring is there; "no ring" waits
0.5 seconds. One rewrite can ring more than once, so a file's ring is "at least one, and only these paths"; processes,
the "once" of a changed path and "no ring" are counted exactly. Every test ends with `stop`, bounded in time.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import io
import os
import resource
import shutil
import signal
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
SETTLE = 0.15
CALL_WAIT = 3.0
LOW_LIMIT = 256
WANTED_LIMIT = 4096
MANY = 600
BIG_NAME = "n" * 600
SLEEPER = "/bin/sleep 60 >/dev/null 2>&1 </dev/null & echo $!"


# ------------------------------------------------------------------ builders
class Bell:
    """What one Watcher rang, in order, and the thread each ring came from. `hook` runs after a ring is noted."""

    def __init__(self):
        self.cond = threading.Condition()
        self.paths, self.pids, self.threads = [], [], []
        self.hook = None

    def on_path(self, path):
        self._note(self.paths, "path", path)

    def on_exit(self, pid):
        self._note(self.pids, "exit", pid)

    def _note(self, into, kind, value):
        with self.cond:
            into.append(value)
            self.threads.append(threading.current_thread())
            self.cond.notify_all()
        if self.hook:
            self.hook(kind, value)

    def snapshot(self):
        with self.cond:
            return list(self.paths)

    def exits(self):
        with self.cond:
            return list(self.pids)

    def wait_ring(self, path, after=0):
        with self.cond:
            return self.cond.wait_for(lambda: path in self.paths[after:], RING_WAIT)

    def wait_exit(self, pid, after=0):
        with self.cond:
            return self.cond.wait_for(lambda: pid in self.pids[after:], RING_WAIT)


class Holds:
    """A bell hook that stops the watcher's thread inside its first rings, each until the test lets it go."""

    def __init__(self, count):
        self.entered = [threading.Event() for _i in range(count)]
        self.release = [threading.Event() for _i in range(count)]
        self.seen = 0  # only the watcher's thread touches it

    def __call__(self, _kind, _value):
        if self.seen < len(self.entered):
            self.seen += 1
            self.entered[self.seen - 1].set()
            self.release[self.seen - 1].wait(CALL_WAIT)

    def open_all(self):
        for event in self.release:
            event.set()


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
def watching(bell=None):
    bell = bell or Bell()
    watcher = watch.Watcher(bell.on_path, bell.on_exit)
    watcher.start()
    try:
        yield watcher, bell
    finally:
        within(watcher.stop)


@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-watch-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@contextlib.contextmanager
def limited(soft):
    old_soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (old_soft, hard))


@contextlib.contextmanager
def replacing_on_open(target, times, act=None):
    """Replaces (or does `act` to) `target` right after the real os.open has returned for it, `times` times."""
    real, left = os.open, [times]

    def fake(path, *args, **kwargs):
        fd = real(path, *args, **kwargs)
        if path == target and left[0] > 0:
            left[0] -= 1
            (act or replace)(target)
        return fd

    os.open = fake
    try:
        yield
    finally:
        os.open = real


def write(*paths, text="x"):
    for path in paths:
        with open(path, "w") as handle:
            handle.write(text)


def rewrite(path):
    write(path, text="again")


def replace(path):
    write(path + ".new", text="new")
    os.replace(path + ".new", path)


def fds():
    return len(os.listdir("/dev/fd"))


def step(bell, path, action):
    """Does one change, waits for its ring, and returns what rang for it."""
    time.sleep(SETTLE)
    mark = len(bell.snapshot())
    action()
    expect(bell.wait_ring(path, mark), "no ring for", path)
    time.sleep(SETTLE)
    return bell.snapshot()[mark:]


def orphan():
    """A live process that is nobody's child of ours: the shell that started it has ended."""
    done = subprocess.run(["/bin/sh", "-c", SLEEPER], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, timeout=10)
    return int(done.stdout)


def kill_quietly(*pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def wait_gone(pid):
    end = time.time() + CALL_WAIT
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    expect(False, "process", pid, "did not end")


def reaped():
    child = subprocess.Popen(["/usr/bin/true"])
    child.wait()
    return child.pid


def zombie():
    """A child that has ended and that nobody has waited for."""
    child = subprocess.Popen(["/usr/bin/true"])
    end = time.time() + CALL_WAIT
    while time.time() < end:
        state = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(child.pid)], stdout=subprocess.PIPE,
                               universal_newlines=True).stdout.strip()
        if state.startswith("Z"):
            return child
        time.sleep(0.02)
    child.wait()
    expect(False, "the child did not become a zombie")


# ------------------------------------------------------------------ the plan's table
@test("files: rewritten in place, replaced, deleted; each rings with its path")
def _():
    with scratch() as root, watching() as (w, bell):
        os.mkdir(J(root, "x"))
        a, b, c, d = J(root, "x", "..", "a"), J(root, "b"), J(root, "c"), J(root, "d")  # a is kept in its odd spelling
        write(a, b, c, d)
        expect(w.set_paths({a, b, c, d}) == {a, b, c, d}, "all four are watched, each under the name it was given")
        moved = lambda: os.rename(d, J(root, "moved"))  # noqa: E731
        for path, act in ((a, lambda: rewrite(a)), (b, lambda: replace(b)), (c, lambda: os.unlink(c)), (d, moved)):
            rang = step(bell, path, act)
            expect(set(rang) == {path}, "only", path, "rang, not", rang)
        mark = len(bell.snapshot())
        rewrite(J(root, "moved"))
        time.sleep(QUIET)
        expect(len(bell.snapshot()) == mark, "a file that was moved away is still watched")


@test("files: a replaced file rings again after the next set_paths")
def _():
    with scratch() as root, watching() as (w, bell):
        a = J(root, "a")
        write(a)
        w.set_paths({a})
        step(bell, a, lambda: replace(a))
        mark = len(bell.snapshot())
        expect(w.set_paths({a}) == {a}, "the new file is watched")
        time.sleep(SETTLE)
        expect(len(bell.snapshot()) == mark, "set_paths rang for a file the ring had already closed")
        step(bell, a, lambda: rewrite(a))


@test("folders: a file that appears in one, or leaves it, rings with the folder's path")
def _():
    with scratch() as root, watching() as (w, bell):
        d, outside = J(root, "d"), J(root, "outside")
        os.mkdir(d)
        write(outside)
        expect(w.set_paths({d}) == {d}, "the folder is watched")
        for what, act in (("made", lambda: write(J(d, "f"))), ("renamed in", lambda: os.rename(outside, J(d, "g"))),
                          ("deleted", lambda: os.unlink(J(d, "f")))):
            expect(set(step(bell, d, act)) == {d}, what, "did not ring with the folder's path alone")
        mark = len(bell.snapshot())
        rewrite(J(d, "g"))
        time.sleep(QUIET)
        expect(len(bell.snapshot()) == mark, "an in-place rewrite inside the folder rang")


@test("files: reading a watched file does not ring")
def _():
    with scratch() as root, watching() as (w, bell):
        d = J(root, "d")
        a = J(d, "a")
        os.mkdir(d)
        write(a)
        w.set_paths({a, d})
        for _i in range(20):
            with open(a) as handle:
                handle.read()
        os.listdir(d)
        os.chmod(a, 0o600)
        time.sleep(QUIET)
        expect(bell.snapshot() == [], "reads, a listing and a chmod rang", bell.snapshot())


@test("files: more than 256 at once")
def _():
    with scratch() as root:
        paths = [J(root, "f{}".format(i)) for i in range(MANY)]
        write(*paths)
        with limited(LOW_LIMIT):
            with watching() as (w, _bell):
                held = w.set_paths(set(paths))
            expect(len(held) < MANY, "the low limit did not hold: all", len(held), "were watched")
            hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
            if hard != resource.RLIM_INFINITY and hard < MANY + 100:
                raise kit.Skip("this system's hard limit is {}".format(hard))
            watch.raise_file_limit(WANTED_LIMIT)
            with watching() as (w, bell):
                expect(w.set_paths(set(paths)) == set(paths), "not every path is watched with the limit raised")
                changed = (paths[10], paths[300], paths[MANY - 1])
                for path in changed:
                    rewrite(path)
                for path in changed:
                    expect(bell.wait_ring(path), "no ring for", path)
                time.sleep(SETTLE)
                expect(set(bell.snapshot()) == set(changed), "rings for", set(bell.snapshot()) - set(changed))


@test("processes: one that is killed hard rings, also if it is not our child")
def _():
    pid = orphan()
    try:
        with watching() as (w, bell):
            w.set_pids({pid})
            time.sleep(SETTLE)
            expect(bell.exits() == [], "rang while it lived")
            os.kill(pid, signal.SIGKILL)
            expect(bell.wait_exit(pid), "no ring after the kill")
            time.sleep(QUIET)
            expect(bell.exits() == [pid], "rang", bell.exits())
    finally:
        kill_quietly(pid)


@test("processes: one that is already gone rings once, however often it is set")
def _():
    gone, waiting = reaped(), zombie()
    try:
        with watching() as (w, bell):
            for _i in range(5):
                w.set_pids({gone, waiting.pid})
            expect(bell.wait_exit(gone) and bell.wait_exit(waiting.pid), "a gone process did not ring")
            time.sleep(QUIET)
            expect(sorted(bell.exits()) == sorted([gone, waiting.pid]), "rings:", bell.exits())
    finally:
        waiting.wait()


@test("set_paths: a path that is not there is left out of the answer, and works once it is there")
def _():
    with scratch() as root, watching() as (w, bell):
        here, later = J(root, "here"), J(root, "later")
        write(here)
        expect(w.set_paths({here, later}) == {here}, "a missing path is in the answer")
        write(later)
        expect(w.set_paths({here, later}) == {here, later}, "the path is not in the answer once it is there")
        step(bell, later, lambda: rewrite(later))


@test("stop: the thread ends and every file is closed")
def _():
    with scratch() as root:
        a, d = J(root, "a"), J(root, "d")
        write(a)
        os.mkdir(d)
        pid = orphan()
        try:
            base_fds, base_threads = fds(), set(threading.enumerate())
            bell = Bell()
            w = watch.Watcher(bell.on_path, bell.on_exit)
            w.start()
            expect(w.set_paths({a, d}) == {a, d}, "not watched")
            w.set_pids({pid})
            within(w.stop)
            expect(fds() == base_fds, "open files before", base_fds, "after", fds())
            expect(set(threading.enumerate()) == base_threads, "a thread is left")
            rewrite(a)
            write(J(d, "f"))
            os.kill(pid, signal.SIGKILL)
            wait_gone(pid)
            time.sleep(QUIET)
            expect(bell.snapshot() == [] and bell.exits() == [], "rang after stop")
        finally:
            kill_quietly(pid)


# ------------------------------------------------------------------ files and folders, beyond the table
@test("folders: a folder that is removed or renamed rings, and is watched again once set again")
def _():
    with scratch() as root, watching() as (w, bell):
        d = J(root, "d")
        os.mkdir(d)
        w.set_paths({d})
        step(bell, d, lambda: os.rmdir(d))
        expect(w.set_paths({d}) == set(), "a removed folder is in the answer")
        os.mkdir(d)
        expect(w.set_paths({d}) == {d}, "the new folder is not watched")
        step(bell, d, lambda: os.rename(d, d + "2"))
        os.mkdir(d)
        expect(w.set_paths({d}) == {d}, "the folder after the rename is not watched")
        step(bell, d, lambda: write(J(d, "g")))


@test("files: the folder above a watched file renamed rings nothing; the next set_paths rings once, and sees what is there")
def _():
    with scratch() as root, watching() as (w, bell):
        sub = J(root, "sub")
        a = J(sub, "a")
        os.mkdir(sub)
        write(a)
        expect(w.set_paths({a}) == {a}, "not watched")
        os.rename(sub, J(root, "moved"))
        time.sleep(QUIET)
        expect(bell.snapshot() == [], "the kernel rang for a renamed folder above")
        expect(w.set_paths({a}) == set(), "a path that is gone is in the answer")
        expect(bell.wait_ring(a), "no ring for the path that went")
        expect(w.set_paths({a}) == set(), "a path that is gone is in the answer")
        os.mkdir(sub)  # another file at the same path
        write(a)
        expect(w.set_paths({a}) == {a}, "the new file is not watched")
        step(bell, a, lambda: rewrite(a))
        os.rename(sub, J(root, "moved2"))
        os.mkdir(sub)
        write(a)
        mark, held = len(bell.snapshot()), fds()
        expect(w.set_paths({a}) == {a}, "the file now at the path is not watched")
        expect(bell.wait_ring(a, mark), "no ring for the replaced file")
        expect(fds() == held, "the old file stayed open")
        time.sleep(QUIET)
        expect(bell.snapshot()[mark:] == [a] and bell.snapshot()[:mark].count(a) >= 2, "rings:", bell.snapshot())
        step(bell, a, lambda: rewrite(a))


@test("files: a file replaced between open and registration is noticed; one replaced at every attempt, or deleted, is left out")
def _():
    with scratch() as root:
        a = J(root, "a")
        write(a)
        base = fds()
        with watching() as (w, bell):
            with replacing_on_open(a, 1):
                expect(w.set_paths({a}) == {a}, "the replaced file is not in the answer")
            step(bell, a, lambda: rewrite(a))
        expect(fds() == base, "the stale file stayed open")
        with watching() as (w, bell):
            with replacing_on_open(a, 1000):
                expect(within(lambda: w.set_paths({a})) == set(), "a path that never holds still is in the answer")
        expect(fds() == base, "a file stayed open")
        with watching() as (w, bell):
            with replacing_on_open(a, 1, os.unlink):
                expect(w.set_paths({a}) == set(), "a file deleted before registration is in the answer")
        expect(fds() == base, "a file deleted before registration stayed open")


@test("set_paths: a path that is no longer in the set is closed, and the same set again opens nothing")
def _():
    with scratch() as root, watching() as (w, bell):
        paths = [J(root, n) for n in "abc"]
        write(*paths)
        w.set_paths(set(paths))
        full = fds()
        expect(w.set_paths(set(paths)) == set(paths) and fds() == full, "the same set opened files")
        expect(w.set_paths({paths[0]}) == {paths[0]} and fds() == full - 2, "files before", full, "after", fds())
        rewrite(paths[1])
        time.sleep(QUIET)
        expect(bell.snapshot() == [], "a path that left the set rang")


@test("set_paths: a path that left the set does not ring, not even for events fetched, nor does one that took its file number")
def _():
    with scratch() as root:
        x, a, b, c = (J(root, n) for n in "xabc")
        write(x, a, b, c)
        holds, bell = Holds(2), Bell()
        bell.hook = holds
        try:
            with watching(bell) as (w, _same):
                w.set_paths({x, a, b})
                rewrite(x)
                expect(holds.entered[0].wait(RING_WAIT), "no ring for the first change")
                rewrite(a)  # these two are fetched together when the thread comes back
                rewrite(b)
                time.sleep(SETTLE)
                holds.release[0].set()
                expect(holds.entered[1].wait(RING_WAIT), "no ring for the next changes")
                rung = len(bell.snapshot())
                expect(within(lambda: w.set_paths({c})) == {c}, "set_paths did not answer while a callback ran")
                holds.open_all()
                time.sleep(QUIET)
                expect(len(bell.snapshot()) == rung, "rings after the paths left the set:", bell.snapshot()[rung:])
                step(bell, c, lambda: rewrite(c))
        finally:
            holds.open_all()


@test("set_paths: an error on one path, or a named pipe, leaves only that path out, and nothing stays open")
def _():
    with scratch() as root:
        good, plain, pipe = J(root, "good"), J(root, "plain"), J(root, "pipe")
        write(good, plain)
        os.mkfifo(pipe)
        bad = {J(plain, "below"), J(root, BIG_NAME), J(root, "missing", "deeper")}
        base = fds()
        with watching() as (w, bell):
            held = within(lambda: w.set_paths({good, pipe} | bad))
            expect(good in held and not held & bad, "answer", held)
            step(bell, good, lambda: rewrite(good))
        expect(fds() == base, "a file stayed open")


# ------------------------------------------------------------------ threads and callbacks
@test("callbacks: every ring comes from one daemon thread, also for a gone process and a vanished path")
def _():
    with scratch() as root, watching() as (w, bell):
        sub = J(root, "sub")
        below = J(sub, "b")
        os.mkdir(sub)
        write(below)
        w.set_paths({below})
        os.rename(sub, J(root, "moved"))  # silent for the kernel: only the next set_paths can notice
        gone = reaped()
        w.set_pids({gone})
        w.set_paths({below})
        expect(bell.wait_ring(below) and bell.wait_exit(gone), "no ring")
        who = set(bell.threads)
        expect(len(who) == 1, "rings came from", len(who), "threads")
        thread = who.pop()
        expect(thread is not threading.current_thread() and thread.daemon, "not a daemon thread of its own")


@test("callbacks: a callback may call set_paths and set_pids itself")
def _():
    with scratch() as root:
        a = J(root, "a")
        write(a)
        gone = reaped()
        answers = []
        bell = Bell()

        def hook(kind, _value):
            if kind == "path" and not answers:
                answers.append(w.set_paths({a}))
                w.set_pids({gone})

        bell.hook = hook
        with watching(bell) as (w, _same):
            w.set_paths({a})
            replace(a)
            end = time.time() + RING_WAIT
            while not answers and time.time() < end:
                time.sleep(0.01)
            expect(answers == [{a}], "the callback's set_paths answered", answers)
            expect(bell.wait_exit(gone), "the process the callback set did not ring")
            step(bell, a, lambda: rewrite(a))


@test("life: before start and after stop, set_paths answers with an empty set and set_pids does nothing, twice each")
def _():
    with scratch() as root:
        a = J(root, "a")
        write(a)
        gone, base, bell = reaped(), fds(), Bell()
        w = watch.Watcher(bell.on_path, bell.on_exit)

        def idle(when):
            for _i in range(2):
                expect(w.set_paths({a}) == set(), when, "answer is not empty")
                w.set_pids({gone})
            expect(fds() == base, when, "something was opened")

        idle("before start")
        w.start()
        within(w.stop)
        idle("after stop")
        time.sleep(SETTLE)
        expect(bell.snapshot() == [] and bell.exits() == [], "rang", bell.exits())


@test("life: start while it runs and stop while it does not run do nothing")
def _():
    with scratch() as root:
        a = J(root, "a")
        write(a)
        base_fds, base_threads, bell = fds(), set(threading.enumerate()), Bell()
        w = watch.Watcher(bell.on_path, bell.on_exit)
        within(w.stop)
        w.start()
        running_fds, running_threads = fds(), set(threading.enumerate())
        expect(len(running_threads - base_threads) == 1, "one thread expected")
        w.start()
        expect(fds() == running_fds and set(threading.enumerate()) == running_threads, "a second start changed it")
        expect(w.set_paths({a}) == {a}, "not watching after the second start")
        within(w.stop)
        within(w.stop)
        expect(fds() == base_fds and set(threading.enumerate()) == base_threads, "a stop left something")


@test("life: a start after a stop begins with nothing watched and nothing remembered")
def _():
    with scratch() as root:
        a = J(root, "a")
        write(a)
        gone, bell = reaped(), Bell()
        w = watch.Watcher(bell.on_path, bell.on_exit)
        w.start()
        try:
            w.set_paths({a})
            w.set_pids({gone})
            expect(bell.wait_exit(gone), "no ring for the gone process")
            within(w.stop)
            w.start()
            rewrite(a)
            time.sleep(QUIET)
            expect(bell.snapshot() == [], "a path set before the stop rang")
            w.set_pids({gone})
            expect(bell.wait_exit(gone, 1), "the gone process was remembered across the stop")
            expect(w.set_paths({a}) == {a}, "not watched again")
        finally:
            within(w.stop)


@test("life: a start that fails leaves nothing open, and the next one works")
def _():
    base, w, real = fds(), watch.Watcher(print, print), threading.Thread.start
    def refuse(_thread):
        raise RuntimeError("no thread")
    threading.Thread.start = refuse
    try:
        w.start()
        expect(False, "the failure did not come out")
    except RuntimeError:
        expect(fds() == base and w.set_paths({_HERE}) == set(), "open files before", base, "after", fds())
    finally:
        threading.Thread.start = real
    w.start()
    expect(w.set_paths({_HERE}) == {_HERE}, "not watching after a good start")
    within(w.stop)


# ------------------------------------------------------------------ processes
@test("processes: one that leaves the set while it lives does not ring when it ends, not even if its end was fetched")
def _():
    one, two, three = orphan(), orphan(), orphan()
    try:
        with scratch() as root:
            x = J(root, "x")
            write(x)
            holds, bell = Holds(2), Bell()
            bell.hook = holds
            with watching(bell) as (w, _same):
                w.set_pids({one})
                w.set_pids(set())
                os.kill(one, signal.SIGKILL)
                wait_gone(one)
                time.sleep(QUIET)
                expect(bell.exits() == [], "rang", bell.exits())
                w.set_paths({x})
                w.set_pids({two, three})
                try:
                    rewrite(x)
                    expect(holds.entered[0].wait(RING_WAIT), "no ring for the first change")
                    for pid in (two, three):  # both ends are fetched together when the thread comes back
                        os.kill(pid, signal.SIGKILL)
                        wait_gone(pid)
                    time.sleep(SETTLE)
                    holds.release[0].set()
                    expect(holds.entered[1].wait(RING_WAIT), "no ring for the ends")
                    rung = len(bell.exits())
                    w.set_pids(set())
                    holds.open_all()
                    time.sleep(QUIET)
                    expect(len(bell.exits()) == rung, "rings after the processes left the set:", bell.exits())
                finally:
                    holds.open_all()
    finally:
        kill_quietly(one, two, three)


@test("processes: one that ended while watched is remembered, and rings once more only after it left the set")
def _():
    pid = orphan()
    try:
        with watching() as (w, bell):
            w.set_pids({pid})
            os.kill(pid, signal.SIGKILL)
            expect(bell.wait_exit(pid), "no ring")
            for _i in range(3):
                w.set_pids({pid})
            time.sleep(QUIET)
            expect(bell.exits() == [pid], "rings", bell.exits())
            w.set_pids(set())
            w.set_pids({pid})
            expect(bell.wait_exit(pid, 1), "no second ring after it was set again")
            time.sleep(QUIET)
            expect(bell.exits() == [pid, pid], "rings", bell.exits())
    finally:
        kill_quietly(pid)


@test("processes: an error other than a vanished process is raised")
def _():
    with watching() as (w, _bell):
        try:
            w.set_pids({-1})
        except ProcessLookupError:
            expect(False, "a bad process number was read as a gone one")
        except Exception:  # whichever error it is, it must come out
            return
        expect(False, "no error for a process number that cannot exist")


# ------------------------------------------------------------------ the file limit
@test("raise_file_limit: raises to the wanted figure, never lowers, and keeps the old limit when the system refuses")
def _():
    with limited(LOW_LIMIT):
        real = resource.setrlimit
        for refusal in (OSError("no"), ValueError("no")):
            def refuse(*_args):
                raise refusal

            resource.setrlimit = refuse
            try:
                got = watch.raise_file_limit(WANTED_LIMIT)
            finally:
                resource.setrlimit = real
            expect(got == LOW_LIMIT == resource.getrlimit(resource.RLIMIT_NOFILE)[0], "a refusal returned", got)
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        want = WANTED_LIMIT if hard == resource.RLIM_INFINITY else min(WANTED_LIMIT, hard)
        got = watch.raise_file_limit(WANTED_LIMIT)
        expect(got == want == resource.getrlimit(resource.RLIMIT_NOFILE)[0], "returned", got, "wanted", want)
        expect(watch.raise_file_limit(LOW_LIMIT * 2) == got, "a smaller figure lowered the limit")
        expect(resource.getrlimit(resource.RLIMIT_NOFILE)[0] == got, "the limit changed")


@test("raise_file_limit: never goes above the hard limit")
def _():
    code = ("import resource, sys\nsys.path.append(sys.argv[1])\nimport watch\n"
            "resource.setrlimit(resource.RLIMIT_NOFILE, (200, 1000))\n"
            "print(watch.raise_file_limit(5000), resource.getrlimit(resource.RLIMIT_NOFILE)[0])")
    done = subprocess.run([sys.executable, "-I", "-c", code, _HERE], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=30)
    expect(done.stdout.split() == ["1000", "1000"], "answer", done.stdout, done.stderr)


# ------------------------------------------------------------------ what it must not do or say
@test("nothing private: a run with failing paths prints nothing and logs nothing")
def _():
    out = io.StringIO()
    with scratch() as root, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        a, pipe = J(root, "a"), J(root, "pipe")
        write(a)
        os.mkfifo(pipe)
        with watching() as (w, bell):
            within(lambda: w.set_paths({a, pipe, J(root, "missing"), J(root, BIG_NAME)}))
            os.unlink(a)
            expect(bell.wait_ring(a), "no ring")
            w.set_paths({a})
            w.set_pids({reaped()})
            time.sleep(SETTLE)
    expect(out.getvalue() == "", "printed", out.getvalue())
    expect(getattr(watch, "logging", None) is None, "the module uses logging")


@test("docs: the Watcher says that its callbacks must not raise and must not call stop")
def _():
    doc = (watch.Watcher.__doc__ or "").lower()
    expect("raise" in doc and "stop" in doc, "docstring:", doc)


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    rc = kit.main("watch")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
