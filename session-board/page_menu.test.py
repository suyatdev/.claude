#!/usr/bin/env python3
"""Tests for session-board/index.html, part 6B: the menu of a card (the keyboard, Move to top, Up, Down, Release pin, Keep, Link to a
card), the pin mark, the list of feature cards, and the one way that note, pin and link are sent, with what the page says when a reply
is lost, late or an error. Dragging and what can be read and hit are in page_moves.test.py; what both need is in moves_kit.py.
Headless Chrome against the real server.py with a FakeEngine.
Run: /usr/bin/python3 -I session-board/page_menu.test.py        (and again with Homebrew python3.14)
Spec: docs/features/session-board.md, Contracts 3, 6 and 9. Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 6, Part 6B.
Fingers, mouse and keys are real input (`Input.dispatch...`). A "nothing happens" wait is marked NEGATIVE. No receipt (a timing suite
with no partner file); without Chrome each test is skipped, by name. TEST_ONLY=<part of a name> runs those. Python 3.9: no `match`, no `X | Y`.
"""

import json
import os
import sys
import threading
import time
from typing import Callable

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this folder off sys.path; appended, never put in front

import page_kit as pk  # noqa: E402
from moves_kit import (  # noqa: E402
    ANSWERS_JS, FIXED, Hand, active, choose, click, entries, focus_on, ids, lineup, lose, menu_shown, middle, note, nothing_sent, open_menu,
    pick, press, see, sel, sent, trouble, wait_entries, wait_sent)

kit, expect, test, sk = pk.kit, pk.expect, pk.kit.test, pk.sk
card, obj_of, NEGATIVE = pk.card, pk.obj_of, pk.NEGATIVE
LOST, UNREAD, GONE = "That did not reach the board. Try again.", "The feature cards could not be read.", "That card is not on the board any more."
STATUS_404, STATUS_500 = ("the server responded with a status of {}".format(n) for n in (404, 500))
CONNECTED = "Connected, sessions last read at "


def attr(board: pk.Board, id_: str, role: str, name: str):
    return board.ev("document.querySelector(" + json.dumps(sel(id_, role)) + ").getAttribute(" + json.dumps(name) + ")")


def faded_count(board: pk.Board) -> int:
    return board.ev("document.querySelectorAll('#cards li[data-faded]').length")


def wait_connected(board: pk.Board, limit_steps: int = 40) -> None:
    """Moves the clock on, half a second at a time, until the page says Connected again."""
    for _ in range(limit_steps):
        if board.connection().startswith(CONNECTED):
            return
        board.step(500)
        time.sleep(0.03)
    board.wait_text("#connection", lambda text: (text or "").startswith(CONNECTED), limit=2.0)


def sender(name: str, board: pk.Board) -> Callable[[], None]:
    """What a test of a lost reply sends: a move, a link or a note."""
    if name == "move":
        return lambda: choose(board, "a", "Down")
    if name == "link":
        return lambda: choose(board, "b", "Link to a card", "No card")
    return note(board, "his text")


# ------------------------------------------------------------------ the menu

@test("menu: opens with the keyboard, arrows move, Escape closes, the focus comes back")
def _keyboard():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        board.ev("document.querySelector({}).focus(); true".format(json.dumps(sel("b", "menu"))))
        press(board, "Enter")
        sk.wait_for(lambda: menu_shown(board), "Enter on the menu button to open #menu")
        expect(attr(board, "b", "menu", "aria-expanded") == "true", "aria-expanded did not become true")
        expect(board.ev("[document.getElementById('menu').getAttribute('role'), document.getElementById('menu').getAttribute('aria-label')]")
               == ["menu", "bravo"], "#menu needs role=menu and the card's name as its label")
        expect(entries(board) == ["Move to top", "Up", "Down", "Link to a card"], "the entries:", entries(board))
        expect(active(board)["inMenu"] and active(board)["text"] == "Move to top", "the first entry has no focus:", active(board))
        for key, text in (("ArrowDown", "Up"), ("End", "Link to a card"), ("ArrowDown", "Move to top"), ("ArrowUp", "Link to a card"),
                          ("Home", "Move to top"), ("ArrowDown", "Up")):
            press(board, key)
            expect(active(board)["text"] == text, key, "should leave the focus on", text, "- it is on", active(board))
        press(board, "Escape")
        sk.wait_for(lambda: not menu_shown(board), "Escape to close the menu")
        focus_on(board, "b", "after Escape")
        expect(attr(board, "b", "menu", "aria-expanded") == "false", "aria-expanded stayed true after Escape")
        press(board, "Enter")
        sk.wait_for(lambda: menu_shown(board), "Enter to open the menu again")
        press(board, "Tab")
        sk.wait_for(lambda: not menu_shown(board), "Tab to close the menu")
        nothing_sent(board, "opening and closing a menu sent something")


@test("scenario: No mouse and no touch")
def _no_mouse():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        board.ev("document.querySelector({}).focus(); true".format(json.dumps(sel("c", "menu"))))
        press(board, "Enter")
        sk.wait_for(lambda: menu_shown(board), "the menu")
        press(board, "ArrowDown")
        expect(active(board)["text"] == "Up", "the second entry is not Up:", entries(board))
        press(board, "Enter")
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "c", "order": ["a", "c", "b", "d"]}],
               "Up pins it one place higher:", sent(board, "/api/pin"))
        see(board, ["a", "c", "b", "d", "x"], "the card to stand one place higher")
        focus_on(board, "c", "after Up")
        board.wait_text("#say", "charlie: place 2")


@test("menu: Move to top, Down and Release pin send their lists; the first card has no Up, the last no Down")
def _menu_moves():
    with pk.open_board(obj_of(lineup(done="x", c={"pin": 3}))) as board:
        for id_, want in (("a", ["Move to top", "Down", "Link to a card"]), ("b", ["Move to top", "Up", "Down", "Link to a card"]),
                          ("c", ["Move to top", "Up", "Down", "Release pin", "Link to a card"]), ("d", ["Move to top", "Up", "Link to a card"]),
                          ("x", ["Link to a card"])):
            open_menu(board, id_)
            expect(entries(board) == want, "the menu of", id_, "holds", entries(board), "not", want)
            press(board, "Escape")
            focus_on(board, id_, "after Escape on " + id_)
        steps = (("c", "Move to top", ["c", "a", "b", "d"], "charlie: place 1"), ("a", "Down", ["c", "b", "a", "d"], "alpha: place 3"),
                 ("c", "Release pin", None, "charlie: pin released"))
        for count, (id_, words, order, said) in enumerate(steps, 1):
            choose(board, id_, words)
            expect(wait_sent(board, "/api/pin", count)[-1] == {"id": id_, "order": order} and not menu_shown(board),
                   words, "sent", sent(board, "/api/pin")[-1], "or left the menu open")
            focus_on(board, id_, "after " + words)
            board.wait_text("#say", said)


@test("menu: an open menu holds new boards back")
def _menu_holds():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        open_menu(board, "b")
        before = entries(board)
        board.publish(obj_of([dict(one, name="renamed " + one["name"]) for one in lineup("dcba", "x")]))
        expect(ids(board) == ["a", "b", "c", "d", "x"] and board.card("a")["name"] == "alpha",
               "a board was drawn while the menu was open:", ids(board))
        expect(menu_shown(board) and entries(board) == before, "the open menu changed")
        press(board, "Escape")
        see(board, ["d", "c", "b", "a", "x"], "the board that waited, drawn after Escape")


@test("menu: while one is open, the clocks and the connection line go on")
def _menu_goes_on():
    with pk.open_board(obj_of(lineup(done="x")), allow=pk.BREAKS, constants={"BEAT": 0.2}) as board:
        open_menu(board, "b")
        before, standing = entries(board), ids(board)
        expect(board.card("a")["lineText"] == "Working, 12 min", "the card does not start at 12 minutes:", board.card("a")["lineText"])
        beats = board.ev("__net.beats()")
        board.forward(30000)
        board.wait("__net.beats() > {}".format(beats), "a heartbeat, so that the stream does not look silent for 60 seconds")
        board.forward(30000)
        sk.wait_for(lambda: board.card("a")["lineText"] == "Working, 13 min",
                    "the card's running time to go on a minute while the menu is open (it says {})".format(board.card("a")["lineText"]))
        expect(board.connection().startswith(CONNECTED) and faded_count(board) == 0, "the line changed with the clocks:", board.connection())
        board.gate.set_mode("refuse")
        board.break_connection()
        board.advance(3500)
        board.wait_text("#connection", lambda text: (text or "").startswith("Disconnected"))
        expect(faded_count(board) == len(standing), "the cards are not faded while the menu is open:", faded_count(board), "of", len(standing))
        expect(menu_shown(board) and entries(board) == before and ids(board) == standing,
               "the open menu or the cards changed while the connection was away:", entries(board), ids(board))
        boards = board.boards()
        board.publish(obj_of(lineup("dcba", "x")), wait=False)
        board.gate.set_mode("open")
        wait_connected(board)
        board.wait("__net.boards() > {}".format(boards), "the new order to reach the page")
        expect(faded_count(board) == 0, "the cards stayed faded after the connection came back:", faded_count(board))
        expect(menu_shown(board) and entries(board) == before and ids(board) == standing,
               "the new order was drawn under an open menu:", entries(board), ids(board))
        press(board, "Escape")
        see(board, ["d", "c", "b", "a", "x"], "the new order, drawn after Escape")


@test("menu: a tap outside closes it and presses nothing")
def _tap_outside():
    with pk.open_board(obj_of(lineup(done="x", a={"line": "needs_approval"}, c={"pin": 2}))) as board:
        open_menu(board, "b")
        click(board, *board.ev("(function () { var r = document.querySelector('#needs button').getBoundingClientRect(); "
                               "return [r.left + r.width / 2, r.top + r.height / 2]; })()"))
        sk.wait_for(lambda: not menu_shown(board), "a click outside to close the menu")
        expect(board.ev("document.querySelectorAll('li[data-marked]').length") == 0, "the click went through to the needs button")
        nothing_sent(board, "a click outside sent something")
        open_menu(board, "b")
        hand = Hand(board)
        hand.down(*middle(board, "c", "pin"))
        hand.up()
        sk.wait_for(lambda: not menu_shown(board), "a tap outside to close the menu")
        nothing_sent(board, "a tap on a pin mark outside the menu released it")


@test("link menu: What the folder says, No card, then the feature cards in the given order")
def _link_menu():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        board.engine.offer = ["zeta card", "alpha card"]
        choose(board, "b", "Link to a card")
        wait_entries(board, FIXED + ["zeta card", "alpha card"])
        expect(board.ev("document.getElementById('menu').getAttribute('aria-label')") == "bravo" and board.gate.count("/api/links") >= 1,
               "the second list lost its label, or did not read GET /api/links")
        press(board, "Escape")
        sk.wait_for(lambda: not menu_shown(board), "Escape to close the second list too")
        focus_on(board, "b", "after Escape in the second list")
        for count, (name, value, said) in enumerate((("What the folder says", None, "what the folder says"), ("No card", False, "no card"),
                                                     ("zeta card", "zeta card", "linked to zeta card"),
                                                     ("alpha card", "alpha card", "linked to alpha card")), 1):
            choose(board, "b", "Link to a card", name)
            expect(wait_sent(board, "/api/link", count)[-1] == {"id": "b", "card": value}, name, "sent", sent(board, "/api/link")[-1])
            focus_on(board, "b", "after " + name)
            board.wait_text("#say", "bravo: " + said)


@test("link menu: on a Done card too, where it is the only choice")
def _link_done():
    with pk.open_board(obj_of(lineup(done="xy", y={"check_link": True}))) as board:
        open_menu(board, "x")
        expect(entries(board) == ["Link to a card"], "the Done card's menu holds", entries(board))
        pick(board, "Link to a card")
        wait_entries(board, FIXED + list(board.engine.offer))
        pick(board, "No card")
        expect(wait_sent(board, "/api/link", 1) == [{"id": "x", "card": False}], "the Done card's link was sent as", sent(board, "/api/link"))
        focus_on(board, "x", "after the pick on a Done card")
        open_menu(board, "y")
        expect(entries(board) == ["Link to a card", "Keep this link"], "the Done card that asks holds", entries(board))


@test("menu: Keep this link, or Keep \"No card\", sends true")
def _keep():
    with pk.open_board(obj_of(lineup(done="x", a={"check_link": True}, b={"check_link": True, "link": None}))) as board:
        for count, (id_, words, said) in enumerate((("a", "Keep this link", "alpha: link kept"), ("b", 'Keep "No card"', "bravo: link kept")), 1):
            open_menu(board, id_)
            expect([one for one in entries(board) if one.startswith("Keep")] == [words] and entries(board)[-1] == words,
                   "the menu of", id_, "holds", entries(board), "- want", words, "last")
            pick(board, words)
            expect(wait_sent(board, "/api/link", count)[-1] == {"id": id_, "card": True}, words, "sent", sent(board, "/api/link")[-1])
            focus_on(board, id_, "after " + words)
            board.wait_text("#say", said)


@test("menu: Keep is there only if the card asked when the menu opened")
def _keep_when_opened():
    with pk.open_board(obj_of(lineup(done="x", d={"check_link": True}))) as board:
        open_menu(board, "b")
        before = entries(board)
        expect("Keep this link" not in before, "Keep is there for a card that did not ask:", before)
        board.publish(obj_of(lineup(done="x", b={"check_link": True}, d={"check_link": False})))
        expect(entries(board) == before, "the open menu changed when the card began to ask:", entries(board))
        press(board, "Escape")
        open_menu(board, "b")
        expect(entries(board)[-1] == "Keep this link", "the reopened menu has no Keep:", entries(board))


@test("pin: the mark shows the number, one tap releases it")
def _pin_mark():
    with pk.open_board(obj_of(lineup(done="x", c={"pin": 3}))) as board:
        expect(board.text(sel("c", "pin")) == "3" and attr(board, "c", "pin", "aria-label") == "Pinned at place 3. Release",
               "the pin mark says", board.text(sel("c", "pin")), attr(board, "c", "pin", "aria-label"))
        for id_, role, want in (("c", "pin", None), ("a", "pin", "true"), ("a", "handle", None), ("a", "menu", None), ("x", "menu", None)):
            expect(attr(board, id_, role, "aria-disabled") == want,
                   "aria-disabled of", role, "of", id_, "is", attr(board, id_, role, "aria-disabled"), "- want", want)
        expect(all([attr(board, id_, "menu", "aria-haspopup"), attr(board, id_, "menu", "aria-expanded")] == ["menu", "false"] for id_ in ("a", "x")),
               "a menu button lacks aria-haspopup or aria-expanded")
        click(board, *middle(board, "a", "pin"))
        nothing_sent(board, "a tap on the empty pin mark sent something")
        expect(attr(board, "a", "pin", "aria-disabled") == "true", "the empty mark lost aria-disabled")
        click(board, *middle(board, "c", "pin"))
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "c", "order": None}], "a tap on the pin sent", sent(board, "/api/pin"))
        board.wait_text("#say", "charlie: pin released")


# ------------------------------------------------------------------ the one way to send

@test("reply: a lost one waits 3 seconds for the stream; a board in time says nothing")
def _lost_reply():
    for in_time in (False, True):
        with pk.open_board(obj_of(lineup(done="x"))) as board:
            board.gate.set_mode("silent")

            def newer() -> None:
                board.publish(obj_of(lineup("bacd", "x", a={"pin": 2})))  # a board that shows the move
            lose(board, lambda: choose(board, "a", "Down"), newer if in_time else None)
            if in_time:
                expect(sk.holds_for(lambda: trouble(board) == "" and board.text("#say") != LOST, NEGATIVE),
                       "a board in time did not stop the words (NEGATIVE):", trouble(board))
            else:
                board.wait_text("#trouble", LOST)
                board.wait_text("#say", LOST)


@test("reply: a connection that fails at once is said after 3 seconds too, for a move, a link and a note")
def _refused_reply():
    for name in ("move", "link", "note"):
        for in_time in (True, False):
            with pk.open_board(obj_of(lineup(done="x"), focus="Start"), allow=pk.BREAKS, constants={"BEAT": 0.2}) as board:
                board.gate.set_mode("refuse")
                beats = board.ev("__net.beats()")

                def late() -> None:  # a board in time says nothing; a heartbeat is none, and for the note a board needs his text
                    if in_time:
                        board.publish(obj_of(lineup("bacd", "x", a={"pin": 2}, b={"link": None}), focus="his text"))  # shows all three
                        return
                    board.wait("__net.beats() >= {}".format(beats + 2), "two heartbeats")
                    if name == "note":
                        board.publish(obj_of(lineup(done="x"), focus="a text that is not his"))
                lose(board, sender(name, board), late)
                if in_time:
                    expect(sk.holds_for(lambda: trouble(board) == "", NEGATIVE),
                           name + ": a board in time did not stop the words (NEGATIVE):", trouble(board))
                else:
                    board.wait_text("#trouble", LOST)


BASE = {"a": {"check_link": True}, "b": {"link": "old-link"}, "c": {"pin": 3}}
SAYS_NOTE, NONE_FOUND, FIRST = "That note cannot be saved just now.", "No feature cards were found.", "first try"


def world(order: str = "abcd", done: str = "x", **changes) -> dict:
    """A board of the cards a, b, c, d in this order, with the fields of BASE, and these fields changed by card."""
    fields = {id_: dict(one) for id_, one in BASE.items()}
    for id_, one in changes.items():
        fields.setdefault(id_, {}).update(one)
    return obj_of(lineup(order, done, **fields))


def link_names(board: pk.Board) -> None:
    choose(board, "b", "Link to a card")
    wait_entries(board, FIXED + list(board.engine.offer))


# what a test of a lost reply does: (what is done before the gate goes silent, the one pick that is sent, the board that shows it)
KINDS = {
    "a move": (None, lambda board: choose(board, "a", "Down"), lambda: world("bacd", a={"pin": 2})),
    "a release": (None, lambda board: choose(board, "c", "Release pin"), lambda: world(c={"pin": None})),
    "a name": (link_names, lambda board: pick(board, "zeta card"), lambda: world(b={"link": "zeta card"})),
    "No card": (link_names, lambda board: pick(board, "No card"), lambda: world(b={"link": None})),
    "Keep": (None, lambda board: choose(board, "a", "Keep this link"), lambda: world(a={"check_link": False})),
    "What the folder says": (link_names, lambda board: pick(board, FIXED[0]), None),
}


def lost_with(board: pk.Board, kind: str, answer) -> None:
    """Sends this kind with the reply lost; `answer` (a board) comes after 1 second, none if None."""
    prep, act, _shows = KINDS[kind]
    board.engine.offer = ["zeta card", "alpha card"]
    if prep:
        prep(board)
    board.gate.set_mode("silent")
    lose(board, lambda: act(board), (lambda: board.publish(answer)) if answer is not None else None)


def said_nothing(board: pk.Board, what: str) -> None:
    expect(sk.holds_for(lambda: trouble(board) == "" and board.text("#say") != LOST, NEGATIVE), what, "(NEGATIVE):", trouble(board))


@test("reply: a board that does not show the move does not answer for it")
def _board_without_it():
    for kind in KINDS:
        with pk.open_board(world()) as board:
            lost_with(board, kind, world("dcba"))
            if kind == "What the folder says":  # any board answers it
                said_nothing(board, kind + ": a board in time did not stop the words")
                continue
            board.wait_text("#trouble", LOST)
            board.wait_text("#say", LOST)
    with pk.open_board(world()) as board:  # a link to a card that is Done now has not been answered; only a card that is gone is
        lost_with(board, "a name", world("acd", done="xb"))
        board.wait_text("#trouble", LOST)


@test("reply: a board that shows the move answers for it, also when other cards have gone")
def _board_with_it():
    cases = [(kind, KINDS[kind][2]() if KINDS[kind][2] else world("dcba")) for kind in KINDS]
    cases += [("a move", world("acd", done="xb", a={"pin": 1})), ("a move", world("bcd")), ("a move", world("bcd", done="xa")),
              ("a name", world("acd")), ("No card", world("acd"))]
    for kind, answer in cases:
        with pk.open_board(world()) as board:
            lost_with(board, kind, answer)
            said_nothing(board, "{}: a board that shows it did not stop the words ({})".format(kind, ids(board)))


@test("reply: a later board that shows the move takes the words away")
def _later_board():
    for kind in ("a move", "No card"):
        with pk.open_board(world()) as board:
            lost_with(board, kind, None)
            board.wait_text("#trouble", LOST)
            board.publish(world("dcba"))
            expect(sk.holds_for(lambda: trouble(board) == LOST, NEGATIVE), kind, ": a board without it took the words away (NEGATIVE):", trouble(board))
            board.publish(KINDS[kind][2]())
            board.wait_text("#trouble", "")


@test("reply: the words about a note stay when a move works, and the other way round")
def _words_per_kind():
    with pk.open_board(world(), allow=(pk.STATUS_400, STATUS_404)) as board:
        board.engine.raises["note"] = lambda: sk.Refused(400, "bad_request", SAYS_NOTE)
        note(board, FIRST)()
        board.wait_text("#trouble", SAYS_NOTE)
        choose(board, "a", "Down")
        wait_sent(board, "/api/pin", 1)
        board.idle()
        expect(sk.holds_for(lambda: trouble(board) == SAYS_NOTE, NEGATIVE), "a move that worked took away the words about the note (NEGATIVE):", trouble(board))
        board.engine.raises["drop"] = lambda: sk.Refused(404, "card_gone", GONE)
        choose(board, "c", "Up")
        board.wait_text("#trouble", SAYS_NOTE + " " + GONE)
        del board.engine.raises["note"]
        board.ev("document.getElementById('focus').focus(); true")
        press(board, "Enter")
        board.wait_text("#trouble", GONE)
        del board.engine.raises["drop"]
        choose(board, "d", "Up")
        board.wait_text("#trouble", "")


@test("link menu: an empty list of names is said")
def _no_names():
    with pk.open_board(world()) as board:
        board.engine.offer = []
        choose(board, "b", "Link to a card")
        sk.wait_for(lambda: NONE_FOUND in (board.text("#menu") or ""), "the sentence for a list without names, in the menu")
        board.wait_text("#say", NONE_FOUND)
        expect(entries(board) == FIXED and UNREAD not in (board.text("#menu") or ""), "the menu holds", entries(board), board.text("#menu"))


@test("reply: the late answer to an older move changes nothing")
def _older_answer():
    with pk.open_board(obj_of(lineup(done="x")), allow=(STATUS_404,)) as board:
        go, original, calls = [threading.Event(), threading.Event()], board.engine.drop, []

        def slow(id_, order) -> None:  # each call waits until the test lets it go; the first then fails
            calls.append(id_)
            me = len(calls) - 1
            go[me].wait(30)
            if me == 0:
                raise sk.Refused(404, "card_gone", GONE)
            original(id_, order)
        board.engine.drop = slow
        choose(board, "a", "Down")
        sk.wait_for(lambda: len(calls) == 1, "the first move to reach the board")
        choose(board, "d", "Move to top")
        sk.wait_for(lambda: len(calls) == 2, "the second move to reach the board")
        go[1].set()
        board.wait("(" + ANSWERS_JS + ")[1][1] === 200", "the answer to the second move to reach the page")
        go[0].set()
        board.wait("(" + ANSWERS_JS + ")[0][1] === 404", "the error answer to the first move to reach the page")
        expect(sk.holds_for(lambda: trouble(board) == "", NEGATIVE), "an old error took the place of the newer answer (NEGATIVE):", trouble(board))
        expect(ids(board) == ["d", "b", "a", "c", "x"], "the newer move's list did not stay:", ids(board))


@test("reply: an error shows the server's sentence")
def _error_sentence():
    with pk.open_board(obj_of(lineup(done="x")), allow=(STATUS_404,)) as board:
        board.engine.raises["drop"] = lambda: sk.Refused(404, "card_gone", GONE)
        choose(board, "a", "Down")
        board.wait_text("#trouble", GONE)
        board.wait_text("#say", GONE)
        see(board, ["a", "b", "c", "d", "x"], "the newest board's list to come back after the error")
        expect(sent(board, "/api/pin")[0] == {"id": "a", "order": ["b", "a", "c", "d"]}, "the move sent", sent(board, "/api/pin")[0])
        del board.engine.raises["drop"]
        choose(board, "c", "Up")
        board.wait_text("#trouble", "")
        see(board, ["a", "c", "b", "d", "x"], "his list after an answer that is fine")
        open_menu(board, "a")  # the card has gone from the newest board while the menu was open; the request goes out all the same
        board.publish(obj_of(lineup("bcd", "x")))
        board.engine.raises["drop"] = lambda: sk.Refused(404, "card_gone", GONE)
        pick(board, "Down")
        board.wait_text("#trouble", GONE)
        expect(len(sent(board, "/api/pin")) == 3 and sent(board, "/api/pin")[-1]["id"] == "a",
               "the move of a card that has gone was not sent:", sent(board, "/api/pin"))
        see(board, ["b", "c", "d", "x"], "the waiting board to be drawn after the error")


@test("link menu: a feature card that is called \"No card\" is still a card")
def _no_card_card():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        board.engine.offer = ["No card", "phone-layout"]
        for count, (nth, want) in enumerate(((0, False), (1, "No card")), 1):
            choose(board, "b", "Link to a card")
            wait_entries(board, FIXED + ["No card", "phone-layout"])
            pick(board, "No card", nth)
            expect(wait_sent(board, "/api/link", count)[-1] == {"id": "b", "card": want},
                   "entry", nth, "called No card sent", sent(board, "/api/link")[-1])


@test("link menu: names that cannot be read leave the two fixed choices")
def _unread_names():
    for how in ("silent", "error"):
        with pk.open_board(obj_of(lineup(done="x")), allow=(STATUS_500,)) as board:
            if how == "silent":
                board.gate.set_mode("silent")
            else:
                board.engine.raises["offered"] = lambda: RuntimeError("no")
            choose(board, "b", "Link to a card")
            if how == "silent":
                board.wait("__net.list().some(function (e) { return e.path === '/api/links'; })", "the names to be asked for")
                board.forward(3500)
            sk.wait_for(lambda: UNREAD in (board.text("#menu") or ""), "the sentence for names that cannot be read ({} gate)".format(how))
            expect(entries(board) == FIXED, "the entries after a", how, "answer:", entries(board))
            pick(board, "No card" if how == "silent" else "What the folder says")
            expect(wait_sent(board, "/api/link", 1) == [{"id": "b", "card": False if how == "silent" else None}],
                   "a fixed choice could not be sent:", sent(board, "/api/link"))


@test("focus note: a board with the text of a failed save ends the error")
def _note_board_ends_error():
    sentence = "That note cannot be saved just now."
    with pk.open_board(obj_of(lineup(done="x"), focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: sk.Refused(400, "bad_request", sentence)
        note(board, "first try")()
        board.wait_text("#trouble", sentence)
        board.publish(obj_of(lineup(done="x"), focus="first try"))
        board.wait_text("#trouble", "")
        board.publish(obj_of(lineup(done="x"), focus="Written elsewhere"))
        board.wait("document.getElementById('focus').value === 'Written elsewhere'", "the next board with another note to change the field")


@test("focus note: a saved note does not go back to the old one while a menu is open")
def _saved_note_stays():
    def field(board: pk.Board) -> str:
        return board.ev("document.getElementById('focus').value")

    for how in ("menu", "handle"):
        with pk.open_board(obj_of(lineup(done="x"), focus="Old note")) as board:
            board.tab.type_into("#focus", "New note")
            if how == "menu":
                open_menu(board, "b")  # the click takes the focus from the field, so the note is saved
            else:
                press(board, "Enter")  # a handle does not take the focus (it cancels the pointerdown), so the field is left by Enter
                hand = Hand(board, "mouse")
                x, y = hand.grab("b")
                hand.move_to(x + 20, y + 4)
            sk.wait_for(lambda: board.posts() == [{"text": "New note"}], how + ": the note to be saved (" + str(board.posts()) + ")")
            board.idle()  # the answer, which is fine, has reached the page
            expect(field(board) == "New note", how + ": the field says", field(board), "once the save has been answered")
            board.publish(obj_of(lineup("dcba", "x"), focus="New note"))
            board.forward(2000)
            expect(ids(board) == ["a", "b", "c", "d", "x"], how + ": the board was drawn while it is held back:", ids(board))
            expect(sk.holds_for(lambda: field(board) == "New note", NEGATIVE),
                   how + ": the field went back to", field(board), "while the board waits (NEGATIVE)")
            press(board, "Escape")
            see(board, list("dcba") + ["x"], how + ": the board that waited, drawn after Escape")
            expect(sk.holds_for(lambda: field(board) == "New note", NEGATIVE),
                   how + ": after Escape the field says", field(board), "(NEGATIVE)")
            if how == "handle":
                hand.up()
            expect(board.posts() == [{"text": "New note"}], how + ": the notes sent were", board.posts())


@test("focus note: a save that failed is not sent again by hiding the page")
def _failed_save_not_resent():
    with pk.open_board(obj_of(lineup(done="x"), focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: sk.Refused(400, "bad_request", SAYS_NOTE)
        note(board, FIRST)()
        board.wait_text("#trouble", SAYS_NOTE)
        board.publish(obj_of(lineup(done="x"), focus="Written elsewhere"))
        board.hide()
        board.hide(False)
        board.wait("__net.boards() >= 3", "the page to be given a board after it was shown again")
        expect(sk.holds_for(lambda: len(board.posts()) == 1 and board.ev("document.getElementById('focus').value") == FIRST
                            and trouble(board) == SAYS_NOTE, NEGATIVE),
               "hiding the page sent the failed note again, or took the text or the words away (NEGATIVE):", board.posts(), trouble(board))
        del board.engine.raises["note"]
        board.ev("(function () { var f = document.getElementById('focus'); f.focus(); f.setSelectionRange(f.value.length, f.value.length); })()")
        board.tab.send("Input.insertText", {"text": "!"})
        board.hide()
        sk.wait_for(lambda: len(board.posts()) == 2, "a letter and then hiding to send the note once (sent: {})".format(board.posts()))
        sk.wait_for(lambda: len(board.engine.named("note")) >= 2, "the engine to be given the note after the new letter")
        expect(board.engine.named("note")[1:] == [(FIRST + "!",)], "the note sent after the new letter:", board.engine.named("note"))


def leave_window(board: pk.Board) -> None:
    """Another tab comes to the front and goes again: the field gets a `blur` and stays the active element, the page is not hidden."""
    board.ev("(function () { var f = document.getElementById('focus'); f.focus(); window.__left = 0;"
             " f.addEventListener('blur', function () { if (document.activeElement === f) window.__left += 1; }, {once: true}); })()")
    other = board.tab.send("Target.createTarget", {"url": "about:blank"})["targetId"]
    board.wait("window.__left === 1", "the field to be told that the window was left")
    board.tab.send("Target.closeTarget", {"targetId": other})
    board.tab.send("Page.bringToFront", {})
    board.wait("document.hasFocus()", "the window to have the focus again")


@test("focus note: a save that failed is not sent again by leaving the window, but by leaving the field")
def _failed_save_other_window():
    with pk.open_board(obj_of(lineup(done="x"), focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: sk.Refused(400, "bad_request", SAYS_NOTE)
        board.tab.type_into("#focus", FIRST)
        leave_window(board)
        board.wait_text("#trouble", SAYS_NOTE)
        expect(len(board.posts()) == 1, "leaving the window with a new note did not send it once:", board.posts())
        board.publish(obj_of(lineup(done="x"), focus="Written elsewhere"))
        leave_window(board)
        expect(sk.holds_for(lambda: len(board.posts()) == 1 and board.ev("document.getElementById('focus').value") == FIRST
                            and trouble(board) == SAYS_NOTE, NEGATIVE),
               "leaving the window sent the failed note again, or took the text or the words away (NEGATIVE):", board.posts(), trouble(board))
        del board.engine.raises["note"]
        press(board, "Tab")
        sk.wait_for(lambda: board.engine.named("note")[1:] == [(FIRST,)], "leaving the field to send the note once")
        board.wait_text("#trouble", "")


@test("focus note: words about a note are said to a screen reader too")
def _note_words_said():
    with pk.open_board(obj_of(lineup(done="x"), focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: sk.Refused(400, "bad_request", SAYS_NOTE)
        note(board, FIRST)()
        board.wait_text("#say", SAYS_NOTE)
    with pk.open_board(obj_of(lineup(done="x"), focus="Start")) as board:
        board.gate.set_mode("silent")
        lose(board, note(board, FIRST))
        board.wait_text("#trouble", LOST)
        board.wait_text("#say", LOST)


@test("menu: a page that gets hidden closes it, and the newest board is there")
def _hidden_closes_menu():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        open_menu(board, "b")
        board.publish(obj_of(lineup("dcba", "x")))
        expect(ids(board) == ["a", "b", "c", "d", "x"], "a board was drawn while the menu was open:", ids(board))
        board.hide()
        sk.wait_for(lambda: not menu_shown(board), "the menu to be closed when the page is hidden")
        expect(attr(board, "b", "menu", "aria-expanded") == "false", "aria-expanded is", attr(board, "b", "menu", "aria-expanded"),
               "after the page was hidden")
        see(board, list("dcba") + ["x"], "the board that waited, drawn when the page was hidden")
        board.hide(False)
        expect(not menu_shown(board) and ids(board) == list("dcba") + ["x"], "the page shown again:", menu_shown(board), ids(board))
        nothing_sent(board, "hiding the page sent something")


@test("menu: after a press outside that makes no click, the next key press counts")
def _press_without_click():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        open_menu(board, "b")
        mouse = Hand(board, "mouse")
        spot = middle(board, "a", "name")  # card a stands above the card whose menu is open
        expect(board.ev("!document.getElementById('menu').contains(document.elementFromPoint({}, {}))".format(*spot)),
               "the test's own spot is inside the menu")
        mouse.down(*spot, button="right")
        mouse.up()
        sk.wait_for(lambda: not menu_shown(board), "a press of the right button outside to close the menu")
        nothing_sent(board, "a press outside sent something")
        board.ev("document.querySelector({}).focus(); true".format(json.dumps(sel("c", "menu"))))
        press(board, "Enter")
        sk.wait_for(lambda: menu_shown(board), "the first Enter on a focused menu button to open its menu (the press outside left the page "
                    "waiting for a click that never came)")
        expect(board.ev("document.getElementById('menu').getAttribute('aria-label')") == "charlie"
               and attr(board, "c", "menu", "aria-expanded") == "true", "the menu is not the one of card c")


if __name__ == "__main__":
    try:
        code = kit.main("page_menu")
    finally:
        pk.close_chrome()
    sys.exit(code)
