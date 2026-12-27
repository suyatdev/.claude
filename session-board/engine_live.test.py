#!/usr/bin/env python3
"""Tests for session-board/engine.py on real files, real threads and real git: the engine with its own thread, the real
watcher, `reads_for` over real `collect` reads, fixture repos with worktrees, and a fake `claude` and `gh` (scripts from
`fake_tool` that print what the test last put beside them). The fake clock and fake reads are in engine.test.py.
Run: /usr/bin/python3 -I session-board/engine_live.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 4 (the bells, the backup read, the banner), Contract 1 (the scenarios
that name "within 2 seconds"), Contract 6 (the object), Observability (the log). Plan: docs/superpowers/plans/
2026-12-24-session-board.md, Part 4F, the second table; brief: .claude/tmp/sb/4f.md (the two extra tests at "Tests").

This is a timing suite and has no partner file, so it writes no receipt. A wait on the object is a poll with a time limit
that ends as soon as the condition holds; the only fixed waits are the ones that show that nothing happens (marked NEGATIVE).
Session files, feature cards and the fake list are rewritten in place, as Claude Code does; the fake list is replaced by a
rename, so a read never meets half of it. Processes that a test starts are killed in `finally`. TEST_ONLY=<part of a name>
runs only those tests. A missing engine.py turns the whole suite red (ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path; both are appended, never put in front.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import collect  # noqa: E402
import store  # noqa: E402
import watch  # noqa: E402
import when  # noqa: E402
import reads  # noqa: E402
import engine  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
WITHIN = 2.0  # the spec's "within 2 seconds"
BOOT = 6.0  # the first read of a new engine: a list, git in each folder, the cards
POLL = 0.02
LOOK_ON = 10.0  # how long a wait that has failed looks on, to tell a late answer from none
NEGATIVE = 0.8  # how long "nothing happens" is watched; always shorter than the interval it is measured against
NAP = 3.0  # the slow list read
SLOW_ANSWER = 0.2
STOP_WITHIN = 2.0
GONE_WAIT = 2.0
SLEEPER = "/bin/sleep 600 >/dev/null 2>&1 </dev/null & echo $!"  # started through sh, so it is no child of the test
FAR = 10800  # a backup read three hours away: the loop has nothing to do for hours
MARKER = "MarkerWordsThatMustNotReachTheLog"
SESSION_IDS = ("0b1f0c9e-1111-4222-8333-444455556661", "0b1f0c9e-1111-4222-8333-444455556662")
STARTED_MS = int((time.time() - 3600) * 1000)
PHONE, SEARCH = "phone layout", "search filters"
PHONE_BRANCH, SEARCH_BRANCH = "feat/phone-layout", "feat/search-filters"
CLAUDE_BODY = ('echo x >> "$0.calls"\n'
               'nap=$(cat "$0.nap" 2>/dev/null)\n'
               '[ -n "$nap" ] && sleep "$nap"\n'
               'if [ -f "$0.watch" ] && ! kill -0 "$(cat "$0.watch")" 2>/dev/null; then cat "$0.without"; '
               'else cat "$0.with"; fi\n')
GH_BODY = 'echo x >> "$0.calls"\ncat "$0.out"\n'


# ------------------------------------------------------------------ builders

def put(path, text):
    """A file that is there whole or not at all, for a reader that may come at any moment."""
    temporary = path + ".new"
    with open(temporary, "w") as handle:
        handle.write(text)
    os.replace(temporary, path)


def rewrite(path, text):
    """In place: the same file, emptied and written again, as Claude Code does with its session files."""
    with open(path, "w") as handle:
        handle.write(text)


def card_text(phase, branch, ticked, left):
    return "\n".join(["---", "phase: " + phase, "branch: " + branch, "---", "# Example feature", ""]
                     + ["- [x] done step"] * ticked + ["- [ ] open step"] * left + [""])


def pull_node(state, branch, draft=False):
    finished = state != "OPEN"
    return {"state": state, "isDraft": draft, "headRefName": branch, "createdAt": "2026-12-20T10:00:00Z",
            "updatedAt": "2026-12-21T10:00:00Z", "mergedAt": "2026-12-21T10:00:00Z" if state == "MERGED" else None,
            "closedAt": "2026-12-21T10:00:00Z" if finished else None}


def pulls_answer(opened=(), merged=()):
    anything = [pull_node("OPEN", branch) for branch in opened] + [pull_node("MERGED", branch) for branch in merged]
    return json.dumps({"data": {"repository": {"open": {"nodes": [pull_node("OPEN", branch) for branch in opened]},
                                              "any": {"nodes": anything}}}})


def fds():
    return len(os.listdir("/dev/fd"))


def lines_of(path):
    try:
        with open(path) as handle:
            return handle.read().splitlines()
    except OSError:
        return []


class World:
    """One home, one fixture repo with worktrees `a` and `b`, a fake `claude` and `gh`, a private folder for the board."""

    def __init__(self, home, repo):
        self.home, self.repo = home, repo
        self.sessions = J(home, ".claude", "sessions")
        os.makedirs(self.sessions)
        bin_dir = J(home, "bin")
        self.claude = kit.fake_tool(J(bin_dir, "claude"), CLAUDE_BODY)
        self.gh = kit.fake_tool(J(bin_dir, "gh"), GH_BODY)
        self.private = os.path.realpath(tempfile.mkdtemp(prefix="board-live-"))
        self.trees = {}
        self.pids = []
        self.engine = None
        self.config = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo",
                                   (repo.main, J(repo.root, "trees")), False)
        self.tools = collect.Tools(self.claude, self.gh, kit.GIT)
        self.log = store.Log(self.private)
        self.rings, self.list_calls = [], []  # when the watcher rang, and (start, end) of each list read

    def recording(self, on_path, on_exit):
        """A real watcher that notes the time of each ring it hands on."""
        def heard(path):
            self.rings.append(time.time())
            on_path(path)
        return watch.Watcher(heard, on_exit)

    def _timed(self, read):
        def call():
            began = time.time()
            try:
                return read()
            finally:
                self.list_calls.append((began, time.time()))
        return call

    def card_file(self, tree):
        return J(self.trees[tree], "docs", "features", "phone-layout.md")

    def orphan(self):
        """A process that lives until the test ends or kills it, and is not the test's child."""
        done = subprocess.run(["/bin/sh", "-c", SLEEPER], capture_output=True, text=True, timeout=5)
        pid = int(done.stdout.strip())
        self.pids.append(pid)
        return pid

    def line(self, pid, tree, name, status="busy", waiting=None, number=0):
        found = {"pid": pid, "cwd": self.trees[tree], "kind": "interactive", "startedAt": STARTED_MS,
                 "sessionId": SESSION_IDS[number], "name": name, "status": status}
        if waiting:
            found["waitingFor"] = waiting
        return found

    def publish(self, lines, without=None, until_gone=None):
        """The list the fake `claude` prints. With `until_gone` (a process ID) it prints `without` once that process is gone."""
        put(self.claude + ".with", json.dumps(lines))
        if until_gone is not None:
            put(self.claude + ".without", json.dumps(without))
            put(self.claude + ".watch", str(until_gone))

    def nap(self, seconds):
        put(self.claude + ".nap", str(seconds))

    def session_file(self, line, **changes):
        """`<pid>.json`, in place when it is there: the line's own fields, as Claude Code writes them."""
        data = kit.fixture("session-busy")
        data.update(pid=line["pid"], sessionId=line["sessionId"], cwd=line["cwd"], startedAt=line["startedAt"],
                    name=line["name"], status=line["status"], statusUpdatedAt=int(time.time() * 1000))
        data.pop("waitingFor", None)
        if line.get("waitingFor"):
            data["waitingFor"] = line["waitingFor"]
        data.update(changes)
        rewrite(J(self.sessions, "{}.json".format(line["pid"])), json.dumps(data))

    def pulls(self, text):
        put(self.gh + ".out", text)

    def calls(self, tool):
        return len(lines_of(tool + ".calls"))

    def start(self, watcher=None, page=False):
        kwargs = {} if watcher is None else {"watcher": watcher}
        bundle = reads.reads_for(self.config, self.tools)
        self.engine = engine.Engine(self.config, self.private, bundle._replace(sessions=self._timed(bundle.sessions)),
                                    self.log, **kwargs)
        if page:
            self.engine.page_opened()
        self.engine.start()
        return self.engine

    def snapshot(self):
        return self.engine.snapshot()

    def card(self, name):
        return next((shown for shown in self.snapshot()["cards"] if shown["name"] == name), None)

    def log_lines(self):
        return lines_of(J(self.private, store.LOG_FILE))


def stop_engine(running):
    """Cleanup that cannot hang the suite: an engine whose `stop` never returns is left to its daemon threads."""
    def stop():
        with contextlib.suppress(Exception):
            running.stop()

    stopper = threading.Thread(target=stop, daemon=True)
    stopper.start()
    stopper.join(STOP_WITHIN)


@contextlib.contextmanager
def world(cards=None):
    """`cards` are feature cards of the main checkout: name -> (phase, branch, ticked, left); `a` and `b` are worktrees on
    the branches of the phone and search cards."""
    with kit.home() as home, kit.Repo() as repo:
        found = World(home, repo)
        try:
            for name, (phase, branch, ticked, left) in (cards or {}).items():
                repo.write(repo.main, "docs/features/{}.md".format(name), card_text(phase, branch, ticked, left))
            if cards:
                repo.publish()
            found.trees["a"] = repo.worktree("a", PHONE_BRANCH)
            found.trees["b"] = repo.worktree("b", SEARCH_BRANCH)
            yield found
        finally:
            if found.engine is not None:
                stop_engine(found.engine)
            for pid in found.pids:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            shutil.rmtree(found.private, ignore_errors=True)


def wait_for(found, what, limit):
    """The first truthy answer of `found()`, polled until `limit` seconds are over; red, naming `what`, if there is none."""
    end = time.time() + limit
    while True:
        got = found()
        if got:
            return got
        if time.time() >= end:
            raise kit.Fail("not within {} seconds: {}".format(limit, what))
        time.sleep(POLL)


def wait_explained(w, found, what, limit):
    """Like `wait_for`, but a miss is not the end: it looks on for LOOK_ON more seconds, so that the failure says whether
    the thing came late or never came, and what the Mac and the board were doing meanwhile."""
    wall, mono = time.time(), time.monotonic()
    came = None
    while came is None and time.time() - wall < limit + LOOK_ON:
        if found():
            came = time.time() - wall
        else:
            time.sleep(POLL)
    if came is not None and came <= limit:
        return
    since = lambda stamp: round(stamp - wall, 2)  # noqa: E731
    verdict = "came after {:.2f} s".format(came) if came is not None else "never came in {} s".format(limit + LOOK_ON)
    raise kit.Fail("not within {} seconds: {}; {}; wall {:.2f} s and monotonic {:.2f} s since the wait began; rings at {}; "
                   "list reads (start, end) {}; health {}; load {}; log {}".format(
                       limit, what, verdict, time.time() - wall, time.monotonic() - mono, [since(t) for t in w.rings],
                       [(since(a), since(b)) for a, b in w.list_calls], w.snapshot()["health"], os.getloadavg(),
                       w.log_lines()))


def holds_for(found, seconds):
    """NEGATIVE: True when `found()` stays true for the whole time."""
    end = time.time() + seconds
    while time.time() < end:
        if not found():
            return False
        time.sleep(POLL)
    return True


@contextlib.contextmanager
def patched(module, **values):
    """Other waits, for the length of a test, in the module that holds them."""
    before = {name: getattr(module, name) for name in values}
    for name, value in values.items():
        setattr(module, name, value)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(module, name, value)


def within(call, seconds):
    """Runs `call` in a thread, so that a call that never returns fails this test and does not hang the suite."""
    box = []

    def run():
        try:
            box.append((True, call()))
        except BaseException as err:  # handed back to the caller below
            box.append((False, err))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    expect(box, "the call did not return within", seconds, "seconds")
    if not box[0][0]:
        raise box[0][1]
    return box[0][1]


class Flaky(watch.Watcher):
    """The real watcher, except that the next `set_paths` after `arm()` raises, once."""

    def __init__(self, on_path, on_exit):
        watch.Watcher.__init__(self, on_path, on_exit)
        self.armed = False

    def arm(self):
        self.armed = True

    def set_paths(self, paths):
        if self.armed:
            self.armed = False
            raise RuntimeError(MARKER)
        return watch.Watcher.set_paths(self, paths)


# ------------------------------------------------------------------ the plan's table

@test("scenario: A session asks for permission")
def _asks_for_permission():
    with world({"phone-layout": ("planning", PHONE_BRANCH, 0, 1)}) as w:
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        w.start()
        before = wait_for(lambda: (w.card(PHONE) or {}).get("stage") == "planning" and w.card(PHONE), "the card, Planning", BOOT)
        expect(before["line"] == "working", before)
        asking = dict(line, status="waiting", waitingFor="permission prompt")
        w.publish([asking])
        began = time.time()
        w.session_file(asking)
        shown = wait_for(lambda: (w.card(PHONE) or {}).get("line") == "needs_approval" and w.card(PHONE),
                         "needs_approval", WITHIN)
        expect(time.time() - began < WITHIN, "it took", time.time() - began)
        expect(shown["stage"] == "planning", "the stage changed with the line:", shown)
        health = w.snapshot()["health"]["bell"]
        expect(health["ok"] is True and type(health["at"]) is int, "the ring that did it is a bell that works:", health)


@test("live: a tick in a worktree's copy turns a merged card Done within 2 seconds")
def _tick_turns_done():
    with world({"phone-layout": ("review", PHONE_BRANCH, 1, 1)}) as w:
        line = w.line(w.orphan(), "a", PHONE, status="idle")
        w.publish([line])
        w.session_file(line)
        w.pulls(pulls_answer(merged=[PHONE_BRANCH]))
        w.start(page=True)
        merged = wait_for(lambda: (w.card(PHONE) or {}).get("stage") == "merged" and w.card(PHONE),
                          "Merged, with a step left", BOOT)
        expect(merged["steps"] == "left", merged)
        path = w.card_file("a")
        with open(path) as handle:
            text = handle.read()
        expect(text.count("- [ ] open step") == 1, "the fixture card has one step left")
        began = time.time()
        rewrite(path, text.replace("- [ ] open step", "- [x] open step"))
        done = wait_for(lambda: (w.card(PHONE) or {}).get("stage") == "done" and w.card(PHONE), "Done", WITHIN)
        expect(time.time() - began < WITHIN, "it took", time.time() - began)
        expect(done["steps"] is None, done)


@test("live: a process killed hard takes its card away within 2 seconds")
def _kill_takes_card_away():
    with world() as w:
        gone, stays = w.orphan(), w.orphan()
        first, second = w.line(gone, "a", PHONE), w.line(stays, "b", SEARCH, number=1)
        w.publish([first, second], without=[second], until_gone=gone)
        w.session_file(first)
        w.session_file(second)
        w.start()
        wait_for(lambda: len(w.snapshot()["cards"]) == 2, "two cards", BOOT)
        began = time.time()
        os.kill(gone, signal.SIGKILL)
        wait_for(lambda: [shown["name"] for shown in w.snapshot()["cards"]] == [SEARCH], "only the other card is left", WITHIN)
        expect(time.time() - began < WITHIN, "it took", time.time() - began)
        expect(w.card(SEARCH)["line"] == "working", w.card(SEARCH))


@test("live: a slow read does not hold up a snapshot or a drop")
def _slow_read():
    with world() as w:
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        eng = w.start()
        shown = wait_for(lambda: w.card(PHONE), "the card", BOOT)
        before = w.calls(w.claude)
        w.nap(NAP)
        waiting = dict(line, status="waiting", waitingFor="input needed")
        w.publish([waiting])
        w.session_file(waiting)
        wait_for(lambda: w.calls(w.claude) > before, "the slow read to begin", WITHIN)
        began = time.time()
        for what, call in (("snapshot", eng.snapshot), ("drop", lambda: eng.drop(shown["id"], [shown["id"]])),
                           ("snapshot after the drop", eng.snapshot)):
            asked = time.time()
            within(call, SLOW_ANSWER * 5)
            expect(time.time() - asked < SLOW_ANSWER, what, "took", time.time() - asked, "seconds")
        expect(w.card(PHONE)["pin"] is not None, "the drop is not in the object:", w.card(PHONE))
        expect(w.card(PHONE)["line"] == "working", "the read had not ended yet:", w.card(PHONE))
        expect(time.time() - began < NAP, "the checks were slower than the read they are meant to overlap")
        ended = wait_for(lambda: (w.card(PHONE) or {}).get("line") == "needs_answer" and w.card(PHONE), "the slow read's answer",
                         NAP + BOOT)
        expect(ended["pin"] == w.card(PHONE)["pin"] and ended["pin"] is not None, "the read lost the drop:", ended)


@test("scenario: A Claude Code update stops writing the session files")
def _update_stops_the_files():
    with world({"phone-layout": ("planning", PHONE_BRANCH, 0, 1)}) as w, patched(when, BACKUP=2, LATE_BELL=1):
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        w.start(watcher=w.recording, page=True)
        first = wait_for(lambda: (w.card(PHONE) or {}).get("line") == "working" and w.snapshot(), "the card", BOOT)
        seen_at = time.time()
        read_at = first["health"]["sessions"]["at"]
        w.publish([dict(line, status="waiting", waitingFor="permission prompt")])  # the session file is not written
        expect(holds_for(lambda: (w.card(PHONE) or {}).get("line") == "working", seen_at + NEGATIVE - time.time()),
               "the page changed its list before the backup read (NEGATIVE)")
        old = w.snapshot()
        expect(old["health"]["sessions"]["at"] == read_at, "the top says the sessions were read again:", old["health"])
        expect(old["health"]["bell"]["ok"] is True, "a banner came before the backup read")
        now_right = wait_for(lambda: (w.card(PHONE) or {}).get("line") == "needs_approval" and w.snapshot(),
                             "the list is right after the backup read", when.BACKUP + WITHIN)
        expect(now_right["health"]["bell"]["ok"] is True, "the banner came with the list, not LATE_BELL later")
        expect(now_right["health"]["sessions"]["at"] >= read_at, now_right["health"])
        wait_for(lambda: w.snapshot()["health"]["bell"]["ok"] is False, "the banner, LATE_BELL after the backup read",
                 when.LATE_BELL + WITHIN)
        rung = dict(line, status="waiting", waitingFor="permission prompt")
        w.session_file(rung)
        wait_explained(w, lambda: w.snapshot()["health"]["bell"]["ok"] is True,
                       "the banner ends with the ring of a session with a card", WITHIN)


# ------------------------------------------------------------------ what the table has no row for

@test("loop: an error in it is logged, and it goes on after the pause")
def _loop_goes_on():
    made = []

    def flaky(on_path, on_exit):
        made.append(Flaky(on_path, on_exit))
        return made[-1]

    with world() as w, patched(engine, ERROR_PAUSE=0.2):
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        w.start(watcher=flaky)
        wait_for(lambda: w.card(PHONE), "the card", BOOT)
        asking = dict(line, status="waiting", waitingFor="permission prompt")
        w.publish([asking])
        made[0].arm()
        w.session_file(asking)
        errors = wait_for(lambda: [text for text in w.log_lines() if " error " in text], "the error in the log", WITHIN)
        expect(re.match(r"\d+ error type=RuntimeError file={} line=\d+$".format(re.escape(os.path.basename(__file__))),
                        errors[0]) is not None, "the error line:", errors[0])
        expect(MARKER not in "\n".join(w.log_lines()), "the text of the exception reached the log")
        expect(not [text for text in w.log_lines() if " watch " in text], "an error in set_paths is not a dead watcher")
        w.session_file(asking)
        wait_for(lambda: (w.card(PHONE) or {}).get("line") == "needs_approval", "the next ring is read", WITHIN + 1)


@test("loop: it wakes at least every LONGEST_WAIT while something is due, reads nothing by waking, and waits for good with nothing due")
def _loop_wakes_for_a_jump():
    jump, ticks = [0], []

    def clock():
        ticks.append(1)
        return time.time() + jump[0]

    with world() as w, patched(engine, LONGEST_WAIT=0.2), patched(when, BACKUP=FAR):
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        w.pulls(pulls_answer())
        eng = w.start()
        eng.now = clock
        wait_for(lambda: w.card(PHONE), "the card", BOOT)
        time.sleep(POLL * 5)
        quiet = len(ticks)
        expect(holds_for(lambda: len(ticks) == quiet, NEGATIVE), "a loop with nothing due woke up (NEGATIVE)")
        eng.page_opened()
        wait_for(lambda: w.snapshot()["health"]["github"]["ok"], "GitHub's answer", BOOT)
        reads_before, woke = (w.calls(w.claude), w.calls(w.gh)), len(ticks)
        wait_for(lambda: len(ticks) >= woke + 3, "the loop wakes by itself while a backup read is due in hours", WITHIN)
        expect(holds_for(lambda: (w.calls(w.claude), w.calls(w.gh)) == reads_before, NEGATIVE),
               "waking up read something (NEGATIVE)")
        jump[0] = FAR + 10
        wait_for(lambda: w.calls(w.claude) > reads_before[0], "the backup read after the clock jumped ahead", WITHIN)


@test("reads: a sessions folder that cannot be listed keeps the last good answer, one that is not there has no files")
def _sessions_folder_unreadable():
    with world() as w:
        errors = []
        safe_reads = reads.safe(reads.reads_for(w.config, w.tools), errors.append)
        line = w.line(w.orphan(), "a", PHONE)
        w.session_file(line)
        good = safe_reads.session_files()
        expect(good == (w.sessions, [J(w.sessions, "{}.json".format(line["pid"]))]), "the setup:", good)
        os.chmod(w.sessions, 0)
        try:
            kept = safe_reads.session_files()
        finally:
            os.chmod(w.sessions, 0o755)
        expect(kept == good and len(errors) == 1 and isinstance(errors[0], PermissionError),
               "a folder that cannot be listed:", kept, errors)
        shutil.rmtree(w.sessions)
        expect(safe_reads.session_files() == (w.sessions, []), "a folder that is not there:", safe_reads.session_files())


@test("stop: it returns while the loop waits for hours, nothing is read after it, and no thread or open file is left")
def _stop_leaves_nothing():
    with world() as w, patched(when, BACKUP=FAR):
        line = w.line(w.orphan(), "a", PHONE)
        w.publish([line])
        w.session_file(line)
        w.pulls(pulls_answer())
        threads, files = set(threading.enumerate()), fds()
        eng = w.start(page=True)
        wait_for(lambda: w.card(PHONE) and w.snapshot()["health"]["github"]["ok"], "the card and GitHub's answer", BOOT)
        within(eng.stop, STOP_WITHIN)
        within(eng.stop, STOP_WITHIN)
        reads = (w.calls(w.claude), w.calls(w.gh))
        eng.page_opened()
        w.session_file(dict(line, status="idle"))
        expect(holds_for(lambda: (w.calls(w.claude), w.calls(w.gh)) == reads, NEGATIVE), "something was read after stop (NEGATIVE)")
        wait_for(lambda: not (set(threading.enumerate()) - threads), "no thread of the engine is left", GONE_WAIT)
        wait_for(lambda: fds() == files, "every file is closed again", GONE_WAIT)


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("engine_live"))
