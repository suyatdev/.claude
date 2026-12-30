#!/usr/bin/env python3
"""Tests for session-board/index.html, part 6A: the connection (Contract 9, "Connection"; the plan's "When the connection
breaks"), in headless Chrome against the real server.py, with the page's own clock moved by the test and a relay between page
and server that can refuse, hold, mute, cut and forbid. What the page shows is in page.test.py.
Run: /usr/bin/python3 -I session-board/page_connection.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 9 and its scenarios; plan: docs/superpowers/plans/2026-12-24-session-board.md,
Task 6, Part 6A ("When the connection breaks", "What the server asks of the page"); brief: .claude/tmp/sb/6a-tests.md.

The page's time moves only when a test says so. A first break counts as one only if the stream lived 10 seconds (`age()`):
a stream that lived less is a failed try, and its next try waits. The network stays real, so a test moves the clock, then waits
with a limit for what the network does (`step()` waits until the page has nothing in flight); "nothing happens" waits are
marked NEGATIVE. Where the brief and the plan differ on the pace of the tries, the plan's wins: a try every half second for
10 seconds after the break, then every 5. Boundaries: a try that fails 10 seconds after the break or later is followed by the
long pause. No receipt: a timing suite with no partner file. TEST_ONLY=<part of a name> runs only those tests.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this folder off sys.path; appended, never put in front

import page_kit as pk  # noqa: E402
from moves_kit import note, press  # noqa: E402

LOST = "That did not reach the board. Try again."
kit, expect, test = pk.kit, pk.expect, pk.kit.test
card, obj_of, at, NOW, BREAKS = pk.card, pk.obj_of, pk.at, pk.NOW, pk.BREAKS
CONNECTED = "Connected, sessions last read at "
LIST_FROM = "Disconnected. This list is from " + at(NOW - 1)  # `health.sessions.at` of the spec's object
NO_LIST = "Disconnected. No list has come yet"
SLEPT = 300000  # five minutes
PACE = list(range(0, 10001, 500)) + [15000, 20000]  # when the tries come after a break, in milliseconds
OBJ = obj_of([card("a1", "phone layout", since=NOW - 630), card("b2", "search filters", "planning", line="needs_answer", since=NOW - 630)],
             health={"bell": {"ok": False, "at": NOW - 9}})
OBJ_DONE = obj_of(OBJ["cards"] + [card("d1", "finished", "done", line="idle", since=NOW - 630)], health={"bell": {"ok": False, "at": NOW - 9}})


def connected(board) -> bool:
    return board.connection().startswith(CONNECTED)


def disconnected(board) -> bool:
    return board.connection().startswith("Disconnected")


def faded_count(board) -> int:
    return board.ev("document.querySelectorAll('#cards li[data-faded]').length")


def lost(board, mode: str = "refuse") -> int:
    """A long-lived stream breaks and the gate answers as `mode`; returns the page's time of the break."""
    board.age()
    board.gate.set_mode(mode)
    began = board.now()
    board.break_connection()
    return began


def tries_until(board, began: int, total: int, step: int = 500) -> None:
    """Moves the clock to `total` ms after the break, a step at a time, waiting for the page between two."""
    while board.now() - began < total:
        board.step(min(step, total - (board.now() - began)))


def wait_disconnected(board, want: str = LIST_FROM) -> None:
    board.wait_text("#connection", want)
    shown = board.ev("document.querySelectorAll('#cards li[data-id]').length")
    expect(shown > 0 and faded_count(board) == shown, "not every card is faded:", faded_count(board), "of", shown)


def wait_connected(board, limit_steps: int = 40) -> None:
    for _ in range(limit_steps):
        if connected(board):
            return
        board.step(500)
        time.sleep(0.03)
    board.wait_text("#connection", lambda text: (text or "").startswith(CONNECTED), limit=2.0)


# ------------------------------------------------------------------ the clock

@test("clock: times go on from the server's time and ask for nothing")
def _clock():
    expect(pk.forbidden_in(pk.page_source()) == [], "the page uses a clock the kit cannot move:", pk.forbidden_in(pk.page_source()))
    for offset in (600, -600):
        with pk.open_board(OBJ, offset=offset) as board:
            expect(board.card("a1")["lineText"] == "Working, 10 min", "a device clock", offset, "seconds off changes the time:", board.card("a1")["lineText"])
            asked = (len(board.gate.calls()), len(board.tab.requests))
            board.forward(29000)
            expect(board.card("a1")["lineText"] == "Working, 10 min", "after 29 seconds:", board.card("a1")["lineText"])
            board.forward(1000)
            expect(board.card("a1")["lineText"] == "Working, 11 min", "after 30 seconds the clock has not gone on:", board.card("a1")["lineText"])
            board.forward(29000)
            expect(board.card("a1")["lineText"] == "Working, 11 min", "after 59 seconds:", board.card("a1")["lineText"])
            expect(board.connection() == CONNECTED + at(NOW - 1, NOW + offset + 59), "the time of the last read changed:", board.connection())
            expect(pk.sk.holds_for(lambda: (len(board.gate.calls()), len(board.tab.requests)) == asked, pk.NEGATIVE), "the clocks asked the board for something (NEGATIVE)")


@test("clock: the difference to the server is taken anew from each object")
def _clock_anew():
    with pk.open_board(OBJ) as board:
        board.engine.gate.acquire()  # the new stream the page opens after the jump gets no answer yet
        try:
            board.jump(10 * 60 * 1000)  # the device's clock is put on while the page is open; the server's time does not move
            board.wait("__k.cards()[0].lineText === 'Working, 20 min'", "the durations to go on with the device's clock")
        finally:
            board.engine.gate.release()
        board.publish(OBJ)
        board.wait("__k.cards()[0].lineText === 'Working, 10 min'", "the durations to be the server's again after the next object")
        expect(pk.sk.holds_for(lambda: board.card("a1")["lineText"] == "Working, 10 min", pk.NEGATIVE), "the durations did not stay the server's (NEGATIVE)")


# ------------------------------------------------------------------ the scenarios

@test("scenario: The Mac goes away while the page is open")
def _mac_goes_away():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        for _ in range(59):
            board.forward(1000)
        expect(connected(board) and faded_count(board) == 0, "it said so before 60 seconds of silence:", board.connection())
        expect(board.card("a1")["lineText"] == "Working, 11 min", "the clocks did not go on:", board.card("a1")["lineText"])
        asked = len(board.gate.calls("/api/events"))
        board.gate.set_mode("mute")
        board.forward(1000)
        wait_disconnected(board)
        frozen = [one["lineText"] for one in board.cards()]
        pk.sk.wait_for(lambda: len(board.gate.calls("/api/events")) == asked + 1, "a new stream to be asked for")
        board.forward(60000)
        expect(disconnected(board) and [one["lineText"] for one in board.cards()] == frozen, "a clock kept counting or the page came back:", frozen)
        board.gate.set_mode("open")
        wait_connected(board)
        expect(faded_count(board) == 0 and board.card("a1")["lineText"].startswith("Working"), "the first event did not end Disconnected")


@test("scenario: The connection breaks and is back within 3 seconds")
def _breaks_and_returns():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        board.reset_rec()
        began = lost(board)
        tries_until(board, began, 2000)
        board.engine.publish(obj_of([card("a1", "renamed while away", since=NOW - 630)], now=NOW + 12))
        board.gate.set_mode("open")
        board.step(500)
        board.wait("__k.cards().length === 1 && __k.cards()[0].name === 'renamed while away'", "the list as it is now")
        shown = board.texts()
        expect(shown and all(text.startswith(CONNECTED) for text in shown), "the page said something else than Connected:", shown)
        expect(not board.faded(), "a card was faded")


@test("scenario: The connection breaks and stays away")
def _breaks_and_stays():
    with pk.open_board(OBJ_DONE, allow=BREAKS) as board:
        banners, before = board.text("#banners"), [(one["bg"], one["ink"]) for one in board.cards()]
        began = lost(board)
        tries_until(board, began, 2500)
        expect(connected(board) and faded_count(board) == 0, "it said so before 3 seconds:", board.connection())
        tries_until(board, began, 2900)
        expect(connected(board) and faded_count(board) == 0, "it said so at 2.9 seconds:", board.connection())
        tries_until(board, began, 3100)
        wait_disconnected(board)
        tries_until(board, began, 3500)
        after = [(one["bg"], one["ink"]) for one in board.cards()]
        same = [index for index, pair in enumerate(zip(before, after)) if pair[0] == pair[1]]
        expect(not same, "a faded card looks the same as before (cards", same, "): fading is made with colors, so it must show")
        expect(board.ev("[].every.call(document.querySelectorAll('#cards li'), function (e) { return getComputedStyle(e).opacity === '1'; })"),
               "a card is faded with opacity, which costs its contrast")
        frozen = [one["lineText"] for one in board.cards()]
        expect(board.text("#banners") == banners and banners, "the banners changed with the connection:", banners, board.text("#banners"))
        board.forward(60000)
        expect(disconnected(board) and [one["lineText"] for one in board.cards()] == frozen, "a clock kept counting, or the page came back:", frozen)
        board.gate.set_mode("open")
        wait_connected(board)
        expect(faded_count(board) == 0, "an event did not end Disconnected")


@test("scenario: He unlocks his phone")
def _unlocks():
    def holding(board):
        board.engine.gate.acquire()  # the server answers no new stream until it is released
    with pk.open_board(OBJ, allow=BREAKS) as board:
        try:
            board.hide()
            pk.sk.wait_for(lambda: board.gate.open_count("/api/events") == 0, "the stream to end")
            board.jump(SLEPT)
            board.engine.publish(obj_of([card("a1", "after unlock", since=NOW - 630)], now=NOW + SLEPT // 1000))
            board.reset_rec()
            holding(board)
            asked = len(board.gate.calls("/api/events"))
            board.hide(False)
            pk.sk.wait_for(lambda: len(board.gate.calls("/api/events")) == asked + 1, "a new stream, at once")
            expect(not board.gate.calls("/api/focus"), "the question went out before the stream")
            board.forward(1000)
            expect(connected(board), "it did not say Connected after the return:", board.connection())
            board.engine.gate.release()
            board.wait("__k.cards().length === 1 && __k.cards()[0].name === 'after unlock'", "the new list")
            shown = board.texts()
            expect(shown and all(text.startswith(CONNECTED) for text in shown) and not board.faded(), "other words on the way:", shown)
            board.hide()
            pk.sk.wait_for(lambda: board.gate.open_count("/api/events") == 0, "the stream to end again")
            board.jump(SLEPT)
            holding(board)
            board.hide(False)
            board.forward(2500)
            expect(connected(board), "it said otherwise at 2.5 seconds:", board.connection())
            board.forward(1000)
            wait_disconnected(board, "Disconnected. This list is from " + at(NOW - 1, NOW + SLEPT // 1000))
        finally:
            if board.engine.gate.locked():
                board.engine.gate.release()
    with pk.open_board(OBJ, hidden=True, wait=False) as board:  # a page that was hidden before its first board
        board.wait_text("#connection", "Connecting")
        expect(pk.sk.holds_for(lambda: not board.gate.calls("/api/events") and not board.gate.calls("/api/focus"), pk.NEGATIVE),
               "a hidden page asked for something (NEGATIVE)")
        board.jump(SLEPT)
        board.hide(False)
        board.wait("__net.boards() >= 1", "the first board")
        board.wait_text("#connection", lambda text: (text or "").startswith(CONNECTED))
        expect(all(text in ("Connecting",) or text.startswith(CONNECTED) for text in board.texts()), "other words:", board.texts())


# ------------------------------------------------------------------ the rules of the tries

@test("connection: any event is a sign of life, a beat as much as a board")
def _sign_of_life():
    with pk.open_board(OBJ, constants={"BEAT": 0.25}) as board:
        board.forward(50000)
        board.wait("__net.beats() >= 1", "a beat to reach the page")
        board.forward(55000)
        expect(connected(board) and faded_count(board) == 0, "a beat did not count as a sign of life:", board.connection())
    with pk.open_board(OBJ, allow=BREAKS) as board:
        board.forward(50000)
        board.publish(obj_of([card("a1", "phone layout", since=NOW - 630)], now=NOW + 50))
        board.forward(55000)
        expect(connected(board) and faded_count(board) == 0, "a board did not count as a sign of life:", board.connection())
        board.gate.set_mode("mute")  # or the first new try would end "Disconnected" before it is looked at
        board.forward(5000)
        wait_disconnected(board, "Disconnected. This list is from " + at(NOW - 1, NOW + 110))


@test("connection: a try that fails or a stream that opens without an event does not start the 3 seconds again")
def _three_seconds_once():
    for mode in ("refuse", "busy", "mute"):
        with pk.open_board(OBJ, allow=BREAKS) as board:
            began = lost(board, mode)
            tries_until(board, began, 2500)
            expect(connected(board), mode, ": it said Disconnected before 3 seconds:", board.connection())
            tries_until(board, began, 3500)
            board.wait_text("#connection", LIST_FROM)
            expect(faded_count(board) == 2, mode, ": the cards are not faded")


@test("connection: the next try comes after half a second, and from 10 seconds on after 5")
def _pace():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        began = lost(board, "refuse")
        tries_until(board, began, 20000)
        got = [one["at"] - began for one in board.probes()]
        expect(got == PACE, "the tries came at", got, "not at", PACE)
    with pk.open_board(OBJ, allow=BREAKS) as board:  # a stream that breaks after each first object is not opened again at once
        board.age()
        board.gate.set_mode("once")
        began, opened = board.now(), board.engine.count("page_opened")
        board.break_connection()
        for _ in range(40):
            board.settle()
            board.forward(500)
        board.settle()
        got = [one["at"] - began for one in board.probes()]
        expect(got == PACE, "with streams that end after their first object the tries came at", got, "not at", PACE)
        expect([one["at"] - began for one in board.streams() if one["at"] >= began] == PACE, "the streams were opened at other times")
        expect(board.engine.count("page_opened") - opened == len(PACE), "the server saw", board.engine.count("page_opened") - opened, "streams")
        asks = board.asks()
        expect(len(asks) == len(PACE) and all(call["token"] and not call["has_body"] for call in asks),
               "the question of a try goes out with the token and without a body:", [(call["token"], call["has_body"]) for call in asks][:3])
        expect(board.gate.count("/") == 1, "the page was loaded again")


@test("connection: a device that slept with the page in front is not disconnected at once")
def _slept():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        board.engine.gate.acquire()  # a new stream gets no answer
        try:
            asked, questions = len(board.gate.calls("/api/events")), len(board.gate.calls("/api/focus"))
            board.jump(SLEPT)
            pk.sk.wait_for(lambda: len(board.gate.calls("/api/events")) == asked + 1, "a new stream after the page woke")
            expect(len(board.gate.calls("/api/focus")) == questions, "a question went out before the stream")
            expect(connected(board) and faded_count(board) == 0, "it said Disconnected at once:", board.connection())
            board.forward(2500)
            expect(connected(board), "it said otherwise at 2.5 seconds:", board.connection())
            board.forward(1000)
            wait_disconnected(board, "Disconnected. This list is from " + at(NOW - 1, NOW + SLEPT // 1000))
        finally:
            board.engine.gate.release()


@test("connection: a try that never answers is given up after 10 seconds, and there are never two at once")
def _try_limit():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        began = lost(board, "silent")
        most = [board.gate.open_count()]
        pk.sk.wait_for(lambda: board.gate.open_count("/api/focus") == 1, "the question to reach the gate")
        for _ in range(9):
            board.forward(1000)
            most.append(board.gate.open_count())
        expect(len(board.asks()) == 1 and most[-1] == 1, "before 10 seconds there are", len(board.asks()), "tries and", most[-1], "connections")
        board.forward(1000)
        pk.sk.wait_for(lambda: board.gate.open_count() == 0, "the try to be given up (its connection to end) after 10 seconds")
        board.forward(4500)
        expect(pk.sk.holds_for(lambda: len(board.asks()) == 1, pk.NEGATIVE), "the next try came before 5 seconds (NEGATIVE)")
        board.forward(500)
        pk.sk.wait_for(lambda: len(board.asks()) == 2, "the next try, 5 seconds after the one that was given up")
        most.append(board.gate.open_count())
        expect(max(most) <= 1, "two connections of the page were open at once:", most)
        expect(board.now() - began == 15000, "the test's clock is off:", board.now() - began)
        board.hide()
        pk.sk.wait_for(lambda: board.gate.open_count() == 0, "a try to end when the page is hidden")
        expect(board.timers() == 0, "a page that was hidden during a try keeps", board.timers(), "timers")
    with pk.open_board(OBJ, allow=BREAKS) as board:  # the question is answered, the stream opens and brings nothing
        began = lost(board, "mute")
        pk.sk.wait_for(lambda: board.gate.open_count("/api/events") == 1, "the stream of the try to open")
        opened = len(board.streams())
        for _ in range(9):
            board.forward(1000)
        expect(len(board.streams()) == opened and board.gate.open_count("/api/events") == 1, "a silent stream was given up before 10 seconds")
        board.forward(1000)
        pk.sk.wait_for(lambda: board.gate.open_count("/api/events") == 0, "a stream without an event to be given up after 10 seconds")
        board.forward(4500)
        expect(pk.sk.holds_for(lambda: len(board.streams()) == opened, pk.NEGATIVE), "the next stream came before 5 seconds (NEGATIVE)")
        board.forward(500)
        pk.sk.wait_for(lambda: len(board.streams()) == opened + 1, "the next stream, 5 seconds after the one that was given up")
        expect(board.now() - began == 15000, "the test's clock is off:", board.now() - began)


@test("connection: hidden during a break asks for nothing, and back again it has 3 new seconds")
def _hidden_during_break():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        began = lost(board, "refuse")
        tries_until(board, began, 1000)
        board.hide()
        asked = len(board.tab.requests)
        board.forward(10000)
        expect(pk.sk.holds_for(lambda: len(board.tab.requests) == asked, pk.NEGATIVE), "a hidden page asked for something (NEGATIVE)")
        board.hide(False)
        board.settle()
        expect(connected(board), "it said Disconnected on the way back:", board.connection())
        board.advance(2500)
        expect(connected(board), "back again it did not have 3 new seconds:", board.connection())
        board.advance(1000)
        board.wait_text("#connection", LIST_FROM)
    with pk.open_board(OBJ, allow=BREAKS) as board:
        began = lost(board, "refuse")
        tries_until(board, began, 10000)
        tries_until(board, began, 20000, 5000)
        board.wait_text("#connection", LIST_FROM)
        board.hide()
        asked = len(board.tab.requests)
        board.forward(3000)
        expect(pk.sk.holds_for(lambda: len(board.tab.requests) == asked, pk.NEGATIVE), "a hidden page asked for something (NEGATIVE)")
        board.hide(False)
        expect(disconnected(board), "it did not stay Disconnected on the way back:", board.connection())
        board.settle()
        before = len(board.probes())
        for count in range(1, 6):
            board.step(500)
            pk.sk.wait_for(lambda: len(board.probes()) == before + count, "the {}. try, half a second after the last".format(count))
        expect(disconnected(board) and faded_count(board) == 2, "it came back without an event:", board.connection(), faded_count(board))


@test("connection: a hidden page closes its stream, and opens a new one when it returns")
def _hidden_stream():
    with pk.open_board(OBJ) as board:
        opened, loads = board.engine.count("page_opened"), board.gate.count("/")
        board.hide()
        pk.sk.wait_for(lambda: board.engine.count("page_closed") == 1 and board.gate.open_count("/api/events") == 0, "the server to see the stream end")
        expect(board.timers() == 0, "a hidden page keeps", board.timers(), "timers")
        expect(not board.gate.calls("/api/focus"), "a hidden page asked a question")
        board.hide(False)
        pk.sk.wait_for(lambda: board.engine.count("page_opened") == opened + 1, "a new stream")
        board.wait("__net.boards() >= 2", "the list again")
        expect(board.gate.count("/") == loads and not board.gate.calls("/api/focus"), "the page was loaded again, or a question went first")


@test("connection: a stream that lived 9 seconds counts as a try that failed, one of 10 does not")
def _lived_limit():
    for lived, pause in ((9000, 500), (9999, 500), (10000, 0)):
        with pk.open_board(OBJ, allow=BREAKS) as board:
            board.forward(lived)
            began = board.now()
            board.gate.cut()
            if pause:  # a try that failed: the next one only after half a second, on the page's clock
                board.settle()
                board.forward(pause - 100)
                expect(pk.sk.holds_for(lambda: not board.asks(), pk.NEGATIVE), "after a stream of", lived, "ms the next try came before half a second (NEGATIVE)")
                board.forward(100)
            pk.sk.wait_for(lambda: len(board.asks()) == 1, "the next try after a stream of {} ms".format(lived))
            got = board.probes()[0]["at"] - began
            expect(got == pause, "after a stream of", lived, "ms the first try came", got, "ms after the break, not", pause)


@test("connection: a page that comes back from the browser's own store opens a new stream")
def _pageshow():
    fire = "window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: %s})); true"
    with pk.open_board(OBJ) as board:
        loads, opened, closed, streams = board.gate.count("/"), board.engine.count("page_opened"), board.engine.count("page_closed"), len(board.streams())

        def unchanged():
            return len(board.streams()) == streams and board.gate.open_count("/api/events") == 1 and board.engine.count("page_opened") == opened
        board.ev(fire % "false")
        expect(pk.sk.holds_for(unchanged, pk.NEGATIVE), "a page shown fresh opened a new stream (NEGATIVE)")
        board.ev(fire % "true")
        pk.sk.wait_for(lambda: len(board.streams()) == streams + 1, "a new stream after the page came back from the store")
        board.wait("__net.list().filter(function (e) { return e.kind === 'es'; })[0].state === 2", "the old stream to be closed by the page")
        pk.sk.wait_for(lambda: board.engine.count("page_closed") == closed + 1 and board.engine.count("page_opened") == opened + 1, "the server to see one end and one start")
        board.wait("__net.boards() >= 2", "the list again")
        expect(pk.sk.holds_for(lambda: board.gate.open_count("/api/events") == 1 and board.gate.count("/") == loads and not board.gate.calls("/api/focus"), pk.NEGATIVE),
               "more than one stream was open, the page was loaded again, or a question went out (NEGATIVE)")


@test("connection: a refused token reloads the page once, not twice")
def _token():
    with pk.open_board(OBJ, allow=BREAKS) as board:
        board.age()
        board.run.srv.token = "y" * 43
        board.gate.cut()
        pk.sk.wait_for(lambda: board.gate.count("/") == 2, "the page to load again")
        board.wait("__net.boards() >= 1", "the page to be connected after its reload")
        board.wait_text("#connection", lambda text: (text or "").startswith(CONNECTED))
        expect(pk.sk.holds_for(lambda: board.gate.count("/") == 2, pk.NEGATIVE), "it loaded again once more (NEGATIVE)")
        board.gate.set_mode("forbid")
        board.age()
        board.gate.cut()
        pk.sk.wait_for(lambda: board.gate.count("/") == 3, "the page to load again after another refusal")
        for _ in range(30):
            board.step(500)
        expect(board.gate.count("/") == 3, "the page loaded", board.gate.count("/"), "times: a refused token must reload once, not twice")
        expect(board.asks() and len(board.asks()) > 3, "it stopped trying")


MINE, SENTENCE, ELSEWHERE = "his words, not saved yet", "That note cannot be saved just now.", "Written elsewhere"
UNSAVED = ("typed and not left", "its save failed", "its save on its way")


def field(board) -> str:
    return board.ev("document.getElementById('focus').value")


def leave_unsaved(board, how: str) -> None:
    """His note is on the page and the board does not hold it: typed, its save failed, or its save is on its way."""
    if how == UNSAVED[0]:
        board.tab.type_into("#focus", MINE)
        return
    if how == UNSAVED[1]:
        board.engine.raises["note"] = lambda: pk.sk.Refused(400, "bad_request", SENTENCE)
    else:
        board.gate.set_mode("silent")  # the save reaches the gate and is never answered
    note(board, MINE)()
    pk.sk.wait_for(lambda: len(board.posts()) == 1, "the save to reach the gate")
    if how == UNSAVED[1]:
        board.wait_text("#trouble", SENTENCE)
        del board.engine.raises["note"]
    else:
        board.gate.set_mode("open")


def reload_for_token(board, loads: int, token: str) -> None:
    """Another token and a cut stream, without letting the page's clock run on: the page asks, is refused, loads again."""
    board.run.srv.token = token * 43
    board.gate.cut()
    board.settle()
    board.forward(500)
    pk.sk.wait_for(lambda: board.gate.count("/") == loads, "the page to be loaded {} times".format(loads))
    board.wait("__net.boards() >= 1", "the first board after the reload")
    board.wait_text("#connection", lambda text: (text or "").startswith(CONNECTED))


@test("connection: a reload for a refused token keeps a note that is not saved")
def _reload_keeps_note():
    for how in UNSAVED:
        with pk.open_board(OBJ, allow=BREAKS + (pk.STATUS_400,)) as board:
            leave_unsaved(board, how)
            tried = len(board.engine.named("note"))
            reload_for_token(board, 2, "y")
            expect(field(board) == MINE and board.text("#trouble") == LOST, how, ": after the reload the field says", field(board),
                   "and #trouble", board.text("#trouble"))
            board.publish(obj_of(OBJ["cards"], focus=ELSEWHERE))
            expect(pk.sk.holds_for(lambda: field(board) == MINE, pk.NEGATIVE), how, ": a board with another note changed the field (NEGATIVE):", field(board))
            expect(board.text("#trouble") == LOST, how, ": the words went with that board:", board.text("#trouble"))
            board.ev("document.getElementById('focus').focus(); true")
            press(board, "Enter")
            pk.sk.wait_for(lambda: board.engine.named("note")[tried:] == [(MINE,)], how + ": Enter to save his text once (saved: {})".format(board.engine.named("note")[tried:]))
            board.wait_text("#trouble", "")
            reload_for_token(board, 3, "z")
            expect(field(board) == ELSEWHERE and board.text("#trouble") == "", how, ": a second reload with nothing unsaved shows", field(board), "and", board.text("#trouble"))


@test("connection: a note that was saved after all is not called lost after the reload")
def _reload_saved_after_all():
    for how in UNSAVED:
        with pk.open_board(OBJ, allow=BREAKS + (pk.STATUS_400,)) as board:
            leave_unsaved(board, how)
            board.engine.current = obj_of(OBJ["cards"], focus=MINE)  # the save did reach the board; no board has told this page yet
            tried = len(board.engine.named("note"))
            reload_for_token(board, 2, "y")
            expect(field(board) == MINE and board.text("#trouble") == "", how, ": the field says", field(board), "and #trouble", board.text("#trouble"))
            expect(pk.sk.holds_for(lambda: board.text("#trouble") == "" and len(board.engine.named("note")) == tried, pk.NEGATIVE),
                   how, ": words or a save after the reload (NEGATIVE):", board.text("#trouble"))
            board.publish(obj_of(OBJ["cards"], focus=ELSEWHERE))
            board.wait("document.getElementById('focus').value === " + repr(ELSEWHERE), "the next board to change the field")


# ------------------------------------------------------------------ before the first board

@test("start: before the first read nothing says that nothing needs him")
def _start_unread():
    obj = obj_of([card("a1")], health={"sessions": {"ok": True, "at": None}})
    with pk.open_board(obj, allow=BREAKS) as board:
        board.wait_text("#connection", "Sessions have not been read yet")
        expect(board.text("#needs") == "" and board.ev("document.querySelectorAll('#needs button').length") == 0, "#needs says:", board.text("#needs"))
        board.age()
        board.gate.set_mode("refuse")
        board.break_connection()
        board.advance(3500)
        board.wait_text("#connection", NO_LIST)
        expect(board.text("#needs") == "", "#needs says something while Disconnected")


@test("start: a page that gets no list says so after 3 seconds")
def _start_no_list():
    with pk.open_board(OBJ, mode="mute", wait=False, allow=BREAKS) as board:
        board.wait_text("#connection", "Connecting")
        for sel in ("#needs", "#merge", "#banners", "#bottom"):
            expect(board.text(sel) == "", sel, "is not empty before the first board:", board.text(sel))
        expect(board.ev("document.querySelectorAll('#cards li').length") == 0, "cards before the first board")
        board.advance(2500)
        expect(board.connection() == "Connecting", "at 2.5 seconds it says:", board.connection())
        board.advance(1000)
        board.wait_text("#connection", NO_LIST)
        board.gate.set_mode("open")
        wait_connected(board)
        board.wait_cards(2)


if __name__ == "__main__":
    try:
        code = kit.main("page_connection")
    finally:
        pk.close_chrome()
    sys.exit(code)
