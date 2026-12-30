#!/usr/bin/env python3
"""Tests for session-board/server.py with real time and real files: the streams (a beat, a ninth, a close, a page that takes
nothing, the end of the server, more than 1,024 open files), the rows that need the real engine (a state file, real cards, a
pull request), the scenario that no private text reaches a browser, and the start of the program (`main`, with a bad config,
a taken port, a missing page, and a process of its own that SIGTERM and SIGINT end with 0). The checks are in server.test.py.
Run: /usr/bin/python3 -I session-board/server_live.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 6 (streams, the object, the checks), Security, Observability, "Running it".
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 5; brief: .claude/tmp/sb/5-tests.md.

This is a timing suite and has no partner file, so it writes no receipt. A wait has a time limit that names what it waits for
and ends as soon as the condition holds; the only fixed waits are the ones that show that nothing happens (marked NEGATIVE).
The engine is real here and so are its files, git and watcher; `claude` and `gh` are scripts that print what a test put
beside them. No fixed port is used but in the tests that replace `server.PORT`. TEST_ONLY=<part of a name> runs only those.
A missing server.py turns the whole suite red (ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import json
import os
import shutil
import re
import resource
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this script's folder off sys.path

import testkit as kit  # noqa: E402
import server_kit as kk  # noqa: E402
import server  # noqa: E402
import collect  # noqa: E402
import engine  # noqa: E402
import reads  # noqa: E402
import store  # noqa: E402
import watch  # noqa: E402
from server_kit import board, board_object, wait_for  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
BOOT = 8.0  # the first read of a real engine: a list, git in each folder, the cards
STOP_WITHIN = 3.0
PHONE, SEARCH = "phone layout", "search filters"
PHONE_BRANCH, SEARCH_BRANCH = "feat/phone-layout", "feat/search-filters"
SESSION_IDS = ("0b1f0c9e-1111-4222-8333-444455556661", "0b1f0c9e-1111-4222-8333-444455556662")
STARTED_MS = int((time.time() - 3600) * 1000)
SLEEPER = "/bin/sleep 600 >/dev/null 2>&1 </dev/null & echo $!"  # started through sh, so it is no child of the test
CLAUDE_BODY = 'echo x >> "$0.calls"\ncat "$0.with"\n'
GH_BODY = 'echo x >> "$0.calls"\ncat "$0.out"\n'
PIN_DONE_MESSAGE = "That card is done, so it has no place number."
MISFIT_MESSAGE = "That order does not fit the board."
GONE_MESSAGE = "That card is no longer on the board."
MORE_THAN_1024 = 1100
FILE_LIMIT_WANTED = 4096


# ------------------------------------------------------------------ the real machine

def put(path, text):
    temporary = path + ".new"
    with open(temporary, "w") as handle:
        handle.write(text)
    os.replace(temporary, path)


def card_text(phase, branch, ticked, left, title="Example feature"):
    return "\n".join(["---", "phase: " + phase, "branch: " + branch, "---", "# " + title, ""]
                     + ["- [x] done step"] * ticked + ["- [ ] open step"] * left + [""])


def pull_node(state, branch, title="Example change"):
    finished = state != "OPEN"
    return {"state": state, "isDraft": False, "headRefName": branch, "createdAt": "2026-12-20T10:00:00Z", "title": title,
            "updatedAt": "2026-12-21T10:00:00Z", "mergedAt": "2026-12-21T10:00:00Z" if state == "MERGED" else None,
            "closedAt": "2026-12-21T10:00:00Z" if finished else None}


def pulls_answer(opened=(), merged=(), title="Example change"):
    anything = [pull_node("OPEN", branch, title) for branch in opened] + [pull_node("MERGED", branch, title) for branch in merged]
    return json.dumps({"data": {"repository": {"open": {"nodes": [pull_node("OPEN", branch, title) for branch in opened]},
                                              "any": {"nodes": anything}}}})


def stop_engine(running):
    """Cleanup that cannot hang the suite: an engine whose `stop` never returns is left to its daemon threads."""
    def stop():
        with contextlib.suppress(Exception):
            running.stop()
    stopper = threading.Thread(target=stop, daemon=True)
    stopper.start()
    stopper.join(STOP_WITHIN)


class World:
    """One home, a fixture repo with worktrees, a fake `claude` and `gh`, and a private folder for the board."""

    def __init__(self, home, repo):
        self.home, self.repo = home, repo
        self.sessions_dir = J(home, ".claude", "sessions")
        os.makedirs(self.sessions_dir)
        self.claude = kit.fake_tool(J(home, "bin", "claude"), CLAUDE_BODY)
        self.gh = kit.fake_tool(J(home, "bin", "gh"), GH_BODY)
        self.private = os.path.realpath(tempfile.mkdtemp(prefix="board-live-"))
        self.log = store.Log(self.private)
        self.config = store.Config(kk.NAME, kk.LOGIN, kk.REPO, (repo.main, J(repo.root, "trees")), False)
        self.tools = collect.Tools(self.claude, self.gh, kit.GIT)
        self.trees, self.lines, self.extras, self.pids, self.engine = {}, [], {}, [], None
        put(self.claude + ".with", "[]")
        put(self.gh + ".out", pulls_answer())

    def orphan(self):
        """A process that lives until the test ends or kills it, and is not the test's child."""
        done = subprocess.run(["/bin/sh", "-c", SLEEPER], capture_output=True, text=True, timeout=5)
        self.pids.append(int(done.stdout.strip()))
        return self.pids[-1]

    def add(self, tree, name, status="busy", extra=None):
        """A session in worktree `tree`; `extra` are more fields in its list line and its file, which the board must ignore."""
        number = len(self.lines)
        line = {"pid": self.orphan(), "cwd": self.trees[tree], "kind": "interactive", "startedAt": STARTED_MS + number,
                "sessionId": SESSION_IDS[number], "name": name, "status": status}
        self.lines.append(line)
        self.extras[line["pid"]] = extra or {}
        return line

    def publish(self):
        put(self.claude + ".with", json.dumps([dict(line, **self.extras[line["pid"]]) for line in self.lines]))
        for line in self.lines:
            data = kit.fixture("session-busy")
            data.update(pid=line["pid"], sessionId=line["sessionId"], cwd=line["cwd"], startedAt=line["startedAt"], name=line["name"],
                        status=line["status"], statusUpdatedAt=int(time.time() * 1000))
            data.update(self.extras[line["pid"]])
            put(J(self.sessions_dir, "{}.json".format(line["pid"])), json.dumps(data))

    def pulls(self, text):
        put(self.gh + ".out", text)

    @contextlib.contextmanager
    def serving(self, **constants):
        """The real engine, started, and a server on it; waits until every session is a card."""
        self.publish()
        bundle = reads.reads_for(self.config, self.tools)
        self.engine = engine.Engine(self.config, self.private, bundle, self.log)
        with board(self.engine, self.config, state_dir=self.private, log=self.log, **constants) as running:
            self.engine.start()
            try:
                wait_for(lambda: len(self.engine.snapshot()["cards"]) == len(self.lines), "every session as a card", BOOT)
                yield running
            finally:
                stop_engine(self.engine)

    def card_named(self, name):
        found = [one for one in self.engine.snapshot()["cards"] if one["name"] == name]
        expect(len(found) == 1, "no card or two named", name)
        return found[0]

    def state_when_quiet(self, limit=4.0):
        """The bytes of state.json once two looks 0.15 s apart agree: a read of the engine may still be writing it."""
        path = J(self.private, store.STATE_FILE)
        previous = [None]

        def quiet():
            try:
                with open(path, "rb") as handle:
                    now = handle.read()
            except FileNotFoundError:
                return False
            same, previous[0] = now == previous[0], now
            return now if same else False
        return wait_for(quiet, "state.json to stand still", limit, step=0.15)


@contextlib.contextmanager
def system(cards=None, trees=(("a", PHONE_BRANCH), ("b", SEARCH_BRANCH))):
    """`cards` are feature cards of the main checkout: name -> (phase, branch, ticked, left[, title]). A worktree is
    made for each of `trees`: (folder name, branch)."""
    with kit.home() as home, kit.Repo() as repo:
        world = World(home, repo)
        try:
            for name, spec in (cards or {}).items():
                repo.write(repo.main, "docs/features/{}.md".format(name), card_text(*spec))
            if cards:
                repo.publish()
            for folder, branch in trees:
                world.trees[folder] = repo.worktree(folder, branch)
            yield world
        finally:
            if world.engine is not None:
                stop_engine(world.engine)
            for pid in world.pids:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            shutil.rmtree(world.private, ignore_errors=True)


PHONE_CARD = ("implementation", PHONE_BRANCH, 1, 2)
SEARCH_CARD = ("implementation", SEARCH_BRANCH, 0, 3)
TWO_CARDS = {"phone-layout": PHONE_CARD, "search-filters": SEARCH_CARD}


# ------------------------------------------------------------------ streams

@test("stream: the object at once and after each change, also if only a time in health is newer; a beat that a page receives")
def _():
    with board(BEAT=0.2, READ_LIMIT=0.3) as b:
        b.engine.current = board_object(focus="first")
        s = b.stream()
        reply = s.reply
        expect(reply.status == 200 and (reply.h("content-type") or "").startswith("text/event-stream"), "head:", reply.status, reply.h("content-type"))
        expect(reply.h("content-length") is None, "a stream has no Content-Length")
        expect(reply.h("cache-control") == "no-store" and reply.h("x-content-type-options") == "nosniff" and reply.h("x-frame-options") == "DENY"
               and "frame-ancestors 'none'" in (reply.h("content-security-policy") or ""), "the headers of the other answers are missing:", reply.headers)
        expect(kk.parse_event_object(s.board(what="the object at once")) == b.engine.current, "the first object is not the engine's")
        second = board_object(focus="second")
        b.engine.publish(second)
        s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e) == second, 3.0, "the object after a change")
        third = board_object(focus="second")
        third["health"]["github"]["at"] += 7
        b.engine.publish(third)
        s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e) == third, 3.0, "the object when only a time in health is newer")
        odd = board_object(focus="a\nb\r\nevent: board\u2028c\x85d\x0b")
        b.engine.publish(odd)
        event = s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e) == odd, 3.0, "a note with line breaks")
        expect(len(event["data"]) == 1 and event["raw"].isascii() and kk.parse_event_object(event) == odd, "the note broke the data line:", event["raw"][:120])
        quiet = s.quiet(1.0)  # longer than READ_LIMIT: a request that has been read has no deadline any more
        beats = [e for e in quiet if e["event"] == "beat"]
        expect(len(beats) >= 2 and all(len(e["data"]) == 1 and e["data"][0] for e in beats), "beats in 1 s at BEAT 0.2:", [(e["event"], e["data"]) for e in quiet])
        expect(all(e["event"] == "beat" for e in quiet), "an event that is not a beat, with nothing changed:", [e["event"] for e in quiet])


@test("stream: a beat comes every BEAT seconds also while the board changes all the time")
def _():
    with board(BEAT=0.3) as b:
        s = b.stream()
        s.board(what="the object at once")
        sent = ["n{}".format(i) for i in range(15)]
        for focus in sent:
            b.engine.publish(board_object(focus=focus))
            time.sleep(0.1)  # a new object every 0.1 s for 1.5 s: never 0.3 s of quiet
        last = s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e)["focus"] == sent[-1], 3.0, "the last object")
        before = s.seen[:s.seen.index(last)]
        beats = [e for e in before if e["event"] == "beat"]
        expect(len(beats) >= 3, "beats before the last object, at BEAT 0.3 and an object every 0.1 s:", [e["event"] for e in before])
        arrived = {kk.parse_event_object(e)["focus"] for e in s.seen if e["event"] == "board"}
        expect(len(set(sent) & arrived) >= 5, "fewer than 5 of the 15 objects arrived (a busy machine may send only the newest):", sorted(arrived))


@test("stream: a ninth is 503, and one that closes makes room at once")
def _():
    with board() as b:
        pages = [b.stream() for _ in range(8)]
        expect(all(p.reply.status == 200 for p in pages), "one of the first eight was refused")
        for page in pages:
            page.board()
        ninth = b.stream()
        expect(ninth.reply.status == 503, "the ninth stream:", ninth.reply.status)
        body = ninth.reply.json()
        expect(body == {"error": "too_many_streams", "message": "Too many pages are open."}, "the ninth answer:", body)
        expect(b.new_lines() == [("refused", {"code": "503", "why": "streams"})], "log:", b.new_lines())
        started = time.monotonic()
        pages[3].close()

        def room():
            found = b.stream()
            if found.reply.status == 200:
                return found
            found.close()
            return None
        wait_for(room, "room for a ninth page within 1 s of a close, at BEAT 25", 1.0, step=0.02)
        expect(time.monotonic() - started < 1.0, "the place came late")


@test("stream: the engine hears of every start and every end")
def _():
    engine_ = kk.FakeEngine()
    with board(engine_) as b:
        pages = [b.stream() for _ in range(3)]
        wait_for(lambda: engine_.count("page_opened") == 3, "page_opened three times", 2.0)
        expect(engine_.count("page_closed") == 0, "a page was closed that is open")
        order = [call[0] for call in engine_.calls]
        expect(order.index("listen") < order.index("snapshot"), "a change between the first object and listening would be lost:", order[:6])
        for page in pages:
            page.close()
        wait_for(lambda: engine_.count("page_closed") == 3, "page_closed three times", 2.0)
        wait_for(lambda: engine_.listeners == [], "every listener taken away again", 2.0)
        expect(engine_.count("listen") == 3 and engine_.count("unlisten") == 3, "listen and unlisten:", engine_.count("listen"), engine_.count("unlisten"))
        more = [b.stream() for _ in range(8)]
        wait_for(lambda: engine_.count("page_opened") == 11, "eleven starts", 2.0)
        refused = b.stream()
        expect(refused.reply.status == 503, "the ninth stream:", refused.reply.status)
        expect(kk.holds_for(lambda: engine_.count("page_opened") == 11 and engine_.count("page_closed") == 3, 0.2),
               "the refused ninth called page_opened or page_closed (NEGATIVE)")
        for page in more:
            page.close()
        wait_for(lambda: engine_.count("page_closed") == 11, "page_closed for every one of them", 2.0)
        gone = b.stream()
        gone.board()
        gone.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        gone.close()
        engine_.publish(board_object(focus="after a reset"))
        wait_for(lambda: engine_.count("page_closed") == 12, "page_closed for a page that was reset away", 3.0)
        expect(engine_.count("page_opened") == engine_.count("page_closed"), "starts and ends differ")


@test("stream: a start that fails is a 500 and gives its place back")
def _():
    engine_ = kk.FakeEngine()
    with board(engine_) as b:
        for method in ("snapshot", "listen", "page_opened"):
            engine_.raises[method] = lambda: RuntimeError("zqcause")
            closed = engine_.count("page_closed")
            for number in range(9):
                failed = b.stream()
                expect(failed.reply.status == 500, method, "raised in stream", number, "and the answer is", failed.reply.status)
                body = failed.reply.json()
                expect(body["error"] == "internal_error" and "zqcause" not in failed.reply.text, "the answer:", body)
                expect([line[0] for line in b.new_lines()] == ["error"], "the log:", b.new_lines())
            del engine_.raises[method]
            wait_for(lambda: engine_.listeners == [], "the listeners of failed streams taken away", 2.0)
            expect(engine_.count("page_closed") - closed == (9 if method == "snapshot" else 0),
                   method, "raised: a page that never opened was counted as closed, or one that opened was not")
        pages = [b.stream(via="tail") for _ in range(8)]
        expect([page.reply.status for page in pages] == [200] * 8, "failed starts kept a place:", [page.reply.status for page in pages])
        expect(kk.parse_event_object(pages[0].board()) == engine_.current, "the object through the address of the phones")
        for page in pages:
            page.close()
        wait_for(lambda: engine_.count("page_closed") >= 8, "page_closed for the eight good pages", 2.0)
        expect(b.noise == "", "something reached standard output or error:", b.noise[:200])


@test("stream: only the newest object follows, and a listener never waits for the engine or a full pair")
def _():
    engine_ = kk.FakeEngine()
    with board(engine_) as b:
        s = b.stream()
        s.board()
        engine_.gate.acquire()
        try:
            objects = [board_object(focus=word) for word in ("A", "B", "C")]
            kk.within(lambda: [engine_.publish(one) for one in objects], 2.0, "publish (a listener waited for the engine)")
            listeners = list(engine_.listeners)
            expect(len(listeners) == 1, "one listener for one page:", len(listeners))
            kk.within(lambda: [listeners[0]() for _ in range(300000)], 20.0, "300,000 calls of the listener (it waited for a full pair)")
        finally:
            engine_.gate.release()
        s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e)["focus"] == "C", 3.0, "the newest object")
        s.quiet(0.2)
        seen = [kk.parse_event_object(e)["focus"] for e in s.seen if e["event"] == "board"]
        expect("A" not in seen and "B" not in seen, "an older object was sent after a newer one was made:", seen)
        expect(engine_.listener_errors == [] and engine_.count("stop") == 0, "a listener raised or stopped the engine:", engine_.listener_errors)


@test("stream: a page that takes nothing for SEND_LIMIT seconds has gone")
def _():
    engine_ = kk.FakeEngine()
    with board(engine_, SEND_LIMIT=0.5) as b:
        healthy = b.stream()
        healthy.board()
        stuck = b.stream(rcvbuf=1024)
        wait_for(lambda: engine_.count("page_opened") == 2, "both pages opened", 2.0)
        done, heard = threading.Event(), []

        def read_healthy():
            while not done.is_set():
                found = healthy.next(0.1)
                if found is not None:
                    heard.append(found)
        reader = threading.Thread(target=read_healthy, daemon=True)
        reader.start()
        try:
            big = "x" * 2500000
            for word in ("one", "two", "three"):
                kk.within(lambda: engine_.publish(board_object(focus=big + word)), 2.0, "publish (a stuck page held the engine)")
            wait_for(lambda: engine_.count("page_closed") == 1, "the page that takes nothing has gone", 5.0)
            engine_.publish(board_object(focus="last-one"))
            wait_for(lambda: any('"focus": "last-one"' in e["raw"] for e in list(heard)), "the healthy page's newest object", 5.0)
            expect(engine_.count("page_closed") == 1, "the healthy page was closed too")
        finally:
            done.set()
            reader.join(2.0)
            stuck.close()


@test("stream: the end of the server ends every stream")
def _():
    engine_ = kk.FakeEngine()
    with board(engine_) as b:
        pages = [b.stream() for _ in range(3)]
        for page in pages:
            page.board()
        kk.within(b.srv.shutdown, 3.0, "shutdown")
        kk.within(b.srv.server_close, 3.0, "server_close")
        for number, page in enumerate(pages):
            expect(page.ends_within(2.0), "stream", number, "was still open 2 s after the end of the server (BEAT is 25)")
        wait_for(lambda: engine_.count("page_closed") == 3, "page_closed for every stream", 2.0)


@test("stream: a page is served when the process holds more than 1,024 open files")
def _():
    soft = watch.raise_file_limit(FILE_LIMIT_WANTED)
    expect(soft >= MORE_THAN_1024 + 300, "the limit for open files is", soft, "and cannot be raised enough for this test")
    held = []
    try:
        for _ in range(MORE_THAN_1024):
            held.append(open(os.devnull, "rb"))
        expect(kk.fds() >= MORE_THAN_1024, "fewer files are open than the test meant:", kk.fds())
        with board(BEAT=0.2) as b:
            s = b.stream()
            expect(s.sock.fileno() >= 1024 and b.srv.socket.fileno() >= 1024, "the sockets are below 1024:", s.sock.fileno(), b.srv.socket.fileno())
            expect(kk.parse_event_object(s.board(what="the first object")) == b.engine.current, "the first object")
            after = board_object(focus="after")
            b.engine.publish(after)
            s.wait(lambda e: e["event"] == "board" and kk.parse_event_object(e) == after, 3.0, "an object after a publish")
            s.wait(lambda e: e["event"] == "beat", 3.0, "a beat")
    finally:
        for handle in held:
            handle.close()


# ------------------------------------------------------------------ the real engine

@test("link: true on a card without a link changes nothing")
def _():
    with system(trees=(("a", PHONE_BRANCH),)) as w:
        w.add("a", PHONE)
        with w.serving() as b:
            card = w.card_named(PHONE)
            expect(card["link"] is None and card["check_link"] is False, "the card has a link:", card)
            before = w.state_when_quiet()
            b.mark()
            b.ok(b.post("/api/link", {"id": card["id"], "card": True}))
            time.sleep(0.4)
            expect(w.state_when_quiet() == before, "state.json changed")
            expect(w.card_named(PHONE)["link"] is None and w.card_named(PHONE)["check_link"] is False, "the card changed:", w.card_named(PHONE))


@test("card: gone is 404 card_gone; a Done card, a doubled ID and an order without the card are 400")
def _():
    cards = {"phone-layout": ("review", PHONE_BRANCH, 2, 0), "search-filters": SEARCH_CARD}
    with system(cards) as w:
        w.add("a", PHONE, status="idle")
        w.add("b", SEARCH)
        w.pulls(pulls_answer(merged=[PHONE_BRANCH]))
        with w.serving() as b:
            b.stream()
            wait_for(lambda: w.card_named(PHONE)["stage"] == "done", "the finished card to be Done (GitHub answered)", BOOT)
            done, other = w.card_named(PHONE)["id"], w.card_named(SEARCH)["id"]
            b.refusal(b.post("/api/pin", {"id": "zzzzzz", "order": None}), 404, "card_gone", "card", GONE_MESSAGE)
            b.refusal(b.post("/api/pin", {"id": "zzzzzz", "order": ["zzzzzz", other]}), 404, "card_gone", "card", GONE_MESSAGE)
            b.refusal(b.post("/api/pin", {"id": done, "order": [done, other]}), 400, "bad_request", "fields", PIN_DONE_MESSAGE)
            b.refusal(b.post("/api/pin", {"id": other, "order": [other, other]}), 400, "bad_request", "fields", MISFIT_MESSAGE)
            b.refusal(b.post("/api/pin", {"id": other, "order": [done]}), 400, "bad_request", "fields", MISFIT_MESSAGE)
            b.mark()
            b.ok(b.post("/api/pin", {"id": other, "order": [other, "zzzzzz"]}))
            wait_for(lambda: w.card_named(SEARCH)["pin"] is not None, "the pin of the dropped card", 3.0)
            expect(w.card_named(PHONE)["pin"] is None, "the Done card got a pin")


@test("repeat: the same POST twice leaves the same board")
def _():
    with system(TWO_CARDS) as w:
        w.add("a", PHONE)
        w.add("b", SEARCH)
        with w.serving() as b:
            one, two = w.card_named(PHONE)["id"], w.card_named(SEARCH)["id"]
            posts = (("a drop", "/api/pin", {"id": one, "order": [two, one]}), ("a link", "/api/link", {"id": one, "card": "search-filters"}),
                     ("No card", "/api/link", {"id": one, "card": False}), ("a note", "/api/focus", {"text": "Friday"}))
            for label, path, payload in posts:
                b.ok(b.post(path, payload))
                after_first = w.state_when_quiet()
                board_first = w.engine.snapshot()
                b.ok(b.post(path, payload))
                time.sleep(0.2)
                expect(w.state_when_quiet() == after_first, label, "twice: state.json is not as after the first")
                second = w.engine.snapshot()
                expect(dict(second, now=0) == dict(board_first, now=0), label, "twice: the board is not as after the first")


MARKERS = {"folder": "zqfolder", "prompt": "zqprompt", "command": "zqcommand", "transcript": "zqtranscript", "card": "zqcardtext",
           "title": "zqprtitle"}


@test("scenario: Private text never reaches a browser")
def _():
    cards = {"phone-layout": ("implementation", PHONE_BRANCH, 1, 2, "Example " + MARKERS["card"])}
    with system(cards, trees=(("zqfolder", PHONE_BRANCH), ("b", SEARCH_BRANCH))) as w:
        extra = {"prompt": "Please do " + MARKERS["prompt"], "command": "make " + MARKERS["command"],
                 "transcript": "said " + MARKERS["transcript"] + " earlier"}
        w.add("zqfolder", PHONE, extra=extra)
        w.add("b", SEARCH)
        w.pulls(pulls_answer(opened=[PHONE_BRANCH], title="Change " + MARKERS["title"]))
        with w.serving() as b:
            planted = " ".join(open(path, encoding="utf-8").read() for path in (
                w.claude + ".with", w.gh + ".out", J(w.trees["zqfolder"], "docs", "features", "phone-layout.md"),
                J(w.sessions_dir, "{}.json".format(w.lines[0]["pid"]))))
            expect(w.lines[0]["cwd"].count(MARKERS["folder"]) == 1 and all(word in planted for key, word in MARKERS.items() if key != "folder"),
                   "a marker word is not in what the board reads")
            s = b.stream()
            wait_for(lambda: w.card_named(PHONE)["pr"] == "open", "GitHub's answer on the card", BOOT)
            events = [s.board()] + s.quiet(0.4)
            answers = [b.get("/").text, b.get("/", via="tail").text, b.get("/api/links").text]
            for headers in (b.good("loop"), kk.with_header(b.good("loop"), "Host", kk.EVIL), kk.without(b.good("loop"), "X-Board-Token")):
                answers.append(b.send("GET", "/x", headers).text)
                answers.append(b.send("PUT", "/api/pin", headers).text)
            answers.append(b.post("/api/pin", {"id": "zzzzzz", "order": None}).text)
            answers.append(b.post("/api/pin", {"id": "x", "order": 5}).text)
            answers.append(b.post("/api/link", {"id": w.card_named(PHONE)["id"], "card": "no-such-card"}).text)
            answers.append(b.post("/api/focus", b"x" * 2000).text)
            time.sleep(0.2)
            with open(J(w.private, store.LOG_FILE), encoding="utf-8") as handle:
                log = handle.read()
            everything = " ".join(answers + [e["raw"] for e in s.seen] + [log, b.noise]).lower()
            expect(len(events) >= 1, "no stream event")
            for key, word in MARKERS.items():
                expect(word not in everything, "the", key, "marker word reached the page, the stream, the names, the log or standard error")
            expect(PHONE in everything and "phone-layout" in b.get("/api/links").text and " read " in log, "the control is missing: a name that must be there")


# ------------------------------------------------------------------ start

START_CONFIG = {"v": 1, "host": kk.NAME, "login": kk.LOGIN, "repo": kk.REPO, "ranking": False}
DRIVER = '''import sys
sys.path.append(sys.argv[1])
sys.path.append(sys.argv[2])
import collect
import server
server.PORT = int(sys.argv[3])
server.PAGE = sys.argv[4]
sys.exit(server.main(collect.Tools(sys.argv[5], sys.argv[6], "/usr/bin/git")))
'''
SLOW_START_DRIVER = DRIVER.replace("import server\n", """import server
import engine
import time
started = engine.Engine.start


def slow_start(self):
    open(sys.argv[7], "w").close()
    time.sleep(1.0)
    started(self)


engine.Engine.start = slow_start
""")
FAKE_PULLS = '{"data": {"repository": {"open": {"nodes": []}, "any": {"nodes": []}}}}'


def write_config(home, **changes):
    folder = store.state_dir()
    os.makedirs(folder, 0o700, exist_ok=True)
    config = dict(START_CONFIG, folders=[J(home, "main")])
    config.update(changes)
    with open(J(folder, store.CONFIG_FILE), "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    return folder


def fake_tools(home):
    claude = kit.fake_tool(J(home, "bin", "claude"), CLAUDE_BODY)
    gh = kit.fake_tool(J(home, "bin", "gh"), GH_BODY)
    put(claude + ".with", "[]")
    put(gh + ".out", FAKE_PULLS)
    return claude, gh


AFTER_MAIN = {}  # what `main` left behind in this process, as the last `run_main` found it
SMALL_LIMIT = 512


@contextlib.contextmanager
def keeping_process_state():
    """`main` sets the umask, the limit of open files and two signal handlers: they start at known values, and the values
    `main` left are noted in AFTER_MAIN before the old ones are put back."""
    umask = os.umask(0o022)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    handlers = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(SMALL_LIMIT, soft), hard))
    try:
        yield
    finally:
        AFTER_MAIN["umask"] = os.umask(umask)
        AFTER_MAIN["files"] = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        for number, handler in handlers.items():
            signal.signal(number, handler)


def run_main(home, **constants):
    claude, gh = fake_tools(home)
    tools = collect.Tools(claude, gh, kit.GIT)
    page = J(home, "index.html")
    put(page, kk.PAGE_TEXT)
    constants = dict({"PAGE": page}, **constants)
    out, err = kk.Noise(), kk.Noise()
    real = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        with keeping_process_state(), kk.patched(server, **constants):
            code = kk.within(lambda: server.main(tools), 15.0, "main")
    finally:
        sys.stdout, sys.stderr = real
    return code, claude, gh, out.getvalue() + err.getvalue()


def lines_of(folder):
    try:
        with open(J(folder, store.LOG_FILE), encoding="utf-8") as handle:
            return [line.split()[1:] for line in handle.read().splitlines()]
    except FileNotFoundError:
        return []


@test("start: a bad config and a taken port end with 0 and one line in the log, another failure with 1")
def _():
    with kit.home() as home:
        folder = write_config(home, folders="not a list")
        code, claude, gh, noise = run_main(home, PORT=kk.free_port())
        expect(code == 0, "a bad config returned", code)
        expect(AFTER_MAIN["umask"] == 0o077, "main left the umask at", oct(AFTER_MAIN["umask"]))
        expect(AFTER_MAIN["files"] > SMALL_LIMIT, "main did not raise the limit of open files:", AFTER_MAIN["files"])
        expect(lines_of(folder) == [["stopped", "why=config_type", "field=folders"]], "the log says", lines_of(folder))
        expect(sorted(os.listdir(folder)) == sorted([store.CONFIG_FILE, store.LOG_FILE]), "a bad config left more than its log line:", os.listdir(folder))
        expect(not os.path.exists(claude + ".calls") and not os.path.exists(gh + ".calls") and noise == "", "something was read or printed:", noise)
    with kit.home() as home:
        folder = store.state_dir()
        code, _claude, _gh, _noise = run_main(home, PORT=kk.free_port())
        expect(code == 0 and lines_of(folder) == [["stopped", "why=config_unreadable", "field=config.json"]], "no config:", code, lines_of(folder))
    with kit.home() as home:
        folder = write_config(home)
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        try:
            code, claude, gh, noise = run_main(home, PORT=blocker.getsockname()[1])
        finally:
            blocker.close()
        expect(code == 0, "a taken port returned", code)
        time.sleep(0.5)  # NEGATIVE: an engine that had been started would have read by now
        expect(lines_of(folder) == [["stopped", "why=port_taken"]], "the log says", lines_of(folder))
        expect(not os.path.exists(J(folder, store.STATE_FILE)) and not os.path.exists(claude + ".calls") and not os.path.exists(gh + ".calls"),
               "a second copy read or saved something:", os.listdir(folder))
        expect(noise == "", "something was printed:", noise)
    with kit.home() as home:
        folder = write_config(home)
        port = kk.free_port()
        code, claude, gh, _noise = run_main(home, PORT=port, PAGE=J(home, "no-such-page.html"))
        expect(code == 1, "a page that cannot be read returned", code)
        said = lines_of(folder)
        expect(len(said) == 1 and said[0][:2] == ["error", "type=FileNotFoundError"] and _noise == "",
               "a failure to start must be one error line in the log and nothing else:", said, _noise)
        time.sleep(0.5)  # NEGATIVE: as above
        expect(not os.path.exists(claude + ".calls") and not os.path.exists(gh + ".calls"), "the engine was started before the page was read")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))


@test("start: make_server looks up no name")
def _():
    def lookup(*_args):
        raise AssertionError("a name was looked up")
    with kk.patched(socket, getfqdn=lookup, gethostbyaddr=lookup, gethostbyname=lookup, gethostbyname_ex=lookup):
        with board() as b:
            expect(b.get("/api/links").status == 200, "the server does not answer")
            expect(b.port > 0 and len(b.token) >= 43, "port or token:", b.port, len(b.token))


def child(home, port, page, driver_text=DRIVER, *more):
    """`server.main` in a process of its own, on a home and a port of its own; the driver lives in the home folder."""
    claude, gh = fake_tools(home)
    driver = J(home, "driver.py")
    with open(driver, "w", encoding="utf-8") as handle:
        handle.write(driver_text)
    out, err = open(J(home, "child.out"), "wb"), open(J(home, "child.err"), "wb")
    argv = [sys.executable, "-I", driver, _HERE, J(os.path.dirname(_HERE), "hooks", "lib"), str(port), page, claude, gh] + list(more)
    proc = subprocess.Popen(argv, cwd=home, env={"HOME": home, "PATH": "/usr/bin:/bin"}, stdout=out, stderr=err)
    out.close()
    err.close()
    return proc


def start_and_stop(number, open_page=False):
    with kit.home() as home:
        folder = write_config(home)
        page = J(home, "index.html")
        put(page, kk.PAGE_TEXT)
        port = kk.free_port()
        proc = child(home, port, page)
        try:
            def served():
                expect(proc.poll() is None, "the program ended on its own with", proc.poll())
                try:
                    return kk.exchange(port, kk.build_request("GET", "/", [("Host", "127.0.0.1:{}".format(port))]), limit=2.0)
                except (OSError, kit.Fail):
                    return None
            reply = wait_for(served, "the page from a program of its own", BOOT, step=0.1)
            expect(reply.status == 200 and "__BOARD_TOKEN__" not in reply.text and "BOARD_TOKEN" in reply.text, "the page:", reply.status, reply.text[:100])
            judges = J(folder, store.JUDGES_DIR)
            expect(os.path.isdir(judges), "the judges folder was not made")
            for path in (folder, judges):
                expect(os.stat(path).st_mode & 0o777 == 0o700, path.replace(home, "~"), "is not 0700")
            page_open = None
            if open_page:
                token = re.search(r'BOARD_TOKEN="([^"]+)"', reply.text).group(1)
                page_open = kk.Stream(port, "/api/events?t=" + quote(token), [("Host", "127.0.0.1:{}".format(port))])
                expect(page_open.reply.status == 200, "the stream:", page_open.reply.status)
                page_open.board(BOOT, "the first object of a real engine")
            proc.send_signal(number)
            code = proc.wait(timeout=8)
            if page_open is not None:
                expect(page_open.ends_within(3.0), "the page's stream is still open after the program has ended")
                page_open.close()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        expect(code == 0, "the program ended with", code, "after the signal")
        for name in ("child.out", "child.err"):
            with open(J(home, name), "rb") as handle:
                expect(handle.read() == b"", name, "is not empty")
        expect(os.stat(J(folder, store.LOG_FILE)).st_mode & 0o777 == 0o600, "board.log is not 0600")
        expect(not any(line[0] == "error" for line in lines_of(folder)), "an error line:", lines_of(folder))


@test("start: a good config serves the page, and SIGTERM ends it with 0")
def _():
    start_and_stop(signal.SIGTERM)


@test("start: SIGINT ends it with 0 too")
def _():
    start_and_stop(signal.SIGINT)


@test("start: SIGTERM ends it with 0 while a page is open")
def _():
    start_and_stop(signal.SIGTERM, open_page=True)


@test("start: a signal while the engine is still starting ends it with 0")
def _():
    with kit.home() as home:
        folder = write_config(home)
        page = J(home, "index.html")
        put(page, kk.PAGE_TEXT)
        began = J(home, "engine-start-began")
        proc = child(home, kk.free_port(), page, SLOW_START_DRIVER, began)
        try:
            wait_for(lambda: os.path.exists(began) or proc.poll() is not None, "the engine to begin its slow start", BOOT, step=0.02)
            expect(proc.poll() is None, "the program ended by itself with", proc.poll())
            proc.send_signal(signal.SIGTERM)
            code = proc.wait(timeout=8)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        expect(code == 0, "the program ended with", code, "after a signal during the start")
        for name in ("child.out", "child.err"):
            with open(J(home, name), "rb") as handle:
                expect(handle.read() == b"", name, "is not empty")
        expect(not any(line[0] == "error" for line in lines_of(folder)), "an error line:", lines_of(folder))


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("server_live"))
