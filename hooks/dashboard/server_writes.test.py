#!/usr/bin/env python3
"""Tests for what hooks/dashboard/server.py writes: switch files (content, modes, temp files, symlinks),
switch-all, switches.log and log_failed, write_failed, and concurrent flips. Contract 4, "the server".
Run: /usr/bin/python3 -I hooks/dashboard/server_writes.test.py        (and again with Homebrew python3)

Shared kit: server_testkit.py. SERVER_UNDER_TEST=<path to a server.py> loads a different server.
"""

import contextlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

_KIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server_testkit.py")
_spec = importlib.util.spec_from_file_location("server_testkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
sys.modules["server_testkit"] = kit
_spec.loader.exec_module(kit)
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})


# ------------------------------------------------------------------ writes: contents, modes, dir, temp files

@test("write: off writes 'until <now+28800>\\n' mode 0600; the reply is the hook, off, re-read from disk")
def _():
    with env() as s:
        before = now_i()
        r = s.switch("doc-guard", "off")
        after = now_i()
        expect(r.status == 200, r.status, r.body[:200])
        until = now_window(s.tree.note("doc-guard"), before, after)
        body = r.json()
        expect("hook" in body and body["hook"]["id"] == "doc-guard", body)
        expect(body["hook"]["state"] == "off" and body["hook"]["off_until"] == until, body["hook"])
        expect(body["hook"] == s.hooks()["doc-guard"], "the reply must equal GET /api/hooks for that hook")
        expect(s.tree.mode(os.path.join(s.tree.sw, "doc-guard")) == 0o600, "note mode")
        expect(s.tree.notes() == ["doc-guard"], "temp files left behind:", s.tree.notes())


@test("write: keep writes 'keep\\n' on a keep hook; on removes the note; on with no note is still 200")
def _():
    with env() as s:
        r = s.switch("doc-guard", "keep")
        expect(r.status == 200 and s.tree.note("doc-guard") == "keep\n", r.status, s.tree.note("doc-guard"))
        expect(r.json()["hook"]["state"] == "kept-off", r.json()["hook"])
        expect(s.switch("doc-guard", "off").status == 200, "off over keep")
        now_window(s.tree.note("doc-guard"), now_i() - 3, now_i())
        r = s.switch("doc-guard", "on")
        expect(r.status == 200 and s.tree.note("doc-guard") is None and r.json()["hook"]["state"] == "on", r.body[:200])
        expect(s.switch("doc-guard", "on").status == 200, "on with no note")
        expect(s.tree.notes() == [], s.tree.notes())


@test("write: on always works for a switchable hook, even one that cannot be switched, and clears its stale note")
def _():
    with env() as s:
        for hook_id in ("merge-guard", "scan-secrets", "no-rule-guard"):
            s.tree.put_note(hook_id, "until {}\n".format(now_i() + 3600))
            r = s.switch(hook_id, "on")
            expect(r.status == 200 and s.tree.note(hook_id) is None, hook_id, r.status, r.body[:120])


@test("write: a planted symlink at the note path is replaced, not followed")
def _():
    with env() as s:
        victim = os.path.join(s.tree.base, "victim")
        with open(victim, "w") as handle:
            handle.write("VICTIM\n")
        os.makedirs(s.tree.sw, mode=0o700)
        os.symlink(victim, os.path.join(s.tree.sw, "git-guard"))
        expect(s.switch("git-guard", "off").status == 200, "off over a symlink")
        expect(not os.path.islink(os.path.join(s.tree.sw, "git-guard")), "the link was left in place")
        with open(victim) as handle:
            expect(handle.read() == "VICTIM\n", "the write went through the link")
        now_window(s.tree.note("git-guard"), now_i() - 3, now_i())


def _modes_test(umask):
    with env(umask=umask) as s:
        expect(s.switch("git-guard", "off").status == 200, "off")
        expect(s.post("/api/switch-all", {"action": "off"}).status == 200, "all off")
        t = s.tree
        for path, want in ((t.sw, 0o700), (os.path.join(t.sw, "git-guard"), 0o600), (os.path.join(t.sw, "all"), 0o600),
                           (t.logfile, 0o600)):
            expect(t.mode(path) == want, "{} is {:o}, want {:o} under umask {:03o}".format(os.path.relpath(path, t.root), t.mode(path), want, umask))
        expect(t.notes() == ["all", "git-guard"], "stray files:", t.notes())


@test("modes: under umask 000 the switches folder is 0700 and notes and the log are 0600")
def _():
    _modes_test(0o000)


@test("modes: under umask 077 the switches folder is 0700 and notes and the log are 0600")
def _():
    _modes_test(0o077)


@test("write: the state and switches folders are created as needed when neither exists")
def _():
    with env() as s:
        expect(not os.path.exists(os.path.join(s.tree.hooks, "state")), "fixture must start without hooks/state")
        expect(s.switch("git-guard", "off").status == 200, "off")
        expect(os.path.isdir(s.tree.sw), "switches folder")


# ------------------------------------------------------------------ switch-all

@test("switch-all off: writes the 'all' note for 8 hours (mode 0600), reply has the GET body shape, hooks go off")
def _():
    with env() as s:
        before = now_i()
        r = s.post("/api/switch-all", {"action": "off"})
        after = now_i()
        expect(r.status == 200, r.status, r.body[:200])
        until = now_window(s.tree.note("all"), before, after)
        body = r.json()
        expect(set(body) == {"now", "live", "all_off_until", "categories", "hooks", "counts", "unlisted", "skips"}, sorted(body))
        expect(body["all_off_until"] == until, body["all_off_until"], until)
        states = {h["id"]: h["state"] for h in body["hooks"]}
        expect(states["git-guard"] == "off" and states["doc-guard"] == "off" and states["live-handoff"] == "off", states)
        expect(states["merge-guard"] == "on" and states["scan-secrets"] == "not-connected" and states["create-worktree"] == "on", states)
        expect(s.tree.mode(os.path.join(s.tree.sw, "all")) == 0o600, "mode")
        again = s.state()
        expect(again["hooks"] == body["hooks"] and again["all_off_until"] == until, "the reply is not the re-read state")


@test("switch-all on: deletes 'all' and every catalog hook's own note, and leaves temp and unrelated files alone")
def _():
    with env() as s:
        t = s.tree
        for name in ("all", "git-guard", "doc-guard", "scan-secrets", "gamma-app", "delta-idle"):
            t.put_note(name, "until {}\n".format(now_i() + 600))
        t.put_note("phase-guard", "keep\n")
        t.put_note(".git-guard.tmp1", "until 1\n")
        t.put_note("not-a-catalog-id", "x\n")
        r = s.post("/api/switch-all", {"action": "on"})
        expect(r.status == 200, r.status, r.body[:200])
        expect(t.notes() == [".git-guard.tmp1", "not-a-catalog-id"], "left in the folder:", t.notes())
        body = r.json()
        expect(body["all_off_until"] is None and all(h["state"] in ("on", "not-connected", "outside") for h in body["hooks"]), body["hooks"][:2])


@test("switch-all on: a note that cannot be deleted is 500 write_failed; deletions already done stay done")
def _():
    with env() as s:
        t = s.tree
        for name in ("all", "git-guard", "doc-guard", "worktree-guard"):
            t.put_note(name, "until {}\n".format(now_i() + 600))
        os.makedirs(os.path.join(t.sw, "merge-guard", "inner"))  # the 4th catalog hook: not deletable as a file
        r = s.post("/api/switch-all", {"action": "on"})
        expect_err(r, 500, "write_failed")
        left = t.notes()
        expect("merge-guard" in left, "the blocking entry should remain", left)
        for gone in ("all", "git-guard", "doc-guard", "worktree-guard"):
            expect(gone not in left, gone, "should already have been deleted (part-way failure keeps the safe direction)", left)


# ------------------------------------------------------------------ write_failed, log, log_failed, concurrency

@test("write_failed: a note that cannot be replaced or deleted is 500, the old state stays, and no temp file is left")
def _():
    with env() as s:
        t = s.tree
        os.makedirs(t.sw)
        os.chmod(t.sw, 0o700)
        for name in ("doc-guard", "all"):  # a non-empty folder where the note file belongs: the final rename must fail
            os.makedirs(os.path.join(t.sw, name, "inner"))
        before = t.snapshot()
        for r in (s.switch("doc-guard", "off"), s.switch("doc-guard", "keep"), s.switch("doc-guard", "on"),
                  s.post("/api/switch-all", {"action": "off"})):
            expect_err(r, 500, "write_failed")
        expect(t.snapshot() == before, "old state must stay, with no temp file left:", t.notes())


@test("write_failed: a switches 'folder' that is really a file is 500 and the file is untouched")
def _():
    with env() as s:
        os.makedirs(os.path.join(s.tree.hooks, "state"))
        with open(s.tree.sw, "w") as handle:
            handle.write("not a folder\n")
        before = s.tree.snapshot()
        expect_err(s.switch("git-guard", "off"), 500, "write_failed")
        expect_err(s.post("/api/switch-all", {"action": "off"}), 500, "write_failed")
        expect(s.tree.snapshot() == before, "something changed")


@test("write_failed: a state folder that cannot get a switches folder is 500 and creates nothing")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root: a read-only folder does not stop a write")
    with env() as s:
        state = os.path.join(s.tree.hooks, "state")
        os.mkdir(state)
        os.chmod(state, 0o500)
        try:
            expect_err(s.switch("git-guard", "off"), 500, "write_failed")
            expect(os.listdir(state) == [], "something was created:", os.listdir(state))
        finally:
            os.chmod(state, 0o700)


@test("log: every successful flip appends '<epoch> <id|all> <action>' to switches.log; errors append nothing")
def _():
    with env() as s:
        t = s.tree
        before = now_i()
        steps = [("git-guard", "off"), ("doc-guard", "keep"), ("git-guard", "on")]
        for hook_id, action in steps:
            expect(s.switch(hook_id, action).status == 200, hook_id, action)
        expect(s.post("/api/switch-all", {"action": "off"}).status == 200, "all off")
        expect(s.post("/api/switch-all", {"action": "on"}).status == 200, "all on")
        expect_err(s.switch("git-guard", "keep"), 409, "keep_not_allowed")
        expect_err(s.switch("nope", "on"), 400, "bad_request")
        lines = t.log_lines()
        want = ["git-guard off", "doc-guard keep", "git-guard on", "all off", "all on"]
        expect(len(lines) == 5, "log has", len(lines), "lines:", lines)
        for line, expected in zip(lines, want):
            m = re.fullmatch(r"(\d+) (\S+ \S+)", line)
            expect(m and m.group(2) == expected and before - 1 <= int(m.group(1)) <= now_i() + 1, "bad log line", repr(line), "want", expected)
        expect(t.mode(t.logfile) == 0o600, "log mode")


@test("log_failed: an unwritable switches.log still gives 200 with log_failed true, and the flip stays")
def _():
    with env() as s:
        os.makedirs(s.tree.logfile)  # a folder where the log file should be
        r = s.switch("git-guard", "off")
        expect(r.status == 200 and r.json().get("log_failed") is True, r.status, r.body[:200])
        expect(r.json()["hook"]["state"] == "off" and s.tree.note("git-guard") is not None, "the flip must stand")
        r = s.post("/api/switch-all", {"action": "off"})
        expect(r.status == 200 and r.json().get("log_failed") is True, r.status, r.body[:100])
        expect(s.tree.note("all") is not None, "the all note must stand")
        expect(s.get("/api/hooks").json().get("log_failed") is None, "log_failed belongs to flip replies only")


@test("log_failed: a flip whose log write works carries no log_failed flag")
def _():
    with env() as s:
        for r in (s.switch("git-guard", "off"), s.post("/api/switch-all", {"action": "on"})):
            expect(r.status == 200 and not r.json().get("log_failed"), r.body[:120])
        expect(len(s.tree.log_lines()) == 2 and s.tree.note("git-guard") is None, "the flips and their log lines must exist")


@test("write: concurrent flips of different hooks all succeed and leave consistent notes, log and no temp files")
def _():
    with env() as s:
        ids = ["git-guard", "doc-guard", "worktree-guard", "phase-guard", "judge-guard", "live-handoff"]
        results = {}

        def flip(hook_id):
            results[hook_id] = s.switch(hook_id, "off").status

        threads = [threading.Thread(target=flip, args=(h,)) for h in ids]
        for th in threads:
            th.start()
        for th in threads:
            th.join(30)
        expect(results == {h: 200 for h in ids}, results)
        expect(s.tree.notes() == sorted(ids), s.tree.notes())
        expect(len(s.tree.log_lines()) == len(ids), s.tree.log_lines())
        expect(all(h["state"] == "off" for i, h in s.hooks().items() if i in ids), "not all off")


@test("scenarios: off writes until+28800 and state off; keep on git-guard is 409 and writes no file")
def _():
    with env() as s:
        r = s.switch("doc-guard", "off")
        expect(r.status == 200 and r.json()["hook"]["state"] == "off", r.body[:200])
        with no_writes(s):
            expect_err(s.switch("git-guard", "keep"), 409, "keep_not_allowed")
        expect(s.tree.note("git-guard") is None, "git-guard note exists")


@test("scenarios: '../../settings' is 400 and 'create-worktree' is 409, and no file is written anywhere")
def _():
    with env() as s:
        with no_writes(s):
            expect_err(s.switch("../../settings", "off"), 400, "bad_request")
            expect_err(s.switch("create-worktree", "off"), 409, "not_switchable")

if __name__ == "__main__":
    kit.finish(kit.main("server writes"), os.path.abspath(__file__))
