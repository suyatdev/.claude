#!/usr/bin/env python3
"""Unit tests for hook_switches.py, the Python mirror of hooks/run-hook.sh's skip decision.
Run: /usr/bin/python3 -I hooks/lib/hook_switches.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-dashboard.md, "Contract 1 -- the switch". The launcher's own suite
(hooks/run-hook.test.sh) runs the same table, hooks/lib/switch-cases.tsv, against the real launcher; this
suite runs every row through the mirror, so the two cannot disagree without one of them going red.

What it pins, for each row of the table: is_skipped(), hook_switch(...).skipped, read_note() on both notes,
all_off_until(), and the Switch fields kept_off / off_until / applies. Then what a table cannot hold: a clock
that is not a clean non-negative int, no rules file, an unreadable rules file, the rules-file grammar, notes
that are folders / links / unreadable / hold a NUL / are 1 MB, and the hand-written Switch cases.

HOOK_SWITCHES_UNDER_TEST=<path> loads a different module (to falsify the suite against a stub); a run
against an override never writes a test marker.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
DEFAULT_MODULE = os.path.join(_HERE, "hook_switches.py")
MODULE_PATH = os.environ.get("HOOK_SWITCHES_UNDER_TEST") or DEFAULT_MODULE
CASES = os.path.join(_HERE, "switch-cases.tsv")

FAKE_NOW = 1765000000
AHEAD = 28860
MIN_TABLE_ROWS = 150
DEFAULT_RULES = b"# fixture\nt-hook timer\nk-hook keep\n"
RULE_FOR = {"timer": "t-hook", "keep": "k-hook", "none": "n-hook"}
SWITCH_FIELDS = ("rule", "own", "all", "skipped", "kept_off", "off_until", "applies")

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok   -- {}".format(name))
    else:
        failed += 1
        print("FAIL -- {}\n    {}".format(name, detail))


def guarded(name, fn):
    """Run fn() and check it returned True; an exception is a red check, never a crash."""
    try:
        result = fn()
    except Exception as exc:  # a crashing case is red, never a silent skip
        check(name, False, "raised {!r}".format(exc))
        return
    if isinstance(result, tuple):
        check(name, result[0], result[1])
    else:
        check(name, bool(result), "returned {!r}".format(result))


# ------------------------------------------------------------------ module under test

def load_module():
    spec = importlib.util.spec_from_file_location("hook_switches_under_test", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ the table

def expand_now(text):
    def repl(match):
        n = int(match.group(2))
        return str(FAKE_NOW + n if match.group(1) == "+" else FAKE_NOW - n)
    return re.sub(r"\{now([+-])([0-9]+)\}", repl, text)


def unescape(text):
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 1
            out.append({"n": "\n", "r": "\r", "t": "\t", "\\": "\\"}[text[i]])
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def decode_cell(cell):
    """A table column -> the note's bytes, or None for no file at all."""
    if cell == "-":
        return None
    if cell == "EMPTY":
        return b""
    return unescape(expand_now(cell)).encode("utf-8")


def read_table():
    with open(CASES, encoding="utf-8", newline="") as handle:
        text = handle.read()
    rows = []
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        rows.append(line.split("\t"))
    return rows


# ------------------------------------------------------------------ an independent reading of the format

def model_note(data, now):
    """(kind, until) by the written rules, applied to raw bytes. Used only to derive expectations."""
    if data is None:
        return ("missing", None)
    body = data[:-1] if data.endswith(b"\n") else data
    if body == b"keep":
        return ("keep", None)
    match = re.fullmatch(rb"until ([0-9]{1,11})", body)
    if match:
        until = int(match.group(1))
        if now < until <= now + AHEAD:
            return ("until", until)
    return ("doubtful", None)


def model_switch(rule, own_bytes, all_bytes, now):
    own = model_note(own_bytes, now)
    all_ = model_note(all_bytes, now)
    own_counts = rule != "none" and (own[0] == "until" or (own[0] == "keep" and rule == "keep"))
    all_counts = rule != "none" and all_[0] == "until"
    applies = tuple(n for n, c in (("own", own_counts), ("all", all_counts)) if c)
    skipped = bool(applies)
    kept_off = rule == "keep" and own[0] == "keep"
    untils = []
    if own_counts and own[0] == "until":
        untils.append(own[1])
    if all_counts:
        untils.append(all_[1])
    off_until = None if (kept_off or not skipped) else max(untils)
    return {"own": own, "all": all_, "skipped": skipped, "kept_off": kept_off,
            "off_until": off_until, "applies": applies}


# ------------------------------------------------------------------ fixtures

class Fixtures:
    def __init__(self, root):
        self.root = root
        self.count = 0

    def hooks_dir(self, rules=DEFAULT_RULES):
        self.count += 1
        path = os.path.join(self.root, "h{}".format(self.count), "hooks")
        os.makedirs(os.path.join(path, "state", "switches"))
        if rules is not None:
            with open(os.path.join(path, "switch-rules.conf"), "wb") as handle:
                handle.write(rules)
        return path

    @staticmethod
    def note_path(hooks_dir, name):
        return os.path.join(hooks_dir, "state", "switches", name)

    def write_note(self, hooks_dir, name, data):
        if data is None:
            return
        with open(self.note_path(hooks_dir, name), "wb") as handle:
            handle.write(data)

    def scratch_file(self, data):
        self.count += 1
        path = os.path.join(self.root, "f{}".format(self.count))
        with open(path, "wb") as handle:
            handle.write(data)
        return path


def good_note(until_offset=3600):
    return "until {}".format(FAKE_NOW + until_offset).encode("ascii")


# ------------------------------------------------------------------ suites

def test_module_surface(hs, fx):
    guarded("MAX_AHEAD_SECONDS is 28860 (8 h + 60 s)", lambda: hs.MAX_AHEAD_SECONDS == AHEAD)
    guarded("RulesUnreadable is an Exception subclass",
            lambda: isinstance(hs.RulesUnreadable, type) and issubclass(hs.RulesUnreadable, Exception))
    d = fx.hooks_dir()
    fx.write_note(d, "t-hook", good_note())

    def fields():
        sw = hs.hook_switch(d, "t-hook", FAKE_NOW, hs.load_rules(d))
        note = hs.read_note(fx.note_path(d, "t-hook"), FAKE_NOW)
        return (type(sw)._fields == SWITCH_FIELDS and type(note)._fields == ("kind", "until"),
                "Switch fields {!r}, Note fields {!r}".format(type(sw)._fields, type(note)._fields))
    guarded("Switch and Note are named tuples with the contracted field order", fields)

    def types():
        rules = hs.load_rules(d)
        sw = hs.hook_switch(d, "t-hook", FAKE_NOW, rules)
        return (isinstance(rules, dict) and sw.skipped is True and sw.kept_off is False
                and isinstance(sw.applies, tuple) and type(sw.off_until) is int
                and hs.is_skipped(d, "t-hook", FAKE_NOW) is True,
                "rules={!r} switch={!r}".format(rules, sw))
    guarded("load_rules returns a dict; skipped / kept_off / is_skipped are real bools; applies is a tuple; "
            "off_until is an int", types)


def test_table(hs, fx):
    check("table: switch-cases.tsv exists", os.path.isfile(CASES))
    rows = read_table() if os.path.isfile(CASES) else []
    check("table: at least {} rows (read {})".format(MIN_TABLE_ROWS, len(rows)), len(rows) >= MIN_TABLE_ROWS)
    malformed = [r[0] for r in rows if len(r) != 5 or r[1] not in RULE_FOR or r[4] not in ("skip", "run")]
    check("table: every row has five columns, a known rule and a known expectation", not malformed, repr(malformed))
    ids = [r[0] for r in rows]
    check("table: case ids are unique", len(ids) == len(set(ids)))
    disagree = []
    for row in rows:
        if len(row) != 5 or row[1] not in RULE_FOR:
            continue
        cid, rule, own, all_, expect = row
        want = model_switch(rule, decode_cell(own), decode_cell(all_), FAKE_NOW)["skipped"]
        if want != (expect == "skip"):
            disagree.append(cid)
    check("table: every expectation agrees with an independent reading of the written rules", not disagree,
          "rows: {!r}".format(disagree))

    for row in rows:
        if len(row) != 5 or row[1] not in RULE_FOR or row[4] not in ("skip", "run"):
            continue
        cid, rule, own_cell, all_cell, expect = row
        hook_id = RULE_FOR[rule]
        own_bytes, all_bytes = decode_cell(own_cell), decode_cell(all_cell)
        d = fx.hooks_dir()
        fx.write_note(d, hook_id, own_bytes)
        fx.write_note(d, "all", all_bytes)
        want_skip = expect == "skip"

        guarded("row {} is_skipped -> {}".format(cid, expect),
                lambda: (hs.is_skipped(d, hook_id, FAKE_NOW) is want_skip,
                         "is_skipped returned {!r}".format(hs.is_skipped(d, hook_id, FAKE_NOW))))
        guarded("row {} hook_switch().skipped -> {}".format(cid, expect),
                lambda: (hs.hook_switch(d, hook_id, FAKE_NOW, hs.load_rules(d)).skipped is want_skip,
                         "skipped was {!r}".format(hs.hook_switch(d, hook_id, FAKE_NOW, hs.load_rules(d)).skipped)))

        def detail_check():
            exp = model_switch(rule, own_bytes, all_bytes, FAKE_NOW)
            sw = hs.hook_switch(d, hook_id, FAKE_NOW, hs.load_rules(d))
            own_note = hs.read_note(fx.note_path(d, hook_id), FAKE_NOW)
            all_note = hs.read_note(fx.note_path(d, "all"), FAKE_NOW)
            problems = []
            if (own_note.kind, own_note.until) != exp["own"]:
                problems.append("read_note(own)={!r} want {!r}".format(tuple(own_note), exp["own"]))
            if (all_note.kind, all_note.until) != exp["all"]:
                problems.append("read_note(all)={!r} want {!r}".format(tuple(all_note), exp["all"]))
            if hs.all_off_until(d, FAKE_NOW) != exp["all"][1]:
                problems.append("all_off_until={!r} want {!r}".format(hs.all_off_until(d, FAKE_NOW), exp["all"][1]))
            if sw.rule != (None if rule == "none" else rule):
                problems.append("rule={!r}".format(sw.rule))
            if (sw.own.kind, sw.own.until) != exp["own"] or (sw.all.kind, sw.all.until) != exp["all"]:
                problems.append("Switch.own/all notes {!r} / {!r}".format(tuple(sw.own), tuple(sw.all)))
            if rule == "none":
                if sw.skipped or sw.kept_off or sw.off_until is not None or tuple(sw.applies) != ():
                    problems.append("an unlisted hook must show skipped/kept_off False and off_until None: {!r}".format(sw))
            else:
                if sw.kept_off is not exp["kept_off"]:
                    problems.append("kept_off={!r} want {!r}".format(sw.kept_off, exp["kept_off"]))
                if sw.off_until != exp["off_until"]:
                    problems.append("off_until={!r} want {!r}".format(sw.off_until, exp["off_until"]))
                if tuple(sw.applies) != exp["applies"]:
                    problems.append("applies={!r} want {!r}".format(sw.applies, exp["applies"]))
            return (not problems, "; ".join(problems))
        guarded("row {} notes, all_off_until and Switch fields".format(cid), detail_check)


def test_rules_file(hs, fx):
    def raises(d):
        try:
            hs.load_rules(d)
        except hs.RulesUnreadable:
            return True
        return False

    d = fx.hooks_dir(rules=None)
    fx.write_note(d, "t-hook", good_note())
    fx.write_note(d, "all", good_note())
    guarded("no rules file: load_rules raises RulesUnreadable", lambda: raises(d))
    guarded("no rules file: is_skipped is False even with valid own and all notes",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)

    d = fx.hooks_dir()
    fx.write_note(d, "t-hook", good_note())
    rules_path = os.path.join(d, "switch-rules.conf")
    os.chmod(rules_path, 0)
    if os.access(rules_path, os.R_OK):
        check("unreadable rules file: precondition (chmod 000 must make it unreadable)", False, "still readable")
    else:
        guarded("unreadable rules file: load_rules raises RulesUnreadable", lambda: raises(d))
        guarded("unreadable rules file: is_skipped is False", lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)
    os.chmod(rules_path, 0o600)

    d = fx.hooks_dir(rules=None)
    os.mkdir(os.path.join(d, "switch-rules.conf"))
    fx.write_note(d, "t-hook", good_note())
    guarded("a folder where the rules file should be: load_rules raises RulesUnreadable", lambda: raises(d))
    guarded("a folder where the rules file should be: is_skipped is False",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)

    grammar = [
        ("a plain two-field line", b"t-hook timer\n", {"t-hook": "timer"}),
        ("two hooks, both rules", b"t-hook timer\nk-hook keep\n", {"t-hook": "timer", "k-hook": "keep"}),
        ("a last line with no trailing newline", b"t-hook timer", {"t-hook": "timer"}),
        ("blank lines and comments around a valid line", b"\n# header\n\n   \nt-hook timer\n\n", {"t-hook": "timer"}),
        ("leading spaces", b"   t-hook timer\n", {"t-hook": "timer"}),
        ("leading tabs and spaces", b"\t \tt-hook timer\n", {"t-hook": "timer"}),
        ("a tab between the fields", b"t-hook\ttimer\n", {"t-hook": "timer"}),
        ("several spaces and tabs between the fields", b"t-hook \t  timer\n", {"t-hook": "timer"}),
        ("trailing spaces", b"t-hook timer   \n", {"t-hook": "timer"}),
        ("the keep rule", b"t-hook keep\n", {"t-hook": "keep"}),
        ("a duplicate ID, same rule: not listed", b"t-hook timer\nt-hook timer\n", {}),
        ("a duplicate ID, different rules: not listed", b"t-hook timer\nt-hook keep\n", {}),
        ("a duplicate with another hook between: only the other survives",
         b"t-hook timer\nk-hook keep\nt-hook timer\n", {"k-hook": "keep"}),
        ("a duplicate ID counts even when the second line is invalid (unknown rule word): not listed",
         b"t-hook timer\nt-hook bogus\n", {}),
        ("a duplicate ID counts even when the first line is the invalid one: not listed",
         b"t-hook bogus\nt-hook timer\n", {}),
        ("a duplicate ID counts even when the second line has three fields: not listed",
         b"t-hook timer\nt-hook timer extra\n", {}),
        ("a duplicate keep ID counts even when the second line has an extra field: not listed",
         b"k-hook keep\nk-hook keep extra\n", {}),
        ("a duplicate keep ID counts even when the first line has the extra field: not listed",
         b"k-hook keep extra\nk-hook keep\n", {}),
        ("an invalid duplicate of one ID does not unlist a different ID",
         b"t-hook timer\nt-hook bogus\nk-hook keep\n", {"k-hook": "keep"}),
        ("an ID once in a comment and once as a line: listed", b"# t-hook timer\nt-hook timer\n", {"t-hook": "timer"}),
        ("an unknown rule word is ignored", b"t-hook always\n", {}),
        ("the rule word is case sensitive", b"t-hook TIMER\n", {}),
        ("three fields is ignored", b"t-hook timer extra\n", {}),
        ("one field is ignored", b"t-hook\n", {}),
        ("a trailing comment makes four fields, ignored", b"t-hook timer # note\n", {}),
        ("a CRLF line ends the rule word with a carriage return, ignored", b"t-hook timer\r\n", {}),
        ("an ID only in a comment", b"# t-hook timer\n", {}),
        ("a hash with no space after it is a comment", b"#t-hook timer\n", {}),
        ("a comment indented by spaces", b"  # t-hook timer\n", {}),
        ("a comment indented by a tab", b"\t# t-hook timer\n", {}),
        ("ID matching is exact: a longer ID", b"t-hook-2 timer\n", {"t-hook-2": "timer"}),
        ("ID matching is case sensitive", b"T-hook timer\n", {"T-hook": "timer"}),
        ("a no-break space is not a separator", "t-hook\u00a0timer\n".encode("utf-8"), {}),
        ("an em space is not a separator", "t-hook\u2003timer\n".encode("utf-8"), {}),
        ("an empty rules file lists nothing", b"", {}),
        ("a line that is not valid UTF-8 is ignored and the next line still counts",
         b"\xff\xfe junk\nt-hook timer\n", {"t-hook": "timer"}),
    ]
    for label, content, want in grammar:
        d = fx.hooks_dir(rules=content)
        guarded("rules: {}".format(label),
                lambda d=d, want=want: (hs.load_rules(d) == want, "got {!r}, want {!r}".format(hs.load_rules(d), want)))
    d = fx.hooks_dir(rules="\u00a0t-hook timer\n".encode("utf-8"))
    guarded("rules: a no-break space before the ID makes a different ID, so t-hook is not listed",
            lambda: "t-hook" not in hs.load_rules(d))
    d = fx.hooks_dir(rules=b"t-hook timer\nt-hook timer\n")
    fx.write_note(d, "t-hook", good_note())
    guarded("rules: a duplicated ID is never skipped, whatever its notes say",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)
    d = fx.hooks_dir(rules=b"k-hook keep\nk-hook keep extra\n")
    fx.write_note(d, "k-hook", b"keep")
    guarded("rules: a keep ID duplicated by an invalid line is never skipped, whatever its notes say",
            lambda: hs.is_skipped(d, "k-hook", FAKE_NOW) is False)
    d = fx.hooks_dir(rules=b"t-hook timer\nt-hook bogus\n")
    fx.write_note(d, "t-hook", good_note())
    guarded("rules: a timer ID duplicated by an invalid line is never skipped, whatever its notes say",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)
    d = fx.hooks_dir(rules=b"   \t t-hook \t timer  \n")
    fx.write_note(d, "t-hook", good_note())
    guarded("rules: an indented, tab-separated line lists the hook for is_skipped", lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is True)
    d = fx.hooks_dir()
    fx.write_note(d, "n-hook", good_note())
    fx.write_note(d, "all", good_note())
    guarded("an unlisted hook is never skipped, even with valid own and all notes",
            lambda: hs.is_skipped(d, "n-hook", FAKE_NOW) is False)


def test_note_files(hs, fx):
    d = fx.hooks_dir()
    sw = os.path.join(d, "state", "switches")
    valid = good_note()

    def kind(path, now=FAKE_NOW):
        note = hs.read_note(path, now)
        return (note.kind, note.until)

    guarded("a missing note is ('missing', None)", lambda: kind(os.path.join(sw, "nothing")) == ("missing", None))
    guarded("a valid until note is ('until', T) with T an int",
            lambda: kind(fx.scratch_file(valid)) == ("until", FAKE_NOW + 3600)
            and type(hs.read_note(fx.scratch_file(valid), FAKE_NOW).until) is int)
    guarded("a valid keep note is ('keep', None)", lambda: kind(fx.scratch_file(b"keep")) == ("keep", None))
    guarded("a format-valid until note that has expired is doubtful with no time",
            lambda: kind(fx.scratch_file(b"until 1765000000")) == ("doubtful", None))
    guarded("a format-valid until note too far ahead is doubtful with no time",
            lambda: kind(fx.scratch_file("until {}".format(FAKE_NOW + AHEAD + 1).encode())) == ("doubtful", None))
    guarded("a note 28860 seconds ahead is still until",
            lambda: kind(fx.scratch_file("until {}".format(FAKE_NOW + AHEAD).encode())) == ("until", FAKE_NOW + AHEAD))
    guarded("leading zeros are decimal: 'until 0' + 10 digits is that time",
            lambda: kind(fx.scratch_file("until 0{}".format(FAKE_NOW + 8999).encode())) == ("until", FAKE_NOW + 8999))

    os.mkdir(os.path.join(sw, "t-hook"))
    guarded("own note is a folder: doubtful", lambda: kind(os.path.join(sw, "t-hook")) == ("doubtful", None))
    target = fx.scratch_file(valid)
    os.symlink(target, os.path.join(sw, "k-hook"))
    guarded("a symlink to a valid note: doubtful", lambda: kind(os.path.join(sw, "k-hook")) == ("doubtful", None))
    os.symlink(os.path.join(fx.root, "no-such-target"), os.path.join(sw, "dangling"))
    guarded("a dangling symlink: doubtful, not missing", lambda: kind(os.path.join(sw, "dangling")) == ("doubtful", None))
    unreadable = fx.scratch_file(valid)
    os.chmod(unreadable, 0)
    if os.access(unreadable, os.R_OK):
        check("unreadable note: precondition (chmod 000 must make it unreadable)", False, "still readable")
    else:
        guarded("an unreadable note: doubtful", lambda: kind(unreadable) == ("doubtful", None))
    os.chmod(unreadable, 0o600)

    for label, data in (("a NUL after a valid until note", valid + b"\x00"),
                        ("a NUL after keep", b"keep\x00"),
                        ("a NUL inside the digits", b"until 17650\x0003600"),
                        ("a note of one NUL", b"\x00"),
                        ("a 1 MB note of text", b"a" * 1048576),
                        ("a valid first line followed by 1 MB of text", valid + b"\n" + b"a" * 1048576),
                        ("a 1 MB note of NUL bytes", b"\x00" * 1048576),
                        ("keep followed by 1 MB of newlines", b"keep" + b"\n" * 1048576)):
        path = fx.scratch_file(data)
        guarded("{}: doubtful".format(label), lambda path=path: kind(path) == ("doubtful", None))

    # Each note is judged alone, through hook_switch.
    d = fx.hooks_dir()
    os.mkdir(os.path.join(d, "state", "switches", "t-hook"))
    fx.write_note(d, "all", valid)
    guarded("own note is a folder + valid all note: skipped",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is True)
    d = fx.hooks_dir()
    os.symlink(fx.scratch_file(valid), os.path.join(d, "state", "switches", "t-hook"))
    guarded("own note is a symlink to a valid note, no all note: not skipped",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is False)
    d = fx.hooks_dir()
    os.mkdir(os.path.join(d, "state", "switches", "all"))
    fx.write_note(d, "t-hook", valid)
    guarded("all note is a folder + valid own note: skipped", lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is True)
    guarded("all note is a folder: all_off_until is None", lambda: hs.all_off_until(d, FAKE_NOW) is None)
    d = fx.hooks_dir()
    os.symlink(fx.scratch_file(valid), os.path.join(d, "state", "switches", "all"))
    guarded("all note is a symlink to a valid note: all_off_until is None and the hook runs",
            lambda: hs.all_off_until(d, FAKE_NOW) is None and hs.is_skipped(d, "t-hook", FAKE_NOW) is False)
    d = fx.hooks_dir()
    with open(os.path.join(d, "state", "switches", "t-hook"), "wb") as handle:
        handle.write(valid)
    os.chmod(os.path.join(d, "state", "switches", "t-hook"), 0)
    if os.access(os.path.join(d, "state", "switches", "t-hook"), os.R_OK):
        check("unreadable own note + valid all note: precondition", False, "still readable")
    else:
        fx.write_note(d, "all", valid)
        guarded("unreadable own note + valid all note: skipped", lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is True)
    os.chmod(os.path.join(d, "state", "switches", "t-hook"), 0o600)


def test_clock(hs, fx):
    d = fx.hooks_dir()
    fx.write_note(d, "t-hook", good_note())
    fx.write_note(d, "all", good_note())
    d2 = fx.hooks_dir()
    fx.write_note(d2, "k-hook", b"keep")
    guarded("clock control: a good clock skips a hook with a valid until own note",
            lambda: hs.is_skipped(d, "t-hook", FAKE_NOW) is True)
    guarded("clock control: a good clock skips a keep hook with a keep own note",
            lambda: hs.is_skipped(d2, "k-hook", FAKE_NOW) is True)
    bad_clocks = [("None", None), ("an empty string", ""), ("a numeric string", "1765000000"), ("-1", -1),
                  ("True", True), ("False", False), ("a float 1.5", 1.5), ("a whole float", 1765000000.0),
                  ("bytes", b"1765000000")]
    for label, now in bad_clocks:
        def one(now=now):
            problems = []
            rules = hs.load_rules(d)
            note_u = hs.read_note(fx.note_path(d, "t-hook"), now)
            if (note_u.kind, note_u.until) != ("doubtful", None):
                problems.append("valid until note read as {!r}".format(tuple(note_u)))
            note_k = hs.read_note(fx.note_path(d2, "k-hook"), now)
            if (note_k.kind, note_k.until) != ("doubtful", None):
                problems.append("keep note read as {!r} (a bad clock makes keep doubtful too)".format(tuple(note_k)))
            if hs.is_skipped(d, "t-hook", now) is not False:
                problems.append("is_skipped on a valid until note is not False")
            if hs.is_skipped(d2, "k-hook", now) is not False:
                problems.append("is_skipped on a keep note is not False")
            if hs.all_off_until(d, now) is not None:
                problems.append("all_off_until is not None")
            sw = hs.hook_switch(d, "t-hook", now, rules)
            if sw.skipped is not False or sw.kept_off is not False or sw.off_until is not None or tuple(sw.applies) != ():
                problems.append("hook_switch on a bad clock: {!r}".format(sw))
            sw2 = hs.hook_switch(d2, "k-hook", now, hs.load_rules(d2))
            if sw2.skipped is not False or sw2.kept_off is not False or sw2.off_until is not None or tuple(sw2.applies) != ():
                problems.append("hook_switch (keep note) on a bad clock: {!r}".format(sw2))
            return (not problems, "; ".join(problems))
        guarded("bad clock ({}): every note is doubtful, nothing is skipped".format(label), one)

    # A bad clock leaves a missing note missing: there is nothing to judge.
    nothing = os.path.join(fx.root, "no-such-note")

    def missing_stays_missing():
        got = [(label, tuple(hs.read_note(nothing, now))) for label, now in bad_clocks]
        wrong = [g for g in got if g[1] != ("missing", None)]
        return (not wrong, "read as something other than ('missing', None): {!r}".format(wrong))
    guarded("bad clock (every kind above): a missing note is still ('missing', None)", missing_stays_missing)

    # 0 is an int and not negative: a good clock, not a bad one.
    d3 = fx.hooks_dir()
    fx.write_note(d3, "t-hook", b"until 5")
    guarded("now=0 is a good clock: 'until 5' is valid",
            lambda: (hs.read_note(fx.note_path(d3, "t-hook"), 0).kind, hs.read_note(fx.note_path(d3, "t-hook"), 0).until) == ("until", 5)
            and hs.is_skipped(d3, "t-hook", 0) is True)
    for text, want in ((b"until 28860", "until"), (b"until 28861", "doubtful"), (b"until 0", "doubtful")):
        with open(fx.note_path(d3, "t-hook"), "wb") as handle:
            handle.write(text)
        guarded("now=0: {!r} reads as {}".format(text, want), lambda want=want: hs.read_note(fx.note_path(d3, "t-hook"), 0).kind == want)


def test_switch_fields(hs, fx):
    def make(rules, own, all_):
        d = fx.hooks_dir(rules=rules)
        fx.write_note(d, "t-hook", own)
        fx.write_note(d, "k-hook", own)
        fx.write_note(d, "n-hook", own)
        fx.write_note(d, "all", all_)
        return d

    def case(label, hook_id, own, all_, want, rules=DEFAULT_RULES, now=FAKE_NOW):
        d = make(rules, own, all_)

        def run():
            sw = hs.hook_switch(d, hook_id, now, hs.load_rules(d))
            got = {"rule": sw.rule, "skipped": sw.skipped, "kept_off": sw.kept_off,
                   "off_until": sw.off_until, "applies": tuple(sw.applies)}
            problems = ["{}={!r} want {!r}".format(k, got[k], v) for k, v in want.items() if got[k] != v or type(got[k]) is not type(v)]
            return (not problems, "; ".join(problems))
        guarded("hook_switch: {}".format(label), run)

    T1, T2 = FAKE_NOW + 3600, FAKE_NOW + 7200
    until1, until2 = "until {}".format(T1).encode(), "until {}".format(T2).encode()
    case("timer + own keep + no all -> not skipped, kept_off False", "t-hook", b"keep", None,
         {"rule": "timer", "skipped": False, "kept_off": False, "off_until": None, "applies": ()})
    case("timer + own keep + valid all -> skipped via all only", "t-hook", b"keep", until1,
         {"rule": "timer", "skipped": True, "kept_off": False, "off_until": T1, "applies": ("all",)})
    case("keep + own keep + no all -> kept off", "k-hook", b"keep", None,
         {"rule": "keep", "skipped": True, "kept_off": True, "off_until": None, "applies": ("own",)})
    case("keep + own keep + valid all -> kept_off True, off_until None", "k-hook", b"keep", until1,
         {"rule": "keep", "skipped": True, "kept_off": True, "off_until": None, "applies": ("own", "all")})
    case("own until T1 + all until T2 (later) -> off_until T2", "t-hook", until1, until2,
         {"skipped": True, "kept_off": False, "off_until": T2, "applies": ("own", "all")})
    case("own until T2 (later) + all until T1 -> off_until T2", "t-hook", until2, until1,
         {"skipped": True, "kept_off": False, "off_until": T2, "applies": ("own", "all")})
    case("own and all both until T1 -> off_until T1", "k-hook", until1, until1,
         {"skipped": True, "kept_off": False, "off_until": T1, "applies": ("own", "all")})
    case("own until only", "t-hook", until1, None,
         {"skipped": True, "kept_off": False, "off_until": T1, "applies": ("own",)})
    case("all until only", "k-hook", None, until2,
         {"skipped": True, "kept_off": False, "off_until": T2, "applies": ("all",)})
    case("own doubtful + valid all: only the all note counts", "t-hook", b"until soon", until1,
         {"skipped": True, "off_until": T1, "applies": ("all",)})
    case("valid own + doubtful all: only the own note counts", "t-hook", until1, b"until soon",
         {"skipped": True, "off_until": T1, "applies": ("own",)})
    case("keep hook + own keep + all keep: the all keep never counts", "k-hook", b"keep", b"keep",
         {"skipped": True, "kept_off": True, "off_until": None, "applies": ("own",)})
    case("timer hook + no notes", "t-hook", None, None,
         {"rule": "timer", "skipped": False, "kept_off": False, "off_until": None, "applies": ()})
    case("timer hook + own too far ahead + all expired", "t-hook", "until {}".format(FAKE_NOW + 32400).encode(),
         "until {}".format(FAKE_NOW - 1).encode(),
         {"skipped": False, "kept_off": False, "off_until": None, "applies": ()})
    case("unlisted hook with valid notes: rule None, not skipped, not kept off, applies ()", "n-hook", until1, until1,
         {"rule": None, "skipped": False, "kept_off": False, "off_until": None, "applies": ()})
    d = make(DEFAULT_RULES, until1, until2)

    def unlisted_notes_still_read():
        sw = hs.hook_switch(d, "n-hook", FAKE_NOW, hs.load_rules(d))
        got = (tuple(sw.own), tuple(sw.all), tuple(sw.applies))
        want = (("until", T1), ("until", T2), ())
        return (got == want, "own/all/applies {!r}, want {!r}".format(got, want))
    guarded("hook_switch: an unlisted hook still reads its own and all notes normally, and applies is ()",
            unlisted_notes_still_read)
    # The rules argument is what decides, not whatever is on disk.
    d = fx.hooks_dir()
    fx.write_note(d, "t-hook", b"keep")

    def passed_rules():
        as_keep = hs.hook_switch(d, "t-hook", FAKE_NOW, {"t-hook": "keep"})
        as_timer = hs.hook_switch(d, "t-hook", FAKE_NOW, {"t-hook": "timer"})
        unlisted = hs.hook_switch(d, "t-hook", FAKE_NOW, {})
        return (as_keep.skipped is True and as_keep.kept_off is True and as_timer.skipped is False
                and unlisted.skipped is False and unlisted.rule is None,
                "keep={!r} timer={!r} unlisted={!r}".format(as_keep, as_timer, unlisted))
    guarded("hook_switch uses the rules dict it is given, not the file on disk", passed_rules)

    # all_off_until
    d = fx.hooks_dir()
    guarded("all_off_until: no all note -> None", lambda: hs.all_off_until(d, FAKE_NOW) is None)
    fx.write_note(d, "all", until1)
    guarded("all_off_until: a valid all note -> its time", lambda: hs.all_off_until(d, FAKE_NOW) == T1
            and type(hs.all_off_until(d, FAKE_NOW)) is int)
    fx.write_note(d, "all", until1 + b"\n")
    guarded("all_off_until: a valid all note with one trailing newline -> its time", lambda: hs.all_off_until(d, FAKE_NOW) == T1)
    fx.write_note(d, "all", b"keep")
    guarded("all_off_until: an all note of keep -> None", lambda: hs.all_off_until(d, FAKE_NOW) is None)
    fx.write_note(d, "all", "until {}".format(FAKE_NOW - 1).encode())
    guarded("all_off_until: an expired all note -> None", lambda: hs.all_off_until(d, FAKE_NOW) is None)
    fx.write_note(d, "all", "until {}".format(FAKE_NOW + AHEAD + 1).encode())
    guarded("all_off_until: an all note too far ahead -> None", lambda: hs.all_off_until(d, FAKE_NOW) is None)
    fx.write_note(d, "all", "until {}".format(FAKE_NOW + AHEAD).encode())
    guarded("all_off_until: an all note exactly 28860 s ahead -> its time",
            lambda: hs.all_off_until(d, FAKE_NOW) == FAKE_NOW + AHEAD)
    fx.write_note(d, "all", b"until soon")
    guarded("all_off_until: a doubtful all note -> None", lambda: hs.all_off_until(d, FAKE_NOW) is None)


def test_is_skipped_never_raises(hs, fx):
    d = fx.hooks_dir()
    fx.write_note(d, "t-hook", good_note())
    missing_dir = os.path.join(fx.root, "no", "such", "folder")
    cases = [("a hooks folder that does not exist", (missing_dir, "t-hook", FAKE_NOW)),
             ("a hooks folder of None", (None, "t-hook", FAKE_NOW)),
             ("a hook ID of None", (d, None, FAKE_NOW)),
             ("an empty hook ID", (d, "", FAKE_NOW)),
             ("a clock of None", (d, "t-hook", None)),
             ("a clock that is a string", (d, "t-hook", "soon")),
             ("a hooks folder that is a plain file", (fx.scratch_file(b"x"), "t-hook", FAKE_NOW))]
    for label, args in cases:
        guarded("is_skipped never raises: {} -> False".format(label), lambda args=args: hs.is_skipped(*args) is False)
    d2 = fx.hooks_dir()
    with open(os.path.join(d2, "switch-rules.conf"), "wb") as handle:
        handle.write(b"\xff\xfe\x00\x01 garbage\n")
    fx.write_note(d2, "t-hook", good_note())
    guarded("is_skipped never raises: a rules file of garbage -> False", lambda: hs.is_skipped(d2, "t-hook", FAKE_NOW) is False)


SUITES = (test_module_surface, test_table, test_rules_file, test_note_files, test_clock,
          test_switch_fields, test_is_skipped_never_raises)


def main():
    try:
        hs = load_module()
    except Exception as exc:  # a module that will not load is one clean red check, not a traceback
        check("module under test loads ({})".format(MODULE_PATH), False, repr(exc))
        print("\nhook switches unit: {} passed, {} failed".format(passed, failed))
        return 1
    check("module under test loads ({})".format(MODULE_PATH), True)
    root = tempfile.mkdtemp(prefix="hook-switches-unit-")
    try:
        fx = Fixtures(os.path.realpath(root))
        for suite in SUITES:
            try:
                suite(hs, fx)
            except Exception as exc:  # a crashing suite is red, never a silent skip
                check("{} did not crash".format(suite.__name__), False, repr(exc))
    finally:
        for path, _dirs, _files in os.walk(root):
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
            for name in _files:
                try:
                    os.chmod(os.path.join(path, name), 0o600)
                except OSError:
                    pass
        shutil.rmtree(root, ignore_errors=True)
    print("\nhook switches unit: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_PATH == DEFAULT_MODULE:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
