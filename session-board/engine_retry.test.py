#!/usr/bin/env python3
"""Tests for session-board/engine.py, third suite: the clock that `tick` reads under the desk's lock, and the pause before a
local read that failed is tried again (it grows, it is set back by a good read, a ring in it reads at once, and with a page
open the backups do not cut it short).
Run: /usr/bin/python3 -I session-board/engine_retry.test.py        (and again with Homebrew python3.14)

A third file because engine.test.py and engine_failures.test.py are at 800 lines. It has no partner file, so it writes no
receipt. The builders are in engine_kit.py. `Loop` below does between two ticks what `Engine._loop` does: after a tick that
raised it waits ERROR_PAUSE, else it waits what `tick` returned, at most LONGEST_WAIT. TEST_ONLY=<part of a name> runs only
those tests. A missing engine.py turns the whole suite red (ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import os
import sys
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this script's folder off sys.path

import testkit as kit  # noqa: E402
import engine  # noqa: E402
from engine_kit import EPS, START, Clock, patched, run_to, world  # noqa: E402

expect = kit.expect
test = kit.test

MARK = "zzmarker"
MAX_STEPS = 5000
HOUR = 3600
BEHIND_THE_CLOCK = 14  # seconds after the start: when GitHub's thread ends its request in the clock test


class Loop:
    """The engine's loop on the fake clock. `to(seconds)` runs it until the clock stands at `seconds` after the start;
    `zeros` counts the ticks that answered "now" without having read anything, which a loop would ask again at once."""

    def __init__(self, w):
        self.w, self.zeros = w, 0

    def to(self, seconds):
        w, end = self.w, START + seconds
        for _ in range(MAX_STEPS):
            try:
                wait = w.eng.tick()
            except RuntimeError:
                wait = engine.ERROR_PAUSE
            else:
                self.zeros += wait <= 0
            step = min(max(wait, EPS), engine.LONGEST_WAIT)
            if w.clock() + step > end + EPS:
                w.clock.t = end
                return
            w.clock.t += step
        raise kit.Fail("the loop took {} steps and did not reach {} s".format(MAX_STEPS, seconds))


def fails(w):
    """From now on every local read ends with an error: the watcher cannot be given its paths."""
    w.paths_raise = RuntimeError(MARK)


def works(w):
    w.paths_raise = None


def ring(w, loop, seconds):
    """A session file rings at `seconds`; its read is due 0.3 s later."""
    loop.to(seconds)
    w.eng.rang(w.sessfile(0))


def tries(w, mark):
    """The times, in seconds after the start, at which a local read began its list: it gives the watcher its paths."""
    found = w.times(mark, "set_paths")  # a read that goes well gives the watcher its paths twice, at one time
    return [t for i, t in enumerate(found) if i == 0 or t != found[i - 1]]


def start_failing(w, loop, seconds=10):
    """The first read that fails is due at `seconds` + 0.3."""
    ring(w, loop, seconds)
    fails(w)


# ------------------------------------------------------------------ the clock

class HookClock(Clock):
    """A clock whose next call first runs `hook`, once, and still answers the time it had before it."""
    hook = None

    def __call__(self):
        seen = self.t
        hook, self.hook = self.hook, None
        if hook is not None:
            hook()
        return seen


@test("clock: an answer from GitHub that lands while tick takes its time causes no second request")
def _():
    with world() as w:
        w.clock.__class__ = HookClock  # the log and the engine already hold this very clock
        w.hold = True
        w.up(page=True)
        expect(len(w.spawns) == 1, "the page should have started one request:", w.spawns)
        w.clock.to(12)
        outcome = {"fired": False, "got": False, "errors": []}

        def other_thread():
            try:
                lock = w.eng.desk.lock
                if lock.acquire(blocking=False):
                    lock.release()
                    outcome["got"] = True
                    w.clock.t = START + BEHIND_THE_CLOCK
                    w.release()
            except BaseException as err:  # kept for the test, not lost in a thread
                outcome["errors"].append(err)

        def while_tick_takes_its_time():
            outcome["fired"] = True
            thread = threading.Thread(target=other_thread, daemon=True)
            thread.start()
            thread.join(5)
            expect(not thread.is_alive(), "the other thread did not end")

        w.clock.hook = while_tick_takes_its_time
        w.eng.tick()
        expect(outcome["fired"], "the clock was not read by tick")
        expect(outcome["errors"] == [], "the other thread raised:", outcome["errors"])
        expect(len(w.spawns) == 1, "a second request was started; the other thread got the lock:", outcome["got"], "spawns:", w.spawns)
        w.clock.t = START + BEHIND_THE_CLOCK
        w.release()
        run_to(w, 100)
        expect(len(w.spawns) == 1, "a request was started again before the backup was due:", w.spawns)


# ------------------------------------------------------------------ the pause before a failed read is tried again

# Seconds after the first try at which each next try comes if every one fails: pauses of 5, 10, 20, 40, 80, 160, then 300 each.
OFFSETS = (0, 5, 15, 35, 75, 155, 315, 615, 915, 1215, 1515, 1815, 2115, 2415, 2715, 3015, 3315, 3615)


def ladder(first, until=HOUR):
    return [round(first + offset, 3) for offset in OFFSETS if first + offset <= until]


@test("retry: a local read that always fails is tried after 5, 10, 20 seconds and so on, at most 300")
def _():
    with world() as w:
        w.up()
        loop = Loop(w)
        start_failing(w, loop)
        m = w.mark()
        loop.to(HOUR)
        expect(tries(w, m) == ladder(10.3), "the tries came at", tries(w, m))
        expect(loop.zeros == 0, "tick answered 0 without reading", loop.zeros, "times")


@test("retry: the longest pause is engine.LONGEST_PAUSE, read when it is used")
def _():
    expect(hasattr(engine, "LONGEST_PAUSE"), "engine.py has no LONGEST_PAUSE")
    with patched(engine, LONGEST_PAUSE=40):
        with world() as w:
            w.up()
            loop = Loop(w)
            start_failing(w, loop)
            m = w.mark()
            loop.to(200)
            expect(tries(w, m) == [10.3, 15.3, 25.3, 45.3, 85.3, 125.3, 165.3], "the tries came at", tries(w, m))


@test("retry: one good read sets the pause back to 5 seconds")
def _():
    with world() as w:
        w.up()
        loop = Loop(w)
        start_failing(w, loop)
        m = w.mark()
        loop.to(50)
        works(w)
        loop.to(90)
        expect(tries(w, m) == [10.3, 15.3, 25.3, 45.3, 85.3], "before the good read the tries came at", tries(w, m))
        expect(len(w.logged("read")) == 2, "the read at 85.3 did not end well; reads logged:", w.logged("read"))
        ring(w, loop, 100)
        fails(w)
        loop.to(130)
        expect(tries(w, m) == [10.3, 15.3, 25.3, 45.3, 85.3, 100.3, 105.3, 115.3], "after the good read the tries came at", tries(w, m))


@test("retry: a ring in the pause reads at once")
def _():
    with world() as w:
        w.up()
        loop = Loop(w)
        start_failing(w, loop)
        m = w.mark()
        loop.to(30)
        expect(tries(w, m) == [10.3, 15.3, 25.3], "before the ring the tries came at", tries(w, m))
        w.eng.rang(w.sessfile(1))
        loop.to(160)
        expect(tries(w, m) == [10.3, 15.3, 25.3, 30.3, 70.3, 150.3],
               "a ring should read at 30.3 at once, and its failure make the pause 40:", tries(w, m))


@test("retry: a ring that comes while a read fails keeps its own time and its card")
def _():
    with world() as w:
        w.up()
        loop = Loop(w)
        ring(w, loop, 10)

        def rings_and_breaks():
            w.eng.rang(w.sessfile(1))
            fails(w)
        w.during["list"] = rings_and_breaks  # the list is there, then the watcher cannot be given its paths
        m = w.mark()
        loop.to(10.4)
        expect(w.times(m, "list") == [10.3], "the read that should fail came at", w.times(m, "list"))
        expect(len(w.logged("read")) == 1, "the read at 10.3 should have failed; reads logged:", w.logged("read"))
        works(w)
        m = w.mark()
        loop.to(15)
        expect(w.times(m, "list") == [10.6], "the second ring should read at 10.6, not after the pause:", w.times(m, "list"))
        expect(set(w.args(m, "folder")) == {w.cwd(0), w.cwd(1)}, "that read is for both cards, not", w.args(m, "folder"))


@test("retry: with a page open the backups do not cut the pause short")
def _():
    with world() as w:
        w.up(page=True)
        loop = Loop(w)
        loop.to(10)
        w.eng.page_opened()  # a second page asks for a read of every kind, which is due at once
        fails(w)
        m = w.mark()
        loop.to(HOUR)
        expect(tries(w, m) == ladder(10), "the tries came at", tries(w, m))
        expect(loop.zeros == 0, "tick answered 0 without reading", loop.zeros, "times")


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("engine_retry"))
