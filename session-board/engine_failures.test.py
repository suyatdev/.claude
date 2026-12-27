#!/usr/bin/env python3
"""Tests for session-board/engine.py, second suite: what the engine does when something goes wrong (a read that fails or
raises, a save that fails, a watcher that cannot watch or has died, a request that cannot start), what he does through
`drop`, `choose` and `note`, what it writes to the log, and what a listener and a second thread get.
Run: /usr/bin/python3 -I session-board/engine_failures.test.py        (and again with Homebrew python3.14)

A second file because one would pass 800 lines. It has no partner file, so it writes no receipt. The builders are in
engine_kit.py. TEST_ONLY=<part of a name> runs only those tests. A missing engine.py turns the whole suite red
(ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import os
import sys
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this script's folder off sys.path

import testkit as kit  # noqa: E402
import engine  # noqa: E402
import store  # noqa: E402
from engine_kit import (FEATURES, MAIN, NEW_OBJECT, PICK, ROOT, SDIR, START, J, bell, listener_log, pull,  # noqa: E402
                        pulls_of, run_to, world)
from links import BY_CHANGE, Entry, FileFacts, Folder, Named  # noqa: E402
from model import Refused  # noqa: E402
from stage import Card  # noqa: E402

expect = kit.expect
test = kit.test

MARK = "zzmarker"


def judge(w, session, age=0, kind="compliance", agent="a1"):
    """A judge record for `session`, `age` seconds old."""
    path = J(w.priv, store.JUDGES_DIR, "%s-judge.%s.%s" % (kind, session, agent))
    with open(path, "w"):
        pass
    os.utime(path, (START - age, START - age))
    return path


def same_but_health(one, two):
    return dict(one, now=0, health=0) == dict(two, now=0, health=0)


# ------------------------------------------------------------------ failed reads
@test("scenario: GitHub does not answer")
def _():
    with world() as w:
        w.pulls_answer = None
        w.up(page=True)
        shown = w.snap()
        expect(shown["merge"] is None and [c["pr"] for c in shown["cards"]] == ["unknown"] * 3, shown["merge"])
        expect(shown["health"]["github"] == {"ok": False, "at": None}, shown["health"]["github"])
        w.pulls_answer = pulls_of(pull("feat/phone-layout"))
        run_to(w, 300)
        expect(w.snap()["health"]["github"] == {"ok": True, "at": START + 300} and w.snap()["merge"]["count"] == 1)
        w.pulls_answer = None
        run_to(w, 600)
        shown = w.snap()
        expect(shown["health"]["github"] == {"ok": False, "at": START + 300}, "at is the last answer:", shown["health"]["github"])
        expect(shown["merge"]["count"] == 1 and w.card_of(0)["pr"] == "open", "the numbers did not stay")


@test("list: a failed read keeps the cards, the judge files and the time of the last good read")
def _():
    with world() as w:
        path = judge(w, w.sid(0))
        w.up()
        before = w.snap()
        w.entries = None
        run_to(w, 50)
        w.eng.rang(w.sessfile(0))
        run_to(w, 51)
        after = w.snap()
        expect(after["health"]["sessions"] == {"ok": False, "at": START}, after["health"]["sessions"])
        expect(same_but_health(before, after), "the cards changed on a failed list")
        expect(bell(w) == {"ok": True, "at": START + 50}, "a ring counts also when the list it asks for fails:", bell(w))
        expect(os.path.exists(path) and w.card_of(0)["judge"] is True, "a judge record went on a failed list")
        expect(w.logged("read")[-1]["ok"] == "0", w.logged("read")[-1])
        expect({w.path(i) for i in range(3)} <= w.after(0, "set_paths")[-1][2], "the card paths were dropped on a failed list")
        expect(w.names(0).count("hook") == 2, "the judge hook is asked with a failed list too")


@test("judges: records of sessions that have ended or were cleared go, only after a good read, and age alone removes none")
def _():
    with world() as w:
        old, ended, cleared = judge(w, w.sid(0), age=3 * 3600), judge(w, "s-ended"), judge(w, w.sid(1), kind="observability")
        elsewhere = judge(w, "s-out")
        w.entries = None
        w.up()
        expect(all(os.path.exists(p) for p in (old, ended, cleared)), "a record went on a failed list")
        w.entries = [w.entry(0), w.entry(1), w.entry(2)]
        w.add_outside()
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect(not os.path.exists(ended) and os.path.exists(old) and os.path.exists(cleared) and os.path.exists(elsewhere),
               "after a good list only the record of the ended session goes:", sorted(os.listdir(J(w.priv, "judges"))))
        w.entries = None
        w.eng.rang(w.sessfile(0))
        run_to(w, 2)
        expect(os.path.exists(cleared), "a failed list removed a record")
        w.entries = [w.entry(0), w.entry(2)]
        w.eng.rang(w.sessfile(0))
        run_to(w, 3)
        expect(not os.path.exists(cleared) and os.path.exists(old), "the record of a cleared session did not go, or the old one did")


@test("judges: a record that appears while the list is being read stays")
def _():
    with world() as w:
        gone = judge(w, "s-gone")
        young = J(w.priv, store.JUDGES_DIR, "compliance-judge.s-young.a1")
        w.during["list"] = lambda: open(young, "w").close()
        w.up()
        expect(os.path.exists(young), "a session younger than the list lost its record")
        expect(not os.path.exists(gone), "the record of an ended session stayed")


@test("folder: git silent or the folder deleted, the card stays as it is; after a restart only the card's own branch finds the pull request")
def _():
    with world() as w:
        w.point(0, "phone-layout", "review", left=0, branch="feat/a")
        w.point(1, "search-filters", "review", left=0, branch="feat/b", card_branch=None)
        w.pulls_answer = pulls_of(finished=[pull("feat/a", "merged", finished=START - 50), pull("feat/b", "merged", finished=START - 40)])
        w.up(page=True)
        before = w.snap()
        expect([w.card_of(i)["pr"] for i in (0, 1)] == ["merged", "merged"], [w.card_of(i)["pr"] for i in (0, 1)])
        w.folders.clear()
        run_to(w, 300)
        expect(w.snap()["health"]["sessions"]["at"] == START + 300, "the backup read did not run")
        expect(same_but_health(before, w.snap()), "silent folders changed the object")
        w.restart()
        w.eng.page_opened()
        run_to(w, 300)
        expect([w.card_of(i)["pr"] for i in (0, 1)] == ["merged", None], "after a restart:", [w.card_of(i)["pr"] for i in (0, 1)])


@test("folder: a detached checkout forgets the branch from before")
def _():
    with world() as w:
        w.point(0, "phone-layout", branch="feat/a", card_branch=None)
        w.pulls_answer = pulls_of(pull("feat/a"))
        w.up(page=True)
        expect(w.card_of(0)["pr"] == "open", w.card_of(0))
        w.folders[w.cwd(0)] = Folder(True, w.cwd(0), None, Named("phone-layout", BY_CHANGE, "implementation"))
        w.eng.rang(w.path(0))
        run_to(w, 1)
        expect(w.card_of(0)["pr"] is None, "the branch from before still found the pull request:", w.card_of(0))


@test("list: its paths are watched before it is read, also when the read then fails")
def _():
    with world() as w:
        w.entries = None
        w.up()
        order = [c for c in w.calls if c[1] in ("set_paths", "list")]
        expect([c[1] for c in order][:2] == ["set_paths", "list"], [c[1] for c in order])
        want = {SDIR, J(w.priv, "judges")} | {w.sessfile(i) for i in range(3)}
        expect(order[0][2] == want, "the first paths:", sorted(order[0][2] ^ want))
        expect(w.snap()["health"]["sessions"]["ok"] is False and w.snap()["cards"] == [])


def boom():
    raise ValueError(MARK)


@test("error: a read that raises is logged by type and place, without its text, and the next bell is read")
def _():
    line = boom.__code__.co_firstlineno + 1
    after = {"list": "hook", "file": "hook", "folder": "card", "card": None, "hook": None, "pulls": None, "trees": None}
    for kind in after:
        with world() as w:
            w.up()
            m = w.mark()
            if kind == "trees":
                w.during[kind] = lambda: w.during.update(trees=boom)  # the first call is the one `choose` makes for its menu
                w.eng.choose(w.snap()["cards"][0]["id"], PICK)
            else:
                w.during[kind] = boom
                w.eng.page_opened() if kind == "pulls" else w.eng.rang(w.sessfile(0))
            run_to(w, 30)
            fields = w.logged("error")
            expect(fields == [{"type": "ValueError", "file": os.path.basename(__file__), "line": str(line)}],
                   kind, "the error line:", fields)
            with open(J(w.priv, store.LOG_FILE), encoding="utf-8") as handle:
                expect(MARK not in handle.read(), kind, "the text of the error is in the log")
            if after[kind]:
                names = w.names(m)
                expect(after[kind] in names[names.index(kind) + 1:], kind, "the rest of the read did not go on:", names)
            m = w.mark()
            w.eng.rang(w.sessfile(1))
            run_to(w, 40)
            expect(w.names(m, "list") == ["list"] and len(w.snap()["cards"]) == 3, kind, "the next bell was not read")
    with world() as w:
        w.up()
        w.during["offered"] = boom
        expect(w.eng.offered() == [] and len(w.logged("error")) == 1, "a menu that cannot be read is empty:", w.logged("error"))


@test("error: a read that raises counts as one that failed")
def _():
    def health(name):
        return lambda w: w.snap()["health"][name]["ok"]
    kinds = {"list": (health("sessions"), True, False), "hook": (health("judges"), True, False),
             "pulls": (health("github"), True, False), "card": (lambda w: w.card_of(0)["stage"], "building", "no_card"),
             "file": (lambda w: w.card_of(0)["still_runs"], True, False)}
    for kind, (look, good, bad) in kinds.items():
        with world() as w:
            w.files[w.sid(0)] = FileFacts(None, True)
            w.up(page=True)
            expect(look(w) == good, kind, "before:", look(w))
            w.raises[kind] = ValueError(MARK)
            run_to(w, 300)
            expect(look(w) == bad and len(w.snap()["cards"]) == 3, kind, "after:", look(w))
    with world() as w:
        w.up()
        w.raises["session_files"] = ValueError(MARK)
        m = w.mark()
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect({SDIR, w.sessfile(0), w.sessfile(2)} <= w.after(m, "set_paths")[-1][2] and w.names(m, "list") == ["list"],
               "the folder and files known before should stay watched")
        expect(w.logged("error")[0]["type"] == "ValueError", w.logged("error"))


# ------------------------------------------------------------------ saves
def break_saves(w):
    """state.json becomes a folder, so no save can replace it; the log, in the same folder, still works."""
    path = J(w.priv, store.STATE_FILE)
    if os.path.exists(path):
        os.remove(path)
    os.mkdir(path)
    return path


def ids_of(w):
    return [c["id"] for c in w.snap()["cards"]]


@test("save: a failed write keeps the old state and is 500")
def _():
    with world() as w:
        w.up()
        before, ids, m = w.snap(), ids_of(w), None
        heard = listener_log(w)
        break_saves(w)
        m = w.mark()
        for act in (lambda: w.eng.note("hello"), lambda: w.eng.drop(ids[0], ids[1:] + ids[:1]),
                    lambda: w.eng.choose(w.card_of(0)["id"], PICK)):
            try:
                act()
            except Refused as refused:
                expect((refused.status, refused.code, refused.message) ==
                       (500, "write_failed", "The board could not save that. Nothing was changed."), refused.args)
            else:
                raise kit.Fail("a failed write did not refuse")
        run_to(w, 5)
        expect(dict(w.snap(), now=0) == dict(before, now=0), "the object changed")
        expect(heard == [] and w.after(m, "list", "folder", "card") == [], "a failed save was published or read")
        w.eng.rang(w.sessfile(1))
        run_to(w, 6)
        expect(same_but_health(w.snap(), before), "the old state did not stay:", w.snap()["focus"])


@test("state: what a read changed is saved; a save that fails is logged and tried again with the next object")
def _():
    with world() as w:
        w.up()
        expect(sorted(w.saved()["cards"]) == sorted(ids_of(w)) and len(ids_of(w)) == 3, "the first read was not saved")
        break_saves(w)
        w.entries[0] = w.entry(0)._replace(name="renamed one")
        w.eng.rang(w.sessfile(0))
        run_to(w, 10)
        expect(len(w.logged("error")) >= 1 and w.logged("error")[0]["type"] == "IsADirectoryError", w.logged("error"))
        expect([c["name"] for c in w.snap()["cards"]].count("renamed one") == 1, "the board did not go on with what it knows")
        os.rmdir(J(w.priv, store.STATE_FILE))
        w.eng.page_opened()
        run_to(w, 20)
        names = sorted(rec["name"] for rec in w.saved()["cards"].values())
        expect("renamed one" in names, "the next object did not save the state again:", names)


# ------------------------------------------------------------------ the watcher
@test("watch: a ring of an unknown path or process reads nothing")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        for path in (J(SDIR, "555.json"), ROOT + "/unknown.json", J(w.cwd(0), FEATURES, "never-watched.md"), SDIR + "/x.key"):
            w.eng.rang(path)
        w.eng.exited(555)
        expect(w.eng.tick() == float("inf"), "something was written down:", w.eng.tick())
        run_to(w, 100)
        expect(w.after(m) == [], w.names(m))
        w.eng.exited(w.pid(1))
        run_to(w, 101)
        expect(w.names(m, "list") == ["list"], "a process that is watched did not read the list")


@test("watch: a process that cannot be watched is logged, and the read goes on")
def _():
    with world() as w:
        w.pids_raise = OSError(MARK)
        w.up()
        fields = w.logged("error")
        expect(len(fields) == 1 and fields[0]["type"] == "OSError", fields)
        expect(w.names(0)[-3:] == ["card"] * 3 and len(w.snap()["cards"]) == 3, "the read did not go on:", w.names(0))
        with open(J(w.priv, store.LOG_FILE), encoding="utf-8") as handle:
            expect(MARK not in handle.read(), "the text of the error is in the log")


@test("watch: a dead watcher shows the banner and is started again")
def _():
    with world() as w:
        w.dead = True
        w.up()
        kinds = [c[1] for c in w.calls if c[1] in ("set_paths", "w.stop", "w.start", "set_pids", "list")]
        expect(kinds[:6] == ["w.start", "set_paths", "w.stop", "w.start", "set_paths", "list"], kinds)
        expect(kinds.count("w.stop") == 1 and w.logged("watch") == [{"restarted": "1"}], "once in a local read:", kinds, w.logged("watch"))
        expect(kinds.index("set_pids") > kinds.index("list"), "set_pids came before the restart was done")
        expect(w.snap()["health"]["bell"]["ok"] is False, "no banner")
        w.dead = False
        w.eng.rang(w.sessfile(0))
        run_to(w, 10)
        expect(w.snap()["health"]["bell"]["ok"] is True and w.snap()["health"]["bell"]["at"] == START, w.snap()["health"]["bell"])
    with world() as w:
        w.dead, w.start_raises = True, RuntimeError(MARK)
        w.up()
        expect(len(w.snap()["cards"]) == 3 and {f["type"] for f in w.logged("error")} == {"RuntimeError"}, w.logged("error"))
    with world() as w:
        w.up()
        w.dead = w.revives = True
        m = w.mark()
        w.eng.choose(w.card_of(0)["id"], None)
        run_to(w, 1)
        calls = [c for c in w.calls[m:] if c[1] in ("set_paths", "w.stop", "w.start", "set_pids", "list")]
        expect([c[1] for c in calls][:4] == ["set_paths", "w.stop", "w.start", "set_paths"] and "list" not in [c[1] for c in calls],
               [c[1] for c in calls])
        expect(bell(w)["ok"] is False, "a watcher that was started again shows the banner until a ring")
        expect(calls[-1][1:] == ("set_pids", {w.pid(i) for i in range(3)}), "a watcher that was started again got no processes:", calls[-1])


@test("stop: one that comes during a read waits for its end, and nothing calls the watcher after it")
def _():
    with world() as w:
        reading, go, ended = threading.Event(), threading.Event(), threading.Event()
        w.during["list"] = lambda: (reading.set(), go.wait(5))
        w.make().start()
        expect(reading.wait(5), "the first read did not begin")
        threading.Thread(target=lambda: (w.eng.stop(), ended.set()), daemon=True).start()
        early = ended.wait(0.2)
        go.set()
        expect(not early and ended.wait(5), "stop came back during the read, or never")
        names = [c[1] for c in w.calls]
        expect(names.count("w.start") == 1 and names[-1] == "w.stop", "after the stop:", names[names.index("w.stop"):])


@test("github: a request that cannot be started counts as failed, and the next page asks again")
def _():
    with world() as w:
        w.up()
        w.spawn_raises = RuntimeError(MARK)
        w.eng.page_opened()
        run_to(w, 0)
        expect(w.spawns == [START] and w.snap()["health"]["github"]["ok"] is False, "the failed start:", w.spawns)
        expect(w.logged("error")[0]["type"] == "RuntimeError", w.logged("error"))
        w.spawn_raises = None
        run_to(w, 30)
        w.eng.page_opened()
        run_to(w, 30)
        expect(w.spawns == [START, START + 30] and w.snap()["health"]["github"] == {"ok": True, "at": START + 30}, w.spawns)


# ------------------------------------------------------------------ the log
@test("list: the word why, the counts and the marks in the log, and no text")
def _():
    with world() as w:
        w.entries[0] = w.entry(0, "idle")
        w.make().begin()
        run_to(w, 0)
        w.entries[0] = w.entry(0, "busy")
        w.eng.page_opened()
        run_to(w, 0)
        w.eng.rang(w.sessfile(1))
        run_to(w, 1)
        w.eng.choose(w.card_of(0)["id"], PICK)
        run_to(w, 299.9)
        w.eng.rang(w.sessfile(1))
        run_to(w, 700)
        w.eng.note("zzfocus words")
        reads = w.logged("read")
        shape = [(r["why"], r["ok"], r["cards"], r["changed"]) for r in reads]
        expect(shape == [("start", "1", "3", "3"), ("page", "1", "3", "1"), ("bell", "1", "3", "0"), ("choice", "1", "3", "0"),
                         ("bell", "1", "3", "0"), ("backup", "1", "3", "0")], shape)
        expect(all(r["ms"].isdigit() for r in reads) and w.logged("github")[0]["ms"].isdigit(), reads)
        expect([(g["why"], g["ok"]) for g in w.logged("github")] == [("page", "1"), ("backup", "1"), ("backup", "1")], w.logged("github"))
        health = w.logged("health")
        expect(health[0] == {"sessions": "1", "bell": "1", "github": "0", "judges": "1", "ping": "off"}, health)
        expect(health[1]["github"] == "1" and health[2]["bell"] == "0" and health[-1] == dict(health[0], github="1"), health)
        with open(J(w.priv, store.LOG_FILE), encoding="utf-8") as handle:
            text = handle.read()
        private = [w.cwd(0), w.copy(0, PICK), "phone", "search", "dark", "feat/", "zzfocus", "example", "s-0", MAIN, PICK]
        expect([word for word in private if word in text] == [], "private text in the log:", [x for x in private if x in text])


# ------------------------------------------------------------------ which copy answers
@test("copies: the folder's own copy answers while the folder names the card, else the best one of the worktrees")
def _():
    with world() as w:
        w.point(0, "phone-layout", "implementation")
        w.cards[w.copy(1, "phone-layout")] = Card("review", "feat/phone-layout", "Phone layout", 0, 5)
        w.up()
        expect(w.card_of(0)["stage"] == "building" and w.args(0, "card").count(w.copy(1, "phone-layout")) == 0
               and w.names(0, "trees") == [], "the own copy should answer alone:", w.args(0, "card"))
        w.folders[w.cwd(0)] = Folder(True, w.cwd(0), "feat/x", Named())
        m = w.mark()
        w.eng.rang(w.path(0))
        run_to(w, 1)
        expect(w.names(m, "trees") == ["trees"] and sorted(w.args(m, "card")) == sorted(J(t, FEATURES, "phone-layout.md") for t in w.tree_list),
               "every worktree is asked once:", w.args(m, "card"))
        expect(w.card_of(0)["stage"] == "review", "the best copy should answer:", w.card_of(0))


@test("copies: a failed list of worktrees keeps the last one; without one the card cannot be read")
def _():
    with world() as w:
        for tree in w.tree_list:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        w.up()
        w.eng.choose(w.card_of(0)["id"], PICK)
        run_to(w, 1)
        first = sorted(p for p in w.args(0, "card") if p.endswith("/" + PICK + ".md"))
        expect(first == sorted(J(t, FEATURES, PICK + ".md") for t in w.tree_list), "the first read:", first)
        w.tree_list = None
        m = w.mark()
        w.eng.rang(w.sessfile(0))
        run_to(w, 3)
        expect(sorted(w.args(m, "card")) == first and w.card_of(0)["stage"] == "planning", "the last answer should count:", w.args(m, "card"))
        w.restart()
        m = w.mark()
        run_to(w, 3)
        expect(sorted(w.args(m, "card")) == sorted(w.path(i) for i in (1, 2)), "no card can be read for the pick:", w.args(m, "card"))
        expect(w.card_of(0)["stage"] == "no_card" and w.card_of(0)["link"] == PICK, w.card_of(0))


@test("copies: the worktrees are asked once for all cards of a read; without them the menu is empty")
def _():
    with world() as w:
        w.up()
        for i in (0, 1):
            w.eng.choose(w.card_of(i)["id"], PICK)
        m = w.mark()
        run_to(w, 1)
        expect(w.names(m, "trees") == ["trees"] and len(w.args(m, "folder")) == 2, "two cards that need them:", w.names(m))
    with world() as w:
        w.up()
        w.tree_list = None
        expect(w.eng.offered() == [] and w.names(0, "offered") == [], "no list of worktrees, no menu:", w.names(0, "offered"))


@test("folder: two sessions in one folder ask it once, and one card file is read once")
def _():
    with world() as w:
        w.entries[1] = w.entry(1, cwd=w.cwd(0))
        w.up()
        expect(w.args(0, "folder").count(w.cwd(0)) == 1 and w.args(0, "card").count(w.path(0)) == 1, w.args(0, "folder"), w.args(0, "card"))
        m = w.mark()
        w.eng.rang(w.path(0))
        run_to(w, 1)
        expect(w.args(m, "folder") == [w.cwd(0)] and w.args(m, "card") == [w.path(0)], w.args(m, "folder"), w.args(m, "card"))


@test("start: the first object with cards comes after the folders and cards were read")
def _():
    with world() as w:
        w.make()
        first = w.snap()
        expect(first["cards"] == [] and first["merge"] is None and first["health"] == NEW_OBJECT and first["missed_pings"] is None,
               "before the first read:", first)
        expect(first["ranking"] == {"state": "off", "at": None, "calls_today": 0, "tokens_today": 0}, first["ranking"])
        heard = []
        w.eng.listen(lambda: heard.append((len(w.snap()["cards"]), len(w.args(0, "folder")), len(w.args(0, "card")))))
        w.eng.begin()
        run_to(w, 0)
        expect(heard[0] == (3, 3, 3), "the first object:", heard)
        health = w.snap()["health"]
        expect(health == dict(NEW_OBJECT, sessions={"ok": True, "at": START}, judges={"ok": True, "at": START}), health)
    with world() as w:  # GitHub answers and he saves a note while the folders are being read
        w.hold, heard = True, []
        w.make()
        w.eng.listen(lambda: heard.append((len(w.snap()["cards"]), len(w.args(0, "folder")), len(w.args(0, "card")))))
        w.during["folder"] = lambda: (w.release(), w.eng.note("early"), w.spawns.append("answered"))
        w.eng.page_opened()
        w.eng.begin()
        run_to(w, 0)
        expect(w.spawns == [START, "answered"] and [h for h in heard if h[0]][0] == (3, 3, 3), "cards came too early:", heard)
        expect(w.snap()["focus"] == "early" and w.snap()["health"]["github"]["ok"] is True, "the first object has it all")
    with world() as w:  # the first list fails
        w.entries, heard = None, []
        w.make()
        w.eng.listen(lambda: heard.append((len(w.snap()["cards"]), len(w.args(0, "folder")), len(w.args(0, "card")))))
        w.eng.begin()
        run_to(w, 1)
        w.eng.note("no cards yet")
        expect(heard and heard[-1] == (0, 0, 0) and w.snap()["focus"] == "no cards yet", "a note without cards is shown at once:", heard)
        w.entries = [w.entry(i) for i in range(3)]
        w.eng.rang(w.sessfile(0))
        run_to(w, 2)
        expect([h for h in heard if h[0]][0] == (3, 3, 3), "cards came too early after a failed list:", heard)


# ------------------------------------------------------------------ what he does
@test("choose: the page hears of it after the read of that card; a name that is not offered is 400 and changes nothing")
def _():
    with world() as w:
        w.up()
        ident, heard = w.card_of(0)["id"], listener_log(w)
        before = w.saved()
        try:
            w.eng.choose(ident, "no such card")
        except Refused as refused:
            expect((refused.status, refused.code, refused.message) == (400, "bad_request", "That feature card is not there any more."), refused.args)
        else:
            raise kit.Fail("a name that is not offered was taken")
        try:
            w.eng.choose("zzzzzz", "no such card")
        except Refused as refused:
            expect(refused.status == 400, "the name is looked up before the card:", refused.args)
        else:
            raise kit.Fail("a name that is not offered was taken")
        run_to(w, 5)
        expect(w.saved() == before and heard == [], "a refused choice changed something")
        for tree in w.tree_list:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        m = w.mark()
        w.eng.choose(ident, PICK)
        expect(heard == [] and w.after(m, "folder", "card", "list") == [], "the page heard of it before the read")
        run_to(w, 6)
        expect(w.names(m, "list") == [] and w.args(m, "folder") == [w.cwd(0)], "the read of that card only:", w.names(m))
        got = [c for c in heard[0]["cards"] if c["id"] == ident][0] if heard else None
        expect(len(heard) == 1 and got["link"] == PICK and got["stage"] == "planning", heard)
        expect(w.saved()["cards"][ident]["link"]["card"] == PICK, "the choice was not saved")


@test("choose: one made while the old card is being read does not get that card")
def _():
    with world() as w:
        for tree in w.tree_list:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        w.up()
        ident, heard = w.card_of(0)["id"], listener_log(w)
        w.during["card"] = lambda: w.eng.choose(ident, PICK)
        w.eng.rang(w.sessfile(0))
        run_to(w, 10)
        seen = [(c["link"], c["stage"]) for o in heard for c in o["cards"] if c["id"] == ident]
        expect(all(stage != "building" for link, stage in seen if link == PICK), "the old card was given to the new link:", seen)
        expect(w.card_of(0)["link"] == PICK and w.card_of(0)["stage"] == "planning", "the choice has its own read:", w.card_of(0))


@test("drop, note: saved first, published at once, without a read")
def _():
    with world() as w:
        w.up()
        ids, m, seen = ids_of(w), w.mark(), []
        w.eng.listen(lambda: seen.append((w.saved()["focus"], [r["pin"] for r in w.saved()["cards"].values()], w.snap()["focus"])))
        w.eng.note("zzfocus")
        expect(seen == [("zzfocus", [None] * 3, "zzfocus")], "the note was published before it was saved or not at once:", seen)
        w.eng.drop(ids[2], ids[2:] + ids[:2])
        expect(len(seen) == 2 and sorted(p for p in seen[1][1] if p) == [1], seen)
        expect([c["pin"] for c in w.snap()["cards"] if c["id"] == ids[2]] == [1], "the pin is not in the object")
        w.eng.drop(ids[2], None)
        expect(w.after(m) == [] and w.eng.tick() == float("inf") and w.after(m, "set_paths") == [] and len(w.logged("read")) == 1,
               "a drop or a note read something:", w.names(m), w.logged("read"))


@test("listen: once for each new object, not if only the time now differs; one that raises does not stop the others; after the end no more")
def _():
    with world() as w:
        one, two, three = [], [], []
        w.make()
        w.eng.listen(lambda: one.append(1))
        w.eng.listen(lambda: (two.append(1), 1 / 0))
        off = w.eng.listen(lambda: three.append(1))
        w.eng.begin()
        run_to(w, 0)
        expect(len(one) == len(two) == len(three) == 1, "once for the first object:", one, two, three)
        run_to(w, 3600)
        w.eng.rang(w.path(0))
        run_to(w, 3601)
        expect(len(one) == 1 and w.snap()["now"] == START + 3601, "a read that changed nothing but the time was published", one)
        w.eng.note("x")
        off()
        w.eng.note("y")
        expect((len(one), len(two), len(three)) == (3, 3, 2), "the others went on and the removed one did not:", one, two, three)
        expect(len(w.logged("error")) == 3 and w.logged("error")[0]["type"] == "ZeroDivisionError", w.logged("error"))
        w.eng.stop()
        w.eng.stop()
        w.eng.note("z")
        w.eng.rang(w.sessfile(0))
        w.eng.tick()
        expect((len(one), len(two)) == (3, 3), "a listener heard of something after the end")


@test("loop: a local read that raises is due again ERROR_PAUSE seconds later with what was asked meanwhile, and tick still raises")
def _():
    def fails(w):
        w.paths_raise = RuntimeError(MARK)
        w.eng.rang(w.sessfile(0))
        w.clock.to(10.3)
        try:
            w.eng.tick()
        except RuntimeError:
            w.paths_raise = None
            return
        raise kit.Fail("tick did not raise")
    pause = engine.ERROR_PAUSE
    with world() as w:
        w.up()
        run_to(w, 10)
        fails(w)
        m = w.mark()
        run_to(w, 10.3 + pause - 0.1)
        expect(w.after(m) == [], "a read came before the pause was over:", w.names(m))
        run_to(w, 10.3 + pause)
        expect([round(t - 10.3 - pause, 3) for t in w.times(m, "list")] == [0] and w.args(m, "folder") == [w.cwd(0)],
               "the wish should be read again after the pause:", w.times(m, "list"), w.args(m, "folder"))
    with world() as w:
        w.up()
        run_to(w, 10)
        fails(w)
        m = w.mark()
        run_to(w, 11)
        w.eng.rang(w.sessfile(1))
        run_to(w, 30)
        expect(len(w.times(m, "list")) == 1 and sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]),
               "one read for the lost wish and the new one:", w.times(m, "list"), w.args(m, "folder"))


@test("loop: a local read that raises after its list still owes the cards that list changed; they are read after the pause")
def _():
    with world() as w:
        w.up()
        run_to(w, 10)
        w.entries[0] = w.entry(0, "idle")
        w.during["folder"] = lambda: setattr(w, "paths_raise", RuntimeError(MARK))
        w.eng.rang(w.sessfile(1))
        w.clock.to(10.3)
        try:
            w.eng.tick()
        except RuntimeError:
            w.paths_raise = None
        else:
            raise kit.Fail("tick did not raise")
        m = w.mark()
        run_to(w, 10.3 + engine.ERROR_PAUSE)
        expect(sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]), "the folders read again:", w.args(m, "folder"))


@test("lock: during every read, listener and call of the watcher another thread gets its answer")
def _():
    with world() as w:
        w.probing = True
        for tree in w.tree_list:
            w.cards[J(tree, FEATURES, PICK + ".md")] = Card("planning", None, "Extra", 1, 0)
        w.make()
        w.eng.listen(lambda: w.probe("listener"))
        w.eng.begin()
        w.eng.page_opened()
        run_to(w, 0)
        w.eng.choose(w.card_of(0)["id"], PICK)
        w.eng.offered()
        w.eng.rang(w.sessfile(1))
        run_to(w, 400)
        w.eng.stop()
        needed = {"list", "file", "folder", "trees", "card", "pulls", "hook", "offered", "names", "set_paths", "set_pids",
                  "w.start", "w.stop", "listener", "session_files"}
        expect(w.leaks == [], "another thread waited for the lock during:", sorted(set(w.leaks)))
        expect(needed <= w.probed, "no probe ran during:", sorted(needed - w.probed))


@test("lock: what a ring means is looked up under it, so the paths cannot change in between")
def _():
    with world() as w:
        w.up()
        bells, lock, free = w.eng.bells, w.eng.desk.lock, []
        look_up = bells.means

        def ask():
            free.append(lock.acquire(blocking=False))
            if free[-1]:
                lock.release()

        def means(path):
            thread = threading.Thread(target=ask, daemon=True)
            thread.start()
            thread.join()
            return look_up(path)
        bells.means = means
        w.eng.rang(w.sessfile(0))
        expect(free == [False], "another thread could take the lock during the look-up:", free)


# ------------------------------------------------------------------ what the list brings
@test("list: each session that is new, changed or moved gets its folder and card read, a new one waits for no ring, a card that left is no longer watched")
def _():
    with world() as w:
        w.up()
        m = w.mark()
        w.entries[1] = w.entry(1, "idle")
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect(sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]), "the ringing and the changed session:", w.args(m, "folder"))
        expect(sorted(w.args(m, "card")) == sorted([w.path(0), w.path(1)]), w.args(m, "card"))
    with world() as w:
        w.up()
        m = w.mark()
        w.entries[2] = w.entry(2)._replace(cwd=w.cwd(1))
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect(sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]), "the ringing and the moved session:", w.args(m, "folder"))
        m = w.mark()
        w.entries.append(Entry(333, START * 1000, "s-new", w.cwd(1), "newcomer", "busy", None, None))
        w.disk.append(333)
        w.eng.rang(w.sessfile(0))
        run_to(w, 20)
        expect(sorted(w.args(m, "folder")) == sorted([w.cwd(0), w.cwd(1)]), "the ringing and the new session:", w.args(m, "folder"))
        expect(bell(w)["ok"] is True, "a new session waited for a ring:", bell(w))
    for full in (False, True):
        with world() as w:
            w.up()
            del w.entries[2]
            w.eng.page_opened() if full else w.eng.rang(w.sessfile(0))
            run_to(w, 1)
            paths = w.after(0, "set_paths")[-1][2]
            expect(w.path(2) not in paths and w.path(0) in paths and w.path(1) in paths,
                   "the card of a session that left is still watched, full read:", full)


@test("list: what it says is published before the folders are asked; a snapshot is the asker's own copy")
def _():
    with world() as w:
        w.up()
        w.entries[0], seen = w.entry(0, "idle"), []
        w.during["folder"] = lambda: seen.append(w.card_of(0)["line"])
        w.eng.rang(w.sessfile(0))
        run_to(w, 1)
        expect(seen == ["idle"], "while the folder was asked the page still had:", seen)
        mine = w.snap()
        del mine["cards"][:]
        mine["health"]["bell"]["ok"] = "changed"
        expect(len(w.snap()["cards"]) == 3 and bell(w)["ok"] is True, "a change to a snapshot changed the board's object")


@test("judges: the state of the hook comes with every read of the list, and its time moves only when it works")
def _():
    with world() as w:
        w.hook = (False, "off")
        w.up()
        expect(w.snap()["health"]["judges"] == {"ok": False, "at": None}, w.snap()["health"]["judges"])
        w.hook = (True, "on")
        run_to(w, 10)
        w.eng.rang(w.sessfile(0))
        run_to(w, 11)
        expect(w.snap()["health"]["judges"] == {"ok": True, "at": START + 10}, w.snap()["health"]["judges"])
        w.hook = (False, "off")
        w.entries = None
        w.eng.rang(w.sessfile(0))
        run_to(w, 20)
        expect(w.snap()["health"]["judges"] == {"ok": False, "at": START + 10} and w.names(0).count("hook") == 3,
               w.snap()["health"]["judges"], w.names(0).count("hook"))


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    sys.exit(kit.main("engine_failures"))
