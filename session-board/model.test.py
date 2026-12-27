#!/usr/bin/env python3
"""Tests for session-board/model.py, what the board knows about the cards on the page, without files, commands or a
clock: how a read of the session list, of a folder, of a feature card and of GitHub changes it, what it shows, and what
a drop, a link choice and a note make of the state.
Run: /usr/bin/python3 -I session-board/model.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contracts 1 to 3, the state.json paragraph of Contract 5, the checks of Contract 6.
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Part 4E. The scenarios are in model_scenarios.test.py.

Each test is named as in the plan's table; the extras say what the table has no row for. TEST_ONLY=<part of a name>
runs only those; such a run never writes a receipt. A missing model.py turns the whole suite red, never a quiet pass.
Cards are found by name: their IDs are random.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import copy
import json
import os
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path. Both are appended, never put in front: hooks/dashboard
# holds a server.py of its own, and hooks/lib must not shadow the stdlib.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import links  # noqa: E402
import stage  # noqa: E402
import store  # noqa: E402
import model  # noqa: E402

expect = kit.expect
test = kit.test

TOP = "/tmp/home/code/watched-repo"
NOW = 1000000
DAY = 86400
CONFIG = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo", (TOP,), False)
SKIP = object()  # `said` without a feature card read
NO_ANSWER = links.Folder(False, None, None, links.Named())
RECORD_KEYS = {"name", "job", "pid", "started", "sessions", "folder_said", "link", "named", "pin", "gone"}


# ------------------------------------------------------------------ builders

def entry(n, name, cwd=None, status="idle", waiting_for=None, job=None, session=None, pid=None, started=None):
    return links.Entry(pid or 100 + n, started or 5000 + n, session or "sess-%d" % n, cwd or "%s/w%d" % (TOP, n),
                       name, status, waiting_for, job)


def folder(branch, card=None, by="branch", phase=None):
    return links.Folder(True, TOP, branch, links.Named(card, by if card else None, phase))


def fcard(phase, branch, left=0, ticked=3):
    return stage.Card(phase, branch, "Phone layout", left, ticked)


def pull(branch, state="open", draft=False, created=10, finished=None):
    return stage.Pull(branch, state, draft, created, finished)


def pulls(open_=(), finished=(), full=False):
    return stage.Pulls(tuple(open_), tuple(finished), full)


def merged(branch, finished, created=10):
    return pull(branch, "merged", False, created, finished)


def record(item, pin=None, gone=None, **more):
    got = {"name": item.name, "job": item.job, "pid": item.pid, "started": item.started, "sessions": [item.session],
           "folder_said": None, "link": None, "named": None, "pin": pin, "gone": gone}
    got.update(more)
    return got


def state_of(cards, order=()):
    state = store.fresh()
    state["cards"] = cards
    state["ranking"]["order"] = list(order)
    return state


def read(board, entries, now, files=None, judges=None):
    return board.see_sessions(list(entries), 0, files or {}, judges or {}, now)


def start(entries, now=NOW, files=None, state=None):
    board = model.Board(CONFIG, store.fresh() if state is None else state)
    read(board, entries, now, files)
    return board


def row(board, name):
    found = [c for c in board.shown() if c.name == name]
    expect(len(found) == 1, "not exactly one card named", name, [c.name for c in board.shown()])
    return found[0]


def ident(board, name):
    return row(board, name).id


def listed(board):
    return [c.name for c in board.shown()]


def pins(board):
    return {c.name: c.pin for c in board.shown()}


def said(board, name, fold, card=SKIP):
    """What the engine does for one card: its folder, then the copy of the feature card that answers."""
    key = ident(board, name)
    board.see_folder(key, fold)
    if card is not SKIP:
        board.see_card(key, card)


def apply_drop(board, name, order):
    board.state = board.drop(ident(board, name), [ident(board, n) for n in order])


def apply_choose(board, name, card):
    board.state = board.choose(ident(board, name), card)


def rank(board, names):
    state = copy.deepcopy(board.state)
    state["ranking"]["order"] = [ident(board, n) for n in names]
    board.state = state


def rec(board, name):
    return board.state["cards"][ident(board, name)]


def refused(call, status, code):
    try:
        call()
    except model.Refused as why:
        expect((why.status, why.code) == (status, code), "refused with", (why.status, why.code), "not", (status, code))
        return why
    raise kit.Fail("not refused: expected {} {}".format(status, code))


def pinned_and_linked():
    entries = [entry(1, "phone layout"), entry(2, "old notes")]
    board = start(entries)
    said(board, "phone layout", folder("feat/pl", "phone-layout", phase="review"), fcard("review", "feat/pl", 0, 3))
    apply_drop(board, "phone layout", ["old notes", "phone layout"])
    return board, entries


# ------------------------------------------------------------------ the plan's table

@test("card: gone for 15 minutes the pin comes back, for longer only the link, after 30 days neither")
def _pin_comes_back():
    away = NOW + 100
    for delay, pin, link, same in ((900, 2, "phone-layout", True), (901, None, "phone-layout", True),
                                   (30 * DAY, None, "phone-layout", True), (30 * DAY + 1, None, None, False)):
        board, entries = pinned_and_linked()
        key = ident(board, "phone layout")
        read(board, entries[1:], away)
        read(board, entries, away + delay)
        card = row(board, "phone layout")
        expect((card.pin, card.link, card.id == key) == (pin, link, same), delay, card)
        expect((key in board.state["cards"]) is same, "the record of a card deleted after 30 days", delay)
        expect(key in board.state["ranking"]["order"], "the ranking is left alone", delay)


@test("card: a returned pin whose number is taken gets the next free one")
def _returned_pin_taken():
    entries = [entry(1, "old notes"), entry(2, "phone layout"), entry(3, "search filters")]
    board = start(entries)
    apply_drop(board, "phone layout", ["old notes", "phone layout", "search filters"])
    read(board, [entries[0], entries[2]], NOW + 10)
    apply_drop(board, "search filters", ["old notes", "search filters"])
    read(board, entries, NOW + 100)
    expect(pins(board) == {"old notes": None, "phone layout": 3, "search filters": 2}, pins(board))
    expect(rec(board, "phone layout")["pin"] == 3, "in the record too")


@test("card: two saved cards with the same number get different ones after a restart")
def _same_number_after_restart():
    a, b, c, g = entry(1, "a"), entry(2, "b"), entry(3, "c"), entry(4, "g")
    cases = (
        ("both stayed", {"aaaaaa": (a, 2, None), "bbbbbb": (b, 2, None)}, {"a": 2, "b": 3}),
        ("by ID, not by the list's order", {"bbbbbb": (b, 2, None), "aaaaaa": (a, 2, None)}, {"a": 2, "b": 3}),
        ("one returned, one stayed: the one that stayed keeps it", {"aaaaaa": (a, 2, NOW - 100), "bbbbbb": (b, 2, None)},
         {"a": 3, "b": 2}),
        ("both returned", {"aaaaaa": (a, 2, NOW - 100), "bbbbbb": (b, 2, NOW - 100)}, {"a": 2, "b": 3}),
        ("the next free number counts every card on the page",
         {"aaaaaa": (a, 2, None), "bbbbbb": (b, 3, None), "cccccc": (c, 2, NOW - 100)}, {"a": 2, "b": 3, "c": 4}),
        ("a number that nobody contests stays", {"aaaaaa": (a, 5, None), "bbbbbb": (b, 2, None)}, {"a": 5, "b": 2}),
        ("a number that a card after it holds is not taken",
         {"aaaaaa": (a, 2, None), "bbbbbb": (b, 2, NOW - 100), "cccccc": (c, 3, NOW - 100)}, {"a": 2, "b": 4, "c": 3}),
        ("those that came back are placed by number, then ID",
         {"111111": (a, 2, None), "222222": (b, 3, None), "aaaaaa": (c, 3, NOW - 100), "bbbbbb": (g, 2, NOW - 100)},
         {"a": 2, "b": 3, "c": 5, "g": 4}),
        ("a card that is away reserves nothing", {"aaaaaa": (a, 2, None), "bbbbbb": (b, 2, NOW - 100),
                                                 "gggggg": (g, 3, NOW - 100)}, {"a": 2, "b": 3}),
    )
    for title, saved, want in cases:
        cards = {key: record(item, pin, gone) for key, (item, pin, gone) in saved.items()}
        board = model.Board(CONFIG, state_of(cards))
        read(board, [item for key, (item, pin, gone) in saved.items() if item.name in want], NOW)
        expect({c.name: c.pin for c in board.shown()} == want, title, pins(board))


@test("card: /clear, a rename and a restart of the board keep folder_said, link and named")
def _clear_rename_restart():
    item = entry(1, "phone layout")
    board = start([item])
    said(board, "phone layout", folder("feat/pl", "phone-layout", phase="review"), fcard("review", "feat/pl", 0, 3))
    apply_choose(board, "phone layout", "search-filters")
    key = ident(board, "phone layout")
    keeps = ("phone-layout", {"card": "search-filters", "over": None}, "phone layout")

    def triple(b):
        got = b.state["cards"][key]
        return got["folder_said"], got["link"], got["named"]
    expect(triple(board) == keeps, triple(board))
    cleared = item._replace(session="sess-cleared")
    read(board, [cleared], NOW + 60)
    expect(ident(board, "phone layout") == key and triple(board) == keeps, "/clear", triple(board))
    renamed = cleared._replace(name="phone layout 2")
    read(board, [renamed], NOW + 120)
    expect(ident(board, "phone layout 2") == key and triple(board) == keeps, "a rename", triple(board))
    again = model.Board(CONFIG, json.loads(json.dumps(board.state)))
    read(again, [renamed], NOW + 300)
    expect(ident(again, "phone layout 2") == key and triple(again) == keeps, "a restart", triple(again))


@test("time: the first read is no change, a later one is, and a card that appears later counts from then")
def _time():
    def since(board, name):
        return row(board, name).since, row(board, name).since_kind
    board = start([entry(1, "phone layout", status="busy")])
    expect(since(board, "phone layout") == (None, "none"), "the first read")
    read(board, [entry(1, "phone layout", status="idle")], NOW + 60)
    expect(since(board, "phone layout") == (NOW + 60, "at_least"), "a later read finds a change")
    read(board, [entry(1, "phone layout", status="idle"), entry(2, "old notes")], NOW + 120)
    expect(since(board, "phone layout") == (NOW + 60, "at_least"), "a card that did not change keeps its time")
    expect(since(board, "old notes") == (NOW + 120, "at_least"), "a card that appears later counts from then")


def _second_request(variant):
    board = start([entry(1, "search filters")])
    card = fcard("review", "feat/sf", 0, 3)
    if variant == "remembered":
        said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), card)
        board.see_folder(ident(board, "search filters"), folder("feat/next"))
    elif variant == "change":
        said(board, "search filters", folder("feat/next", "search-filters", by="change", phase="review"), card)
    else:
        said(board, "search filters", folder("feat/next"))
        apply_choose(board, "search filters", "search-filters")
        board.see_card(ident(board, "search filters"), card)
    return board


@test("pull request: a second one with a remembered link, with a card named by a change, and with a picked one on another feature's branch")
def _second_pull_request():
    first = merged("feat/sf", 200)
    for variant in ("remembered", "change", "picked"):
        board = _second_request(variant)
        board.see_pulls(pulls(finished=(first,)))
        card = row(board, "search filters")
        expect((card.stage, card.pr) == ("done", "merged"), variant, card)
        board.see_pulls(pulls(open_=(pull("feat/next", draft=True),), finished=(first,)))
        expect(row(board, "search filters").pr == "merged", "a draft there does not count", variant)
        board.see_pulls(pulls(open_=(pull("feat/next"),), finished=(first,)))
        card = row(board, "search filters")
        expect((card.stage, card.pr) == ("pr_open", "open"), "without a tag of the first", variant, card)
        board.see_pulls(pulls(finished=(first, merged("feat/next", 400, created=20))))
        card = row(board, "search filters")
        expect((card.stage, card.pr) == ("done", "merged"), "the first one is back", variant, card)


@test("pull request: two sessions in one folder both show it, and it counts once")
def _two_sessions_one_folder():
    same = TOP + "/same"
    board = start([entry(1, "phone layout", cwd=same), entry(2, "old notes", cwd=same)])
    said(board, "phone layout", folder("feat/a"))
    said(board, "old notes", folder("feat/a"))
    expect(board.merge() is None and [c.pr for c in board.shown()] == ["unknown"] * 2, "before GitHub's first answer")
    board.see_pulls(pulls(open_=(pull("feat/a"),)))
    expect([c.pr for c in board.shown()] == ["open", "open"], [c.pr for c in board.shown()])
    expect(board.merge() == {"count": 1, "no_card": 0, "at_least": False}, board.merge())


@test("pull request: a picked card that names no branch shows the one of the folder's branch")
def _picked_without_branch():
    board = start([entry(1, "phone layout")])
    said(board, "phone layout", folder("feat/old"))
    apply_choose(board, "phone layout", "new-idea")
    board.see_card(ident(board, "phone layout"), fcard("planning", None, 0, 0))
    board.see_pulls(pulls(finished=(merged("feat/old", 200),)))
    card = row(board, "phone layout")
    expect((card.stage, card.pr, card.link) == ("planning", "merged", "new-idea"), card)
    board.see_card(card.id, None)
    expect((row(board, "phone layout").stage, row(board, "phone layout").steps) == ("merged", "unknown"), "his pick, no copy")


@test("link: a remembered card that names no branch uses the folder's; without a copy left the link stays")
def _remembered_without_branch():
    board = start([entry(1, "phone layout")])
    key = ident(board, "phone layout")
    said(board, "phone layout", folder("feat/old", "phone-layout", phase="implementation"),
         fcard("implementation", None, 2, 1))
    board.see_folder(key, folder("feat/b"))
    board.see_pulls(pulls(finished=(merged("feat/b", 200),)))
    card = row(board, "phone layout")
    expect((card.stage, card.pr, card.link) == ("building", "merged", "phone-layout"), "the folder's branch", card)
    board.see_card(key, None)
    card = row(board, "phone layout")
    expect((card.stage, card.steps, card.link) == ("merged", "unknown", "phone-layout"), "no copy left", card)
    board.see_pulls(pulls())
    card = row(board, "phone layout")
    expect((card.stage, card.steps, card.link) == ("no_card", None, "phone-layout"), "Stage unknown", card)


@test("keep: it answers what the board knows now")
def _keep_knows_now():
    board = start([entry(1, "phone layout")])
    apply_choose(board, "phone layout", "phone-layout")
    key = ident(board, "phone layout")
    before = copy.deepcopy(board.state)
    board.see_folder(key, folder("feat/x", "new-idea", by="change", phase="planning"))  # after the menu was opened
    got = board.choose(key, True)["cards"][key]
    expect((got["link"], got["named"]) == ({"card": "phone-layout", "over": "new-idea"}, "phone layout"), got)
    expect(board.state["cards"][key]["link"] == before["cards"][key]["link"], "the board itself is as it was")


@test("reset notice: what ends it and what does not")
def _reset_notice():
    notice = NOW - 5
    board = start([entry(1, "phone layout"), entry(2, "old notes")], state=store.fresh(notice))
    key, other = ident(board, "phone layout"), ident(board, "old notes")
    expect(board.state["reset_at"] == notice, "a read leaves the notice")
    board.see_folder(key, folder("feat/x"))
    board.see_card(key, fcard("review", "feat/x"))
    board.see_pulls(pulls())
    expect(board.state["reset_at"] == notice, "a read of a folder, a card and GitHub leaves it too")
    ends = {"a drop": board.drop(key, [other, key]), "a name": board.choose(key, "phone-layout"),
            "False": board.choose(key, False), "None": board.choose(key, None), "a note": board.note("Friday")}
    for what, got in ends.items():
        expect(got["reset_at"] is None, what, "ends it")
    expect(ends["a note"]["focus"] == "Friday" and board.state["focus"] == "", "the note is saved in the new state only")
    stays = {"True": board.choose(key, True), "a released pin": board.drop(key, None)}
    for what, got in stays.items():
        expect(got["reset_at"] == notice, what, "does not end it")
    expect(board.state["reset_at"] == notice, "the board itself is as it was")


def _three():
    board = start([entry(1, "A"), entry(2, "B"), entry(3, "C")])
    rank(board, ["A", "B", "C"])
    return board


@test("drop: over a newer order both told lists are emptied, else they stay")
def _newer_empties_the_lists():
    for names, dropped, newer in ((["C", "B", "A"], "A", True), (["C", "A", "B"], "C", False)):
        board = _three()
        state = copy.deepcopy(board.state)
        key = ident(board, "A")
        state["ranking"].update({"given": {"focus": "1d07", key: "9f2c"}, "open": [key], "last": "ok", "at": 5, "calls": 4})
        board.state = state
        got = board.drop(ident(board, dropped), [ident(board, n) for n in names])
        told = (got["ranking"]["given"], got["ranking"]["open"])
        expect((told == ({}, [])) is newer, "newer" if newer else "not newer", told)
        expect(got["ranking"]["order"] == [ident(board, n) for n in names], "his list becomes the order")
        expect([got["ranking"][k] for k in ("last", "at", "calls")] == ["ok", 5, 4], "the rest is left")


@test("drop: an order that repeats an ID or lacks the dropped card, and a Done card, are 400; an ID that is not there is skipped; a card that has gone is 404")
def _drop_refusals():
    entries = [entry(1, "A"), entry(2, "B"), entry(3, "old notes")]
    board = start(entries)
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/on", 100),)))
    a, b, done = ident(board, "A"), ident(board, "B"), ident(board, "old notes")
    before = copy.deepcopy(board.state)
    refused(lambda: board.drop(a, [a, b, b]), 400, "bad_request")
    refused(lambda: board.drop(a, [b, done]), 400, "bad_request")
    refused(lambda: board.drop(done, [a, b, done]), 400, "bad_request")
    got = board.drop(a, ["zzzzzz", b, a])
    expect(got["ranking"]["order"] == [b, a], "an ID that is not there is skipped", got["ranking"]["order"])
    expect(got["cards"][a]["pin"] == 3 and got["cards"][b]["pin"] is None, "pins", [r["pin"] for r in got["cards"].values()])
    read(board, entries[1:], NOW + 60)
    refused(lambda: board.drop(a, [a, b]), 404, "card_gone")
    refused(lambda: board.drop("zzzzzz", ["zzzzzz", b]), 404, "card_gone")
    expect(board.state["cards"][b] == before["cards"][b], "a refused call changes nothing")


@test("done: a card that turns Done loses its pin for good")
def _done_loses_the_pin():
    entries = [entry(1, "X"), entry(2, "A")]
    board = start(entries)
    said(board, "X", folder("feat/x", "x-card", phase="review"), fcard("review", "feat/x", 1, 3))
    board.see_pulls(pulls(finished=(merged("feat/x", 200),)))
    apply_drop(board, "X", ["X", "A"])
    expect(row(board, "X").pin == 1, row(board, "X"))
    board.see_card(ident(board, "X"), fcard("review", "feat/x", 0, 4))
    expect((row(board, "X").stage, row(board, "X").pin) == ("done", None), row(board, "X"))
    expect(rec(board, "X")["pin"] is None, "in the record too")
    board.see_card(ident(board, "X"), fcard("review", "feat/x", 1, 4))
    expect((row(board, "X").stage, row(board, "X").pin) == ("merged", None), "a new step: merged, no pin", row(board, "X"))


# ------------------------------------------------------------------ extra tests

@test("state: one put there from outside is the one the board works with")
def _state_from_outside():
    board = start([entry(1, "A"), entry(2, "B")])
    outside = copy.deepcopy(board.state)
    outside["cards"][ident(board, "B")]["pin"] = 1
    outside["cards"][ident(board, "A")]["link"] = {"card": "phone-layout", "over": None}
    outside["focus"] = "Friday"
    board.state = outside
    expect((row(board, "B").pin, row(board, "A").link, listed(board)) == (1, "phone-layout", ["B", "A"]), board.shown())
    read(board, [entry(1, "A"), entry(2, "B"), entry(3, "C")], NOW + 60)
    expect((row(board, "B").pin, row(board, "A").link, board.state["focus"]) == (1, "phone-layout", "Friday"),
           "a read keeps what was put there", board.shown())
    expect(listed(board) == ["B", "A", "C"], listed(board))


@test("state: what the see_ calls make is one that store accepts")
def _store_accepts():
    entries = [entry(1, "A", job="job-1"), entry(2, "B"), entry(3, "C")]
    board = start(entries, state=store.fresh(NOW - 5))
    states = [board.state]
    said(board, "A", folder("feat/a", "card-a", phase="review"), fcard("review", "feat/a", 1, 3))
    apply_drop(board, "B", ["A", "B", "C"])
    states.append(board.state)
    apply_choose(board, "C", False)
    states += [board.state, board.note("Friday")]
    read(board, entries[:2], NOW + 60)
    states.append(board.state)
    read(board, entries, NOW + 120)
    states += [board.state, board.drop(ident(board, "B"), None)]
    where = tempfile.mkdtemp(prefix="board-model-")
    try:
        for state in states:
            store.save_state(where, state)
            loaded = store.load_state(where, NOW)
            expect(loaded == state, "read back as it was saved, not set aside", loaded, state)
    finally:
        shutil.rmtree(where, ignore_errors=True)


@test("state: nothing that was given or handed out is changed")
def _nothing_is_changed():
    given = store.fresh()
    mine = copy.deepcopy(given)
    board = model.Board(CONFIG, given)
    entries = [entry(1, "A"), entry(2, "B")]
    files, judges = {"sess-1": links.FileFacts(NOW - 5, True)}, {"sess-2": NOW - 90}
    files_before, judges_before = copy.deepcopy(files), copy.deepcopy(judges)
    board.see_sessions(entries, 0, files, judges, NOW)
    handed = board.state
    handed_before = copy.deepcopy(handed)
    expect(given == mine and handed is not given, "the state that was given")
    for call in (lambda: board.see_folder(ident(board, "A"), folder("feat/a", "card-a", phase="review")),
                 lambda: board.see_card(ident(board, "A"), fcard("review", "feat/a")),
                 lambda: board.see_pulls(pulls(open_=(pull("feat/a"),))),
                 lambda: read(board, [entries[0]._replace(session="sess-new"), entries[1]], NOW + 60),
                 lambda: read(board, entries[:1], NOW + 120)):
        call()
        expect(board.state is not handed, "a new state is put in place")
        expect(handed == handed_before, "the state that was handed out", handed)
        expect(given == mine, "the state that was given")
        handed, handed_before = board.state, copy.deepcopy(board.state)
    order = [ident(board, "A")]
    order_before = list(order)
    for out in (board.drop(ident(board, "A"), order), board.choose(ident(board, "A"), "card-x"), board.note("x")):
        expect(out is not board.state and out["cards"] is not board.state["cards"], "a new state comes back")
        out["cards"][ident(board, "A")]["sessions"].append("changed")
        out["ranking"]["order"].append("changed")
    expect(board.state == handed_before, "drop, choose and note leave the board as it was")
    expect(order == order_before and files == files_before and judges == judges_before, "what was passed in")


@test("seen: new, changed and moved in all their cases")
def _seen():
    one, two = entry(1, "A", status="busy"), entry(2, "B")
    board = model.Board(CONFIG, store.fresh())
    got = read(board, [one, two], NOW)
    expect((got.new, got.changed, got.moved) == ({ident(board, "A"), ident(board, "B")}, set(), set()), "all new", got)
    got = read(board, [one, two], NOW + 10)
    expect((got.new, got.changed, got.moved) == (set(), set(), set()), "nothing changed", got)
    shell = {one.session: links.FileFacts(None, True)}
    for title, change, files, field in (
            ("status", {"status": "idle"}, None, "changed"), ("waiting_for", {"waiting_for": "input needed"}, None, "changed"),
            ("shell", {}, shell, "changed"), ("cwd", {"cwd": TOP + "/elsewhere"}, None, "moved")):
        board = model.Board(CONFIG, store.fresh())
        read(board, [one, two], NOW)
        got = read(board, [one._replace(**change), two], NOW + 10, files=files)
        mine = {"new": got.new, "changed": got.changed, "moved": got.moved}
        expect(mine.pop(field) == {ident(board, "A")} and not any(mine.values()), title, got)
    board = model.Board(CONFIG, store.fresh())
    read(board, [one, two], NOW)
    got = read(board, [one._replace(session="sess-new", name="A2"), two, entry(3, "C")], NOW + 10)
    expect((got.new, got.changed, got.moved) == ({ident(board, "C")}, set(), set()),
           "a new card only; a session ID or a name alone is in none", got)
    read(board, [two], NOW + 20)
    got = read(board, [one._replace(session="sess-new", name="A2"), two], NOW + 30)
    expect(got.new == {ident(board, "A2")}, "a card that came back is new", got)
    expect((row(board, "A2").since, row(board, "A2").since_kind) == (NOW + 30, "at_least"), row(board, "A2"))


@test("link: a card read for the old link no longer counts, until the next one")
def _card_read_for_the_old_link():
    board = start([entry(1, "phone layout")])
    key = ident(board, "phone layout")
    said(board, "phone layout", folder("feat/a", "card-a", phase="review"), fcard("review", "feat/a", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/a", 200), merged("feat/b", 300))))
    expect(row(board, "phone layout").stage == "done", row(board, "phone layout"))
    apply_choose(board, "phone layout", True)
    expect(row(board, "phone layout").stage == "done", "keeping the link does not unread it")
    expect(board.see_folder(key, folder("feat/b", "card-b", phase="review")) is True)
    card = row(board, "phone layout")
    expect((card.stage, card.steps, card.link) == ("merged", "unknown", "card-b"), "by the folder", card)
    board.see_card(key, fcard("review", "feat/b", 1, 3))
    expect((row(board, "phone layout").stage, row(board, "phone layout").steps) == ("merged", "left"), "read again")
    apply_choose(board, "phone layout", "card-c")
    card = row(board, "phone layout")
    expect((card.stage, card.steps, card.link) == ("merged", "unknown", "card-c"), "by his choice", card)
    board.see_pulls(pulls())
    expect(row(board, "phone layout").stage == "no_card", "Stage unknown, not a guess", row(board, "phone layout"))
    apply_choose(board, "phone layout", "card-d")
    expect(board.see_folder(key, folder("feat/d", "card-d", phase="review")) is False, "the same link, though folder_said is new")


@test("folder: an answer gives its branch to the other card in the same folder, not its named")
def _same_folder():
    same = TOP + "/same"
    board = start([entry(1, "A", cwd=same), entry(2, "B", cwd=same), entry(3, "C")])
    board.see_pulls(pulls(open_=(pull("feat/a"),)))
    said(board, "A", folder("feat/a", "card-a", phase="review"))
    expect([row(board, n).pr for n in "ABC"] == ["open", "open", None], [row(board, n).pr for n in "ABC"])
    expect([row(board, n).link for n in "ABC"] == ["card-a", None, None], "its named only for itself", board.shown())
    apply_choose(board, "B", "card-x")
    said(board, "A", folder("feat/a", "np", by="change", phase="planning"))
    expect(row(board, "B").check_link is False, "the planning card is not B's named", row(board, "B"))
    expect(board.see_folder(ident(board, "B"), folder("feat/c", "card-c", phase="review")) is True)
    expect([row(board, n).pr for n in "ABC"] == [None, None, None], "the other one moves with it")


@test("folder: one that does not answer keeps the record and the last branch that this folder gave")
def _folder_silent():
    board = start([entry(1, "A"), entry(2, "B")])
    key = ident(board, "A")
    board.see_pulls(pulls(finished=(merged("feat/a", 200),)))
    said(board, "A", folder("feat/a", "card-a", phase="review"), fcard("review", None, 0, 3))
    read(board, [entry(1, "A2"), entry(2, "B")], NOW + 10)
    expect(row(board, "A2").check_link is False, "the folder still names the card")
    before = copy.deepcopy(board.state)
    expect(board.see_folder(key, NO_ANSWER) is False)
    expect(board.state == before, "the record stays")
    card = row(board, "A2")
    expect((card.pr, card.link, card.check_link) == ("merged", "card-a", True), "the last branch; it names nothing now", card)
    expect(board.see_folder(ident(board, "B"), NO_ANSWER) is False)
    expect((row(board, "B").pr, row(board, "B").link) == (None, None), "a folder that never answered has none", row(board, "B"))


@test("folder: an answer with no branch forgets the one from before")
def _detached_answer():
    board = start([entry(1, "A")])
    board.see_pulls(pulls(open_=(pull("feat/a"),)))
    said(board, "A", folder("feat/a"))
    expect(row(board, "A").pr == "open")
    said(board, "A", folder(None))
    expect(row(board, "A").pr is None, "detached: no branch, and none from before", row(board, "A"))
    board.see_folder(ident(board, "A"), NO_ANSWER)
    expect(row(board, "A").pr is None, "silent after a detached answer: still none", row(board, "A"))


@test("folder: a card that moved keeps its branch and named until its new folder has been asked")
def _moved_card():
    board = start([entry(1, "A")])
    key = ident(board, "A")
    board.see_pulls(pulls(finished=(merged("feat/a", 200),)))
    said(board, "A", folder("feat/a"))
    apply_choose(board, "A", "card-x")
    board.see_folder(key, folder("feat/a", "new-idea", by="change", phase="planning"))
    expect((row(board, "A").pr, row(board, "A").check_link) == ("merged", True), row(board, "A"))
    got = read(board, [entry(1, "A", cwd=TOP + "/elsewhere")], NOW + 60)
    expect(got.moved == {key}, got)
    expect((row(board, "A").pr, row(board, "A").check_link) == ("merged", True), "nothing flickers in between", row(board, "A"))
    board.see_folder(key, NO_ANSWER)
    expect((row(board, "A").pr, row(board, "A").check_link) == (None, False), "the new folder never gave a branch", row(board, "A"))


@test("card: a job's ID that the entry lacks is kept, and an entry with the job finds the card")
def _job_id():
    board = start([entry(1, "A", job="job-1")])
    key = ident(board, "A")
    read(board, [entry(1, "A")], NOW + 10)
    expect(rec(board, "A")["job"] == "job-1", "an entry without a job leaves it", rec(board, "A"))
    read(board, [entry(1, "A", job="job-2")], NOW + 20)
    expect(rec(board, "A")["job"] == "job-2", "an entry with one takes it", rec(board, "A"))
    read(board, [entry(1, "A", job="job-2", pid=777, started=9999, session="sess-x")], NOW + 30)
    expect(ident(board, "A") == key, "the job's ID finds the card")


@test("card: a new card's ID is not one that a record holds, also one that is away")
def _new_id():
    saved = {"aaaaaa": record(entry(1, "A"), gone=NOW - 100)}
    board = model.Board(CONFIG, state_of(saved))
    draws = iter(["aaaaaa", "bbbbbb"])
    before = store._draw_id
    store._draw_id = lambda: next(draws)
    try:
        read(board, [entry(2, "B")], NOW)
    finally:
        store._draw_id = before
    expect(ident(board, "B") == "bbbbbb" and "aaaaaa" in board.state["cards"], "not the ID of the one that is away", board.state["cards"])


@test("card: a new one, a known one and one that is away")
def _records():
    start_state = store.fresh()
    start_state["ranking"].update(order=["zzzzzz"], given={"focus": "1d07"}, open=["zzzzzz"], last="ok", at=5, calls=4)
    board = model.Board(CONFIG, start_state)
    ranking = copy.deepcopy(board.state["ranking"])
    board.see_sessions([entry(1, "A", job="job-1"), entry(2, "B")], 7, {}, {}, NOW)
    first = board.state["cards"][ident(board, "A")]
    expect(set(first) == RECORD_KEYS and len(ident(board, "A")) == store.ID_LENGTH, "a new record", first)
    expect(first == record(entry(1, "A", job="job-1")), "its values", first)
    expect(board.hidden == 7, "hidden is only kept")
    read(board, [entry(1, "A2", pid=555, started=6666, session="sess-1"), entry(2, "B", session="sess-b2")], NOW + 10)
    got = rec(board, "A2")
    expect((got["name"], got["pid"], got["started"], got["sessions"]) == ("A2", 555, 6666, ["sess-1"]), "taken from the entry", got)
    expect(rec(board, "B")["sessions"] == ["sess-2", "sess-b2"], "a new session ID goes at the end", rec(board, "B"))
    read(board, [entry(2, "B", session="sess-2")], NOW + 20)
    key = [k for k, r in board.state["cards"].items() if r["name"] == "A2"][0]
    expect(board.state["cards"][key]["gone"] == NOW + 20, "away from this read on", board.state["cards"][key])
    read(board, [entry(2, "B", session="sess-2")], NOW + 90)
    expect(board.state["cards"][key]["gone"] == NOW + 20 and board.state["cards"][key]["sessions"] == ["sess-1"], "once")
    expect(board.state["ranking"] == ranking, "the ranking is left alone")
    pulled = pulls(open_=(pull("feat/a"),))
    board.see_pulls(pulled)
    expect(board.pulls == pulled, "the pull requests are kept")


@test("shown: a missing file or judge means no facts, a judge record gives the judge line and its time, the name is the entry's")
def _files_and_judges():
    odd = "ab\u202ecd\x07 \u200d" + "x" * 80
    entries = [entry(1, "A", status="busy"), entry(2, "B", status="waiting", waiting_for="permission prompt"), entry(3, odd)]
    board = start(entries)
    lines = [(c.line, c.judge, c.still_runs) for c in board.shown()]
    expect(lines == [("working", False, False), ("needs_approval", False, False), ("idle", False, False)], "no file, no judge", lines)
    expect(row(board, odd).name == odd, "view.py cleans names, not the model")
    read(board, entries, NOW + 60, files={"sess-1": links.FileFacts(NOW - 5, False)}, judges={"sess-1": NOW + 30, "sess-2": NOW + 31})
    one, two = row(board, "A"), row(board, "B")
    expect((one.line, one.judge, one.since, one.since_kind) == ("judge", True, NOW + 30, "exact"), one)
    expect((two.line, two.judge) == ("needs_approval", True), "a judge never hides a need for him", two)


@test("merge: a linked card's branch and every folder's branch count")
def _merge_branches():
    board = start([entry(1, "A"), entry(2, "B"), entry(3, "C")])
    board.see_pulls(pulls(open_=(pull("feat/a"), pull("feat/b"), pull("feat/c"), pull("feat/d"))))
    said(board, "A", folder("feat/a", "card-a", phase="review"), fcard("review", "feat/a", 1, 1))
    board.see_folder(ident(board, "A"), folder("feat/x"))  # its folder is elsewhere; its card still names feat/a
    said(board, "B", folder("feat/b"))  # no card: only the folder
    expect(board.merge() == {"count": 4, "no_card": 2, "at_least": False}, "feat/c and feat/d have none", board.merge())
    board.see_pulls(pulls(open_=(pull("feat/a"),), full=True))
    expect(board.merge() == {"count": 1, "no_card": 0, "at_least": True}, board.merge())
    apply_choose(board, "A", "card-z")
    expect(board.merge() == {"count": 1, "no_card": 1, "at_least": True}, "a card read for the old link covers nothing", board.merge())


@test("see_folder, see_card: an ID that is not on the page does nothing")
def _not_on_the_page():
    entries = [entry(1, "A"), entry(2, "B")]
    board = start(entries)
    gone = ident(board, "B")
    read(board, entries[:1], NOW + 60)
    before = copy.deepcopy(board.state)
    for key in ("zzzzzz", gone):
        expect(board.see_folder(key, folder("feat/a", "card-a", phase="review")) is False, key)
        expect(board.see_card(key, fcard("review", "feat/a")) is None and board.state == before, key)


@test("done: every see_ call takes the pin of a Done card")
def _every_call_takes_the_pin():
    def pinned(open_, left=0, status="idle"):
        entries = [entry(1, "X", status=status), entry(2, "A")]
        board = start(entries)
        key = ident(board, "X")
        board.see_folder(key, folder("feat/x"))
        apply_choose(board, "X", "x-card")
        board.see_card(key, fcard("review", None, left, 3))
        board.see_pulls(pulls(open_=open_, finished=(merged("feat/y", 100), merged("feat/x", 200))))
        apply_drop(board, "X", ["X", "A"])
        expect(row(board, "X").pin == 1 and row(board, "X").stage != "done", "set up", row(board, "X"))
        return board, key, entries
    ready = (pull("feat/x", created=300),)
    cases = (("see_folder", ready, 0, "idle", lambda b, k, e: b.see_folder(k, folder("feat/y"))),
             ("see_card", (), 1, "idle", lambda b, k, e: b.see_card(k, fcard("review", None, 0, 4))),
             ("see_pulls", ready, 0, "idle", lambda b, k, e: b.see_pulls(pulls(finished=(merged("feat/x", 400),)))),
             ("see_sessions", (), 0, "busy",  # then the engine reads the card of the session that changed
              lambda b, k, e: [read(b, [e[0]._replace(status="idle"), e[1]], NOW + 60), b.see_card(k, fcard("review", None, 0, 3))]))
    for title, open_, left, status, trigger in cases:
        board, key, entries = pinned(open_, left, status)
        trigger(board, key, entries)
        expect((row(board, "X").stage, board.state["cards"][key]["pin"]) == ("done", None), title, row(board, "X"))


@test("drop: with no order it releases the pin and changes nothing else")
def _release():
    board = _three()
    apply_drop(board, "B", ["A", "B", "C"])
    a, b, c = (ident(board, n) for n in "ABC")
    want = copy.deepcopy(board.state)
    want["cards"][b]["pin"] = None
    expect(board.drop(b, None) == want, "the pin is None, nothing else changes")
    expect(board.drop(a, None) == board.state, "a card without a pin is no error")
    refused(lambda: board.drop("zzzzzz", None), 404, "card_gone")
    board.see_folder(c, folder("feat/c", "card-c", phase="review"))
    board.see_card(c, fcard("review", "feat/c", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/c", 100),)))
    expect(row(board, "C").stage == "done" and board.drop(c, None) == board.state, "a Done card is no error")


@test("drop: his list becomes the ranking, the pins go into the records, cards that are away are left")
def _drop_state():
    entries = [entry(1, "A"), entry(2, "B"), entry(3, "C"), entry(4, "G")]
    board = start(entries)
    apply_drop(board, "G", ["G", "A", "B", "C"])
    read(board, entries[:3], NOW + 10)
    got = board.drop(ident(board, "C"), [ident(board, n) for n in ("C", "A", "B")])
    key = {n: ident(board, n) for n in "ABC"}
    expect(got["ranking"]["order"] == [key["C"], key["A"], key["B"]], got["ranking"]["order"])
    expect([got["cards"][key[n]]["pin"] for n in "ABC"] == [None, None, 1], "his pin", got["cards"])
    gone = [r for r in got["cards"].values() if r["name"] == "G"][0]
    expect(gone["gone"] == NOW + 10 and gone["pin"] == 1, "a card that is away keeps its record", gone)
    expect(got["focus"] == board.state["focus"] and got["v"] == 1, "the rest is as it was")


@test("drop: the checks come in the order bad_request, card_gone, bad_request")
def _drop_check_order():
    entries = [entry(1, "A"), entry(2, "B"), entry(3, "old notes")]
    board = start(entries)
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/on", 100),)))
    a, b, done = ident(board, "A"), ident(board, "B"), ident(board, "old notes")
    refused(lambda: board.drop("zzzzzz", [a, b]), 400, "bad_request")
    refused(lambda: board.drop("zzzzzz", ["zzzzzz", "zzzzzz"]), 400, "bad_request")
    refused(lambda: board.drop("zzzzzz", ["zzzzzz", a]), 404, "card_gone")
    refused(lambda: board.drop(done, [done, a]), 400, "bad_request")


@test("choose: 404 first, then the four kinds of answer, with what the board knows now")
def _choose_kinds():
    board = start([entry(1, "A", cwd=TOP + "/a"), entry(2, "B")])
    key = ident(board, "A")
    for what in ("a name", True, False, None):
        refused(lambda: board.choose("zzzzzz", what), 404, "card_gone")
    board.see_folder(key, folder("feat/a", "card-a", phase="review"))
    read(board, [entry(1, "A2", cwd=TOP + "/a"), entry(2, "B")], NOW + 10)
    got = lambda out: (out["cards"][key]["folder_said"], out["cards"][key]["link"], out["cards"][key]["named"])
    expect(got(board.choose(key, "any name")) == ("card-a", {"card": "any name", "over": None}, "A2"), "a name is not checked here")
    expect(got(board.choose(key, False)) == ("card-a", {"card": False, "over": None}, "A2"), "No card")
    expect(got(board.choose(key, True)) == ("card-a", None, "A2"), "keeping a link that is not a pick writes `named`")
    expect(got(board.choose(key, None)) == ("card-a", None, "A2"), "what the folder says")
    board.see_folder(key, folder("feat/a", "np", by="change", phase="planning"))
    expect(board.choose(key, "card-b")["cards"][key]["link"] == {"card": "card-b", "over": "np"}, "over: the planning card named now")
    expect(board.choose(key, None)["cards"][key]["folder_said"] == "np", "what the folder names now")


@test("refused: a plain sentence, with no name, ID or folder in it")
def _refused_message():
    board = start([entry(1, "secret topic", cwd=TOP + "/secret-folder")])
    key = ident(board, "secret topic")
    for call, code in ((lambda: board.drop(key, [key, key]), 400), (lambda: board.drop("zzzzzz", None), 404)):
        text = refused(call, code, {400: "bad_request", 404: "card_gone"}[code]).message
        expect(isinstance(text, str) and text.endswith(".") and text[:1].isupper(), "a sentence", text)
        expect(all(bit not in text for bit in ("secret", key, "zzzzzz", TOP)), "no name, ID or folder", text)


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("model")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
