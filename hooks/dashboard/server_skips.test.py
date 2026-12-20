#!/usr/bin/env python3
"""Tests for the skip record in hooks/dashboard/server.py: the `skips` field of GET /api/hooks and POST
/api/switch-all, and the clean-up of old skip files when the server starts. Contract 2, "reading it on the dashboard".
Run: /usr/bin/python3 -I hooks/dashboard/server_skips.test.py        (and again with Homebrew python3)

The file format is built by hand from the spec (Contract 1): <hooks dir>/state/skips/<N>.log, N = epoch seconds
// 2592000, six tab-separated fields. How lines are counted, to the second, is skip_log.test.py's job; this suite
covers what the server does with it: the keys of the body, that a failure never fails a request, that clean-up
runs once, after the port is bound and before the first answer, and never stops the server from starting.

Shared kit: server_testkit.py. SERVER_UNDER_TEST=<path to a server.py> loads a different server.
No script is called server_skips.py, so the commit guard does not run this suite for you: run it by hand.
"""

import importlib.util
import os
import re
import sys
import time

_KIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server_testkit.py")
_spec = importlib.util.spec_from_file_location("server_testkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
sys.modules["server_testkit"] = kit
_spec.loader.exec_module(kit)
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})

PERIOD = 2592000
DAY = 86400
ANSWER_SECONDS = 1.0
MANY_LINES = 300000
OLD_KEYS = {"now", "live", "all_off_until", "categories", "hooks", "counts", "unlisted"}
READY_KEYS = {"days", "by_id", "unreadable", "status", "cleanup"}
FAILED_KEYS = {"status", "cleanup"}


def this_period():
    return now_i() // PERIOD


def skips_dir(tree):
    return os.path.join(tree.hooks, "state", "skips")


def log_file(tree, number):
    return os.path.join(skips_dir(tree), "{}.log".format(number))


def row(when, hook="doc-guard", note="own", event="PreToolUse", session="sess-1", call="toolu_01"):
    return "\t".join((str(when), hook, note, event, session, call)) + "\n"


def put_log(tree, number, text=""):
    os.makedirs(skips_dir(tree), exist_ok=True)
    with open(log_file(tree, number), "w") as handle:
        handle.write(text)


def add_to_log(tree, number, text):
    os.makedirs(skips_dir(tree), exist_ok=True)
    with open(log_file(tree, number), "a") as handle:
        handle.write(text)


def skips_of(srv):
    return srv.state()["skips"]


def names(tree):
    try:
        return sorted(os.listdir(skips_dir(tree)))
    except OSError:
        return None


def stage_old_files(tree):
    """This period's file, the last one and the one before, and a file that only looks like a log."""
    n = this_period()
    for number in (n, n - 1, n - 2):
        put_log(tree, number, row(now_i() - 100))
    with open(os.path.join(skips_dir(tree), "notes.log"), "w") as handle:
        handle.write(row(now_i() - 100))


# ------------------------------------------------------------------ the shape of the body

@test("skips: with no skips folder yet the record is ready and empty, and the clean-up is ok")
def _():
    with env() as s:
        expect(skips_of(s) == {"status": "ready", "days": 30, "by_id": {}, "unreadable": 0, "cleanup": "ok"}, skips_of(s))
        expect(not os.path.exists(os.path.join(s.tree.hooks, "state", "skips")), "reading or starting made the folder")


@test("skips: GET /api/hooks keeps every key it had and gains exactly one, skips")
def _():
    with env() as s:
        expect(set(s.state()) == OLD_KEYS | {"skips"}, sorted(s.state()))
        expect(set(skips_of(s)) == READY_KEYS, sorted(skips_of(s)))


@test("skips: 14 lines for doc-guard in the last 30 days and 3 older ones give a count of 14 and the newest time as last")
def _():
    def prepare(tree):
        n = this_period()
        now = now_i()
        put_log(tree, n, "".join(row(now - 1000 - i) for i in range(14)))
        add_to_log(tree, n - 1, "".join(row(now - 31 * DAY - i) for i in range(3)))
    with env(prepare=prepare) as s:
        got = skips_of(s)
        expect(set(got["by_id"]) == {"doc-guard"}, got)
        expect(got["by_id"]["doc-guard"]["count"] == 14, got)
        expect(abs(got["by_id"]["doc-guard"]["last"] - (now_i() - 1000)) <= 30, got)
        expect(got["unreadable"] == 0 and got["status"] == "ready" and got["days"] == 30, got)
        expect(all(type(v) is int for v in (got["unreadable"], got["days"], got["by_id"]["doc-guard"]["count"],
                                            got["by_id"]["doc-guard"]["last"])), "not all whole numbers:", got)


@test("skips: a damaged line (four fields) is unreadable 1 and changes no hook's count; so does an unknown hook")
def _():
    def prepare(tree):
        now = now_i()
        put_log(tree, this_period(), row(now - 10) + "\t".join((str(now - 20), "doc-guard", "own", "PreToolUse")) + "\n"
                + row(now - 30, "not-a-hook") + row(now - 40, "git-guard"))
    with env(prepare=prepare) as s:
        got = skips_of(s)
        expect(got["unreadable"] == 2, got)
        expect({k: v["count"] for k, v in got["by_id"].items()} == {"doc-guard": 1, "git-guard": 1}, got)


@test("skips: dates are judged on the server's own clock: 30 s ahead counts, 600 s ahead is unreadable")
def _():
    def prepare(tree):
        now = now_i()
        put_log(tree, this_period(), row(now + 30) + row(now + 600, "git-guard"))
    with env(prepare=prepare) as s:
        got = skips_of(s)
        expect(set(got["by_id"]) == {"doc-guard"} and got["unreadable"] == 1, got)


@test("skips: the record is read afresh on every request: a line written after the server started shows at once")
def _():
    with env() as s:
        expect(skips_of(s)["by_id"] == {}, "start empty")
        add_to_log(s.tree, this_period(), row(now_i() - 5))
        expect(skips_of(s)["by_id"]["doc-guard"]["count"] == 1, skips_of(s))
        add_to_log(s.tree, this_period(), row(now_i() - 4) + row(now_i() - 3, "git-guard"))
        got = skips_of(s)["by_id"]
        expect(got["doc-guard"]["count"] == 2 and got["git-guard"]["count"] == 1, got)


@test("skips: a last line still being written is not counted and does not break the reply")
def _():
    def prepare(tree):
        put_log(tree, this_period(), row(now_i() - 10) + str(now_i() - 5) + "\tdoc-gu")
    with env(prepare=prepare) as s:
        got = skips_of(s)
        expect(got["status"] == "ready" and got["by_id"]["doc-guard"]["count"] == 1 and got["unreadable"] == 0, got)


@test("skips: reading the record writes nothing")
def _():
    def prepare(tree):
        put_log(tree, this_period(), row(now_i() - 10) + "junk\n")
    with env(prepare=prepare) as s:
        s.state()
        with no_writes(s):
            s.state()
            s.get("/")
    with env() as s:  # and with no skips folder at all: reading must not make one
        with no_writes(s):
            s.state()


# ------------------------------------------------------------------ the record cannot be read

def _fault_fifo_this(tree):
    put_log(tree, this_period() - 1, row(now_i() - 10))
    os.makedirs(skips_dir(tree), exist_ok=True)
    os.mkfifo(log_file(tree, this_period()))


def _fault_fifo_last(tree):
    put_log(tree, this_period(), row(now_i() - 10))
    os.mkfifo(log_file(tree, this_period() - 1))


def _fault_link(tree):
    put_log(tree, this_period(), row(now_i() - 10))
    elsewhere = os.path.join(tree.base, "elsewhere")
    os.makedirs(elsewhere)
    real = os.path.join(elsewhere, "real.log")
    with open(real, "w") as handle:
        handle.write(row(now_i() - 10))
    os.unlink(log_file(tree, this_period()))
    os.symlink(real, log_file(tree, this_period()))


def _fault_no_permission(tree):
    put_log(tree, this_period(), row(now_i() - 10))
    os.chmod(log_file(tree, this_period()), 0o000)


def _fault_folder(tree):
    put_log(tree, this_period() - 1, row(now_i() - 10))
    os.makedirs(log_file(tree, this_period()))


FAULTS = [("a named pipe this period", _fault_fifo_this), ("a named pipe last period", _fault_fifo_last),
          ("a link to a good log", _fault_link), ("a file without read permission", _fault_no_permission),
          ("a folder in a log's place", _fault_folder)]


@test("unreadable record: a pipe, a link, a file without permission or a folder gives 200 within 1 second, status failed, no counts")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root: permission faults cannot be made")
    for label, fault in FAULTS:
        with env(prepare=fault) as s:
            started = time.time()
            r = s.get("/api/hooks")
            took = time.time() - started
            expect(r.status == 200, label, "answered", r.status, r.body[:120])
            expect(took < ANSWER_SECONDS, label, "took", round(took, 2), "seconds")
            got = r.json()["skips"]
            expect(set(got) == FAILED_KEYS and got["status"] == "failed" and got["cleanup"] == "ok", label, got)
            expect(len(r.json()["hooks"]) == len(IDS), label, "the rest of the body is still there")


@test("unreadable record: a link for skips, or skips that is a file or a pipe, is failed for the record and for the clean-up")
def _():
    def link(tree):
        elsewhere = os.path.join(tree.base, "elsewhere")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "{}.log".format(this_period())), "w") as handle:
            handle.write(row(now_i() - 10))
        os.makedirs(os.path.dirname(skips_dir(tree)), exist_ok=True)
        os.symlink(elsewhere, skips_dir(tree))

    def plain_file(tree):
        os.makedirs(os.path.dirname(skips_dir(tree)), exist_ok=True)
        with open(skips_dir(tree), "w") as handle:
            handle.write(row(now_i() - 10))

    def pipe(tree):
        os.makedirs(os.path.dirname(skips_dir(tree)), exist_ok=True)
        os.mkfifo(skips_dir(tree))

    for label, prepare in (("a link", link), ("a file", plain_file), ("a named pipe", pipe)):
        with env(prepare=prepare) as s:
            started = time.time()
            got = skips_of(s)
            expect(time.time() - started < ANSWER_SECONDS, label, "was slow")
            expect(got == {"status": "failed", "cleanup": "failed"}, label, got)


@test("unreadable record: switching everything off still succeeds, and its body says the record failed")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root")
    with env(prepare=_fault_no_permission) as s:
        r = s.post("/api/switch-all", {"action": "off"})
        expect(r.status == 200, r.status, r.body[:200])
        expect(r.json()["skips"]["status"] == "failed", r.json()["skips"])
        expect(s.tree.note("all") is not None, "the all-off note was not written")


# ------------------------------------------------------------------ switch-all returns the record too

@test("switch-all: its body has the same skips as GET /api/hooks, off and on; switch (one hook) has none")
def _():
    def prepare(tree):
        put_log(tree, this_period(), row(now_i() - 10) + row(now_i() - 20, "git-guard"))
    with env(prepare=prepare) as s:
        for action in ("off", "on"):
            r = s.post("/api/switch-all", {"action": action})
            expect(r.status == 200, action, r.status, r.body[:200])
            body = r.json()
            expect("skips" in body, action, "no skips in", sorted(body))
            expect(body["skips"] == skips_of(s), action, body["skips"], skips_of(s))
            expect(body["skips"]["by_id"]["doc-guard"]["count"] == 1, body["skips"])
            expect(set(body) == OLD_KEYS | {"skips"}, action, sorted(body))
        r = s.switch("doc-guard", "off")
        expect(r.status == 200 and "skips" not in r.json() and set(r.json()) == {"hook"}, sorted(r.json()))


# ------------------------------------------------------------------ clean-up at start

@test("clean-up: only the numbered file older than the previous period is deleted; skips.cleanup is ok")
def _():
    with env(prepare=stage_old_files) as s:
        n = this_period()
        expect(names(s.tree) == sorted(["{}.log".format(n), "{}.log".format(n - 1), "notes.log"]), names(s.tree))
        expect(skips_of(s)["cleanup"] == "ok", skips_of(s))
        expect(skips_of(s)["status"] == "ready", skips_of(s))


@test("clean-up: it has happened before the very first answer, not some time after")
def _():
    with env(prepare=stage_old_files, start=False) as s:
        n = this_period()
        old = log_file(s.tree, n - 2)
        expect(os.path.exists(old), "the old file should exist before the server starts")
        s.start()
        expect(not os.path.exists(old), "the first answer was given while the old file was still there")


@test("clean-up: runs once, at start; an old file that appears later is left")
def _():
    with env() as s:
        late = log_file(s.tree, this_period() - 3)
        put_log(s.tree, this_period() - 3, row(now_i() - 100 * DAY))
        for _i in range(3):
            s.state()
        expect(os.path.exists(late), "a request deleted a file")
        expect(skips_of(s)["cleanup"] == "ok", skips_of(s))


@test("clean-up: a server that cannot bind its port deletes nothing")
def _():
    with env(prepare=stage_old_files, start=False) as s:
        with Listener(header=None) as other:
            rc, _out, err = run_cli(s.tree, ["--no-open", "--port", str(other.port)])
        expect(rc == 1, "rc", rc, err)
        expect(os.path.exists(log_file(s.tree, this_period() - 2)), "files were deleted by a server that never had its port")


@test("clean-up: there is no skips folder yet and nothing is made")
def _():
    with env() as s:
        expect(skips_of(s)["cleanup"] == "ok", skips_of(s))
        expect(not os.path.exists(os.path.join(s.tree.hooks, "state", "skips")), "folder created")


def _old_file_in_unlistable(tree):
    stage_old_files(tree)
    os.chmod(skips_dir(tree), 0o300)


def _old_file_in_undeletable(tree):
    stage_old_files(tree)
    os.chmod(skips_dir(tree), 0o500)


@test("clean-up fails: skips that cannot be listed, or does not allow deleting, still starts the server with cleanup failed")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root: permissions do not stop it")
    for label, prepare in (("cannot be listed", _old_file_in_unlistable), ("does not allow deleting", _old_file_in_undeletable)):
        with env(prepare=prepare) as s:
            r = s.get("/api/hooks")
            expect(r.status == 200, label, r.status)
            got = r.json()["skips"]
            expect(got["cleanup"] == "failed", label, got)
            expect(os.path.exists(log_file(s.tree, this_period() - 2)), label, "the old file went anyway")
    with env(prepare=_old_file_in_undeletable) as s:
        got = skips_of(s)
        expect(got["status"] == "ready" and got["by_id"]["doc-guard"]["count"] >= 1, "the record itself is still read:", got)


@test("clean-up fails: it stays failed for the whole run and the server still switches hooks")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root")
    with env(prepare=_old_file_in_undeletable) as s:
        for _i in range(3):
            expect(skips_of(s)["cleanup"] == "failed", skips_of(s))
        expect(s.switch("git-guard", "off").status == 200, "a flip must still work")


@test("clean-up fails: a linked skips folder is left alone, and skips.status and skips.cleanup are both failed")
def _():
    def prepare(tree):
        elsewhere = os.path.join(tree.base, "elsewhere")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "{}.log".format(this_period() - 2)), "w") as handle:
            handle.write(row(now_i() - 100 * DAY))
        os.makedirs(os.path.dirname(skips_dir(tree)), exist_ok=True)
        os.symlink(elsewhere, skips_dir(tree))
    with env(prepare=prepare) as s:
        old = os.path.join(s.tree.base, "elsewhere", "{}.log".format(this_period() - 2))
        expect(os.path.exists(old), "the file behind the link was deleted")
        expect(skips_of(s) == {"status": "failed", "cleanup": "failed"}, skips_of(s))


@test("clean-up fails: a regular file in skips's place, a pipe, and an old file that is a link or a folder never stop the start")
def _():
    def link_and_folder(tree):
        n = this_period()
        put_log(tree, n, row(now_i() - 10))
        target = os.path.join(tree.base, "precious")
        with open(target, "w") as handle:
            handle.write("precious\n")
        os.symlink(target, log_file(tree, n - 2))
        os.makedirs(log_file(tree, n - 3))
        os.mkfifo(log_file(tree, n - 4))
    with env(prepare=link_and_folder) as s:
        n = this_period()
        got = skips_of(s)
        expect(got["status"] == "ready" and got["cleanup"] == "ok", got)
        expect(names(s.tree) == sorted("{}.log".format(x) for x in (n, n - 2, n - 3, n - 4)), names(s.tree))
        expect(os.path.exists(os.path.join(s.tree.base, "precious")), "the link's target was deleted")


# ------------------------------------------------------------------ speed, and the header

@test("speed: GET /api/hooks answers within 1 second with 300,000 log lines")
def _():
    def prepare(tree):
        now = now_i()
        rows = ["{}\t{}\town\tPreToolUse\tsession-{}\ttoolu_{}\n".format(now - 1 - (i % 100000), "doc-guard" if i % 3 else "git-guard", i % 40, i)
                for i in range(MANY_LINES)]
        put_log(tree, this_period(), "".join(rows))
    with env(prepare=prepare) as s:
        best = None
        for _i in range(3):
            started = time.time()
            r = s.get("/api/hooks")
            took = time.time() - started
            best = took if best is None else min(best, took)
            expect(r.status == 200, r.status)
        got = r.json()["skips"]
        print("     (GET /api/hooks with 300,000 lines: best of 3 = {:.2f} s)".format(best))
        expect(sum(v["count"] for v in got["by_id"].values()) == MANY_LINES and got["unreadable"] == 0, got["unreadable"])
        expect(best < ANSWER_SECONDS, "best of 3 took", round(best, 2), "seconds")


@test("header: server.py no longer claims it writes only the switch notes with one log line per flip, and names the skip files")
def _():
    with open(SERVER_PATH, encoding="utf-8") as handle:
        source = handle.read()
    header = source.split('"""', 2)[1]
    flat = re.sub(r"\s+", " ", header)
    expect("writes only the switch notes" not in flat, "the header still says it writes only the switch notes")
    expect("one log line per flip" not in flat or "skip" in flat, "the header still has the old claim")
    expect("state/skips" in flat and ("delete" in flat.lower()), "the header does not say it deletes old skip files:", flat[:400])


if __name__ == "__main__":
    kit.finish(kit.main("server skips"), os.path.abspath(__file__))
