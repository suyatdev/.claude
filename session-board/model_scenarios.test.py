#!/usr/bin/env python3
"""Scenario tests for session-board/model.py: one test per scenario of Contracts 1, 2 and 3 that the plan gives to
part 4E, each following the scenario's own steps and reading `shown()` and `merge()` after every "Then". A few more
tests stand at the end, because model.test.py has no room left.
Run: /usr/bin/python3 -I session-board/model_scenarios.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contracts 1, 2 and 3. Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Part 4E. The table of model.test.py and its extra tests live there; this file has no partner file, so it writes no
receipt. The builders below are the ones model.test.py has: testkit.py is not changed for them.

Left out of every scenario, because the plan gives them to another part: "a ranking is due" and "no ranking is due"
(Task 11), seconds and "within 2 seconds" (part F, the engine), the taps and the words on the page (part 6A), and what
reads a session file or a feature card's copy (parts 4D and F: here the answer arrives as `FileFacts` or `Card`).
A missing model.py turns the whole suite red (ModuleNotFoundError), never a quiet pass.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import copy
import os
import sys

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
CONFIG = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo", (TOP,), False)
SKIP = object()  # `said` without a feature card read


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


def read(board, entries, now, files=None, judges=None):
    return board.see_sessions(list(entries), 0, files or {}, judges or {}, now)


def start(entries, now=NOW, files=None):
    board = model.Board(CONFIG, store.fresh())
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


def said(board, name, fold, card=SKIP):
    """What the engine does for one card: its folder, then the copy of the feature card that answers."""
    key = ident(board, name)
    changed = board.see_folder(key, fold)
    if card is not SKIP:
        board.see_card(key, card)
    return changed


def apply_drop(board, name, order):
    board.state = board.drop(ident(board, name), [ident(board, n) for n in order])


def apply_choose(board, name, card):
    board.state = board.choose(ident(board, name), card)


def rank(board, names):
    """Claude's order arrives: put by the engine, from outside the board."""
    state = copy.deepcopy(board.state)
    state["ranking"]["order"] = [ident(board, n) for n in names]
    board.state = state


def pins(board):
    return {c.name: c.pin for c in board.shown() if c.pin is not None}


# ------------------------------------------------------------------ Contract 1

@test("scenario: Merged is not the same as done")
def _merged_is_not_done():
    asking = entry(1, "search filters", status="waiting", waiting_for="input needed")
    others = [entry(2, "phone layout", status="busy"), entry(3, "old notes")]
    board = start([asking] + others)
    said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), fcard("review", "feat/sf", 0, 4))
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 1, 3))
    board.see_pulls(pulls(finished=(merged("feat/sf", 200), merged("feat/on", 100))))
    card = row(board, "search filters")
    expect((card.stage, card.steps, card.line, card.pin) == ("merged", None, "needs_answer", None), card)
    expect(listed(board) == ["phone layout", "search filters", "old notes"], "below every active card", listed(board))
    read(board, [asking._replace(status="idle")] + others, NOW + 60)
    card = row(board, "search filters")
    expect((card.stage, card.steps, card.line) == ("done", None, "idle"), card)
    expect(listed(board) == ["phone layout", "old notes", "search filters"], "Done at the bottom", listed(board))
    # "neither change makes a ranking due" is Task 11's


@test("scenario: Claude has finished, but a command still runs")
def _command_still_runs():
    busy = entry(1, "search filters", status="busy")
    board = start([busy], files={busy.session: links.FileFacts(NOW - 30, False)})
    said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), fcard("review", "feat/sf", 0, 4))
    board.see_pulls(pulls(finished=(merged("feat/sf", 200),)))
    card = row(board, "search filters")
    expect((card.stage, card.line, card.still_runs, card.pin) == ("merged", "working", False, None), card)
    read(board, [busy], NOW + 10, files={busy.session: links.FileFacts(NOW + 5, True)})
    card = row(board, "search filters")
    expect((card.stage, card.line, card.still_runs) == ("done", "idle", True), "gray, no bell", card)
    expect(card.since == NOW + 5 and card.since_kind == "exact", card)
    # a file with another session ID or another shape is the read of part 4D: here the board is given no file
    read(board, [busy], NOW + 20, files={})
    card = row(board, "search filters")
    expect((card.stage, card.steps, card.line, card.still_runs) == ("merged", None, "working", False), card)
    expect((card.since, card.since_kind) == (NOW + 20, "at_least"), card)
    # "neither change makes a ranking due" is Task 11's


@test("scenario: Merged, but a step is left")
def _step_is_left():
    idle = entry(1, "search filters")
    others = [entry(2, "phone layout", status="busy"), entry(3, "old notes")]
    board = start([idle] + others)
    said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), fcard("review", "feat/sf", 1, 3))
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/sf", 50), merged("feat/on", 100))))
    card = row(board, "search filters")
    expect((card.stage, card.steps, card.line) == ("merged", "left", "idle"), card)
    expect(listed(board) == ["phone layout", "search filters", "old notes"], "between active and Done", listed(board))
    board.see_card(card.id, fcard("review", "feat/sf", 0, 4))
    card = row(board, "search filters")
    expect((card.stage, card.steps) == ("done", None), card)
    expect(listed(board) == ["phone layout", "old notes", "search filters"], "at the bottom", listed(board))
    board.see_card(card.id, fcard("review", "feat/sf", 1, 4))
    card = row(board, "search filters")
    expect((card.stage, card.steps) == ("merged", "left"), "green again", card)
    expect(listed(board) == ["phone layout", "search filters", "old notes"], listed(board))
    # "within 2 seconds" is part F's, "none of this makes a ranking due" is Task 11's


@test("scenario: Merged, but the feature card was never moved on")
def _never_moved_on():
    board = start([entry(1, "phone layout", status="busy")])
    said(board, "phone layout", folder("feat/pl", "phone-layout", phase="implementation"),
         fcard("implementation", "feat/pl", 2, 1))
    board.see_pulls(pulls(open_=(pull("feat/pl"),)))
    card = row(board, "phone layout")
    expect((card.stage, card.pr) == ("pr_open", "open"), card)
    board.see_pulls(pulls(finished=(merged("feat/pl", 300),)))
    card = row(board, "phone layout")
    expect((card.stage, card.pr, card.steps) == ("building", "merged", None), "Building with the tag PR merged", card)
    # "no ranking is due" is Task 11's


@test("scenario: A second pull request after the merge")
def _second_pull_request():
    idle = entry(1, "search filters")
    others = [entry(2, "phone layout", status="busy"), entry(3, "old notes")]
    board = start([idle] + others)
    said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), fcard("review", "feat/sf", 0, 4))
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 0, 3))
    board.see_folder(ident(board, "search filters"), folder("feat/next"))  # its folder is on another branch
    first = merged("feat/sf", 200)
    board.see_pulls(pulls(finished=(first, merged("feat/on", 300))))
    expect(row(board, "search filters").stage == "done", "gray")
    expect(listed(board) == ["phone layout", "old notes", "search filters"], listed(board))
    board.see_pulls(pulls(open_=(pull("feat/next", created=20),), finished=(first, merged("feat/on", 300))))
    card = row(board, "search filters")
    expect((card.stage, card.pr) == ("pr_open", "open"), card)
    expect(listed(board) == ["search filters", "phone layout", "old notes"], "among the active cards", listed(board))
    expect(board.merge() == {"count": 1, "no_card": 0, "at_least": False}, "that pull request has a card", board.merge())
    second = merged("feat/next", 400, created=20)
    board.see_pulls(pulls(finished=(first, second, merged("feat/on", 300))))
    card = row(board, "search filters")
    expect((card.stage, card.pr) == ("done", "merged"), card)
    expect(listed(board) == ["phone layout", "old notes", "search filters"], "the place of the first merge", listed(board))


@test("scenario: The merge count covers the whole repo")
def _merge_count():
    first, second = entry(1, "phone layout", cwd=TOP + "/a1"), entry(2, "search filters", cwd=TOP + "/a2")
    board = start([first, second])
    for name in ("phone layout", "search filters"):
        said(board, name, folder("feat/a"))
    board.see_pulls(pulls(open_=(pull("feat/a"), pull("feat/b"), pull("feat/c", draft=True))))
    expect(all(c.pr == "open" for c in board.shown()), "two cards show A", [c.pr for c in board.shown()])
    expect(board.merge() == {"count": 2, "no_card": 1, "at_least": False}, "2 to merge, 1 without a card", board.merge())
    read(board, [], NOW + 60)
    expect(board.merge() == {"count": 2, "no_card": 2, "at_least": False}, "2 to merge, 2 without a card", board.merge())


# ------------------------------------------------------------------ Contract 2

@test("scenario: The main checkout is behind")
def _main_checkout_is_behind():
    board = start([entry(1, "search filters")])
    said(board, "search filters", folder("main"))
    apply_choose(board, "search filters", "search-filters")
    board.see_pulls(pulls(finished=(merged("feat/sf", 200),)))
    key = ident(board, "search filters")
    in_main = links.Copy("main checkout", fcard("review", "feat/sf", 1, 4))
    in_worktree = links.Copy("worktree", fcard("review", "feat/sf", 0, 5))
    # which copy answers is links.best_copy's rule, which the engine calls; the board is given the answer
    board.see_card(key, links.best_copy([in_main, in_worktree]).card)
    expect(row(board, "search filters").stage == "done", "the worktree's copy answers", row(board, "search filters"))
    in_worktree = links.Copy("worktree", fcard("review", "feat/sf", 1, 5))
    board.see_card(key, links.best_copy([in_main, in_worktree]).card)
    card = row(board, "search filters")
    expect((card.stage, card.steps) == ("merged", "left"), card)


def _pinned_with_a_link(remembered):
    names = ["old notes", "phone layout", "search filters"]
    entries = [entry(1, "phone layout"), entry(2, "old notes"), entry(3, "search filters")]
    board = start(entries)
    key = ident(board, "phone layout")
    planning = fcard("planning", "feat/pl", 0, 0)
    if remembered:
        said(board, "phone layout", folder("feat/pl", "phone-layout", phase="planning"), planning)
        board.see_folder(key, folder("main"))
    else:
        apply_choose(board, "phone layout", "phone-layout")
        board.see_card(key, planning)
    board.see_pulls(pulls())
    apply_drop(board, "phone layout", names)
    return board, entries, names


@test("scenario: Clearing keeps the link, renaming asks about it")
def _clearing_and_renaming():
    for remembered in (False, True):
        board, entries, names = _pinned_with_a_link(remembered)
        key = ident(board, "phone layout")
        before = row(board, "phone layout")
        expect((before.pin, before.link, before.check_link) == (2, "phone-layout", False), remembered, before)
        read(board, [entries[0]._replace(session="sess-cleared")] + entries[1:], NOW + 60)
        card = row(board, "phone layout")
        expect((card.id, card.pin, card.link, card.check_link) == (key, 2, "phone-layout", False), "/clear", remembered, card)
        expect(listed(board) == names, "the same place", remembered, listed(board))
        renamed = entries[0]._replace(session="sess-cleared", name="phone layout 2")
        read(board, [renamed] + entries[1:], NOW + 120)
        card = row(board, "phone layout 2")
        expect((card.id, card.pin, card.link, card.check_link) == (key, 2, "phone-layout", True), "rename", remembered, card)
        expect(listed(board) == ["old notes", "phone layout 2", "search filters"], "the same place", listed(board))
        apply_choose(board, "phone layout 2", True)
        expect(row(board, "phone layout 2").check_link is False, "until he keeps the link", remembered)


@test("scenario: A terminal is restarted")
def _terminal_restarted():
    for delay, pin in ((300, 2), (86400, None)):
        board, entries, names = _pinned_with_a_link(True)
        key = ident(board, "phone layout")
        read(board, entries[1:], NOW + 100)
        expect(listed(board) == ["old notes", "search filters"], "the card has left the page", listed(board))
        back = entries[0]._replace(pid=999, started=7777)  # `claude --resume`: a new process, the same session
        read(board, [back] + entries[1:], NOW + 100 + delay)
        card = row(board, "phone layout")
        expect((card.id, card.pin, card.link) == (key, pin, "phone-layout"), delay, card)


@test("scenario: The folder moves on after the merge")
def _folder_moves_on():
    board = start([entry(1, "search filters"), entry(2, "phone layout", status="busy")])
    said(board, "search filters", folder("feat/sf", "search-filters", phase="review"), fcard("review", "feat/sf", 1, 3))
    board.see_pulls(pulls(finished=(merged("feat/sf", 200),)))
    key = ident(board, "search filters")
    card = row(board, "search filters")
    expect((card.stage, card.steps) == ("merged", "left"), card)
    expect(board.see_folder(key, folder("main")) is False, "the link is the same")
    card = row(board, "search filters")
    expect((card.stage, card.steps, card.link) == ("merged", "left", "search-filters"), "still, in the same place", card)
    expect(listed(board) == ["phone layout", "search filters"], listed(board))
    board.see_card(key, fcard("review", "feat/sf", 0, 4))  # ticked in any worktree's copy
    expect(row(board, "search filters").stage == "done", row(board, "search filters"))
    expect(board.see_folder(key, folder("feat/other", "other-card", phase="implementation")) is True, "another feature card")
    board.see_card(key, fcard("implementation", "feat/other", 2, 1))
    card = row(board, "search filters")
    expect((card.link, card.stage) == ("other-card", "building"), card)
    # "no ranking is due" is Task 11's


@test("scenario: New work without a feature card")
def _new_work():
    idle = entry(1, "search filters")
    others = [entry(2, "phone layout", status="busy"), entry(3, "old notes")]
    board = start([idle] + others)
    said(board, "search filters", folder("feat/old", "search-old", phase="review"), fcard("review", "feat/old", 0, 3))
    said(board, "old notes", folder("feat/on", "old-notes", phase="review"), fcard("review", "feat/on", 0, 3))
    board.see_folder(ident(board, "search filters"), folder("feat/new-work"))
    done = (merged("feat/old", 200), merged("feat/on", 300))
    board.see_pulls(pulls(finished=done))
    expect(listed(board) == ["phone layout", "old notes", "search filters"], listed(board))
    expect(row(board, "search filters").stage == "done", "gray")
    read(board, [idle._replace(name="new work")] + others, NOW + 60)
    card = row(board, "new work")
    expect((card.check_link, card.stage, card.link) == (True, "done", "search-old"), card)
    expect(listed(board) == ["phone layout", "old notes", "new work"], "the same place", listed(board))
    apply_choose(board, "new work", False)
    card = row(board, "new work")
    expect((card.check_link, card.stage, card.link) == (False, "no_card", None), card)
    expect(listed(board) == ["new work", "phone layout", "old notes"], "among the active cards", listed(board))
    board.see_pulls(pulls(open_=(pull("feat/new-work", created=30),), finished=done))
    expect((row(board, "new work").stage, row(board, "new work").pr) == ("pr_open", "open"), row(board, "new work"))
    expect(board.see_folder(card.id, folder("feat/other", "other-card", phase="implementation")) is True)
    board.see_card(card.id, fcard("implementation", "feat/other", 1, 1))
    card = row(board, "new work")
    expect((card.link, card.stage, card.check_link) == ("other-card", "building", False), card)


@test("scenario: A pick outlives a changed line")
def _pick_outlives_a_changed_line():
    board = start([entry(1, "phone layout")])
    said(board, "phone layout", folder("feat/x"))
    apply_choose(board, "phone layout", "phone-layout")
    key = ident(board, "phone layout")
    board.see_card(key, fcard("review", "feat/pl", 1, 3))
    board.see_folder(key, folder("feat/x", "other-card", by="change", phase="review"))
    card = row(board, "phone layout")
    expect((card.link, card.check_link) == ("phone-layout", False), "still his pick, no new tag", card)
    expect(board.see_folder(key, folder("feat/other", "other-card", by="branch", phase="review")) is True)
    expect(row(board, "phone layout").link == "other-card", "the card that the branch names", row(board, "phone layout"))


@test("scenario: Planning starts under a pick")
def _planning_starts_under_a_pick():
    for no_card in (False, True):
        board = start([entry(1, "phone layout")])
        said(board, "phone layout", folder("feat/x"))
        pick = False if no_card else "phone-layout"
        apply_choose(board, "phone layout", pick)
        key = ident(board, "phone layout")
        board.see_pulls(pulls())
        shows = None if no_card else "phone-layout"
        idea = folder("feat/x", "new-idea", by="change", phase="planning")
        board.see_folder(key, idea)
        card = row(board, "phone layout")
        expect((card.link, card.check_link) == (shows, True), "still his pick, and Check link", no_card, card)
        apply_choose(board, "phone layout", True)
        expect(row(board, "phone layout").check_link is False, "keeping it", no_card)
        board.see_folder(key, idea)
        expect(row(board, "phone layout").check_link is False, "more changes do not bring it back", no_card)
        read(board, [entry(1, "phone layout 2")], NOW + 60)
        expect(row(board, "phone layout 2").check_link is True, "a rename", no_card)
        apply_choose(board, "phone layout 2", True)
        board.see_folder(key, folder("feat/x", "another-idea", by="change", phase="planning"))
        expect(row(board, "phone layout 2").check_link is True, "a different one at planning", no_card)
        apply_choose(board, "phone layout 2", None)
        board.see_card(key, fcard("planning", None, 0, 0))
        card = row(board, "phone layout 2")
        expect((card.link, card.stage, card.check_link) == ("another-idea", "planning", False), no_card, card)


@test("scenario: The folder cannot say")
def _folder_cannot_say():
    for answer in (folder("main"), links.Folder(False, None, None, links.Named())):
        board = start([entry(1, "phone layout")])
        board.see_folder(ident(board, "phone layout"), answer)
        board.see_pulls(pulls())
        card = row(board, "phone layout")
        expect((card.stage, card.link, card.pr, card.check_link) == ("no_card", None, None, False), answer, card)


# ------------------------------------------------------------------ Contract 3

def _four():
    board = start([entry(i, name) for i, name in enumerate(("A", "B", "C", "D"), 1)])
    rank(board, ["A", "B", "C", "D"])
    return board


@test("scenario: Claude ranks while he drags, and the pin holds")
def _ranks_while_he_drags():
    board = _four()
    rank(board, ["D", "C", "B", "A"])  # arrives while he drags A
    apply_drop(board, "A", ["B", "C", "A", "D"])
    expect(listed(board) == ["B", "C", "A", "D"], "as he saw it", listed(board))
    expect(pins(board) == {"A": 3}, pins(board))  # "a ranking is due" is Task 11's
    rank(board, ["D", "C", "B", "A"])  # Claude ranks A last
    expect(listed(board) == ["D", "C", "A", "B"], "A holds place 3", listed(board))
    read(board, [entry(i, name) for i, name in ((1, "A"), (2, "B"), (3, "C"), (5, "E"))], NOW + 60)
    expect(listed(board) == ["C", "B", "A", "E"], "a new session and one that finished", listed(board))
    expect(pins(board) == {"A": 3}, pins(board))


@test("scenario: A pinned card finishes")
def _pinned_card_finishes():
    names = ["X", "A", "B", "C"]
    entries = [entry(1, "X", status="busy"), entry(2, "A"), entry(3, "B"), entry(4, "C")]
    board = start(entries)
    said(board, "X", folder("feat/x", "x-card", phase="review"), fcard("review", "feat/x", 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/x", 200),)))
    apply_drop(board, "X", names)
    apply_drop(board, "B", names)
    expect(listed(board) == names and pins(board) == {"X": 1, "B": 3}, listed(board), pins(board))
    read(board, [entries[0]._replace(status="idle")] + entries[1:], NOW + 60)
    board.see_card(ident(board, "X"), fcard("review", "feat/x", 0, 3))  # the engine reads the card of every card that changed
    expect(listed(board) == ["A", "C", "B", "X"], "X is gray at the bottom", listed(board))
    expect((row(board, "X").stage, pins(board)) == ("done", {"B": 3}), row(board, "X"), pins(board))
    read(board, [entries[0]._replace(status="idle")] + entries[2:], NOW + 120)
    expect(listed(board) == ["C", "B", "X"], listed(board))
    expect(pins(board) == {"B": 3}, "B keeps number 3 for three places again", pins(board))


@test("scenario: The last step of a pinned card is ticked")
def _last_step_ticked():
    entries = [entry(1, "X"), entry(2, "A"), entry(3, "B")]
    board = start(entries)
    said(board, "X", folder("feat/x", "x-card", phase="review"), fcard("review", "feat/x", 1, 3))
    board.see_pulls(pulls(finished=(merged("feat/x", 200),)))
    apply_drop(board, "X", ["X", "A", "B"])
    expect(listed(board) == ["X", "A", "B"] and pins(board) == {"X": 1}, listed(board), pins(board))
    board.see_card(ident(board, "X"), fcard("review", "feat/x", 0, 4))
    expect(listed(board) == ["A", "B", "X"], listed(board))
    expect((row(board, "X").stage, pins(board)) == ("done", {}), "gray, not pinned", row(board, "X"), pins(board))
    board.see_card(ident(board, "X"), fcard("review", "feat/x", 1, 4))
    expect((row(board, "X").stage, row(board, "X").pin) == ("merged", None), "green again, no pin", row(board, "X"))
    expect(listed(board) == ["A", "B", "X"], "still last", listed(board))


def _pinned_and_merged(status="busy", fold=None, card=fcard("review", "feat/x", 0, 3)):
    """X, pinned at place 1, with its pull request merged and Claude still working (or `status`); A below it."""
    entries = [entry(1, "X", status=status), entry(2, "A")]
    board = start(entries)
    said(board, "X", fold or folder("feat/x", "x-card", phase="review"), card)
    board.see_pulls(pulls(finished=(merged("feat/x", 200),)))
    apply_drop(board, "X", ["X", "A"])
    key = ident(board, "X")
    expect(listed(board) == ["X", "A"] and board.state["cards"][key]["pin"] == 1, "set up", listed(board), pins(board))
    return board, entries, key


def _looks_done_but_kept(board, key, what):
    """A card that was read as changed and whose card has not been read: gray, listed last, and the pin still saved."""
    card = row(board, "X")
    expect((card.stage, card.pin) == ("done", None), what, "shown as Done, without a pin", card)
    expect(board.state["cards"][key]["pin"] == 1, what, "the pin is still in the saved state", board.state["cards"][key])
    expect(listed(board) == ["A", "X"], what, "at the bottom", listed(board))


@test("scenario: A pinned card looks Done while its folder moves to another feature")
def _looks_done_then_folder_moves():
    board, entries, key = _pinned_and_merged()
    read(board, [entries[0]._replace(status="idle"), entries[1]], NOW + 60)  # the turn ends; the old link and card still stand
    _looks_done_but_kept(board, key, "after the list")
    expect(board.see_folder(key, folder("feat/y", "y-card", phase="planning")) is True, "the folder is on another feature")
    expect(board.state["cards"][key]["pin"] == 1, "after the folder", board.state["cards"][key])
    board.see_card(key, fcard("planning", "feat/y", 2, 0))
    card = row(board, "X")
    expect((card.stage, card.link, card.pin) == ("planning", "y-card", 1), "it never was Done", card)
    expect(board.state["cards"][key]["pin"] == 1 and listed(board) == ["X", "A"], board.state["cards"][key], listed(board))


@test("scenario: A pinned card looks Done while the step that was added is not read yet")
def _looks_done_then_step_added():
    board, entries, key = _pinned_and_merged()
    read(board, [entries[0]._replace(status="idle"), entries[1]], NOW + 60)  # the list comes before the card
    _looks_done_but_kept(board, key, "after the list")
    board.see_card(key, fcard("review", "feat/x", 1, 3))
    card = row(board, "X")
    expect((card.stage, card.steps, card.pin) == ("merged", "left", 1), card)
    expect(board.state["cards"][key]["pin"] == 1 and listed(board) == ["X", "A"], board.state["cards"][key], listed(board))


@test("scenario: A card that changed keeps its pin through every read until its own card is read")
def _kept_through_every_read():
    board, entries, key = _pinned_and_merged()
    same = folder("feat/x", "x-card", phase="review")
    idle = [entries[0]._replace(status="idle"), entries[1]]
    read(board, idle, NOW + 60)
    steps = (("see_folder", lambda: board.see_folder(key, same)),
             ("see_pulls", lambda: board.see_pulls(pulls(finished=(merged("feat/x", 200),)))),
             ("see_sessions, nothing changed", lambda: read(board, idle, NOW + 120)),
             ("see_pulls again", lambda: board.see_pulls(pulls(finished=(merged("feat/x", 200), merged("feat/z", 300))))))
    for what, call in steps:
        call()
        _looks_done_but_kept(board, key, what)
    board.see_card(key, fcard("review", "feat/x", 0, 4))
    expect((row(board, "X").stage, row(board, "X").pin) == ("done", None), "its card says Done", row(board, "X"))
    expect(board.state["cards"][key]["pin"] is None and pins(board) == {}, "now the pin goes", board.state["cards"][key])
    read(board, idle, NOW + 180)
    board.see_folder(key, same)
    expect(board.state["cards"][key]["pin"] is None, "and stays gone", board.state["cards"][key])


@test("scenario: A card with no feature card is settled by the read that finds none")
def _settled_by_no_card():
    board, entries, key = _pinned_and_merged(fold=folder("feat/x"), card=None)
    expect(row(board, "X").stage == "merged", "no link: merged, Claude still working", row(board, "X"))
    read(board, [entries[0]._replace(status="idle"), entries[1]], NOW + 60)
    _looks_done_but_kept(board, key, "after the list")
    expect(board.see_folder(key, folder("feat/x")) is False, "the folder has no card to name")
    _looks_done_but_kept(board, key, "after the folder")
    board.see_card(key, None)
    expect((row(board, "X").stage, row(board, "X").pin) == ("done", None), row(board, "X"))
    expect(board.state["cards"][key]["pin"] is None, "now the pin goes", board.state["cards"][key])


@test("scenario: A judge record that goes ends a pin at once, and a card that changed in the same read keeps its own")
def _judge_goes():
    entries = [entry(1, "X"), entry(2, "Y", status="busy"), entry(3, "A")]
    board = start(entries)
    for name, branch in (("X", "feat/x"), ("Y", "feat/y")):
        said(board, name, folder(branch, name.lower() + "-card", phase="review"), fcard("review", branch, 0, 3))
    board.see_pulls(pulls(finished=(merged("feat/x", 200), merged("feat/y", 300))))
    read(board, entries, NOW + 30, judges={"sess-1": NOW + 20})
    expect((row(board, "X").stage, row(board, "X").line) == ("merged", "judge"), "judged, so not gray", row(board, "X"))
    apply_drop(board, "X", ["X", "Y", "A"])
    apply_drop(board, "Y", ["X", "Y", "A"])
    expect(pins(board) == {"X": 1, "Y": 2}, pins(board))
    read(board, [entries[0], entries[1]._replace(status="idle"), entries[2]], NOW + 60)  # the judge record is gone, Y's turn ends
    keys = {name: ident(board, name) for name in ("X", "Y")}
    expect((row(board, "X").stage, board.state["cards"][keys["X"]]["pin"]) == ("done", None), "X: nothing changed but the judge", row(board, "X"))
    expect((row(board, "Y").stage, row(board, "Y").pin) == ("done", None), "Y looks Done", row(board, "Y"))
    expect(board.state["cards"][keys["Y"]]["pin"] == 2, "Y keeps its pin until its card is read", board.state["cards"][keys["Y"]])
    board.see_card(keys["Y"], fcard("review", "feat/y", 1, 3))
    expect((row(board, "Y").stage, row(board, "Y").pin) == ("merged", 2), "it was not Done", row(board, "Y"))


@test("scenario: A restarted board keeps a saved pin of a card that looks Done until its card is read")
def _restart_keeps_the_pin():
    board, entries, key = _pinned_and_merged(fold=folder("feat/x"), card=None)
    saved = copy.deepcopy(board.state)
    again = model.Board(CONFIG, saved)
    read(again, [entries[0]._replace(status="idle"), entries[1]], NOW + 500)  # the first read of a new board
    again.see_pulls(pulls(finished=(merged("feat/x", 200),)))  # GitHub answers before the folder
    expect(again.see_folder(key, folder("feat/x")) is False, "no link to change")
    card = row(again, "X")
    expect((card.id, card.stage, card.pin) == (key, "done", None), "shown as Done, without a pin", card)
    expect(again.state["cards"][key]["pin"] == 1, "the saved pin is kept", again.state["cards"][key])
    again.see_card(key, None)
    expect(again.state["cards"][key]["pin"] is None and row(again, "X").stage == "done", "settled", again.state["cards"][key])


@test("scenario: A card that needs him does not jump the line")
def _needs_him_does_not_jump():
    names = ["card %d" % i for i in range(1, 10)]
    names[3], names[8] = "search filters", "old notes"
    entries = [entry(i, name) for i, name in enumerate(names, 1)]
    entries[3] = entries[3]._replace(status="waiting", waiting_for="permission prompt")
    board = start(entries)
    rank(board, names)
    expect(listed(board) == names and row(board, "search filters").line == "needs_approval", listed(board))
    entries[8] = entries[8]._replace(status="waiting", waiting_for="input needed")
    read(board, entries, NOW + 60)
    expect(row(board, "old notes").line == "needs_answer", "it gets its bell", row(board, "old notes"))
    expect(listed(board) == names, "no card has changed places", listed(board))
    # the count at the top and the taps on it are part 6A's


@test("scenario: Two devices drop at once")
def _two_devices():
    board = start([entry(i, name) for i, name in enumerate(("A", "B", "C"), 1)])
    rank(board, ["A", "B", "C"])
    apply_drop(board, "C", ["C", "A", "B"])  # the first device
    apply_drop(board, "A", ["B", "C", "A"])  # the second, which has not seen that
    expect(listed(board) == ["B", "C", "A"], "the list the second one saw", listed(board))
    expect(pins(board) == {"C": 2, "A": 3}, "with A and C pinned", pins(board))


# ------------------------------------------------------------------ beside the scenarios; model.test.py is full

@test("facts: what was read for each card on the page, and none for one that is away")
def _facts():
    first, second = entry(1, "phone layout"), entry(2, "old notes")
    on_file = links.FileFacts(NOW - 30, False)
    board = model.Board(CONFIG, store.fresh())
    expect(board.facts == {} and board.pulls is None, "before the first read", board.facts)
    read(board, [first, second], NOW, files={first.session: on_file}, judges={second.session: NOW - 5})
    one, two = ident(board, "phone layout"), ident(board, "old notes")
    none = links.Named()
    expect(board.facts == {one: model.Facts(first, on_file, None, None, None, none, None),
                           two: model.Facts(second, links.FileFacts(None, False), NOW - 5, None, None, none, None)}, board.facts)
    fold, card = folder("feat/pl", "phone-layout", phase="review"), fcard("review", "feat/pl")
    said(board, "phone layout", fold, card)
    renamed = first._replace(name="phone layout 2")
    read(board, [renamed], NOW + 60)
    expect(board.facts == {one: model.Facts(renamed, links.FileFacts(None, False), None, None, "feat/pl", fold.named, card)},
           "the folder and the card stay, the file is the new read's, the other one is away", board.facts)


@test("merged: a card that is merged and not Done keeps its pin at every read")
def _merged_keeps_the_pin():
    entries = [entry(1, "X"), entry(2, "A")]
    board = start(entries)
    key = ident(board, "X")
    fold, card, done = folder("feat/x", "x-card", phase="review"), fcard("review", "feat/x", 1, 3), merged("feat/x", 200)
    said(board, "X", fold, card)
    board.see_pulls(pulls(finished=(done,)))
    apply_drop(board, "X", ["X", "A"])
    for what, call in (("see_sessions", lambda: read(board, entries, NOW + 60)), ("see_folder", lambda: board.see_folder(key, fold)),
                       ("see_card", lambda: board.see_card(key, card)), ("see_pulls", lambda: board.see_pulls(pulls(finished=(done,))))):
        call()
        expect((row(board, "X").stage, row(board, "X").pin) == ("merged", 1), what, row(board, "X"))


@test("drop: a released pin leaves what the last ranking was told")
def _release_leaves_the_ranking():
    board = start([entry(1, "A"), entry(2, "B")])
    apply_drop(board, "B", ["A", "B"])
    key = ident(board, "B")
    state = copy.deepcopy(board.state)
    state["ranking"].update({"given": {"focus": "1d07", key: "9f2c"}, "open": [key], "last": "ok", "at": 5, "calls": 4})
    board.state = state
    got = board.drop(key, None)
    expect(got["cards"][key]["pin"] is None and got["ranking"] == state["ranking"], got["ranking"])


@test("time: a first read without a session is a read, and a card that appears after it counts from then")
def _first_read_is_empty():
    board = start([])
    read(board, [entry(1, "A")], NOW + 60)
    expect((row(board, "A").since, row(board, "A").since_kind) == (NOW + 60, "at_least"), row(board, "A"))


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("model_scenarios"))
