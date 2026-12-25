#!/usr/bin/env python3
"""Tests for session-board/links.py, the pure rules of which entry is which card, which feature card a folder
names, what his pick and "Check link" do, and which copy of a feature card answers.
Run: /usr/bin/python3 -I session-board/links.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 2 ("which session, which feature"), in Contract 5 the paragraph on
state.json, and in Tests the points "Link" and "Check link". Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Part 4B.

Each test is named as in the plan's table; the extras say what the table has no row for. TEST_ONLY=<part of a name>
runs only those; such a run never writes a receipt. A missing links.py turns the whole suite red
(ModuleNotFoundError), never a quiet pass.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import copy
import itertools
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path. Both are appended, never put in front: hooks/dashboard
# holds a server.py of its own, and hooks/lib must not shadow the stdlib.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import stage  # noqa: E402
import links  # noqa: E402

expect = kit.expect
test = kit.test

FOLDERS = ["/tmp/home/code/watched-repo", "/tmp/home/.worktrees/watched-repo"]
NAME_OLD = "phone layout"
NAME_NEW = "search filters"
NO_CARD = False
EXTRA_KEYS = {"pin": 3, "gone": None, "keepme": {"deep": [1, 2]}}


# ------------------------------------------------------------------ builders

def entry(pid=1, started=1000, session="s0", cwd="/tmp/home/code/watched-repo", name=NAME_OLD, status="idle",
          waiting_for=None, job=None):
    return links.Entry(pid, started, session, cwd, name, status, waiting_for, job)


def rec(name=NAME_OLD, job=None, pid=None, started=0, sessions=(), folder_said=None, link=None, named=None):
    """One card of state.json, with keys these functions do not use; they must all stay."""
    got = copy.deepcopy(EXTRA_KEYS)
    got.update({"name": name, "job": job, "pid": pid, "started": started, "sessions": list(sessions),
                "folder_said": folder_said, "link": link, "named": named})
    return got


def picked(card, over=None):
    return {"card": card, "over": over}


def says(card=None, by=None, phase=None):
    return links.Named(card, by, phase)


def card_of(phase, branch="feat/a", left=0, ticked=0):
    return stage.Card(phase, branch, "Phone layout", left, ticked)


def copy_of(tree, phase, ticked=0, left=0, branch="feat/a"):
    return links.Copy(tree, card_of(phase, branch, left, ticked))


def run(fn, record, *args):
    """Calls a function of links on a record and checks that the record that went in is as it was."""
    before = copy.deepcopy(record)
    out = fn(record, *args)
    expect(record == before, fn.__name__, "changed the record that went in", before, record)
    return out


def same_but(got, want, *changed):
    """The two records agree on every key except the ones named."""
    expect(set(got) == set(want), "the keys differ", sorted(got), sorted(want))
    for key in want:
        if key not in changed:
            expect(got[key] == want[key], "key", key, "changed from", want[key], "to", got[key])


def ids(cards, entries):
    before = copy.deepcopy(cards)
    got = links.match(cards, entries)
    expect(cards == before, "match changed the cards that went in")
    return list(got)


# ------------------------------------------------------------------ on page

@test("on page: at or under a folder, in any case, and only with a process")
def _():
    inside = entry(pid=1, cwd="/tmp/home/Code/Watched-Repo/x")
    sibling = entry(pid=2, cwd="/tmp/home/code/watched-repo-2")
    job = entry(pid=None, job="j1", cwd="/tmp/home/code/watched-repo/x")
    shown, hidden = links.on_page([inside, sibling, job], FOLDERS)
    expect(list(shown) == [inside], "shown", shown)
    expect(hidden == 1, "hidden", hidden)
    # at the folder itself, the second folder in another case, and jobs without a process under either
    at = entry(pid=9, cwd="/tmp/home/code/watched-repo")
    other_tree = entry(pid=3, cwd="/tmp/home/.WORKTREES/Watched-Repo/feat")
    hidden_a = entry(pid=None, job="j2", cwd="/tmp/home/code/watched-repo")
    hidden_b = entry(pid=None, job="j3", cwd="/tmp/home/.worktrees/watched-repo/feat")
    away_job = entry(pid=None, job="j4", cwd="/elsewhere/x")
    away = entry(pid=5, cwd="/elsewhere/x")
    everything = [at, sibling, hidden_a, other_tree, away, hidden_b, away_job]
    shown, hidden = links.on_page(everything, FOLDERS)
    expect(list(shown) == [at, other_tree], "the order of the entries stays", shown)
    expect(hidden == 2, "only jobs under a folder are hidden", hidden)
    # a trailing slash on a folder changes nothing, and does not let a sibling in
    shown, hidden = links.on_page(everything, [FOLDERS[0] + "/", FOLDERS[1] + "/"])
    expect(list(shown) == [at, other_tree] and hidden == 2, "trailing slashes", shown, hidden)
    # case folding, not lower-casing: the German sharp s folds to "ss"
    shown, hidden = links.on_page([entry(pid=1, cwd="/tmp/home/STRASSE/x")], ["/tmp/home/Stra\u00dfe"])
    expect(len(shown) == 1, "casefold", shown)
    shown, hidden = links.on_page([entry(pid=1, cwd="/tmp/home/Stra\u00dfe/x")], ["/tmp/home/STRASSE"])
    expect(len(shown) == 1, "casefold, the other way round", shown)
    shown, hidden = links.on_page(everything, [])
    expect(list(shown) == [] and hidden == 0, "no folder", shown, hidden)
    shown, hidden = links.on_page([], FOLDERS)
    expect(list(shown) == [] and hidden == 0, "no entry", shown, hidden)


# ------------------------------------------------------------------ same card

@test("same card: job, process and start, an old session ID, the name of one missing card, in this order")
def _():
    cards = {"kjob": rec(name="a", job="job-1"), "kproc": rec(name="b", pid=10, started=1000),
             "kold": rec(name="c", sessions=["s-old"]), "kname": rec(name="d")}
    entries = [entry(pid=None, job="job-1", name="zzz", session="n1"),
               entry(pid=10, started=1000, name="yyy", session="n2"),
               entry(pid=99, started=5, name="xxx", session="s-old"),
               entry(pid=98, started=6, name="d", session="n3")]
    expect(ids(cards, entries) == ["kjob", "kproc", "kold", "kname"], ids(cards, entries))
    # one entry that fits four cards, one by each sign: the stronger sign wins, one by one
    ladder = {"kname": rec(name="n"), "kold": rec(name="o1", sessions=["s0"]),
              "kproc": rec(name="p1", pid=10, started=1000), "kjob": rec(name="j1", job="j")}
    one = [entry(pid=10, started=1000, session="s0", name="n", job="j")]
    for strongest in ("kjob", "kproc", "kold", "kname"):
        expect(ids(ladder, one) == [strongest], "the strongest sign should win", strongest, ids(ladder, one))
        del ladder[strongest]
    # /clear: a new session ID, the same process and start
    cards = {"k": rec(name=NAME_OLD, pid=10, started=1000, sessions=["s0"])}
    expect(ids(cards, [entry(pid=10, started=1000, session="s1")]) == ["k"], "/clear")
    # a rename: the same process and start under another name
    expect(ids(cards, [entry(pid=10, started=1000, session="s0", name=NAME_NEW)]) == ["k"], "rename")
    # --resume: a new process, the old session ID, whatever the name
    expect(ids(cards, [entry(pid=77, started=5000, session="s0", name=NAME_NEW)]) == ["k"], "--resume")
    # the process and the start must both fit
    expect(ids(cards, [entry(pid=10, started=2000, session="n", name=NAME_NEW)]) == [None], "start differs")
    expect(ids(cards, [entry(pid=11, started=1000, session="n", name=NAME_NEW)]) == [None], "pid differs")
    # no process on either side is not a process in common, even with the same start
    expect(ids({"k": rec(name="a", started=1000)}, [entry(pid=None, started=1000, name="b", session="n")]) == [None],
           "pid None")
    # no job on either side is not a job in common
    expect(ids({"k": rec(name="a", job=None)}, [entry(pid=5, job=None, name="b", session="n")]) == [None], "job None")
    expect(ids({"k": rec(name="a", job="j")}, [entry(pid=5, job="other", name="b", session="n")]) == [None], "job")
    # the name: a new process and session, the name of one missing card, exactly
    named_card = {"k": rec(name=NAME_OLD)}
    expect(ids(named_card, [entry(pid=50, started=1, session="n")]) == ["k"], "name")
    expect(ids(named_card, [entry(pid=50, started=1, session="n", name="Phone layout")]) == [None], "name in case")
    expect(ids(named_card, [entry(pid=50, started=1, session="n", name=NAME_OLD + " ")]) == [None], "name and space")
    # two missing cards of one name: a new card
    twins = {"k1": rec(name="n"), "k2": rec(name="n")}
    expect(ids(twins, [entry(pid=50, started=1, session="n", name="n")]) == [None], "two missing cards of one name")
    # a card that has an entry by an earlier sign is not missing, so the other one of that name is the only one
    cards = {"k1": rec(name="n", pid=10, started=1000), "k2": rec(name="n")}
    entries = [entry(pid=10, started=1000, session="a1", name="renamed"),
               entry(pid=11, started=1, session="a2", name="n")]
    expect(ids(cards, entries) == ["k1", "k2"], ids(cards, entries))
    # ... and when it is the only card of that name, a card that has its entry is out of the name pass
    cards = {"k": rec(name="n", pid=10, started=1000)}
    expect(ids(cards, entries) == ["k", None], ids(cards, entries))
    # two new entries of one name: the first in the list gets the card
    cards = {"k": rec(name="n")}
    entries = [entry(pid=11, started=1, session="a1", name="n"), entry(pid=12, started=2, session="a2", name="n")]
    expect(ids(cards, entries) == ["k", None], ids(cards, entries))
    expect(ids({"k": rec()}, []) == [], "no entries")


@test("same card: a weaker sign never takes a card from a stronger one, and a card takes one entry")
def _():
    # the card's old name on entry 1, its process and start on entry 2
    cards = {"k": rec(name=NAME_OLD, pid=10, started=1000)}
    entries = [entry(pid=99, started=5, session="x1", name=NAME_OLD), entry(pid=10, started=1000, session="x2", name="z")]
    expect(ids(cards, entries) == [None, "k"], ids(cards, entries))
    # an old session ID on entry 1, the process and start on entry 2
    cards = {"k": rec(name="a", pid=10, started=1000, sessions=["s0"])}
    entries = [entry(pid=77, started=5, session="s0", name="b"), entry(pid=10, started=1000, session="x", name="c")]
    expect(ids(cards, entries) == [None, "k"], ids(cards, entries))
    # the process and start on entry 1, the job on entry 2
    cards = {"k": rec(name="a", job="j", pid=10, started=1000)}
    entries = [entry(pid=10, started=1000, session="x1", name="b"), entry(pid=None, job="j", session="x2", name="c")]
    expect(ids(cards, entries) == [None, "k"], ids(cards, entries))
    # the old name on entry 1, an old session ID on entry 2
    cards = {"k": rec(name=NAME_OLD, sessions=["s0"])}
    entries = [entry(pid=99, started=5, session="x1", name=NAME_OLD), entry(pid=98, started=6, session="s0", name="z")]
    expect(ids(cards, entries) == [None, "k"], ids(cards, entries))
    # the weaker entry still gets another card that it fits
    cards = {"k": rec(name="a", pid=10, started=1000), "m": rec(name=NAME_OLD)}
    entries = [entry(pid=99, started=5, session="x1", name=NAME_OLD), entry(pid=10, started=1000, session="x2", name="z")]
    expect(ids(cards, entries) == ["m", "k"], ids(cards, entries))
    # a card takes one entry: the same old session ID on two entries, the first gets it
    cards = {"k": rec(name="a", sessions=["s0"])}
    entries = [entry(pid=1, started=1, session="s0", name="b"), entry(pid=2, started=2, session="s0", name="c")]
    expect(ids(cards, entries) == ["k", None], ids(cards, entries))
    # two free cards fit one entry by the same sign: the first in the mapping gets it, not the first in sorted order
    for sign, first, second, mine in (
            ("job", rec(name="a", job="j"), rec(name="b", job="j"), entry(pid=5, job="j", session="n", name="c")),
            ("process", rec(name="a", pid=10, started=1000), rec(name="b", pid=10, started=1000),
             entry(pid=10, started=1000, session="n", name="c")),
            ("session", rec(name="a", sessions=["s0"]), rec(name="b", sessions=["s0"]),
             entry(pid=5, started=2, session="s0", name="c"))):
        cards = {"zz": first, "aa": second}
        expect(ids(cards, [mine]) == ["zz"], sign, ids(cards, [mine]))
        cards = {"aa": second, "zz": first}
        expect(ids(cards, [mine]) == ["aa"], sign, ids(cards, [mine]))


# ------------------------------------------------------------------ which feature card the folder names

@test("folder: by its branch if exactly one card names it, else by the only changed one, never by a change in the main checkout")
def _():
    cards = {"a": card_of("review", "feat/a"), "b": card_of("planning", "feat/b"),
             "c": card_of("implementation", None), "d": card_of("review", "feat/a"),
             "e": card_of(None, "feat/e")}
    before = copy.deepcopy(cards)
    names = links.folder_names
    expect(names("feat/b", cards, [], False) == says("b", "branch", "planning"), "one by its branch")
    expect(names("feat/b", cards, ["a"], False) == says("b", "branch", "planning"), "the branch beats a change")
    expect(names("feat/b", cards, [], True) == says("b", "branch", "planning"), "the branch also in the main checkout")
    expect(names("feat/e", cards, [], True) == says("e", "branch", None), "a card with no phase")
    # two cards name the branch: not by its branch, then by the only changed one
    expect(names("feat/a", cards, ["c"], False) == says("c", "change", "implementation"), "two by branch, one changed")
    expect(names("feat/a", cards, ["a"], False) == says("a", "change", "review"), "two by branch, one of them changed")
    expect(names("feat/a", cards, [], False) == says(), "two by branch, none changed")
    expect(names("feat/a", cards, ["c", "b"], False) == says(), "two by branch, two changed")
    # nothing names the branch
    expect(names("feat/none", cards, ["b"], False) == says("b", "change", "planning"), "no card, one changed")
    expect(names("feat/none", cards, ["b", "c"], False) == says(), "two changed")
    expect(names("feat/none", cards, [], False) == says(), "none changed")
    expect(names("feat/none", cards, ["c", "c"], False) == says("c", "change", "implementation"), "one name twice")
    # never by a change in the main checkout
    expect(names("main", cards, ["b"], True) == says(), "main checkout, one changed")
    expect(names("feat/a", cards, ["c"], True) == says(), "main checkout, two by branch")
    # no branch fits nothing, not even a card that names none
    expect(names(None, cards, [], False) == says(), "no branch, none changed")
    expect(names(None, cards, [], True) == says(), "no branch, main checkout")
    expect(names(None, cards, ["b"], False) == says("b", "change", "planning"), "no branch, one changed")
    # a changed name that has no card in the folder's own copy has no phase
    expect(names("feat/none", cards, ["ghost"], False) == says("ghost", "change", None), "changed, no card")
    expect(cards == before, "folder_names changed the cards that went in")


# ------------------------------------------------------------------ what a read of the folder does

# (what the folder names now, what it named before, his pick,
#  folder_said after, his pick after, the link after, whether `named` takes the session's name now)
# Cards: "p" is what the folder names now, "o" is another one it named before, "x" is another one he may pick.
# A pick of False is "No card"; a link of None is no link.
MIXES = [
    ("nothing", None, None, None, None, None, False),
    ("nothing", None, False, None, False, None, False),
    ("nothing", None, "p", None, "p", "p", False),
    ("nothing", None, "x", None, "x", "x", False),
    ("nothing", "p", None, "p", None, "p", False),
    ("nothing", "p", False, "p", False, None, False),
    ("nothing", "p", "p", "p", "p", "p", False),
    ("nothing", "p", "x", "p", "x", "x", False),
    ("nothing", "o", None, "o", None, "o", False),
    ("nothing", "o", False, "o", False, None, False),
    ("nothing", "o", "p", "o", "p", "p", False),
    ("nothing", "o", "x", "o", "x", "x", False),
    ("branch", None, None, "p", None, "p", True),
    ("branch", None, False, "p", None, "p", True),
    ("branch", None, "p", "p", None, "p", True),
    ("branch", None, "x", "p", None, "p", True),
    ("branch", "o", None, "p", None, "p", True),
    ("branch", "o", False, "p", None, "p", True),
    ("branch", "o", "p", "p", None, "p", True),
    ("branch", "o", "x", "p", None, "p", True),
    ("branch", "p", None, "p", None, "p", True),
    ("branch", "p", False, "p", False, None, False),
    ("branch", "p", "p", "p", "p", "p", False),
    ("branch", "p", "x", "p", "x", "x", False),
    ("change", None, None, "p", None, "p", True),
    ("change", None, False, None, False, None, False),
    ("change", None, "p", None, "p", "p", False),
    ("change", None, "x", None, "x", "x", False),
    ("change", "o", None, "p", None, "p", True),
    ("change", "o", False, "o", False, None, False),
    ("change", "o", "p", "o", "p", "p", False),
    ("change", "o", "x", "o", "x", "x", False),
    ("change", "p", None, "p", None, "p", True),
    ("change", "p", False, "p", False, None, False),
    ("change", "p", "p", "p", "p", "p", False),
    ("change", "p", "x", "p", "x", "x", False),
]


def folder_now(now):
    return says() if now == "nothing" else says("p", now, "review")


def mix_record(before, pick):
    link = None if pick is None else picked(pick, "z")
    return rec(folder_said=before, link=link, named="old")


@test("link: every mix of the folder now, before, and his pick gives one link or none")
def _():
    expect(len(MIXES) == 3 * 3 * 4 and len(set(row[:3] for row in MIXES)) == 36, "the table is not 3 x 3 x 4")
    for now, before, pick, said, pick_after, link_after, takes_name in MIXES:
        label = "now={} before={} pick={}".format(now, before, pick)
        start = mix_record(before, pick)
        got = run(links.observe, start, folder_now(now), "new")
        same_but(got, start, "folder_said", "link", "named")
        expect(got["folder_said"] == said, label, "folder_said", got["folder_said"])
        expect(links.linked(got) == link_after, label, "link", links.linked(got))
        if pick_after is None:
            expect(got["link"] is None, label, "the pick should be over", got["link"])
        else:
            expect(got["link"] == picked(pick_after, "z"), label, "the pick should hold", got["link"])
        expect(got["named"] == ("new" if takes_name else "old"), label, "named", got["named"])
        # several reads of the folder in a row give what one read gives
        again = got
        for _read in range(3):
            again = run(links.observe, again, folder_now(now), "new")
        expect(again == got, label, "a second read changed the record", got, again)


@test("link: a card the folder names by a change is not remembered while he has a pick")
def _():
    change = says("b", "change", "review")
    for pick in ("a", NO_CARD):
        for before in (None, "fs"):
            start = rec(folder_said=before, link=picked(pick), named="old")
            got = run(links.observe, start, change, "new")
            expect(got == start, "pick", pick, "before", before, "the record changed", got)
            expect(got["folder_said"] == before, "folder_said", got["folder_said"])
    # with no pick the same change is remembered, and the link stays none
    start = rec(folder_said="fs", named="old")
    got = run(links.observe, start, change, "new")
    same_but(got, start, "folder_said", "named")
    expect(got["folder_said"] == "b" and got["named"] == "new" and got["link"] is None, got)
    # nothing named: nothing changes, with or without a pick
    for link in (None, picked("a"), picked(NO_CARD)):
        start = rec(folder_said="fs", link=link, named="old")
        expect(run(links.observe, start, says(), "new") == start, "nothing named", link)


# ------------------------------------------------------------------ his pick

@test("pick: a changed line in another card ends no pick")
def _():
    for choice in ("a", NO_CARD):
        chosen = run(links.pick, rec(), choice, says(), NAME_OLD)
        got = run(links.observe, chosen, says("b", "change", "review"), NAME_OLD)
        expect(got == chosen, "the record changed", choice, chosen, got)
        expect(got["link"]["card"] == choice and links.linked(got) == (None if choice is NO_CARD else "a"), got)


@test("pick: a card the folder named by a change before he picked does not end the pick on its own branch")
def _():
    for choice in ("a", NO_CARD):
        named_b = run(links.observe, rec(), says("b", "change", "review"), NAME_OLD)
        expect(named_b["folder_said"] == "b", "the change is remembered while he has no pick", named_b)
        chosen = run(links.pick, named_b, choice, says("b", "change", "review"), NAME_OLD)
        on_branch = run(links.observe, chosen, says("b", "branch", "review"), "another name")
        expect(on_branch == chosen, "the pick should hold", choice, chosen, on_branch)
        expect(links.linked(on_branch) == (None if choice is NO_CARD else "a"), "linked", links.linked(on_branch))


@test("pick: if the folder had named nothing, the first branch of a card ends it")
def _():
    for choice in ("a", NO_CARD):
        chosen = run(links.pick, rec(), choice, says(), NAME_OLD)
        expect(chosen["folder_said"] is None, "folder_said stays", chosen)
        got = run(links.observe, chosen, says("b", "branch", "review"), NAME_NEW)
        expect(got["link"] is None and got["folder_said"] == "b", "the pick should end", got)
        expect(got["named"] == NAME_NEW, "named takes the name now", got["named"])
        expect(links.linked(got) == "b", "linked", links.linked(got))
        same_but(got, chosen, "link", "folder_said", "named")
    # a branch of the card that the folder named last does not end it; another card's does
    chosen = run(links.pick, rec(folder_said="fs"), "a", says(), NAME_OLD)
    expect(run(links.observe, chosen, says("fs", "branch", "review"), NAME_OLD) == chosen, "the one named last")
    expect(run(links.observe, chosen, says("b", "branch", "review"), NAME_OLD)["link"] is None, "another one")


@test("pick: taken back, the folder's card now counts, or else the one from before")
def _():
    for choice in ("a", NO_CARD):
        start = rec(folder_said="fs", link=picked(choice), named="old")
        # the folder names a card now, by its branch or by a change
        for by in ("branch", "change"):
            got = run(links.take_back, start, says("p", by, "review"), "new")
            same_but(got, start, "link", "folder_said", "named")
            expect(got["link"] is None and got["folder_said"] == "p" and got["named"] == "new", by, got)
            expect(links.linked(got) == "p", "linked", links.linked(got))
        # it names nothing: the one from before, and the link is certain now
        got = run(links.take_back, start, says(), "new")
        same_but(got, start, "link", "named")
        expect(got["link"] is None and got["folder_said"] == "fs" and got["named"] == "new", got)
        expect(links.linked(got) == "fs", "linked", links.linked(got))
        # it never named one: no link, and `named` stays
        start = rec(link=picked(choice), named="old")
        got = run(links.take_back, start, says(), "new")
        same_but(got, start, "link")
        expect(got["link"] is None and got["folder_said"] is None and got["named"] == "old", got)
        expect(links.linked(got) is None, "linked", links.linked(got))
    # a change that named a card while he had a pick was not remembered, so taking the pick back gives the old one
    start = run(links.pick, rec(folder_said="fs"), "a", says(), NAME_OLD)
    start = run(links.observe, start, says("b", "change", "review"), NAME_OLD)
    got = run(links.take_back, start, says(), NAME_OLD)
    expect(links.linked(got) == "fs", "the one from before", links.linked(got))


@test("pick: over is the planning card the folder names unless it is the picked card, and named is the name now")
def _():
    start = rec(folder_said="fs", link=picked("old-pick", "old-over"), named="old")
    for by in ("branch", "change"):
        got = run(links.pick, start, "a", says("p", by, "planning"), "new")
        same_but(got, start, "link", "named")
        expect(got["link"] == picked("a", "p") and got["named"] == "new", by, got)
        expect(got["folder_said"] == "fs", "folder_said stays", got["folder_said"])
    got = run(links.pick, start, NO_CARD, says("p", "change", "planning"), "new")
    expect(got["link"] == {"card": False, "over": "p"}, "No card keeps `over` too", got["link"])
    for phase in ("implementation", "review", None):
        got = run(links.pick, start, "a", says("p", "change", phase), "new")
        expect(got["link"] == picked("a", None), phase, got["link"])
    got = run(links.pick, start, "p", says("p", "change", "planning"), "new")
    expect(got["link"] == picked("p", None), "the picked card is not `over`", got["link"])
    got = run(links.pick, start, "a", says(), "new")
    expect(got["link"] == picked("a", None) and got["named"] == "new", "the folder names nothing", got)
    # a card whose name is the text of the sentinel is still a card
    got = run(links.pick, start, "No card", says(), "new")
    expect(got["link"] == picked("No card", None) and links.linked(got) == "No card", got)


@test("keep: over is worked out again with a pick, only named on a remembered link")
def _():
    start = rec(folder_said="fs", link=picked("a", "p"), named="old")
    got = run(links.keep, start, says("q", "change", "planning"), "new")
    same_but(got, start, "link", "named")
    expect(got["link"] == picked("a", "q") and got["named"] == "new", got)
    got = run(links.keep, start, says("a", "branch", "planning"), "new")
    expect(got["link"] == picked("a", None), "the picked card is not `over`", got["link"])
    got = run(links.keep, start, says("q", "change", "review"), "new")
    expect(got["link"] == picked("a", None), "no planning", got["link"])
    got = run(links.keep, start, says(), "new")
    expect(got["link"] == picked("a", None) and got["named"] == "new", "the folder names nothing", got)
    # No card too: the link stays no card
    start = rec(folder_said="fs", link=picked(NO_CARD, None), named="old")
    got = run(links.keep, start, says("q", "branch", "planning"), "new")
    expect(got["link"] == {"card": False, "over": "q"} and got["named"] == "new", got)
    # a remembered link stays a remembered one
    start = rec(folder_said="fs", named="old")
    for named in (says(), says("fs", "branch", "review"), says("q", "change", "planning")):
        got = run(links.keep, start, named, "new")
        same_but(got, start, "named")
        expect(got["named"] == "new" and got["link"] is None and got["folder_said"] == "fs", named, got)


@test("linked: the picked name, None for No card, else what the folder said")
def _():
    expect(links.linked(rec(link=picked("a"), folder_said="fs")) == "a", "a pick")
    expect(links.linked(rec(link=picked(NO_CARD), folder_said="fs")) is None, "No card")
    expect(links.linked(rec(link=picked("No card"), folder_said="fs")) == "No card", "a card with that name")
    expect(links.linked(rec(folder_said="fs")) == "fs", "remembered")
    expect(links.linked(rec()) is None, "nothing")


# ------------------------------------------------------------------ "Check link"

@test('check link: a rename asks about a picked and a remembered link, not after "No card", and not while the folder names the card, neither then nor later')
def _():
    ask = links.asks
    # a pick: a rename asks, also while the folder names that very card; /clear alone does not
    picked_rec = rec(link=picked("a"), named=NAME_OLD, folder_said="a")
    expect(ask(picked_rec, says(), NAME_NEW) is True, "a picked link, renamed")
    expect(ask(picked_rec, says("a", "branch", "review"), NAME_NEW) is True, "renamed while the folder names the pick")
    expect(ask(picked_rec, says(), NAME_OLD) is False, "a picked link, not renamed")
    # a remembered link
    remembered = rec(folder_said="fs", named=NAME_OLD)
    expect(ask(remembered, says(), NAME_NEW) is True, "a remembered link, renamed")
    expect(ask(remembered, says(), NAME_OLD) is False, "a remembered link, not renamed")
    # No card: a rename alone never asks
    no_card = rec(link=picked(NO_CARD), named=NAME_OLD)
    expect(ask(no_card, says(), NAME_NEW) is False, "No card, renamed")
    expect(ask(no_card, says("q", "change", "review"), NAME_NEW) is False, "No card, renamed, another card named")
    # renamed while the folder names the card, no pick: not then, and not later when the folder leaves
    naming = says("fs", "branch", "review")
    expect(ask(remembered, naming, NAME_NEW) is False, "the folder names the card, renamed")
    read = run(links.observe, remembered, naming, NAME_NEW)
    expect(read["named"] == NAME_NEW, "the read takes the new name", read)
    expect(ask(read, naming, NAME_NEW) is False, "then")
    expect(ask(read, says(), NAME_NEW) is False, "later, when the folder names nothing")
    expect(ask(read, says("q", "change", "review"), NAME_NEW) is False, "later, when another card is changed")
    expect(ask(read, says(), "a third name") is True, "later, renamed once more while the folder names nothing")
    # nothing linked and no pick: never
    nothing = rec(named=None)
    for named in (says(), says("q", "change", "planning"), says("q", "branch", "review")):
        expect(ask(nothing, named, NAME_NEW) is False, "nothing linked", named)


@test('check link: planning under a pick or "No card" asks, no other phase does')
def _():
    ask = links.asks
    for link in (picked("a"), picked(NO_CARD)):
        base = rec(link=link, named=NAME_OLD)
        for by in ("change", "branch"):
            expect(ask(base, says("q", by, "planning"), NAME_OLD) is True, "planning", by, link)
            for phase in ("implementation", "review", None):
                expect(ask(base, says("q", by, phase), NAME_OLD) is False, phase, by, link)
        expect(ask(base, says(), NAME_OLD) is False, "the folder names nothing", link)
    # the picked card itself at planning
    expect(ask(rec(link=picked("a"), named=NAME_OLD), says("a", "branch", "planning"), NAME_OLD) is False, "the pick")
    # a remembered link is asked about by a rename only
    expect(ask(rec(folder_said="fs", named=NAME_OLD), says("q", "change", "planning"), NAME_OLD) is False, "remembered")


@test("check link: kept or chosen, the same planning card is quiet; another one or a rename asks again")
def _():
    ask = links.asks
    planning_p = says("p", "change", "planning")
    for choice in ("a", NO_CARD):
        chosen = run(links.pick, rec(folder_said="fs"), choice, planning_p, NAME_OLD)
        asked = rec(link=picked(choice), named=NAME_OLD, folder_said="fs")
        kept = run(links.keep, asked, planning_p, NAME_OLD)
        for label, got in (("chosen", chosen), ("kept", kept)):
            expect(got["link"] == picked(choice, "p"), label, choice, got["link"])
            expect(ask(got, planning_p, NAME_OLD) is False, label, choice, "the same planning card is quiet")
            expect(ask(got, says("p", "branch", "planning"), NAME_OLD) is False, label, choice, "by its branch")
            expect(ask(got, says("q", "change", "planning"), NAME_OLD) is True, label, choice, "another one")
            expect(ask(got, planning_p, NAME_NEW) is True, label, choice, "a rename")
            if choice is not NO_CARD:
                expect(ask(got, says(), NAME_NEW) is True, label, choice, "a rename, the folder names nothing now")
        # before he kept it, it asked
        expect(ask(asked, planning_p, NAME_OLD) is True, choice, "asked before keeping")


@test("check link: kept again while the folder names nothing, the same planning card asks again")
def _():
    planning_p = says("p", "change", "planning")
    for choice in ("a", NO_CARD):
        kept = run(links.pick, rec(), choice, planning_p, NAME_OLD)
        expect(links.asks(kept, planning_p, NAME_OLD) is False, choice, "quiet after the first keep")
        again = run(links.keep, kept, says(), NAME_OLD)
        expect(again["link"]["over"] is None, choice, "over is null afterwards", again["link"])
        expect(again["link"]["card"] == choice, choice, "the pick stays", again["link"])
        expect(links.asks(again, planning_p, NAME_OLD) is True, choice, "the same planning card asks again")


@test("check link: what ends it")
def _():
    ask = links.asks
    planning_p = says("p", "change", "planning")
    # keeping and choosing end a rename, and a planning card
    for link in (picked("a"), picked(NO_CARD)):
        renamed = rec(link=link, named=NAME_OLD)
        if link["card"]:
            expect(ask(renamed, says(), NAME_NEW) is True, "renamed")
            expect(ask(run(links.keep, renamed, says(), NAME_NEW), says(), NAME_NEW) is False, "keeping ends a rename")
            expect(ask(run(links.pick, renamed, "b", says(), NAME_NEW), says(), NAME_NEW) is False, "choosing ends it")
        expect(ask(renamed, planning_p, NAME_OLD) is True, "planning")
        expect(ask(run(links.keep, renamed, planning_p, NAME_OLD), planning_p, NAME_OLD) is False, "keeping ends planning")
        expect(ask(run(links.pick, renamed, "b", planning_p, NAME_OLD), planning_p, NAME_OLD) is False, "choosing ends it")
        # from planning: a folder that names it no more, or a phase that moves on
        expect(ask(renamed, says(), NAME_OLD) is False, "the folder names it no more")
        expect(ask(renamed, says("p", "change", "implementation"), NAME_OLD) is False, "the phase moves on")
        expect(ask(renamed, says("p", "branch", "review"), NAME_OLD) is False, "the phase moves on, by its branch")
    # from a rename: the old name coming back, on a pick and on a remembered link
    for start in (rec(link=picked("a"), named=NAME_OLD), rec(folder_said="fs", named=NAME_OLD)):
        expect(ask(start, says(), NAME_NEW) is True, "renamed")
        expect(ask(start, says(), NAME_OLD) is False, "the old name came back")
    # on a remembered link also the folder naming the card
    remembered = rec(folder_said="fs", named=NAME_OLD)
    expect(ask(remembered, says(), NAME_NEW) is True, "renamed")
    expect(ask(remembered, says("fs", "branch", "review"), NAME_NEW) is False, "the folder names the card again")
    expect(ask(remembered, says("fs", "change", "planning"), NAME_NEW) is False, "by a change, at planning")
    expect(ask(remembered, says("other", "change", "review"), NAME_NEW) is True, "another card does not end it")
    # on a pick the folder naming the card does not end a rename
    expect(ask(rec(link=picked("a"), named=NAME_OLD, folder_said="a"), says("a", "branch", "review"), NAME_NEW) is True)
    # "Keep this link" and choosing again also end it after a rename from a remembered link
    kept = run(links.keep, remembered, says(), NAME_NEW)
    expect(ask(kept, says(), NAME_NEW) is False and kept["folder_said"] == "fs" and kept["link"] is None, kept)


@test("check link: keep on a card without any link changes nothing")
def _():
    for named in (None, NAME_OLD):
        start = rec(named=named)
        for folder in (says(), says("p", "branch", "review")):
            got = run(links.keep, start, folder, NAME_NEW)
            expect(got == start, "the record changed", named, folder, got)
    expect(links.asks(rec(), says(), NAME_NEW) is False, "and it never asks")


# ------------------------------------------------------------------ which copy

@test("copies: the folder's own answers only if it names the card now and he has picked none")
def _():
    own = links.own_copy_answers
    here = says("fs", "branch", "review")
    expect(own(rec(folder_said="fs"), here) is True, "no pick, the folder names the card now")
    expect(own(rec(folder_said="fs"), says("fs", "change", "planning")) is True, "named by a change")
    expect(own(rec(link=picked("fs"), folder_said="fs"), here) is False, "picked")
    expect(own(rec(link=picked("a"), folder_said="fs"), here) is False, "picked, another card")
    expect(own(rec(link=picked(NO_CARD), folder_said="fs"), here) is False, "No card")
    expect(own(rec(folder_said="fs"), says()) is False, "remembered: the folder names nothing now")
    expect(own(rec(), says()) is False, "nothing at all")
    expect(own(rec(link=picked(NO_CARD)), says()) is False, "No card, the folder names nothing")


@test("copies: furthest phase, most ticked, most left, one that names a branch, the first")
def _():
    best = links.best_copy
    ranking = ["review", "implementation", "planning", None]
    # every order of the four phases: the furthest wins, and so on down the ranking
    for start in range(len(ranking)):
        rest = ranking[start:]
        for order in itertools.permutations(rest):
            copies = [copy_of("t-" + str(phase), phase) for phase in order]
            got = best(copies)
            expect(got.tree == "t-" + str(rest[0]), "phase", order, got.tree)
    # a phase counts more than steps
    far = copy_of("far", "review", ticked=0, left=0)
    near = copy_of("near", "implementation", ticked=9, left=9)
    expect(best([near, far]) is far and best([far, near]) is far, "phase before ticked")
    # 5 ticked of 5 before 4 ticked of 5, whatever the order, and before one with more left
    done = copy_of("done", "review", ticked=5, left=0)
    behind = copy_of("behind", "review", ticked=4, left=1)
    expect(best([behind, done]) is done and best([done, behind]) is done, "5 ticked before 4 of 5")
    expect(best([done, copy_of("x", "review", ticked=4, left=3)]) is done, "ticked before left")
    # an added step: the same ticked, one more left
    old = copy_of("old", "review", ticked=5, left=0)
    added = copy_of("added", "review", ticked=5, left=1)
    expect(best([old, added]) is added and best([added, old]) is added, "an added step wins")
    # ticked before left before a branch
    expect(best([copy_of("a", "review", ticked=5, branch=None), copy_of("b", "review", ticked=4, left=5)]).tree == "a")
    expect(best([copy_of("a", "review", left=2, branch=None), copy_of("b", "review", left=1)]).tree == "a")
    # one that names a branch answers, whatever the order
    no_branch = copy_of("nb", "review", ticked=2, left=1, branch=None)
    branch = copy_of("br", "review", ticked=2, left=1, branch="feat/a")
    expect(best([no_branch, branch]) is branch and best([branch, no_branch]) is branch, "a branch")
    # a full tie: the first in the list
    ties = [copy_of("one", "review", 2, 1, "feat/a"), copy_of("two", "review", 2, 1, "feat/b"),
            copy_of("three", "review", 2, 1, "feat/c")]
    expect(best(ties) is ties[0] and best(ties[1:]) is ties[1], "the first of a tie")
    noned = [copy_of("one", None, 2, 1, None), copy_of("two", None, 2, 1, None)]
    expect(best(noned) is noned[0], "the first of a tie with no phase")
    # a copy that cannot be read does not count; none that can be read gives None
    unread = links.Copy("gone", None)
    expect(best([unread, near]) is near and best([near, unread]) is near, "a copy with no card")
    expect(best([unread]) is None and best([unread, links.Copy("also", None)]) is None, "none can be read")
    expect(best([]) is None, "no copy")
    # a card with no known phase is still a card that can be read
    blank = copy_of("blank", None)
    expect(best([unread, blank]) is blank, "a card with no phase counts")


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("links")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
