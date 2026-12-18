#!/usr/bin/env python3
"""Tests for hooks/dashboard/block_counts.py, part 2: how a refusal's label ends, the three attribution rules in
order (script path in the label, `<ID>:` after it, PATTERNS), and the PATTERNS evidence. For each hook whose
refusal text does not start with `<ID>:` the real stderr text is pinned in block_counts_testkit.py (EVIDENCE)
with where it came from; the suite shows PATTERNS maps it to its hook and that no hook's pattern matches any
other hook's text. Repo tests (names start "repo") check that the pinned evidence still agrees with the real
catalog and scripts. Sibling suite: block_counts.test.py. Shared kit: block_counts_testkit.py.
Run: /usr/bin/python3 -I hooks/dashboard/block_counts_attribution.test.py   (and again with Homebrew python3)

BLOCK_COUNTS_UNDER_TEST=<path to a block_counts.py> loads a different module; a run against an override never
writes a test marker. A module that is missing or does not import turns every test red.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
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

SUITE = kit.Suite("block_counts_attribution", os.path.abspath(__file__))
test = SUITE.test


@test("label: a label ends at the first ']: ', and later brackets in the output are not part of it")
def _(mod, tmp):
    cases = [
        (frame("command hook 8", "git-guard: refused [a/b/phase-guard.sh]: see [c]: d"), "git-guard"),
        (frame("command hook 8", "git-guard: a [b]: c"), "git-guard"),
        (frame("command hook 8", "not-an-id: x]: git-guard: y"), None),   # the rest is never re-split
    ]
    bad = ["{!r} -> {!r}".format(t[:70], attr(mod, t)) for t, want in cases if attr(mod, t) != want]
    return (not bad, "; ".join(bad))


@test("label: a label may contain '[ ... ]' (the Orca-style command) and still ends at its own ']: '")
def _(mod, tmp):
    orca = ("if [ -f \"$HOME/.orca/agent-hooks/claude-hook.sh\" ] && [ -x \"$HOME/.orca/agent-hooks/"
            "claude-hook.sh\" ]; then /bin/sh \"$HOME/.orca/agent-hooks/claude-hook.sh\"; fi")
    short = "if [ -f x ]; then /bin/sh y; fi"
    bad = []
    for label in (orca, short):
        for rest in ("git-guard: x", "plain words", ""):
            got = attr(mod, frame(label, rest))
            if got is not None:            # rule 1 names a script that is not a hook: None, no fall-through
                bad.append("{!r}/{!r} -> {!r}".format(label[:20], rest[:12], got))
    # and the label's own brackets must not end the label early: the path after '[ -f y ]' is read
    got = attr(mod, frame("x [ -f y ] $HOME/.claude/hooks/git-guard.sh", "phase-guard: y"))
    if got != "git-guard":
        bad.append("bracketed label with a hook path -> {!r}".format(got))
    return (not bad, "; ".join(bad))


@test("label: a ']' that ends the text, or is followed by a newline, also ends the label")
def _(mod, tmp):
    lab = "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/git-guard.sh"
    t_end = "PreToolUse:Bash hook error: [{}]".format(lab)
    t_nl = "PreToolUse:Bash hook error: [{}]\nphase-guard: later".format(lab)
    got = (attr(mod, t_end), attr(mod, t_nl))
    return got == ("git-guard", "git-guard"), "got {!r}".format(got)


@test("label: an unterminated or empty refusal is None, never an error")
def _(mod, tmp):
    cases = ["PreToolUse:Bash hook error: [command hook 8", "PreToolUse:Bash hook error: [", "", "plain text",
             "PreToolUse:Bash hook error: [command hook 8]: ", frame("command hook 8", ""),
             "Error: " + GG, " " + GG, "Error: " + frame(path_label("git-guard"), "x")]  # not a refusal start
    bad = ["{!r} -> {!r}".format(t, attr(mod, t)) for t in cases if attr(mod, t) is not None]
    # a control so that "always None" cannot pass
    ok = attr(mod, GG) == "git-guard"
    return (ok and not bad, "; ".join(bad) or "control (git-guard refusal) was not attributed")


# ================================================================== rule 1: a script path in the label

@test("rule 1: '$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/git-guard.sh' is git-guard")
def _(mod, tmp):
    t = frame("$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/git-guard.sh", "x")
    return attr(mod, t) == "git-guard", repr(attr(mod, t))


@test("rule 1: every catalog hook's launcher label ('run-hook.sh <script>') attributes to that hook")
def _(mod, tmp):
    bad = []
    for hid in sorted(KNOWN):
        if not SCRIPT_OF[hid].endswith(".sh"):
            continue                                    # outside hooks have prose, not a script path
        got = attr(mod, frame(path_label(hid), "garbled output"))
        if got != hid:
            bad.append("{} -> {!r}".format(hid, got))
    return (not bad, "; ".join(bad))


@test("rule 1: the ID is the basename without a trailing .sh, arguments after the path are ignored")
def _(mod, tmp):
    cases = [
        ("$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/handoff/proactive-handoff.sh save", "proactive-handoff"),
        ("$HOME/.claude/hooks/git-guard.sh", "git-guard"),                  # direct, no launcher
        ("/some/where/hooks/git-guard", "git-guard"),                       # no .sh at all
        ("${HOME}/.claude/hooks/phase-guard.sh", "phase-guard"),
        ("~/.claude/hooks/run-hook.sh ~/.claude/hooks/handoff/pre-compact.sh", "pre-compact"),
        ("/usr/bin/env FOO=1 $HOME/.claude/hooks/git-guard.sh", None),      # first path-word is env: no guess
    ]
    bad = []
    for label, want in cases:
        got = attr(mod, frame(label, "x"))
        if got != want:
            bad.append("{!r} -> {!r} (want {!r})".format(label, got, want))
    return (not bad, "; ".join(bad))


@test("rule 1: a label path wins over a '<ID>:' in the output and over a pattern match")
def _(mod, tmp):
    lab = path_label("git-guard")
    got = [attr(mod, frame(lab, "phase-guard: x")),
           attr(mod, frame(lab, "/tmp/a.txt:3: possible secret [AWS access key id]"))]
    return got == ["git-guard", "git-guard"], "got {!r}".format(got)


@test("rule 1: a path naming a script that is not a catalog ID gives None and never falls through")
def _(mod, tmp):
    bad = []
    unknown = "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/not-a-hook.sh"
    for rest in ("git-guard: x", "/tmp/a.txt:3: possible secret [AWS access key id]", "words"):
        got = attr(mod, frame(unknown, rest))
        if got is not None:
            bad.append("{!r} -> {!r}".format(rest[:30], got))
    for label in ('"$CLAUDE_PROJECT_DIR/.claude/hooks/unicode-scan.sh"', "/bin/sh y", "x/y.py"):
        got = attr(mod, frame(label, "git-guard: x"))
        if got is not None:
            bad.append("{!r} -> {!r}".format(label, got))
    return (not bad, "; ".join(bad))


@test("rule 1: a known script whose ID is missing from known_ids is None, and known_ids may be any container")
def _(mod, tmp):
    t = frame(path_label("git-guard"), "git-guard: x")
    got = [attr(mod, t, known={"phase-guard"}), attr(mod, t, known=["git-guard"]),
           attr(mod, t, known=("git-guard",)), attr(mod, t, known=frozenset({"git-guard"})),
           attr(mod, t, known=set())]
    return got == [None, "git-guard", "git-guard", "git-guard", None], "got {!r}".format(got)


@test("rule 1: only the label is searched for a path, not the output after it")
def _(mod, tmp):
    t = frame("command hook 8", "git-guard: wrote /usr/local/hooks/phase-guard.sh and $HOME/x/dependency-guard.sh")
    return attr(mod, t) == "git-guard", repr(attr(mod, t))


@test("rule 1: a launcher path on its own ('run-hook.sh' only) is not a script, so rule 2 decides")
def _(mod, tmp):
    t = frame("$HOME/.claude/hooks/run-hook.sh", "git-guard: x")
    return attr(mod, t) == "git-guard", repr(attr(mod, t))


# ================================================================== rule 2: '<ID>:' after the label

@test("rule 2: '<ID>: ...' after '[command hook 8]' attributes to that hook, for every catalog ID")
def _(mod, tmp):
    bad = []
    for hid in sorted(KNOWN):
        got = attr(mod, frame("command hook 8", "{}: something was refused".format(hid)))
        if got != hid:
            bad.append("{} -> {!r}".format(hid, got))
    return (not bad, "; ".join(bad))


@test("rule 2: an ID that is not in known_ids, no colon, odd case, or a leading space is not matched")
def _(mod, tmp):
    cases = [("evil-hook: x", None), ("git-guard blocked", None), (" git-guard: x", None), ("Git-Guard: x", None),
             ("git-guard : x", None), ("the git-guard: x", None), ("something\ngit-guard: x", None),
             ("git-guard:", "git-guard"), ("git-guard:x", "git-guard")]
    bad = []
    for rest, want in cases:
        got = attr(mod, frame("command hook 8", rest))
        if got != want:
            bad.append("{!r} -> {!r} (want {!r})".format(rest, got, want))
    return (not bad, "; ".join(bad))


@test("rule 2: the ID must end at the colon ('git' is not 'git-guard'), and the longer known ID wins")
def _(mod, tmp):
    t = frame("command hook 8", "git-guard: x")
    got = [attr(mod, t, known={"git"}), attr(mod, t, known={"git", "git-guard"}),
           attr(mod, frame("command hook 8", "git: y"), known={"git", "git-guard"}),
           attr(mod, frame("command hook 8", "git: y"), known={"git-guard"}),     # a prefix of a known ID is no ID
           attr(mod, frame("command hook 8", "git-guard-extra: y"), known={"git-guard"})]
    return got == [None, "git-guard", "git", None, None], "got {!r}".format(got)


# ================================================================== rule 3: PATTERNS

@test("rule 3: exactly one matching pattern gives that hook (match anchors at the start of the output)")
def _(mod, tmp):
    one = {"alpha": re.compile(r"needle")}
    both = {"alpha": re.compile(r"needle"), "beta": re.compile(r"need")}
    none = {"alpha": re.compile(r"zzz"), "beta": re.compile(r"yyy")}
    res = []
    with patched_patterns(mod, one):
        res.append(attr(mod, frame("command hook 8", "needle in text"), known={"alpha"}))     # 1 match
        res.append(attr(mod, frame("command hook 8", "hay needle"), known={"alpha"}))         # not at start
    with patched_patterns(mod, both):
        res.append(attr(mod, frame("command hook 8", "needle"), known={"alpha", "beta"}))      # two match
        res.append(attr(mod, frame("command hook 8", "need only"), known={"alpha", "beta"}))   # one match
    with patched_patterns(mod, none):
        res.append(attr(mod, frame("command hook 8", "needle"), known={"alpha", "beta"}))      # zero match
    return res == ["alpha", None, None, "beta", None], "got {!r}".format(res)


@test("rule 3: a pattern's hook that is not in known_ids is never returned")
def _(mod, tmp):
    with patched_patterns(mod, {"alpha": re.compile(r"needle")}):
        got = attr(mod, frame("command hook 8", "needle"), known={"beta"})
    return got is None, repr(got)


@test("rule 3: a '<ID>:' start (rule 2) beats a pattern that would also match")
def _(mod, tmp):
    with patched_patterns(mod, {"phase-guard": re.compile(r"git-guard: ")}):
        got = attr(mod, frame("command hook 8", "git-guard: x"))
    return got == "git-guard", repr(got)


@test("rule 3: the real scan-secrets pattern needs a known_ids that contains scan-secrets")
def _(mod, tmp):
    t = frame("command hook 13", "/tmp/a.txt:3: possible secret [AWS access key id]", "PreToolUse:Write")
    got = [attr(mod, t), attr(mod, t, known=KNOWN - {"scan-secrets"})]
    return got == ["scan-secrets", None], "got {!r}".format(got)


@test("rule 3: text no rule can place is None, including output that only resembles a pattern's hook")
def _(mod, tmp):
    cases = ["words", "possible secret [AWS access key id]",
             "12: possible secret", "/tmp/a.txt:x: possible secret [x]", "unicode-scan: BLOCKED"]
    bad = []
    for rest in cases:
        got = attr(mod, frame("command hook 13", rest, "PreToolUse:Write"))
        if got is not None:
            bad.append("{!r} -> {!r}".format(rest, got))
    return (not bad and attr(mod, SS) == "scan-secrets", "; ".join(bad) or "control did not attribute")


# ================================================================== PATTERNS evidence

@test("evidence: every pinned stderr text, framed as '[command hook N]', is attributed to its own hook")
def _(mod, tmp):
    bad = []
    for hid, event, text, _src in EVIDENCE:
        got = attr(mod, frame("command hook 8", text, event))
        want = hid if (hid != "scan-invisible-unicode" or "scan-invisible-unicode" in mod.PATTERNS) else None
        if got != want:
            bad.append("{} {!r} -> {!r} (want {!r})".format(hid, text[:40], got, want))
    return (not bad, "; ".join(bad))


@test("evidence: ... and framed with the launcher path as the label (not-connected hooks have no such label)")
def _(mod, tmp):
    bad = []
    for hid, event, text, _src in EVIDENCE:
        if hid in ("scan-invisible-unicode", "checkpoint-before-modify", "require-project-standards"):
            continue
        got = attr(mod, frame(path_label(hid), text, event))
        if got != hid:
            bad.append("{} {!r} -> {!r}".format(hid, text[:40], got))
    return (not bad, "; ".join(bad))


@test("evidence: no hook's pattern matches any other hook's pinned text, and each pattern matches its own")
def _(mod, tmp):
    bad = []
    for pid, pat in mod.PATTERNS.items():
        own = [t for h, _e, t, _s in EVIDENCE if h == pid]
        if not own:
            bad.append("pattern {} has no pinned evidence".format(pid))
        for t in own:
            if pat.match(t) is None and not t.startswith(pid + ":"):
                bad.append("{} pattern does not match its own text {!r}".format(pid, t[:40]))
        for hid, _e, t, _s in EVIDENCE:
            if hid != pid and pat.match(t) is not None:
                bad.append("{} pattern also matches {} text {!r}".format(pid, hid, t[:40]))
    return (bool(mod.PATTERNS) and not bad, "; ".join(bad) or "PATTERNS is empty")


@test("evidence: the scan-secrets pattern matches the first line of each of its pinned file-name texts")
def _(mod, tmp):
    pat = mod.PATTERNS.get("scan-secrets")
    texts = [t for h, _e, t, _s in EVIDENCE if h == "scan-secrets" and not t.startswith("scan-secrets:")]
    bad = [t[:40] for t in texts if pat is None or pat.match(t) is None]
    return (len(texts) == 3 and not bad, "no match for {}".format(bad))


@test("evidence: scan-invisible-unicode's text is never taken for scan-secrets (and vice versa)")
def _(mod, tmp):
    iu = [t for h, _e, t, _s in EVIDENCE if h == "scan-invisible-unicode"][0]
    ss = [t for h, _e, t, _s in EVIDENCE if h == "scan-secrets" and not t.startswith("scan-secrets:")][0]
    a = attr(mod, frame("command hook 8", iu, "PreToolUse:Write"))
    b = attr(mod, frame("command hook 8", ss, "PreToolUse:Write"))
    return (a in (None, "scan-invisible-unicode") and b == "scan-secrets", "got {!r}, {!r}".format(a, b))


@test("evidence: a whole tree of one pinned refusal per hook counts end to end, one per hook ID")
def _(mod, tmp):
    d = workdir(tmp)
    lines, want = [], {}
    for i, (hid, event, text, _src) in enumerate(EVIDENCE):
        lines.append(refusal(frame("command hook {}".format(i + 1), text, event), "e{}".format(i)))
    write_log(d, "p/s.jsonl", lines)
    got = count(mod, d)
    for hid, event, text, _src in EVIDENCE:
        if hid == "scan-invisible-unicode" and "scan-invisible-unicode" not in mod.PATTERNS:
            continue
        want[hid] = want.get(hid, 0) + 1
    unattributed = len(EVIDENCE) - sum(want.values())
    return same(got, exp(len(EVIDENCE), want, 0, unattributed))


@test("repo: every EVIDENCE hook ID is in the real catalog")
def _(mod, tmp):
    missing = sorted({h for h, _e, _t, _s in EVIDENCE} - KNOWN)
    miss = evidence_misses(mod)
    return (not missing and not miss, "not in hooks/catalog.json: {}; not attributed: {}".format(missing, miss))


@test("repo: every switchable/always-on hook whose effect blocks or asks has pinned text, or says why not")
def _(mod, tmp):
    have = {h for h, _e, _t, _s in EVIDENCE}
    bad = []
    for h in CATALOG:
        if h["kind"] in ("switchable", "always-on") and h["effect"] in ("blocks", "asks"):
            if h["id"] not in have and h["id"] not in NO_REFUSAL_TEXT:
                bad.append(h["id"])
    stale = sorted(set(NO_REFUSAL_TEXT) - KNOWN)
    miss = evidence_misses(mod)
    return (not bad and not stale and not miss,
            "no pinned refusal text for {}; stale NO_REFUSAL_TEXT {}; not attributed {}".format(bad, stale, miss))


@test("repo: the scripts still print what the evidence says (scan-secrets' 'possible secret [' line, '<ID>:' prefixes)")
def _(mod, tmp):
    bad = []
    with open(os.path.join(HOOKS_DIR, "scan-secrets.sh"), encoding="utf-8") as fh:
        if "possible secret [" not in fh.read():
            bad.append("scan-secrets.sh no longer prints 'possible secret ['")
    libdir = os.path.join(HOOKS_DIR, "lib")
    lib_text = ""
    for name in sorted(os.listdir(libdir)):          # a script may build its message in a helper under lib/
        if name.endswith((".py", ".sh")) and ".test." not in name:
            with open(os.path.join(libdir, name), encoding="utf-8") as fh:
                lib_text += fh.read()
    for hid in sorted({h for h, _e, t, _s in EVIDENCE if t.startswith(h + ":")}):
        with open(os.path.join(HOOKS_DIR, SCRIPT_OF[hid]), encoding="utf-8") as fh:
            if hid + ":" not in fh.read() + lib_text:
                bad.append("{} (and hooks/lib) no longer mention '{}:'".format(SCRIPT_OF[hid], hid))
    bad += evidence_misses(mod)
    return (not bad, "; ".join(bad))


SUITE.run_and_exit()  # the shared kit's runner
