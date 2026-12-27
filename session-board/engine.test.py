#!/usr/bin/env python3
"""Tests for session-board/engine.py, what decides when the board reads: which bell causes which read, the backup read,
GitHub's gap, and which copies are watched. Everything runs on a fake clock, with fake reads, a fake watcher and a `spawn`
that runs a request at once or keeps it, so the suite never sleeps; the builders are in engine_kit.py.
Run: /usr/bin/python3 -I session-board/engine.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 4 and Contract 6 (the object, the checks), Observability.
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Part 4F; the rows on failed reads, saves, the watcher and the
log, and what he does, are in engine_failures.test.py. Real files, threads and git are in engine_live.test.py.

Each test is named as in the plan's table; the extras say what the table has no row for. TEST_ONLY=<part of a name> runs
only those; such a run never writes a receipt. A missing engine.py turns the whole suite red (ModuleNotFoundError).
The suite uses only the engine's public interface and the files and log it writes, never a private name.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import io
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this script's folder off sys.path

import testkit as kit  # noqa: E402
import store  # noqa: E402
import when  # noqa: E402
from engine_kit import (EPS, FEATURES, MAIN, PICK, SDIR, START, TREES, J, bell, listener_log, patched,  # noqa: E402
                        pull, pulls_of, run_to, world)
from links import BY_BRANCH, BY_CHANGE, FileFacts, Folder, Named  # noqa: E402
from model import Refused  # noqa: E402
from stage import Card  # noqa: E402

expect = kit.expect
test = kit.test


# ------------------------------------------------------------------ bells
@test("bell: a ring reads the list, and the folder and card of that session only")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        w.eng.rang(w.sessfile(0))
        expect(abs(w.eng.tick() - 0.3) < EPS, "the wait after a ring is the settle time, not", w.eng.tick())
        run_to(w, 0.3)
        expect(w.times(m, "list") == [0.3], "the list was read at", w.times(m, "list"))
        expect(w.names(m, "list", "folder", "card") == ["list", "folder", "card"], w.names(m))
        expect(w.args(m, "folder") == [w.cwd(0)] and w.args(m, "card") == [w.path(0)], w.args(m, "folder"), w.args(m, "card"))
        everything = {w.path(i) for i in range(3)} | {w.sessfile(i) for i in range(3)}
        last = w.after(0, "set_paths")[-1][2]
        expect(everything <= last, "the paths of the sessions that did not ring stay watched:", sorted(everything - last))


@test("bell: five rings within 0.3 seconds are one read, a ring during a read is one more")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        for k in range(5):
            w.eng.rang(w.sessfile(0))
            run_to(w, 0.05 * (k + 1))
        run_to(w, 3)
        expect(w.times(m, "list") == [0.3], "five rings should be one read at 0.3:", w.times(m, "list"))
    with world() as w:
        w.up()
        m = w.mark()
        w.during["list"] = lambda: w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        w.eng.rang(w.sessfile(0))
        run_to(w, 5)
        expect(w.times(m, "list") == [1.3, 1.6], "a ring during the read is exactly one more:", w.times(m, "list"))


@test("bell: a card file reads branch, link and card of the sessions linked to it")
def _():
    with world() as w:
        w.point(1, "phone-layout")
        w.up()
        m = w.mark()
        w.eng.rang(w.path(0))
        run_to(w, 0.3)
        expect(w.times(m, "folder") == [0.3, 0.3] and sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]), w.args(m, "folder"))
        expect(sorted(w.args(m, "card")) == sorted([w.path(0), w.path(1)]), w.args(m, "card"))
        expect(w.names(m, "list") == [], "a card file does not ask for the list")


@test("bell: a judge file reads the list and the judge files")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        with open(J(w.priv, store.JUDGES_DIR, "compliance-judge.%s.agent1" % w.sid(0)), "w"):
            pass
        w.eng.rang(J(w.priv, store.JUDGES_DIR))
        run_to(w, 0.3)
        expect(w.names(m, "list", "folder", "card") == ["list"], w.names(m))
        expect([w.card_of(i)["judge"] for i in range(3)] == [True, False, False], "the judge file was not looked at")


@contextlib.contextmanager
def changed(status="idle", shell=False):
    """A started world in which session 0 has since changed its status, or its word shell, with no ring."""
    with world() as w:
        w.up()
        w.entries[0] = w.entry(0, status)
        w.files[w.sid(0)] = FileFacts(None, shell)
        yield w


@test("bell: a changed status without a ring raises the banner after 5 seconds, a late ring prevents it, the next ring ends it")
def _():
    with changed() as w:
        w.add_outside()
        run_to(w, 100)
        w.eng.page_opened()
        run_to(w, 104.9)
        expect(bell(w)["ok"] is True, "the banner came before 5 seconds")
        run_to(w, 105)
        expect(bell(w)["ok"] is False, "the banner did not come at 5 seconds")
        w.eng.rang(J(SDIR, "900.json"))
        run_to(w, 111)
        expect(bell(w) == {"ok": False, "at": None}, "a file without a card ended the banner:", bell(w))
        w.eng.rang(w.sessfile(0))
        run_to(w, 121)
        expect(bell(w) == {"ok": True, "at": START + 111}, bell(w))
    with changed() as w:
        run_to(w, 100)
        w.eng.page_opened()
        run_to(w, 104)
        w.eng.rang(w.sessfile(0))
        run_to(w, 110)
        expect(bell(w)["ok"] is True, "a ring at 4 seconds did not prevent the banner")


@test("bell: a changed status that its own ring announced raises no banner, nor does one whose card has left")
def _():
    with changed() as w:
        run_to(w, 100)
        w.eng.rang(w.sessfile(0))
        run_to(w, 120)
        expect(w.card_of(0)["line"] == "idle" and bell(w) == {"ok": True, "at": START + 100}, w.card_of(0)["line"], bell(w))
    with changed() as w:
        run_to(w, 100)
        w.eng.page_opened()
        run_to(w, 100)
        expect(abs(w.eng.tick() - 5) < EPS, "the end of the wait for a ring should be the next due thing:", w.eng.tick())
        run_to(w, 102)
        del w.entries[0]
        w.eng.rang(SDIR)
        run_to(w, 120)
        expect(len(w.snap()["cards"]) == 2 and bell(w)["ok"] is True, "a card that has left still waited for its ring")


@test("bell: the word shell that comes or goes without a ring raises the banner")
def _():
    with changed("busy", shell=True) as w:
        run_to(w, 100)
        w.eng.page_opened()
        run_to(w, 104.9)
        expect(bell(w)["ok"] is True, "the word shell raised the banner early")
        run_to(w, 105)
        expect(bell(w)["ok"] is False, "the word shell coming raised no banner")
        w.eng.rang(w.sessfile(0))
        run_to(w, 150)
        expect(bell(w)["ok"] is True, "the ring did not end the banner")
        w.files[w.sid(0)] = FileFacts(None, False)
        run_to(w, 200)
        w.eng.page_opened()
        run_to(w, 204.9)
        expect(bell(w)["ok"] is True, "the banner came before 5 seconds")
        run_to(w, 205)
        expect(bell(w)["ok"] is False, "the word shell going raised no banner")


@test("bell: a card with another process than before waits for no ring")
def _():
    with world() as w:
        w.up()
        ident = w.card_of(0)["id"]
        w.entries[0] = w.entry(0, "idle")._replace(pid=777)
        w.disk[0] = 777
        w.eng.rang(SDIR)
        run_to(w, 20)
        expect(w.card_of(0)["id"] == ident and w.card_of(0)["line"] == "idle", "it should be the same card:", w.card_of(0))
        expect(bell(w)["ok"] is True, "a session file that is new was taken for a silent one")


@test("bell: a sessions folder that cannot be watched raises the banner")
def _():
    with world() as w:
        w.unwatchable.add(SDIR)
        w.up()
        expect(bell(w)["ok"] is False, "the sessions folder is not watched and no banner shows")
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect(bell(w) == {"ok": False, "at": START}, "a ring ended a banner that the folder keeps:", bell(w))
    with world() as w:
        w.up()
        expect(bell(w)["ok"] is True, "a watched sessions folder shows a banner")


@test("bell: a file without a card, a folder, a card file and an ended process do not move the time of the last bell")
def _():
    with world() as w:
        w.add_outside()
        w.up()
        run_to(w, 100)
        w.eng.rang(w.sessfile(0))
        run_to(w, 101)
        expect(bell(w) == {"ok": True, "at": START + 100}, bell(w))
        for when, ring in ((200, lambda: w.eng.rang(J(SDIR, "900.json"))), (300, lambda: w.eng.rang(SDIR)),
                           (400, lambda: w.eng.rang(w.path(1))), (500, lambda: w.eng.exited(w.pid(2)))):
            run_to(w, when)
            m = w.mark()
            ring()
            run_to(w, when + 1)
            expect(bell(w) == {"ok": True, "at": START + 100}, "moved at", when, bell(w))
            expect(w.names(m, "list") != [] or when == 400, "the ring at", when, "read nothing")


# ------------------------------------------------------------------ pages and the backup read
def full(w, m):
    """What one full read of the three kinds shows after mark `m`: the times of the list, the folders and the requests."""
    return w.times(m, "list"), w.times(m, "folder"), w.times(m, "pulls")


@test("page: opening one reads everything; without a page only bells read")
def _():
    with world() as w:
        w.up()
        expect(w.names(0) == ["list", "file", "file", "file", "hook", "folder", "folder", "folder", "card", "card", "card"],
               "the first read:", w.names(0))
        m = w.mark()
        run_to(w, 3600)
        expect(w.after(m) == [], "an hour without a page or a bell read", w.names(m))
        w.eng.rang(w.sessfile(1))
        run_to(w, 3601)
        expect(w.names(m, "list", "pulls") == ["list"], "a bell reads the list and not GitHub:", w.names(m))
        m = w.mark()
        w.eng.page_opened()
        run_to(w, 3601)
        expect(sorted(w.names(m, "list", "folder", "card", "pulls")) == ["card"] * 3 + ["folder"] * 3 + ["list", "pulls"],
               "a page reads everything:", w.names(m))
        run_to(w, 3620)
        m = w.mark()
        w.eng.page_opened()
        run_to(w, 3620)
        expect(sorted(w.names(m, "list", "pulls")) == ["list", "pulls"] and len(w.args(m, "folder")) == 3,
               "the second page reads everything again:", w.names(m))
        for _ in range(3):
            w.eng.page_closed()
        w.eng.page_opened()
        run_to(w, 3630)
        m = w.mark()
        run_to(w, 3960)
        expect(w.times(m, "list") == [3920], "a count that went below 0 would hide the backup read:", w.times(m, "list"))


@test("backup: starts with the first page, comes every 300 seconds for each kind, and stops with the last page")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        w.eng.page_opened()
        run_to(w, 650)
        lists, folders, pulls = full(w, m)
        expect(lists == [0, 300, 600], "the list:", lists)
        expect(folders == [0] * 3 + [300] * 3 + [600] * 3, "the folders:", folders)
        expect(pulls == [0, 300, 600] and w.spawns[-3:] == [START, START + 300, START + 600], "GitHub:", pulls, w.spawns)
        run_to(w, 700)
        w.eng.page_closed()
        m = w.mark()
        run_to(w, 700 + 3600)
        expect(w.after(m) == [], "a read came with no page open:", w.names(m))


@test("backup: a bell for one card does not move the folders' clock, a read of the list moves the list's")
def _():
    with world() as w:
        w.up()
        w.eng.page_opened()
        run_to(w, 0)
        m = w.mark()
        for ring in (100, 200):
            run_to(w, ring)
            w.eng.rang(w.sessfile(0))
        run_to(w, 299)
        expect(w.times(m, "folder") == [100.3, 200.3] and set(w.args(m, "folder")) == {w.cwd(0)},
               "a bell reads the folder of its session only:", w.times(m, "folder"))
        run_to(w, 300)
        expect(w.times(m, "folder")[2:] == [300] * 3 and set(w.args(m, "folder")[2:]) == {w.cwd(i) for i in range(3)},
               "at 300 all folders:", w.times(m, "folder"))
        run_to(w, 500)
        expect(w.times(m, "list") == [100.3, 200.3], "the list was read again before 300 seconds:", w.times(m, "list"))
        run_to(w, 501)
        expect(w.times(m, "list") == [100.3, 200.3, 500.3], w.times(m, "list"))


@test("backup: a failed read starts the 5 minutes again")
def _():
    with world() as w:
        w.pulls_answer = None
        w.up()
        m = w.mark()
        w.eng.page_opened()
        run_to(w, 899)
        expect(w.times(m, "pulls") == [0, 300, 600], "GitHub silent should be asked 3 times:", w.times(m, "pulls"))
    with world() as w:
        w.entries = None
        w.up()
        m = w.mark()
        w.eng.page_opened()
        run_to(w, 899)
        expect(w.times(m, "list") == [0, 300, 600], "a list that fails should be read 3 times:", w.times(m, "list"))


@test("backup: it finds a tick and a moved folder that nothing announced")
def _():
    with world() as w:
        w.entries[0] = w.entry(0, "idle")
        w.point(0, "phone-layout", "review", left=1, branch="feat/a0")
        w.pulls_answer = pulls_of(pull("feat/new"), finished=[pull("feat/a0", "merged", finished=START - 500)])
        w.up()
        w.eng.page_opened()
        run_to(w, 0)
        first = w.snap()
        expect(w.card_of(0)["stage"] == "merged" and w.card_of(0)["steps"] == "left", w.card_of(0))
        expect(first["merge"] == {"count": 1, "no_card": 1, "at_least": False}, first["merge"])
        w.cards[w.path(0)] = Card("review", "feat/a0", "Phone layout", 0, 3)
        w.folders[w.cwd(2)] = Folder(True, w.cwd(2), "feat/new", Named("dark-mode", BY_CHANGE, "implementation"))
        run_to(w, 299)
        expect(w.card_of(0)["stage"] == "merged" and w.snap()["merge"]["no_card"] == 1, "something showed before the backup")
        run_to(w, 300)
        expect(w.card_of(0)["stage"] == "done", "the ticked card is not done:", w.card_of(0))
        expect(w.snap()["merge"] == {"count": 1, "no_card": 0, "at_least": False}, "the moved folder:", w.snap()["merge"])
        expect(w.snap()["health"]["bell"] == {"ok": True, "at": None}, "the backup read raised a banner")


@test("scenario: A merge that no ping announces")
def _():
    with world() as w:
        w.pulls_answer = pulls_of(pull("feat/phone-layout"))
        w.up()
        w.eng.page_opened()
        run_to(w, 0)
        expect(w.card_of(0)["pr"] == "open" and w.snap()["merge"]["count"] == 1, w.card_of(0))
        w.pulls_answer = pulls_of(finished=[pull("feat/phone-layout", "merged", finished=START + 100)])
        run_to(w, 299)
        expect(w.card_of(0)["pr"] == "open", "the merge showed before the next backup read")
        run_to(w, 300)
        expect(w.card_of(0)["pr"] == "merged" and w.snap()["merge"]["count"] == 0, "the backup read missed the merge")
        w.eng.page_closed()
        w.pulls_answer = pulls_of(pull("feat/dark-mode"))
        m = w.mark()
        run_to(w, 300 + 7200)
        expect(w.after(m) == [] and w.card_of(2)["pr"] is None, "a read came after the last page closed:", w.names(m))
        w.eng.rang(w.sessfile(1))
        run_to(w, 300 + 7201)
        expect(w.names(m, "list", "pulls") == ["list"], "only the bell reads:", w.names(m))
        w.eng.page_opened()
        run_to(w, 300 + 7201)
        expect(w.names(m, "pulls") == ["pulls"] and w.card_of(2)["pr"] == "open", "a page reads GitHub again")


@test("folder: one that moves in the middle of a turn shows at once if the linked file changes with it, else at the backup read")
def _():
    def moved(w):
        w.folders[w.cwd(0)] = Folder(True, w.cwd(0), "feat/moved", Named(PICK, BY_BRANCH, "planning"))
        w.cards[w.copy(0, PICK)] = Card("planning", "feat/moved", "Extra", 1, 0)
    with world() as w:
        w.up(page=True)
        run_to(w, 10)
        moved(w)
        w.eng.rang(w.path(0))
        run_to(w, 10.29)
        expect(w.card_of(0)["link"] == "phone-layout", "the move showed before the settle time")
        run_to(w, 10.31)
        expect(w.card_of(0)["link"] == PICK and w.card_of(0)["stage"] == "planning", "the ring did not show the move:", w.card_of(0))
    with world() as w:
        w.up(page=True)
        run_to(w, 10)
        moved(w)
        run_to(w, 299)
        expect(w.card_of(0)["link"] == "phone-layout", "a move that nothing announced showed before the backup read")
        run_to(w, 300)
        expect(w.card_of(0)["link"] == PICK, "the backup read did not find the move:", w.card_of(0))


# ------------------------------------------------------------------ GitHub
@test("github: never twice within 10 seconds, whatever asks")
def _():
    with world() as w:
        w.up()
        for at in (0, 3, 6):
            run_to(w, at)
            w.eng.page_opened()
        run_to(w, 20)
        expect(w.spawns == [START, START + 10], "requests at", [s - START for s in w.spawns])
        expect(w.times(0, "pulls") == [0, 10], w.times(0, "pulls"))


@test("github: a wish while a request runs is one more request after it, not within 10 seconds")
def _():
    with world() as w:
        w.up()
        w.hold = True
        w.eng.page_opened()
        run_to(w, 0)
        expect(len(w.queue) == 1, "one request should run")
        for at in (3, 5):
            run_to(w, at)
            w.eng.page_opened()
        run_to(w, 4)
        w.clock.to(4)
        w.release()
        run_to(w, 9.9)
        expect(w.spawns == [START], "the second request started before 10 seconds:", [s - START for s in w.spawns])
        run_to(w, 10)
        expect(w.spawns == [START, START + 10] and len(w.queue) == 1, "one more request at 10:", [s - START for s in w.spawns])
        run_to(w, 20)
        w.eng.page_opened()
        run_to(w, 30)
        expect(len(w.spawns) == 2, "a request started while one was running:", [s - START for s in w.spawns])
        w.clock.to(40)
        w.release()
        run_to(w, 40)
        expect([s - START for s in w.spawns] == [0, 10, 40], "the third starts at the end of the second:", [s - START for s in w.spawns])
        w.release()
        run_to(w, 100)
        expect(len(w.spawns) == 3, "two wishes during a request were two requests:", [s - START for s in w.spawns])


@test("github: the backup asks for nothing while a request runs, and its 5 minutes start when that one has ended")
def _():
    with world() as w:
        w.up(page=True)
        w.hold = True
        run_to(w, 300)
        expect(len(w.queue) == 1, "the backup read did not ask GitHub")
        for at in (302, 306):
            w.eng.rang(w.sessfile(0))
            run_to(w, at)
        run_to(w, 312)
        w.release()
        run_to(w, 611.9)
        expect([s - START for s in w.spawns] == [0, 300], "a request that runs was asked for again:", [s - START for s in w.spawns])
        run_to(w, 612)
        expect([s - START for s in w.spawns] == [0, 300, 612], "the next backup read:", [s - START for s in w.spawns])


@test("github: an answer that comes after the local read is published at once")
def _():
    with world() as w:
        w.up()
        w.hold, w.pulls_answer = True, pulls_of(pull("feat/phone-layout"))
        w.eng.page_opened()
        run_to(w, 1)
        heard = listener_log(w)
        w.release()
        expect(len(heard) == 1 and heard[0]["merge"]["count"] == 1 and w.card_of(0)["pr"] == "open", "the answer:", heard)


@test("copies: every copy of a picked or remembered card is watched, one in a new worktree from the next read of that card on")
def _():
    four = J(TREES, "fourth")
    with world() as w:
        w.up()
        w.tree_list = [MAIN, w.cwd(0), w.cwd(1)]
        for tree in w.tree_list + [four]:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        ident = w.snap()["cards"][0]["id"]
        w.eng.choose(ident, PICK)
        run_to(w, 0)
        extra = lambda: {p for p in w.after(0, "set_paths")[-1][2] if p.endswith("/" + PICK + ".md")}  # noqa: E731
        expect(extra() == {J(t, FEATURES, PICK + ".md") for t in w.tree_list}, "3 worktrees, 3 paths:", sorted(extra()))
        w.tree_list = w.tree_list + [four]
        m = w.mark()
        run_to(w, 100)
        expect(w.after(m) == [], "a new copy that nothing announced was read")
        w.eng.rang(J(MAIN, FEATURES, PICK + ".md"))
        run_to(w, 101)
        expect(four + "/" + FEATURES + "/" + PICK + ".md" in extra() and len(extra()) == 4, "the fourth copy:", sorted(extra()))


@test("watch: the path is watched before the card is read")
def _():
    with world() as w:
        for tree in w.tree_list:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        w.up()
        w.eng.choose(w.snap()["cards"][0]["id"], PICK)
        run_to(w, 0)
        cards = [i for i, c in enumerate(w.calls) if c[1] == "card"]
        expect(len(cards) >= 7, "three cards and four copies should have been read:", len(cards))
        for i in cards:
            before = [c for c in w.calls[:i] if c[1] == "set_paths"]
            expect(before and w.calls[i][2] in before[-1][2], "read before it was watched:", w.calls[i][2])


@test("sleep: 8 hours later one read of each kind, not a backlog")
def _():
    with world() as w:
        w.up(page=True)
        run_to(w, 10)
        m = w.mark()
        woke = 10 + 8 * 3600
        w.clock.to(woke)
        run_to(w, woke + 310)
        lists, folders, pulls = full(w, m)
        expect(lists == [woke, woke + 300], "the list after the sleep:", lists)
        expect(folders == [woke] * 3 + [woke + 300] * 3, "the folders after the sleep:", folders)
        expect(pulls == [woke, woke + 300], "GitHub after the sleep:", pulls)


# ------------------------------------------------------------------ pins, banners, names, clocks and GitHub's answer
def pinned_merged(w):
    """Session 0's card is merged (its feature card has no step left), Claude is still busy, and he pinned it."""
    w.point(0, "phone-layout", "review", left=0, branch="feat/a0")
    w.pulls_answer = pulls_of(finished=[pull("feat/a0", "merged", finished=START - 500)])
    w.up(page=True)
    ident = w.card_of(0)["id"]
    w.eng.drop(ident, [c["id"] for c in w.snap()["cards"]])
    pin = w.card_of(0)["pin"]
    expect(w.card_of(0)["stage"] == "merged" and pin is not None, "the setup:", w.card_of(0))
    return ident, pin


@test("pin: a pinned card that looks Done between the list and its folder or card keeps its pin to the end")
def _():
    with world() as w:
        ident, pin = pinned_merged(w)
        shown = []
        w.during["folder"] = lambda: shown.append((w.card_of(0)["stage"], w.card_of(0)["pin"]))
        w.entries[0] = w.entry(0, "idle")
        w.folders[w.cwd(0)] = Folder(True, w.cwd(0), "feat/moved", Named(PICK, BY_BRANCH, "planning"))
        w.cards[w.copy(0, PICK)] = Card("planning", "feat/moved", "Extra", 1, 0)
        w.eng.rang(w.sessfile(0))
        run_to(w, 5)
        expect(shown == [("done", None)], "the list is published first, and a Done card shows no pin:", shown)
        expect(w.card_of(0)["link"] == PICK and w.card_of(0)["stage"] == "planning", "the folder move:", w.card_of(0))
        expect(w.card_of(0)["pin"] == pin, "the pin was lost for the moment it looked Done:", w.card_of(0)["pin"], pin)
        expect(w.saved()["cards"][ident]["pin"] == pin, "state.json lost the pin:", w.saved()["cards"][ident]["pin"])
    with world() as w:
        ident, pin = pinned_merged(w)
        w.entries[0] = w.entry(0, "idle")
        w.cards[w.path(0)] = Card("review", "feat/a0", "Phone layout", 1, 3)
        w.eng.rang(w.sessfile(0))
        run_to(w, 5)
        expect(w.card_of(0)["stage"] == "merged" and w.card_of(0)["steps"] == "left", "the added step:", w.card_of(0))
        expect(w.card_of(0)["pin"] == pin and w.saved()["cards"][ident]["pin"] == pin, "the pin was lost:", w.card_of(0)["pin"])


def change_after_a_failed_list(w, ringing):
    """Session 0 goes idle. The list that the ring of session `ringing` asks for at 100 fails; at 110 session 1 rings and
    its list shows the change."""
    w.up()
    run_to(w, 100)
    good = list(w.entries)
    good[0], w.entries = w.entry(0, "idle"), None
    w.eng.rang(w.sessfile(ringing))
    run_to(w, 101)
    expect(w.snap()["health"]["sessions"]["ok"] is False, "the list should have failed")
    w.entries = good
    run_to(w, 110)
    w.eng.rang(w.sessfile(1))


@test("bell: a change that its ring announced raises no banner when the list read before it failed")
def _():
    with world() as w:
        change_after_a_failed_list(w, 0)
        run_to(w, 111)
        expect(w.card_of(0)["line"] == "idle", "the next good list should show the change:", w.card_of(0)["line"])
        run_to(w, 130)
        expect(bell(w)["ok"] is True, "the ring came before the failed list, and the banner still came:", bell(w))


@test("bell: a change with no ring raises the banner also when the list read before it failed")
def _():
    with world() as w:
        change_after_a_failed_list(w, 1)
        run_to(w, 115.2)
        expect(bell(w)["ok"] is True, "the banner came before its 5 seconds")
        run_to(w, 115.4)
        expect(bell(w)["ok"] is False, "a change with no ring raised no banner after a failed list:", bell(w))


@test("choose: a name is checked against the file names of the worktrees, with no card read and no menu asked")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        w.eng.choose(w.card_of(0)["id"], PICK)
        expect(w.names(m) == ["trees", "names"], "the reads for a choice:", w.names(m))
        expect(w.args(m, "names") == [tuple(w.tree_list)], "the names of all the worktrees:", w.args(m, "names"))


@test("choose: every name is refused when git never gave the worktrees or the names read raised, and one error is logged for the second")
def _():
    for why in ("git never gave the worktrees", "the names read raised"):
        with world() as w:
            w.up()
            if why.startswith("git"):
                w.tree_list = None
            else:
                w.raises["names"] = ValueError("x")
            try:
                w.eng.choose(w.card_of(0)["id"], PICK)
            except Refused as refused:
                expect(refused.status == 400, why, "the refusal:", refused.args)
            else:
                raise kit.Fail("a name was taken though {}".format(why))
            expect(len(w.logged("error")) == (0 if why.startswith("git") else 1), why, "the errors:", w.logged("error"))


@test("github: while its gap holds a backup request back, tick tells the time left and not 0")
def _():
    with world() as w, patched(when, BACKUP=2):
        w.up(page=True)
        run_to(w, 1.9)
        w.clock.to(2)
        wait = w.eng.tick()
        expect(abs(wait - 2) < EPS, "the list and the folders are next, at 4; tick said", wait)
        run_to(w, 10)
        expect(w.spawns == [START, START + 10], "the backup request waits for the gap:", [s - START for s in w.spawns])


@test("clock: one set back makes each kind be read at the next tick, once, and then every 300 seconds")
def _():
    with world() as w:
        w.up(page=True)
        run_to(w, 5000)
        w.clock.to(100)
        m = w.mark()
        run_to(w, 100)
        expect(full(w, m) == ([100], [100] * 3, [100]), "the first tick after the jump:", full(w, m))
        run_to(w, 450)
        expect(full(w, m) == ([100, 400], [100] * 3 + [400] * 3, [100, 400]), "then every 300 seconds:", full(w, m))


@test("clock: one set back does not hold a request to GitHub that was waiting for its gap")
def _():
    with world() as w:
        w.up(page=True)
        run_to(w, 5000)
        w.eng.page_opened()
        run_to(w, 5000)
        w.clock.to(5015)
        w.eng.page_opened()
        w.eng.tick()
        w.clock.to(5018)
        w.eng.page_opened()
        w.eng.tick()
        asked = len(w.spawns)
        w.clock.to(100)
        run_to(w, 200)
        expect(w.spawns[asked:] == [START + 100], "one request, at the first tick after the jump:", [s - START for s in w.spawns[asked:]])


@test("bell: a ring that comes while a list is being read counts for the change that the next list shows")
def _():
    with world() as w:
        w.up()
        run_to(w, 100)

        def ring_meanwhile():
            w.clock.to(100.8)
            w.eng.rang(w.sessfile(0))

        def end_of_the_read():
            w.clock.to(101.2)
            w.entries[0] = w.entry(0, "idle")
        w.during["list"], w.during["hook"] = ring_meanwhile, end_of_the_read
        w.eng.rang(w.sessfile(1))
        run_to(w, 120)
        expect(w.card_of(0)["line"] == "idle", "the next list should show the change:", w.card_of(0)["line"])
        expect(bell(w)["ok"] is True, "it rang during the list before, and the banner still came:", bell(w))


def failed_read(w, meanwhile):
    """The read that the card file of session 0 asks for at 10 raises after its folder; `meanwhile` runs in the middle of it."""
    def in_the_middle():
        meanwhile()
        w.paths_raise = RuntimeError("x")
    w.up()
    run_to(w, 10)
    w.during["folder"] = in_the_middle
    w.eng.rang(w.path(0))
    w.clock.to(10.3)
    try:
        w.eng.tick()
    except RuntimeError:
        w.paths_raise = None
        return w.mark()
    raise kit.Fail("tick did not raise")


@test("loop: what is asked for while a local read fails is read together with what that read was for")
def _():
    for what, ask, cards, lists in (
            ("a session file", lambda w: w.eng.rang(w.sessfile(1)), (0, 1), 1),
            ("a card file", lambda w: w.eng.rang(w.path(1)), (0, 1), 0),
            ("a choice", lambda w: w.eng.choose(w.card_of(1)["id"], None), (0, 1), 0),
            ("a page", lambda w: w.eng.page_opened(), (0, 1, 2), 1)):
        with world() as w:
            m = failed_read(w, lambda: ask(w))
            run_to(w, 30)
            expect(len(w.times(m, "list")) == lists, what, "the lists:", w.times(m, "list"))
            expect(sorted(w.args(m, "folder")) == sorted(w.cwd(i) for i in cards), what, "the folders:", w.args(m, "folder"))
            if what == "a session file":
                expect(bell(w)["at"] == START + 10, "the time of the ring was lost:", bell(w))


@test("clock: one set back while a failed read waits for its next try does not hold back the reads that bells ask for")
def _():
    with world() as w:
        w.up()
        run_to(w, 5000)
        w.paths_raise = RuntimeError("x")
        w.eng.rang(w.sessfile(0))
        w.clock.to(5000.3)
        try:
            w.eng.tick()
        except RuntimeError:
            w.paths_raise = None
        w.clock.to(100)
        m = w.mark()
        w.eng.rang(w.sessfile(1))
        run_to(w, 101)
        expect(len(w.times(m, "list")) == 1 and sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]),
               "a bell after the jump should be read at once:", w.times(m, "list"), w.args(m, "folder"))


@test("stop: an answer from GitHub that comes after it changes nothing: no save, no log line, the same object")
def _():
    with world() as w:
        w.point(0, "phone-layout", "review", left=0, branch="feat/a0")
        w.entries[0] = w.entry(0, "idle")
        w.up()
        w.eng.drop(w.card_of(0)["id"], [c["id"] for c in w.snap()["cards"]])
        expect(w.card_of(0)["pin"] is not None, "the setup:", w.card_of(0))
        w.hold, w.pulls_answer = True, pulls_of(finished=[pull("feat/a0", "merged", finished=START - 500)])
        w.eng.page_opened()
        run_to(w, 0)
        expect(len(w.queue) == 1, "one request should be held")
        before, state, lines = w.snap(), w.saved(), w.log_lines()
        w.eng.stop()
        w.release()
        expect(dict(w.snap(), now=0) == dict(before, now=0), "the object changed:", w.card_of(0))
        expect(w.saved() == state, "the answer was saved after the end")
        expect(w.log_lines() == lines, "the answer was logged after the end:", w.log_lines()[len(lines):])


def spoiled():
    raise ValueError("secret words")


@test("github: an error while its answer is handled stays inside the function given to spawn, is logged by place, and the next request is made")
def _():
    line = spoiled.__code__.co_firstlineno + 1
    quiet = io.StringIO()
    with world() as w, contextlib.redirect_stderr(quiet):
        w.up()
        w.hold = True
        w.eng.page_opened()
        run_to(w, 0)
        real, tries = w.eng.desk.publish, []

        def publish_once():
            tries.append(1)
            if len(tries) == 1:
                spoiled()
            real()
        w.eng.desk.publish = publish_once
        try:
            w.release()
        except ValueError as err:
            raise kit.Fail("the error left the function given to spawn: {!r}".format(err))
        w.eng.desk.publish = real
        expect(w.logged("error") == [{"type": "ValueError", "file": os.path.basename(__file__), "line": str(line)}],
               "the error line:", w.logged("error"))
        expect("secret" not in quiet.getvalue() and quiet.getvalue() == "", "something reached standard error:", quiet.getvalue())
        run_to(w, 20)
        w.eng.page_opened()
        run_to(w, 20)
        w.release()
        expect(w.spawns == [START, START + 20] and w.snap()["health"]["github"]["at"] == START + 20, "the next request:", w.spawns)


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("engine")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
