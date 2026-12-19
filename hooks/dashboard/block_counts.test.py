#!/usr/bin/env python3
"""Tests for hooks/dashboard/block_counts.py, the refusal counter behind the hook dashboard's `counts`:
what a refusal is, de-duplication by tool_use_id, the 30-day window, undated lines, offsets, totals, file
walking, and "only numbers leave the scanner". Sibling suite: block_counts_attribution.test.py (labels, the
three attribution rules, PATTERNS evidence). Shared kit: block_counts_testkit.py.
Run: /usr/bin/python3 -I hooks/dashboard/block_counts.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-dashboard.md, "Contract 4 -- the server" (the `counts` paragraphs); pinned details:
the task-5 contract, section "block_counts.py".
BLOCK_COUNTS_UNDER_TEST=<path to a block_counts.py> loads a different module (to falsify the suite against a
stub); a run against an override never writes a test marker. A module that is missing or does not import
turns every test red, it does not stop the suite with 0 tests.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import importlib.util
import os
import sys

_KIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "block_counts_testkit.py")
_spec = importlib.util.spec_from_file_location("block_counts_testkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
sys.modules["block_counts_testkit"] = kit
_spec.loader.exec_module(kit)

# The kit's names (helpers, constants, pinned EVIDENCE) are used bare below, as in the sibling suites.
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k != "Suite"})
import contextlib  # noqa: E402,F401  (used by tests that patch or restrict access)
import json  # noqa: E402,F401
import re  # noqa: E402,F401
import subprocess  # noqa: E402,F401

SUITE = kit.Suite("block_counts", os.path.abspath(__file__))
test = SUITE.test


# ================================================================== module surface

@test("surface: DAYS is 30, PATTERNS maps scan-secrets to a compiled regex, attribute and count_refusals exist")
def _(mod, tmp):
    p = getattr(mod, "PATTERNS", None)
    ok = (getattr(mod, "DAYS", None) == 30 and isinstance(p, dict) and "scan-secrets" in p
          and hasattr(p["scan-secrets"], "match") and callable(getattr(mod, "attribute", None))
          and callable(getattr(mod, "count_refusals", None)))
    return ok, "DAYS={!r} PATTERNS={!r}".format(getattr(mod, "DAYS", None), p)


@test("surface: PATTERNS holds only hooks with captured evidence (scan-secrets, optionally scan-invisible-unicode)")
def _(mod, tmp):
    extra = set(mod.PATTERNS) - PATTERN_ALLOWED
    return (bool(mod.PATTERNS) and not extra and set(mod.PATTERNS) <= KNOWN,
            "patterns for hooks with no pinned evidence or not in the catalog: {}".format(sorted(extra)))


# ================================================================== what is a refusal (count_refusals)

@test("shape: a string-content tool_result error that starts '<event> hook error: [' is one refusal")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(GG, "a")])
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("shape: list content joins the text items with a newline; images are ignored; the start must be first")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(GG, "a", as_list=True),                                         # one text item: counts
        line({"type": "tool_result", "tool_use_id": "b", "is_error": True,
              "content": [{"type": "image", "source": "x"}, {"type": "text", "text": GG}]}),  # image first: counts
        line({"type": "tool_result", "tool_use_id": "c", "is_error": True,
              "content": [{"type": "text", "text": "note"}, {"type": "text", "text": GG}]}),  # starts "note\n": no
        line({"type": "tool_result", "tool_use_id": "d", "is_error": True,
              "content": [{"type": "text", "text": GG}, {"type": "text", "text": "more output"}]}),  # counts
        line({"type": "tool_result", "tool_use_id": "e", "is_error": True, "content": []}),  # nothing: no
    ])
    return same(count(mod, d), exp(3, {"git-guard": 3}))


@test("shape: a list of several text items is joined; items after the first do not change the attribution")
def _(mod, tmp):
    d = workdir(tmp)
    head = "PreToolUse:Bash hook error: [command hook 8]: "
    write_log(d, "p/s.jsonl", [line({"type": "tool_result", "tool_use_id": "a", "is_error": True,
                                     "content": [{"type": "text", "text": head + "git-guard: x"},
                                                 {"type": "text", "text": "git-guard: y"}]})])
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("shape: is_error must be exactly true (false, missing, 'true' and 1 are not refusals)")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(GG, "a", is_error=False), refusal(GG, "b", is_error=None), refusal(GG, "c", is_error="true"),
        refusal(GG, "d", is_error=1), refusal(GG, "e"),
    ])
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("shape: only tool_result blocks count (text, tool_use and typeless blocks carrying the text do not)")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(GG, "a", btype="text"), refusal(GG, "b", btype="tool_use"),
        line({"tool_use_id": "c", "is_error": True, "content": GG}),
        line({"type": "text", "text": GG}),
        refusal(GG, "d"),
    ])
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("shape: the text must START with '\\w+:\\S+ hook error: [' (no leading space, prefix, or look-alike)")
def _(mod, tmp):
    d = workdir(tmp)
    ok_tail = "command hook 8]: git-guard: x"
    bad = [" PreToolUse:Bash hook error: [" + ok_tail, "Error: PreToolUse:Bash hook error: [" + ok_tail,
           "\nPreToolUse:Bash hook error: [" + ok_tail, "PreToolUse:Bash hook failed: [" + ok_tail,
           "PreToolUse hook error: [" + ok_tail, "PreToolUse: hook error: [" + ok_tail,
           "PreToolUse:Bash hook error [" + ok_tail, "PreToolUse:Bash hook error: " + ok_tail,
           "PreToolUse:Bash  hook error: [" + ok_tail]
    good = ["PostToolUse:Write hook error: [" + ok_tail, "PreToolUse:mcp__srv__tool hook error: [" + ok_tail,
            "PreToolUse:Bash hook error: [" + ok_tail]
    lines = [refusal(t, "bad{}".format(i)) for i, t in enumerate(bad)]
    lines += [refusal(t, "good{}".format(i)) for i, t in enumerate(good)]
    write_log(d, "p/s.jsonl", lines)
    return same(count(mod, d), exp(3, {"git-guard": 3}))


@test("shape: lines of the wrong shape are skipped, and the lines after them still count")
def _(mod, tmp):
    d = workdir(tmp)
    text = GG
    junk = [
        "not json at all hook error: [",
        json.dumps([text]), json.dumps(text), json.dumps(12), json.dumps(None), json.dumps(True),
        '{"message": {"content": [{"type": "tool_result", "is_error": true, "content": "PreToolUse:Bash hook error: [x',
        "",
        json.dumps({"timestamp": iso(NOW), "content": [block(text, "t1")]}),                    # no message
        json.dumps({"timestamp": iso(NOW), "message": "x", "content": [block(text, "t2")]}),    # message not an object
        json.dumps({"timestamp": iso(NOW), "message": {"content": text}}),                      # content a string
        json.dumps({"timestamp": iso(NOW), "message": {"content": {"type": "tool_result"}}}),   # content an object
        json.dumps({"timestamp": iso(NOW), "message": {"content": [None, 3, "x", [block(text, "t3")]]}}),
        json.dumps({"timestamp": iso(NOW), "toolUseResult": block(text, "t4")}),                # wrong place
        json.dumps({"timestamp": iso(NOW), "message": {"role": "user", "content": [block(text, "t5")]}}),
    ]
    write_log(d, "p/s.jsonl", junk)
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("shape: every refusal block in one message is counted, each by its own tool_use_id")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [line([block(GG, "a"), block(PS, "b"), block(UN, "c"),
                                     {"type": "text", "text": "hello"}, block("fine", "d", is_error=False)])])
    return same(count(mod, d), exp(3, {"git-guard": 1, "phase-guard": 1}, 0, 1))


# ================================================================== de-duplication by tool_use_id

@test("dedupe: the same tool_use_id twice in one file, or across files and subagent folders, counts once")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p1/s.jsonl", [refusal(GG, "same"), refusal(GG, "same"), refusal(GG, "other")])
    write_log(d, "p2/s2.jsonl", [refusal(GG, "same")])
    write_log(d, "p1/s/subagents/agent-1.jsonl", [refusal(GG, "same"), refusal(PS, "ph")])
    return same(count(mod, d), exp(3, {"git-guard": 2, "phase-guard": 1}))


@test("dedupe: a block without a string tool_use_id counts once per occurrence")
def _(mod, tmp):
    d = workdir(tmp)
    lines = [refusal(GG, None), refusal(GG, None), refusal(GG, 7), refusal(GG, 7)]
    lines.append(line({"type": "tool_result", "tool_use_id": None, "is_error": True, "content": GG}))
    lines.append(line({"type": "tool_result", "tool_use_id": ["x"], "is_error": True, "content": GG}))
    write_log(d, "p/s.jsonl", lines)
    return same(count(mod, d), exp(6, {"git-guard": 6}))


@test("dedupe: the earliest valid timestamp of an ID decides; an old first sighting leaves the call out")
def _(mod, tmp):
    d = workdir(tmp)
    old, inside, future = iso(CUTOFF - 10), iso(NOW - DAY), iso(NOW + 5 * DAY)
    write_log(d, "p/a.jsonl", [refusal(GG, "A", ts=inside), refusal(GG, "A", ts=old)])         # earliest old: out
    write_log(d, "p/b.jsonl", [refusal(GG, "B", ts=future), refusal(GG, "B", ts=inside)])      # earliest inside
    write_log(d, "p/c.jsonl", [refusal(GG, "C", ts=old), refusal(GG, "C", ts=old)])            # out
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("dedupe: undated only when no occurrence is dated; a bad stamp next to a good one is ignored")
def _(mod, tmp):
    d = workdir(tmp)
    ins, old = iso(NOW - DAY), iso(CUTOFF - 5)
    write_log(d, "p/a.jsonl", [refusal(GG, "U1", ts=None), refusal(GG, "U1", ts="garbage")])     # undated
    write_log(d, "p/b.jsonl", [refusal(GG, "D1", ts=None), refusal(GG, "D1", ts=ins)])          # dated, in
    write_log(d, "p/c.jsonl", [refusal(GG, "D2", ts=None), refusal(GG, "D2", ts=old)])          # dated, out
    write_log(d, "p/d.jsonl", [refusal(GG, "D3", ts="nope"), refusal(GG, "D3", ts=ins)])        # dated, in
    return same(count(mod, d), exp(2, {"git-guard": 2}, 1, 0))


# ================================================================== the 30-day window

@test("window: a stamp exactly at now - 30 days counts; one second (or one millisecond) older does not")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(GG, "at", ts=iso(CUTOFF)), refusal(GG, "old1", ts=iso(CUTOFF - 1)),
        refusal(GG, "oldms", ts=iso(CUTOFF - 0.001)), refusal(GG, "new1", ts=iso(CUTOFF + 1)),
        refusal(GG, "newms", ts=iso(CUTOFF + 0.001)), refusal(GG, "now", ts=iso(NOW)),
    ])
    return same(count(mod, d), exp(4, {"git-guard": 4}))


@test("window: future stamps count, however far ahead")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(GG, "f1", ts=iso(NOW + 1)), refusal(GG, "f2", ts=iso(NOW + 400 * DAY)),
                               refusal(PS, "f3", ts=iso(NOW + 4000 * DAY))])
    return same(count(mod, d), exp(3, {"git-guard": 2, "phase-guard": 1}))


@test("window: the days argument moves the edge and is echoed; the default is 30 and equals DAYS")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(GG, "a", ts=iso(NOW - 7 * DAY)), refusal(GG, "b", ts=iso(NOW - 7 * DAY - 1)),
        refusal(GG, "c", ts=iso(NOW - 1 * DAY)), refusal(GG, "d", ts=iso(NOW - 20 * DAY)),
    ])
    r7, r1, r30, rdefault = (count(mod, d, days=7), count(mod, d, days=1), count(mod, d, days=30), count(mod, d))
    ok = (r7 == exp(2, {"git-guard": 2}, days=7) and r1 == exp(1, {"git-guard": 1}, days=1)
          and r30 == exp(4, {"git-guard": 4}, days=30) and rdefault == r30 and rdefault["days"] == mod.DAYS == 30)
    return ok, "7: {!r}\n1: {!r}\n30: {!r}\ndefault: {!r}".format(r7, r1, r30, rdefault)


@test("window: now may be a float; the edge moves with it")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(GG, "a", ts=iso(CUTOFF + 0.5)), refusal(GG, "b", ts=iso(CUTOFF + 0.4)),
                               refusal(GG, "c", ts=iso(CUTOFF + 0.6))])
    got = count(mod, d, now=NOW + 0.5)
    return same(got, exp(2, {"git-guard": 2}))


@test("window: out-of-window refusals are in no number (not total, not unattributed, not undated)")
def _(mod, tmp):
    d = workdir(tmp)
    old = iso(CUTOFF - DAY)
    write_log(d, "p/s.jsonl", [refusal(GG, "a", ts=old), refusal(UN, "b", ts=old), refusal(SS, "c", ts=old),
                               refusal(GG, "d")])
    return same(count(mod, d), exp(1, {"git-guard": 1}))


# ================================================================== undated

@test("undated: a missing, unparseable, offset-less or non-string stamp is undated, and in no other number")
def _(mod, tmp):
    d = workdir(tmp)
    bad_stamps = [None, "yesterday", "", "2026-12-18T19:06:07", "2026-12-18T19:06:07.123", "2026-12-18",
                  1766000000, 1766000000.5, True, ["2026-12-18T19:06:07Z"], {"a": 1}, "2026-13-45T99:99:99Z"]
    lines = []
    for i, st in enumerate(bad_stamps):
        obj = {"type": "user", "message": {"content": [block(GG if i % 2 else UN, "u{}".format(i))]}}
        if st is not None:
            obj["timestamp"] = st
        lines.append(json.dumps(obj))
    lines.append(json.dumps({"type": "user", "message": {"timestamp": iso(NOW), "content": [block(GG, "nested")]}}))
    lines.append(refusal(GG, "dated"))
    write_log(d, "p/s.jsonl", lines)
    return same(count(mod, d), exp(1, {"git-guard": 1}, len(bad_stamps) + 1, 0))


# ================================================================== offsets

@test("offsets: Z, +00:00, +02:00 and -05:00 stamps are read in their own zone (edge is exact in each)")
def _(mod, tmp):
    bad = []
    for tz in ("Z", "+00:00", "+02:00", "-05:00", "+05:30", "-00:00"):
        for digits in (0, 3, 6):
            d = workdir(tmp)
            write_log(d, "p/s.jsonl", [refusal(GG, "at", ts=iso(CUTOFF, tz, digits)),
                                       refusal(GG, "old", ts=iso(CUTOFF - 1, tz, digits)),
                                       refusal(GG, "new", ts=iso(CUTOFF + 1, tz, digits))])
            got = count(mod, d)
            if got != exp(2, {"git-guard": 2}):
                bad.append("{} digits={}: {!r}".format(tz, digits, got))
    return (not bad, "; ".join(bad))


@test("offsets: dedupe compares instants across zones (a +02:00 stamp that is the earlier instant decides)")
def _(mod, tmp):
    d = workdir(tmp)
    # read as UTC wall time the +02:00 stamp would look 2h LATER than the Z one; as an instant it is earlier, and out
    write_log(d, "p/s.jsonl", [refusal(GG, "x", ts=iso(CUTOFF - 1, "+02:00")), refusal(GG, "x", ts=iso(CUTOFF + 3600, "Z"))])
    return same(count(mod, d), exp(0))


# ================================================================== totals

@test("totals: total = attributed + unattributed, by_id has only non-zero IDs, undated and old are apart")
def _(mod, tmp):
    d = workdir(tmp)
    lines = []
    for i in range(3):
        lines.append(refusal(GG, "g{}".format(i)))
    for i in range(2):
        lines.append(refusal(SS, "s{}".format(i), ts=iso(NOW - 3 * DAY, "+02:00")))
    for i in range(4):
        lines.append(refusal(UN, "x{}".format(i)))
    for i in range(5):
        lines.append(refusal(GG, "u{}".format(i), ts=None))
    for i in range(6):
        lines.append(refusal(GG, "o{}".format(i), ts=iso(CUTOFF - 100)))
    write_log(d, "p/s.jsonl", lines)
    got = count(mod, d)
    ok = (got == exp(9, {"git-guard": 3, "scan-secrets": 2}, 5, 4)
          and got["total"] == sum(got["by_id"].values()) + got["unattributed"])
    return ok, repr(got)


@test("totals: nothing attributable leaves by_id empty and everything in unattributed")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(UN, "a"), refusal(UN, "b"), refusal(frame("x/y/z.sh", "git-guard: q"), "c")])
    return same(count(mod, d), exp(3, {}, 0, 3))


# ================================================================== files

@test("files: every *.jsonl is read at any depth, including subagent folders and hidden names; others are not")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "a/one.jsonl", [refusal(GG, "1")])
    write_log(d, "a/sess/subagents/agent-x.jsonl", [refusal(GG, "2")])
    write_log(d, "b/c/d/e/deep.jsonl", [refusal(GG, "3")])
    write_log(d, "top.jsonl", [refusal(GG, "4")])
    write_log(d, "a/.hidden.jsonl", [refusal(GG, "5")])
    for name in ("a/x.json", "a/x.jsonl.bak", "a/x.txt", "a/jsonl", "a/x.jsonl.gz", "a/x.ndjson"):
        write_log(d, name, [refusal(GG, "no-" + name)])
    return same(count(mod, d), exp(5, {"git-guard": 5}))


@test("files: a directory named like a log, and a file that is not UTF-8 or JSON at all, do not stop the walk")
def _(mod, tmp):
    d = workdir(tmp)
    os.makedirs(os.path.join(d, "a", "looks-like.jsonl"))
    write_log(d, "a/looks-like.jsonl/inner.jsonl", [refusal(GG, "1")])
    with open(os.path.join(d, "a", "garbage.jsonl"), "wb") as fh:
        fh.write(bytes(range(256)) * 40 + b"\x00\x00hook error\xff\xfe\n\n\n")
    with open(os.path.join(d, "a", "empty.jsonl"), "wb"):
        pass
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("files: a symlinked file and a symlinked folder are skipped, a dangling link and a loop are harmless")
def _(mod, tmp):
    d = workdir(tmp)
    outside = workdir(tmp)
    write_log(outside, "ext/linked.jsonl", [refusal(GG, "ext-file")])
    write_log(outside, "extdir/inner.jsonl", [refusal(GG, "ext-dir")])
    write_log(d, "p/real.jsonl", [refusal(GG, "real")])
    os.symlink(os.path.join(outside, "ext", "linked.jsonl"), os.path.join(d, "p", "link.jsonl"))
    os.symlink(os.path.join(outside, "extdir"), os.path.join(d, "p", "linkdir"))
    os.symlink(os.path.join(d, "p", "nowhere.jsonl"), os.path.join(d, "p", "dangling.jsonl"))
    os.symlink(d, os.path.join(d, "p", "loop"))
    return same(count(mod, d), exp(1, {"git-guard": 1}))


@test("files: an unreadable file is skipped and its neighbours are still counted")
def _(mod, tmp):
    if os.geteuid() == 0:
        return True, "root reads everything; nothing to test"
    d = workdir(tmp)
    write_log(d, "p/ok.jsonl", [refusal(GG, "ok")])
    secret = write_log(d, "p/locked.jsonl", [refusal(GG, "locked")])
    with no_access(secret):
        got = count(mod, d)
    return same(got, exp(1, {"git-guard": 1}))


@test("files: an unreadable folder is skipped and the other folders are still counted")
def _(mod, tmp):
    if os.geteuid() == 0:
        return True, "root reads everything; nothing to test"
    d = workdir(tmp)
    write_log(d, "ok/ok.jsonl", [refusal(GG, "ok")])
    write_log(d, "locked/inner.jsonl", [refusal(GG, "locked")])
    with no_access(os.path.join(d, "locked")):
        got = count(mod, d)
    return same(got, exp(1, {"git-guard": 1}))


@test("files: invalid UTF-8 bytes inside a refusal are replaced, not fatal; the refusal still counts")
def _(mod, tmp):
    d = workdir(tmp)
    good = refusal(frame("command hook 8", "git-guard: blocked \u00e9 {}".format("MARK")), "u1")
    raw = good.replace("MARK", "XX").encode("utf-8").replace(b"XX", b"\xff\xfe\xc3(")
    other = refusal(PS, "u2").encode("utf-8")
    junk = b"\xff\xff hook error \xc3\x28\n"
    write_log(d, "p/s.jsonl", [junk, raw, other, junk])
    return same(count(mod, d), exp(2, {"git-guard": 1, "phase-guard": 1}))


@test("files: CRLF line endings and a last line with no newline are read")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/crlf.jsonl", [refusal(GG, "1"), refusal(PS, "2")], newline=b"\r\n")
    write_log(d, "p/nonl.jsonl", [refusal(GG, "3"), refusal(GG, "4")], trailing=False)
    return same(count(mod, d), exp(4, {"git-guard": 3, "phase-guard": 1}))


@test("files: a missing projects_dir, an empty one and one holding no logs all give zeros (days echoed)")
def _(mod, tmp):
    d = workdir(tmp)
    empty = os.path.join(d, "empty")
    os.makedirs(empty)
    os.makedirs(os.path.join(d, "nologs", "x"))
    write_log(d, "nologs/x/readme.txt", [GG])
    got = [count(mod, os.path.join(d, "does-not-exist")), count(mod, empty), count(mod, os.path.join(d, "nologs")),
           count(mod, os.path.join(d, "does-not-exist"), days=9)]
    # a control so an all-zeros stub cannot satisfy this test: a log in the tree is counted
    write_log(d, "nologs/x/real.jsonl", [refusal(GG, "c")])
    control = count(mod, os.path.join(d, "nologs"))
    ok = got[:3] == [exp()] * 3 and got[3] == exp(days=9) and control == exp(1, {"git-guard": 1})
    return ok, "got {!r}, control {!r}".format(got, control)


@test("files: the scan reads the tree and never writes to it")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(GG, "a"), refusal(UN, "b")])
    write_log(d, "p/s/subagents/x.jsonl", [refusal(PS, "c")])
    before = snapshot(d)
    ents_before = sorted(os.path.join(a, n) for a, ds, fs in os.walk(d) for n in ds + fs)
    got = count(mod, d)
    after = snapshot(d)
    ents_after = sorted(os.path.join(a, n) for a, ds, fs in os.walk(d) for n in ds + fs)
    return (before == after and ents_before == ents_after and got["total"] == 3,
            "tree changed or wrong count {!r}".format(got))


# ================================================================== what leaves the scanner

@test("result: exactly the five keys, ints for the numbers, a dict of positive ints, a fresh dict per call")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [refusal(GG, "a"), refusal(UN, "b"), refusal(GG, "c", ts=None)])
    r1 = count(mod, d)
    r1["by_id"]["x"] = 9
    r1["total"] = 99
    r2 = count(mod, d)
    types_ok = all(type(r2[k]) is int for k in ("days", "total", "undated", "unattributed")) \
        and isinstance(r2["by_id"], dict) and all(type(v) is int and v >= 1 for v in r2["by_id"].values())
    return (set(r2) == RESULT_KEYS and types_ok and r2 == exp(2, {"git-guard": 1}, 1, 1),
            "keys {} / {!r}".format(sorted(r2), r2))


@test("result: no log text, file name, folder name or tool_use_id appears anywhere in the result")
def _(mod, tmp):
    d = workdir(tmp)
    m = "ZQXMARKER7731"
    lines = [
        refusal(frame("command hook 8", "git-guard: {} secret text".format(m)), "tid-" + m),
        refusal(frame("command hook 9", "{} unknown words".format(m)), "tid2-" + m),
        refusal(frame("command hook 13", "/tmp/{}/a.txt:3: possible secret [AWS access key id]".format(m),
                      "PreToolUse:Write"), "tid3"),
        refusal(frame("$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/{}.sh".format(m), "x"), "tid4"),
        refusal(frame("{}-label".format(m), "{}-id: y".format(m)), "tid5", ts=None),
    ]
    write_log(d, "proj-{}/sess-{}.jsonl".format(m, m), lines)
    got = count(mod, d)
    want = exp(4, {"git-guard": 1, "scan-secrets": 1}, 1, 2)
    flat = repr(got) + json.dumps(got) + str(sorted(got))
    return (got == want and m not in flat and "tid" not in flat, "result {!r}".format(got))


@test("result: an unknown ID, a script that is not in the catalog, or an unlisted pattern never becomes a by_id key")
def _(mod, tmp):
    d = workdir(tmp)
    write_log(d, "p/s.jsonl", [
        refusal(frame("command hook 8", "leakid-xyz: blocked"), "a"),
        refusal(frame("$HOME/.claude/hooks/leakscript.sh", "git-guard: x"), "b"),
        refusal(GG, "c"),
    ])
    got = count(mod, d, known={"git-guard"})
    got2 = count(mod, d, known=set())
    return (got == exp(3, {"git-guard": 1}, 0, 2) and got2 == exp(3, {}, 0, 3)
            and "leak" not in repr(got) + repr(got2), "{!r} {!r}".format(got, got2))


_rc = SUITE.main()
if _rc == 0 and kit.MODULE_PATH == kit.DEFAULT_MODULE:
    # A green run against the real module records the receipt; an override run never does.
    subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", SUITE.self_path], cwd=kit.ROOT, check=True)
sys.exit(_rc)
