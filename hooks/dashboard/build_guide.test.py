#!/usr/bin/env python3
"""Tests for hooks/dashboard/build_guide.py, the generator of docs/hooks-guide.md from hooks/catalog.json.
Run: /usr/bin/python3 -I hooks/dashboard/build_guide.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-dashboard.md, "Contract 3 -- the catalog". Every case builds a throwaway tree
    <tmp>/hooks/dashboard/{build_guide.py, catalog.py}   (the script under test, and the validator)
    <tmp>/hooks/lib/hook_switches.py                     (copied from this repo)
    <tmp>/hooks/catalog.json, <tmp>/hooks/switch-rules.conf   (fixtures written here)
    <tmp>/docs/
and runs the script in it as a subprocess with this interpreter (so a run under 3.14 tests 3.14), from a
different working folder, under a non-UTF-8 locale, with bytecode writing off. One last test, named
"repo ...", runs `build_guide.py --check` on the real repository.

BUILD_GUIDE_UNDER_TEST=<path to a build_guide.py> tests a different script; CATALOG_UNDER_TEST=<path to a
catalog.py> supplies a different validator to the fixture tree. A run against either override never writes a
test marker. A script that is missing turns every test red, it does not stop the suite with 0 tests.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import copy
import json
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
ROOT = MARKER_ROOT
DEFAULT_SCRIPT = os.path.join(_HERE, "build_guide.py")
SCRIPT_PATH = os.getenv("BUILD_GUIDE_UNDER_TEST") or DEFAULT_SCRIPT
DEFAULT_CATALOG = os.path.join(_HERE, "catalog.py")
CATALOG_SRC = os.getenv("CATALOG_UNDER_TEST") or DEFAULT_CATALOG
SWITCHES_SRC = os.path.join(ROOT, "hooks", "lib", "hook_switches.py")
OVERRIDDEN = SCRIPT_PATH != DEFAULT_SCRIPT or CATALOG_SRC != DEFAULT_CATALOG

GUIDE_REL = "docs/hooks-guide.md"
LINE_1 = "# Hooks guide"
GENERATED_LINE = ("<!-- Generated from hooks/catalog.json and hooks/switch-rules.conf by "
                  "hooks/dashboard/build_guide.py. Do not edit by hand. -->")
WROTE_LINE = "wrote docs/hooks-guide.md"
STALE_MESSAGE = ("docs/hooks-guide.md is out of date; run: /usr/bin/python3 hooks/dashboard/build_guide.py")
KIND_LABELS = {"switchable": "Can be switched off", "always-on": "Always on",
               "outside": "Run by another program", "not-connected": "Not connected"}
EFFECT_LABELS = {"blocks": "Blocks", "asks": "Asks you first", "reminds": "Reminds",
                 "works-quietly": "Works quietly"}
RULE_LABELS = {"timer": "Off for up to 8 hours at a time",
               "keep": "Off for up to 8 hours, or kept off until switched back on"}
NOT_LISTED_LABEL = "Not in hooks/switch-rules.conf, so no switch works on it"

OLD_MTIME = 1000000000  # 2001: any rewrite of a file we planted shows up as a later mtime

passed = failed = 0
TESTS = []  # (name, fn(ctx)) in definition order


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok   -- {}".format(name))
    else:
        failed += 1
        print("FAIL -- {}\n    {}".format(name, detail))


def guarded(name, fn, *args):
    """Run fn(*args) and check it returned True; an exception is a red check, never a crash."""
    try:
        result = fn(*args)
    except Exception as exc:  # a crashing case is red, never a silent skip
        check(name, False, "raised {!r}".format(exc))
        return
    if isinstance(result, tuple):
        check(name, result[0], result[1])
    else:
        check(name, bool(result), "returned {!r}".format(result))


def test(name):
    def deco(fn):
        TESTS.append((name, fn))
        return fn
    return deco


# ------------------------------------------------------------------ the fixture catalog

def make_catalog():
    """Three categories out of alphabetical order, six hooks (one of each situation) interleaved across them.

    Every text carries a unique token so a missing or misplaced one is visible; some carry Markdown
    punctuation and non-ASCII characters that must come through untouched.
    """
    def ex(tag, n):
        return {"title": "EX{}-{}-TITLE".format(n, tag), "you_or_claude": "EX{}-{}-YOU runs `cmd {}`".format(n, tag, n),
                "hook": "EX{}-{}-HOOK says <b>no</b> | really".format(n, tag),
                "result": "EX{}-{}-RESULT caf\u00e9 \u2014 \u65e5\u672c".format(n, tag)}

    def hook(hid, name, cat, kind, effect, events, tag, n_examples, bypass="", reason=None):
        return {"id": hid, "script": hid + ".sh", "name": name, "category": cat, "kind": kind,
                "kind_reason": ("" if kind == "switchable" else (reason or "REASON-{} it has no switch".format(tag))),
                "events": events, "when": "WHEN-{} before a command".format(tag),
                "summary": "SUMMARY-{} does one thing.".format(tag),
                "details": ["DETAIL-{}-1 uses `code`, *stars*, _under_ and [a link](x).".format(tag),
                            "DETAIL-{}-2 second paragraph.".format(tag),
                            "DETAIL-{}-3 third, #hash & ampersand.".format(tag)],
                "effect": effect, "examples": [ex(tag, i + 1) for i in range(n_examples)],
                "if_off": "IFOFF-{} you lose it.".format(tag), "bypass": bypass}

    return {
        "categories": [
            {"id": "zed", "title": "Zed Zone", "blurb": "ZED-BLURB the first category."},
            {"id": "mid", "title": "Mid Ground", "blurb": "MID-BLURB the second one."},
            {"id": "aaa", "title": "Aaa Area", "blurb": "AAA-BLURB listed last."},
        ],
        "hooks": [
            hook("zeta-guard", "Zeta Guard", "zed", "switchable", "blocks", ["PreToolUse", "Stop"], "ZETA", 3,
                 bypass="BYPASS-ZETA put `X=1` first (a | b)"),
            hook("yankee-keep", "Yankee Keep", "aaa", "switchable", "asks", ["SessionStart"], "YANKEE", 1),
            hook("xray-unlisted", "Xray Unlisted", "zed", "switchable", "reminds", ["PreCompact"], "XRAY", 2,
                 bypass="BYPASS-XRAY none of note"),
            hook("whiskey-on", "Whiskey On", "mid", "always-on", "works-quietly", ["WorktreeCreate"], "WHISKEY", 1),
            hook("victor-out", "Victor Out", "aaa", "outside", "reminds", [], "VICTOR", 2),
            hook("uniform-nc", "Uniform NC", "mid", "not-connected", "blocks", [], "UNIFORM", 1,
                 bypass="BYPASS-UNIFORM unplugged"),
        ],
    }


CATEGORY_ORDER = ["zed", "mid", "aaa"]
HOOK_ORDER_IN = {"zed": ["zeta-guard", "xray-unlisted"], "mid": ["whiskey-on", "uniform-nc"],
                 "aaa": ["yankee-keep", "victor-out"]}
DEFAULT_RULES_TEXT = ("# fixture rules\nzeta-guard timer\nyankee-keep keep\n"
                      "whiskey-on timer\nghost-hook keep\n")
DEFAULT_RULES = {"zeta-guard": "timer", "yankee-keep": "keep", "whiskey-on": "timer", "ghost-hook": "keep"}


def by_id(catalog):
    return dict((h["id"], h) for h in catalog["hooks"])


# ------------------------------------------------------------------ throwaway trees

class Tree:
    def __init__(self, root):
        self.root = root
        self.script = os.path.join(root, "hooks", "dashboard", "build_guide.py")
        self.guide = os.path.join(root, "docs", "hooks-guide.md")

    def snapshot(self):
        """{relative path: None for a folder, bytes for a file}."""
        out = {}
        for base, dirs, files in os.walk(self.root):
            for name in dirs:
                out[os.path.relpath(os.path.join(base, name), self.root)] = None
            for name in files:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    out[os.path.relpath(path, self.root)] = handle.read()
        return out

    def guide_bytes(self):
        try:
            with open(self.guide, "rb") as handle:
                return handle.read()
        except OSError:
            return None


class Ctx:
    def __init__(self, base):
        self.base = base
        self.count = 0
        self.cwd = os.path.join(base, "elsewhere")
        os.makedirs(self.cwd)
        self.cache = {}

    def tree(self, catalog=None, catalog_text=None, no_catalog=False, rules_text=DEFAULT_RULES_TEXT,
             rules="file", guide=None, guide_mtime=OLD_MTIME):
        """Build a fresh fixture tree. rules: "file" | "dir" | "missing"."""
        self.count += 1
        root = os.path.join(self.base, "t{}".format(self.count), "work-{}".format(self.count))
        for sub in ("hooks/dashboard", "hooks/lib", "docs"):
            os.makedirs(os.path.join(root, sub))
        for src, rel in ((SCRIPT_PATH, "hooks/dashboard/build_guide.py"), (CATALOG_SRC, "hooks/dashboard/catalog.py"),
                         (SWITCHES_SRC, "hooks/lib/hook_switches.py")):
            shutil.copyfile(src, os.path.join(root, rel))
        if not no_catalog:
            text = catalog_text if catalog_text is not None else json.dumps(catalog or make_catalog(), ensure_ascii=False)
            with open(os.path.join(root, "hooks", "catalog.json"), "wb") as handle:
                handle.write(text.encode("utf-8"))
        rules_path = os.path.join(root, "hooks", "switch-rules.conf")
        if rules == "file":
            with open(rules_path, "w", encoding="utf-8") as handle:
                handle.write(rules_text)
        elif rules == "dir":
            os.mkdir(rules_path)
        if guide is not None:
            with open(os.path.join(root, "docs", "hooks-guide.md"), "wb") as handle:
                handle.write(guide)
            os.utime(os.path.join(root, "docs", "hooks-guide.md"), ns=(guide_mtime * 10 ** 9, guide_mtime * 10 ** 9))
        return Tree(os.path.realpath(root))

    def run(self, tree, args=(), cwd=None):
        return run_script(tree.script, args, cwd or self.cwd)

    def default(self):
        """The default fixture, built with no arguments once: (tree, rc, out, err, guide text)."""
        if "default" not in self.cache:
            tree = self.tree()
            res = self.run(tree)
            data = tree.guide_bytes()
            self.cache["default"] = (tree, res[0], res[1], res[2], data)
        return self.cache["default"]

    def default_guide(self):
        """The default build's guide bytes, after a sanity check: tests that compare against it must not be
        vacuous (an empty or unrelated file would otherwise equal itself)."""
        data = self.default()[4]
        if data is None:
            raise AssertionError("the script wrote no guide (exit {}, stderr {!r})".format(self.default()[1], self.default()[3]))
        if not data.startswith((LINE_1 + "\n").encode("utf-8")) or b"## Zed Zone" not in data:
            raise AssertionError("the default build wrote something that is not this guide: {!r}".format(data[:60]))
        return data

    def guide_text(self):
        return self.default_guide().decode("utf-8")


def clean_env():
    env = dict((k, v) for k, v in os.environ.items() if not k.startswith("PYTHON"))
    # A locale that is not UTF-8: a script that forgets encoding="utf-8" mis-reads or mis-writes the fixture text.
    env["LC_ALL"] = "en_US.ISO8859-1"
    env["LANG"] = "en_US.ISO8859-1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_script(script, args, cwd):
    proc = subprocess.run([sys.executable, "-B", script] + list(args), cwd=cwd, env=clean_env(),
                          capture_output=True, timeout=120)
    return (proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace"))


# ------------------------------------------------------------------ reading the output

def lines_of(text):
    return text.split("\n")


def line_index(lines, exact, start=0):
    for i in range(start, len(lines)):
        if lines[i] == exact:
            return i
    return -1


def anchor_line(kind, ident):
    return '<a id="{}-{}"></a>'.format(kind, ident)


def anchors(lines):
    """[(index, line)] of every line that is an anchor."""
    return [(i, ln) for i, ln in enumerate(lines) if ln.startswith('<a id="')]


def section(text, kind, ident):
    """The lines from this anchor up to (not including) the next anchor line; None when there is no anchor."""
    lines = lines_of(text)
    start = line_index(lines, anchor_line(kind, ident))
    if start < 0:
        return None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith('<a id="'):
            end = i
            break
    return "\n".join(lines[start:end])


def non_blank(lines):
    return [ln for ln in lines if ln.strip() != ""]


# ------------------------------------------------------------------ writing the guide

@test("write: no arguments exit 0 and print exactly 'wrote docs/hooks-guide.md'")
def _(ctx):
    _t, rc, out, err, _d = ctx.default()
    return (rc == 0 and out == WROTE_LINE + "\n", "exit {} stdout {!r} stderr {!r}".format(rc, out, err))


@test("write: creates nothing but docs/hooks-guide.md (no temp file, no folder, no bytecode)")
def _(ctx):
    tree = ctx.tree()
    before = set(tree.snapshot())
    ctx.run(tree)
    added = set(tree.snapshot()) - before
    return (added == {GUIDE_REL.replace("/", os.sep)}, "added {}".format(sorted(added)))


@test("write: touches nothing else in the tree (catalog, rules, scripts byte-identical)")
def _(ctx):
    tree = ctx.tree()
    before = tree.snapshot()
    ctx.run(tree)
    after = tree.snapshot()
    changed = [k for k in before if before[k] != after.get(k)]
    return (not changed, "changed {}".format(changed))


@test("write: the file is UTF-8, has no carriage return, and ends with exactly one newline")
def _(ctx):
    data = ctx.default_guide()
    if data is None:
        return (False, "no guide written")
    problems = []
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        problems.append("not UTF-8: {}".format(exc))
    if b"\r" in data:
        problems.append("contains a carriage return")
    if not data.endswith(b"\n") or data.endswith(b"\n\n"):
        problems.append("does not end with exactly one newline: {!r}".format(data[-10:]))
    return (not problems, "; ".join(problems))


@test("write: replaces an existing guide that holds other content")
def _(ctx):
    tree = ctx.tree(guide=b"old stale text\n")
    rc, out, _err = ctx.run(tree)
    return (rc == 0 and tree.guide_bytes() == ctx.default_guide(), "exit {}, guide {!r}".format(rc, (tree.guide_bytes() or b"")[:40]))


@test("write: the same inputs give a byte-identical guide on a second run in the same tree")
def _(ctx):
    tree = ctx.tree()
    ctx.run(tree)
    first = tree.guide_bytes()
    ctx.run(tree)
    return (first == ctx.default_guide() and first == tree.guide_bytes(), "second run differs from the first, or no guide")


@test("write: the same inputs give a byte-identical guide from a tree at another path and another working folder")
def _(ctx):
    other = ctx.tree()
    ctx.run(other, cwd=other.root)
    return (other.guide_bytes() == ctx.default_guide() and other.guide_bytes() is not None,
            "guides differ between two trees (a path, time or environment leaked in)")


@test("write: the guide holds no path of the tree it was built in (no absolute paths, no temp folder names)")
def _(ctx):
    tree, _rc, _o, _e, _d = ctx.default()
    text = ctx.guide_text()
    leaks = [p for p in (tree.root, os.path.dirname(tree.root), ctx.base, os.path.basename(tree.root)) if p in text]
    return (not leaks, "found {}".format(leaks))


@test("write: the guide holds no time stamp or date")
def _(ctx):
    text = ctx.guide_text()
    match = re.search(r"\b(19|20)\d\d-\d\d-\d\d\b|\b\d\d:\d\d:\d\d\b", text)
    return (match is None, "found {!r}".format(match.group(0) if match else ""))


# ------------------------------------------------------------------ guide structure

@test("layout: line 1 is exactly '# Hooks guide'")
def _(ctx):
    first = lines_of(ctx.guide_text())[0]
    return (first == LINE_1, "line 1 is {!r}".format(first))


@test("layout: the 'Generated from ...' comment line appears before the first '## ' heading")
def _(ctx):
    lines = lines_of(ctx.guide_text())
    gen = line_index(lines, GENERATED_LINE)
    first_h2 = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), -1)
    return (gen >= 0 and first_h2 > gen, "comment line at {}, first '## ' heading at {}".format(gen, first_h2))


@test("layout: each category has its anchor line exactly once, and '## <title>' after it with no other heading or anchor between")
def _(ctx):
    cat = dict((c["id"], c) for c in make_catalog()["categories"])
    lines = lines_of(ctx.guide_text())
    for cid in CATEGORY_ORDER:
        if lines.count(anchor_line("cat", cid)) != 1:
            return (False, "anchor for {} appears {} times".format(cid, lines.count(anchor_line("cat", cid))))
        a = lines.index(anchor_line("cat", cid))
        h = line_index(lines, "## " + cat[cid]["title"], a)
        if h < 0:
            return (False, "no '## {}' after the anchor of {}".format(cat[cid]["title"], cid))
        between = lines[a + 1:h]
        if any(ln.startswith("## ") or ln.startswith('<a id="') for ln in between):
            return (False, "another heading or anchor between the anchor and heading of {}: {!r}".format(cid, between))
    return True


@test("layout: categories come in catalog order (zed, mid, aaa), not sorted")
def _(ctx):
    lines = lines_of(ctx.guide_text())
    got = [lines.index(anchor_line("cat", c)) for c in CATEGORY_ORDER]
    return (got == sorted(got), "anchor lines in catalog order are at {}".format(got))


@test("layout: each category's blurb follows its heading and comes before the next anchor")
def _(ctx):
    cat = dict((c["id"], c) for c in make_catalog()["categories"])
    text = ctx.guide_text()
    lines = lines_of(text)
    for cid in CATEGORY_ORDER:
        a = lines.index(anchor_line("cat", cid))
        h = line_index(lines, "## " + cat[cid]["title"], a)
        nxt = next((i for i in range(h + 1, len(lines)) if lines[i].startswith('<a id="')), len(lines))
        if not any(cat[cid]["blurb"] in ln for ln in lines[h + 1:nxt]):
            return (False, "blurb of {} is not between its heading and the next anchor".format(cid))
    return True


@test("layout: each hook has its anchor line exactly once, and '### <name>' after it with no other anchor or heading between")
def _(ctx):
    hooks = by_id(make_catalog())
    lines = lines_of(ctx.guide_text())
    for hid, hook in hooks.items():
        if lines.count(anchor_line("hook", hid)) != 1:
            return (False, "anchor for {} appears {} times".format(hid, lines.count(anchor_line("hook", hid))))
        a = lines.index(anchor_line("hook", hid))
        h = line_index(lines, "### " + hook["name"], a)
        if h < 0:
            return (False, "no '### {}' after the anchor of {}".format(hook["name"], hid))
        between = lines[a + 1:h]
        if any(ln.startswith("#") or ln.startswith('<a id="') for ln in between):
            return (False, "another heading or anchor between the anchor and heading of {}: {!r}".format(hid, between))
    return True


@test("layout: every hook sits under its own category (the nearest category anchor above it is its category)")
def _(ctx):
    hooks = by_id(make_catalog())
    lines = lines_of(ctx.guide_text())
    for hid, hook in hooks.items():
        a = lines.index(anchor_line("hook", hid))
        above = [ln for ln in lines[:a] if ln.startswith('<a id="cat-')]
        want = anchor_line("cat", hook["category"])
        if not above or above[-1] != want:
            return (False, "{} should be under {}, nearest category anchor above is {!r}".format(hid, want, above[-1:] ))
    return True


@test("layout: hooks keep catalog order inside each category (zeta before xray, whiskey before uniform, yankee before victor)")
def _(ctx):
    lines = lines_of(ctx.guide_text())
    for cid, order in HOOK_ORDER_IN.items():
        idx = [lines.index(anchor_line("hook", h)) for h in order]
        if idx != sorted(idx):
            return (False, "{}: {} found at {}".format(cid, order, idx))
    return True


@test("layout: a contents list near the top links every category as [<title>](#cat-<id>), in catalog order, before the first category anchor")
def _(ctx):
    cat = dict((c["id"], c) for c in make_catalog()["categories"])
    lines = lines_of(ctx.guide_text())
    first_cat = min(lines.index(anchor_line("cat", c)) for c in CATEGORY_ORDER)
    positions = []
    for cid in CATEGORY_ORDER:
        link = "[{}](#cat-{})".format(cat[cid]["title"], cid)
        found = [i for i, ln in enumerate(lines) if link in ln]
        if not found or found[0] >= first_cat:
            return (False, "link {} found at {}, first category anchor at {}".format(link, found, first_cat))
        positions.append(found[0])
    return (positions == sorted(positions) and len(set(positions)) == 3, "links at {}".format(positions))


# ------------------------------------------------------------------ labels

@test("labels: every hook shows its own kind label and none of the other three")
def _(ctx):
    text = ctx.guide_text()
    for hid, hook in by_id(make_catalog()).items():
        sec = section(text, "hook", hid)
        if sec is None or KIND_LABELS[hook["kind"]] not in sec:
            return (False, "{}: kind label {!r} missing".format(hid, KIND_LABELS[hook["kind"]]))
        wrong = [lab for kind, lab in KIND_LABELS.items() if kind != hook["kind"] and lab in sec]
        if wrong:
            return (False, "{}: also shows {}".format(hid, wrong))
    return True


@test("labels: every hook shows its own effect label and none of the other three")
def _(ctx):
    text = ctx.guide_text()
    for hid, hook in by_id(make_catalog()).items():
        sec = section(text, "hook", hid)
        if sec is None or EFFECT_LABELS[hook["effect"]] not in sec:
            return (False, "{}: effect label {!r} missing".format(hid, EFFECT_LABELS[hook["effect"]]))
        wrong = [lab for eff, lab in EFFECT_LABELS.items() if eff != hook["effect"] and lab in sec]
        if wrong:
            return (False, "{}: also shows {}".format(hid, wrong))
    return True


@test("labels: a switchable hook with a 'timer' rule shows the timer label only")
def _(ctx):
    sec = section(ctx.guide_text(), "hook", "zeta-guard") or ""
    return (RULE_LABELS["timer"] in sec and RULE_LABELS["keep"] not in sec and NOT_LISTED_LABEL not in sec,
            "section: {!r}".format(sec[:300]))


@test("labels: a switchable hook with a 'keep' rule shows the keep label only")
def _(ctx):
    sec = section(ctx.guide_text(), "hook", "yankee-keep") or ""
    return (RULE_LABELS["keep"] in sec and RULE_LABELS["timer"] not in sec and NOT_LISTED_LABEL not in sec,
            "section: {!r}".format(sec[:300]))


@test("labels: a switchable hook absent from the rules shows 'Not in hooks/switch-rules.conf, so no switch works on it' and no rule label")
def _(ctx):
    sec = section(ctx.guide_text(), "hook", "xray-unlisted") or ""
    return (NOT_LISTED_LABEL in sec and not any(lab in sec for lab in RULE_LABELS.values()),
            "section: {!r}".format(sec[:300]))


@test("labels: the not-listed label appears only for the switchable hook that is not listed")
def _(ctx):
    text = ctx.guide_text()
    holders = [hid for hid in by_id(make_catalog()) if NOT_LISTED_LABEL in (section(text, "hook", hid) or "")]
    return (holders == ["xray-unlisted"], "shown on {}".format(holders))


@test("labels: an always-on hook that IS listed in the rules file shows no rule label")
def _(ctx):
    sec = section(ctx.guide_text(), "hook", "whiskey-on") or ""
    shown = [lab for lab in list(RULE_LABELS.values()) + [NOT_LISTED_LABEL] if lab in sec]
    return (bool(sec) and not shown, "shows {}".format(shown))


@test("labels: outside and not-connected hooks show no rule label and no not-listed label")
def _(ctx):
    text = ctx.guide_text()
    for hid in ("victor-out", "uniform-nc"):
        sec = section(text, "hook", hid) or ""
        shown = [lab for lab in list(RULE_LABELS.values()) + [NOT_LISTED_LABEL] if lab in sec]
        if not sec or shown:
            return (False, "{}: shows {}".format(hid, shown))
    return True


@test("labels: changing the rules file changes the label (timer to keep, and an unlisted hook becoming listed)")
def _(ctx):
    tree = ctx.tree(rules_text="zeta-guard keep\nxray-unlisted timer\nyankee-keep keep\n")
    ctx.run(tree)
    text = (tree.guide_bytes() or b"").decode("utf-8")
    zeta, xray = section(text, "hook", "zeta-guard") or "", section(text, "hook", "xray-unlisted") or ""
    ok = (RULE_LABELS["keep"] in zeta and RULE_LABELS["timer"] not in zeta
          and RULE_LABELS["timer"] in xray and NOT_LISTED_LABEL not in xray)
    return (ok, "zeta {!r} / xray {!r}".format(zeta[-160:], xray[-160:]))


@test("labels: a rules line with a bad rule word leaves the hook unlisted (it follows load_rules)")
def _(ctx):
    tree = ctx.tree(rules_text="zeta-guard sometimes\nyankee-keep keep\n")
    ctx.run(tree)
    sec = section((tree.guide_bytes() or b"").decode("utf-8"), "hook", "zeta-guard") or ""
    return (NOT_LISTED_LABEL in sec, "section: {!r}".format(sec[-200:]))


# ------------------------------------------------------------------ verbatim fields

def every_hook_section(ctx):
    text = ctx.guide_text()
    for hid, hook in by_id(make_catalog()).items():
        sec = section(text, "hook", hid)
        if sec is None:
            raise AssertionError("no section for {}".format(hid))
        yield hid, hook, sec


def verbatim_test(name, strings_of):
    def run(ctx):
        missing = []
        for hid, hook, sec in every_hook_section(ctx):
            for s in strings_of(hook):
                if s not in sec:
                    missing.append("{}: {!r}".format(hid, s))
        return (not missing, "not found inside its hook's section: {}".format(missing[:6]))
    TESTS.append(("verbatim: " + name, run))


verbatim_test("each hook's 'when' text", lambda h: [h["when"]])
verbatim_test("each hook's 'summary' text", lambda h: [h["summary"]])
verbatim_test("every 'details' paragraph (Markdown punctuation untouched)", lambda h: h["details"])
verbatim_test("every example's title, you_or_claude, hook and result (all of 1, 2 and 3 examples)",
              lambda h: [e[k] for e in h["examples"] for k in ("title", "you_or_claude", "hook", "result")])
verbatim_test("each hook's 'if_off' text", lambda h: [h["if_off"]])
verbatim_test("each non-empty 'kind_reason'", lambda h: [h["kind_reason"]] if h["kind_reason"] else [])
verbatim_test("each non-empty 'bypass'", lambda h: [h["bypass"]] if h["bypass"] else [])
verbatim_test("each event name", lambda h: h["events"])
verbatim_test("each hook's name (as its heading)", lambda h: ["### " + h["name"]])


@test("verbatim: non-ASCII text comes through as the same UTF-8 characters")
def _(ctx):
    text = ctx.guide_text()
    return ("caf\u00e9 \u2014 \u65e5\u672c" in text, "the accented/CJK characters are missing or altered")


@test("order: a hook's details paragraphs and its examples appear in catalog order")
def _(ctx):
    for hid, hook, sec in every_hook_section(ctx):
        wanted = hook["details"] + [e["title"] for e in hook["examples"]]
        positions = [sec.find(s) for s in wanted]
        if -1 in positions or positions != sorted(positions):
            return (False, "{}: positions {}".format(hid, positions))
    return True


@test("order: events appear in the order the catalog lists them")
def _(ctx):
    sec = section(ctx.guide_text(), "hook", "zeta-guard") or ""
    a, b = sec.find("PreToolUse"), sec.find("Stop")
    return (-1 < a < b, "PreToolUse at {}, Stop at {}".format(a, b))


@test("verbatim: nothing from one hook leaks into another hook's section")
def _(ctx):
    text = ctx.guide_text()
    secs = dict((hid, section(text, "hook", hid) or "") for hid in by_id(make_catalog()))
    tags = {"zeta-guard": "ZETA", "yankee-keep": "YANKEE", "xray-unlisted": "XRAY", "whiskey-on": "WHISKEY",
            "victor-out": "VICTOR", "uniform-nc": "UNIFORM"}
    for hid, sec in secs.items():
        for other, tag in tags.items():
            if other != hid and re.search(r"(DETAIL|SUMMARY|WHEN|IFOFF|REASON|BYPASS|EX\d)-?" + tag, sec):
                return (False, "{} holds text of {}".format(hid, other))
    return True


@test("bypass: an empty bypass produces no bypass line (a twin with a non-empty bypass differs by exactly those lines)")
def _(ctx):
    twin = make_catalog()
    by_id(twin)["yankee-keep"]["bypass"] = "TWIN-BYPASS-TEXT"
    tree_b = ctx.tree(catalog=twin)
    rc, _o, err = ctx.run(tree_b)
    text_a, text_b = ctx.guide_text(), (tree_b.guide_bytes() or b"").decode("utf-8")
    if rc != 0 or "TWIN-BYPASS-TEXT" not in text_b:
        return (False, "twin build failed or lost the bypass text (exit {}, stderr {!r})".format(rc, err))
    a_lines = non_blank(lines_of(text_a))
    b_lines = non_blank(ln for ln in lines_of(text_b) if "TWIN-BYPASS-TEXT" not in ln)
    return (a_lines == b_lines, "the outputs differ by more than the bypass line(s)")


@test("bypass: a non-empty bypass is shown in its own hook's section only")
def _(ctx):
    text = ctx.guide_text()
    holders = [hid for hid in by_id(make_catalog()) if "BYPASS-" in (section(text, "hook", hid) or "")]
    return (sorted(holders) == ["uniform-nc", "xray-unlisted", "zeta-guard"], "shown on {}".format(holders))


# ------------------------------------------------------------------ render()

RENDER_PROBE = r"""
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("build_guide_probe", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
with open(sys.argv[2], encoding="utf-8") as handle:
    catalog = json.load(handle)
rules = json.loads(sys.argv[3])
frozen = json.dumps(catalog, sort_keys=True)
first = mod.render(catalog, rules)
second = mod.render(catalog, rules)
payload = {"first": first, "same": first == second, "untouched": json.dumps(catalog, sort_keys=True) == frozen,
           "is_str": isinstance(first, str)}
sys.stdout.buffer.write(json.dumps(payload).encode("ascii"))
"""


def probe_render(ctx, tree, rules):
    proc = subprocess.run([sys.executable, "-B", "-c", RENDER_PROBE, tree.script,
                           os.path.join(tree.root, "hooks", "catalog.json"), json.dumps(rules)],
                          cwd=ctx.cwd, env=clean_env(), capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError("render probe exit {}: {}".format(proc.returncode, proc.stderr.decode("utf-8", "replace")[-400:]))
    return json.loads(proc.stdout.decode("ascii"))


@test("render: render(catalog, rules) returns a str equal to the file the command line writes")
def _(ctx):
    tree = ctx.tree()
    got = probe_render(ctx, tree, DEFAULT_RULES)
    return (got["is_str"] and got["first"].encode("utf-8") == ctx.default_guide(), "render() output differs from the written guide")


@test("render: render is pure (same result twice, input catalog not modified, nothing written)")
def _(ctx):
    tree = ctx.tree()
    before = tree.snapshot()
    got = probe_render(ctx, tree, DEFAULT_RULES)
    return (got["same"] and got["untouched"] and tree.snapshot() == before,
            "same={} untouched={} tree changed={}".format(got["same"], got["untouched"], tree.snapshot() != before))


@test("render: an empty rules dict makes every switchable hook 'not listed'")
def _(ctx):
    tree = ctx.tree()
    text = probe_render(ctx, tree, {})["first"]
    ok = all(NOT_LISTED_LABEL in (section(text, "hook", h) or "") for h in ("zeta-guard", "yankee-keep", "xray-unlisted"))
    return (ok and not any(lab in text for lab in RULE_LABELS.values()), "a rule label shows with no rules")


# ------------------------------------------------------------------ --check

def stat_key(path):
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns)


@test("check: exits 0 when the file on disk is byte-identical to what would be written, and changes nothing")
def _(ctx):
    tree = ctx.tree(guide=ctx.default_guide())
    before = (tree.snapshot(), stat_key(tree.guide))
    rc, _o, err = ctx.run(tree, ["--check"])
    return (rc == 0 and (tree.snapshot(), stat_key(tree.guide)) == before, "exit {} stderr {!r}".format(rc, err))


def stale_check(ctx, guide):
    tree = ctx.tree(guide=guide)
    before = (tree.snapshot(), stat_key(tree.guide))
    rc, out, err = ctx.run(tree, ["--check"])
    after = (tree.snapshot(), stat_key(tree.guide))
    return rc, out, err, before == after


def expected_bytes(ctx):
    return ctx.default_guide()


@test("check: a guide that differs exits 1 with the exact message on stderr, and the file is left as it was")
def _(ctx):
    rc, _o, err, unchanged = stale_check(ctx, b"# Hooks guide\n\nsomething else\n")
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged,
            "exit {} stderr {!r} unchanged={}".format(rc, err, unchanged))


@test("check: a guide with one extra trailing newline is out of date (byte-exact comparison)")
def _(ctx):
    rc, _o, err, unchanged = stale_check(ctx, expected_bytes(ctx) + b"\n")
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged, "exit {} stderr {!r}".format(rc, err))


@test("check: a guide with the last newline missing is out of date")
def _(ctx):
    rc, _o, err, unchanged = stale_check(ctx, expected_bytes(ctx)[:-1])
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged, "exit {} stderr {!r}".format(rc, err))


@test("check: a guide with Windows line ends is out of date")
def _(ctx):
    rc, _o, err, unchanged = stale_check(ctx, expected_bytes(ctx).replace(b"\n", b"\r\n"))
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged, "exit {} stderr {!r}".format(rc, err))


@test("check: a guide that differs by one changed letter is out of date")
def _(ctx):
    data = expected_bytes(ctx)
    i = data.index(b"ZETA")
    rc, _o, err, unchanged = stale_check(ctx, data[:i] + b"ZETB" + data[i + 4:])
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged, "exit {} stderr {!r}".format(rc, err))


@test("check: an empty guide file is out of date")
def _(ctx):
    rc, _o, err, unchanged = stale_check(ctx, b"")
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and unchanged, "exit {} stderr {!r}".format(rc, err))


@test("check: a guide that is current for an older catalog is out of date once the catalog changes")
def _(ctx):
    changed = make_catalog()
    by_id(changed)["zeta-guard"]["summary"] = "SUMMARY-ZETA edited."
    tree = ctx.tree(catalog=changed, guide=expected_bytes(ctx))
    rc, _o, err = ctx.run(tree, ["--check"])
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE, "exit {} stderr {!r}".format(rc, err))


@test("check: a missing guide exits 1 with the exact message, and does not create it")
def _(ctx):
    tree = ctx.tree()
    before = tree.snapshot()
    rc, _o, err = ctx.run(tree, ["--check"])
    return (rc == 1 and err.rstrip("\n") == STALE_MESSAGE and tree.snapshot() == before,
            "exit {} stderr {!r} tree changed={}".format(rc, err, tree.snapshot() != before))


@test("check: after a write, --check passes; after the catalog changes, --check fails until the next write")
def _(ctx):
    tree = ctx.tree()
    ctx.run(tree)
    first = ctx.run(tree, ["--check"])[0]
    edited = make_catalog()
    by_id(edited)["yankee-keep"]["when"] = "WHEN-YANKEE edited"
    with open(os.path.join(tree.root, "hooks", "catalog.json"), "w", encoding="utf-8") as handle:
        json.dump(edited, handle, ensure_ascii=False)
    second = ctx.run(tree, ["--check"])[0]
    ctx.run(tree)
    third = ctx.run(tree, ["--check"])[0]
    return ((first, second, third) == (0, 1, 0), "exit codes {}".format((first, second, third)))


# ------------------------------------------------------------------ errors write nothing

INVALID_KIND = make_catalog()
by_id(INVALID_KIND)["zeta-guard"]["kind"] = "bogus"


def error_case(ctx, args, tree_kwargs, want_tokens=()):
    """Run with a broken input; expect exit 2, 'build_guide: ' on stderr, and nothing written."""
    for with_guide in (False, True):
        old = b"previous guide\n"
        tree = ctx.tree(guide=old if with_guide else None, **tree_kwargs)
        before = tree.snapshot()
        mtime = stat_key(tree.guide) if with_guide else None
        rc, out, err = ctx.run(tree, args)
        problems = []
        if rc != 2:
            problems.append("exit {}".format(rc))
        if not err.startswith("build_guide: "):
            problems.append("stderr {!r} does not start with 'build_guide: '".format(err[:80]))
        if tree.snapshot() != before or (with_guide and stat_key(tree.guide) != mtime):
            problems.append("the tree changed")
        if not with_guide and tree.guide_bytes() is not None:
            problems.append("a guide was created")
        if with_guide and tree.guide_bytes() != old:
            problems.append("the existing guide changed")
        missing = [t for t in want_tokens if t not in err]
        if missing:
            problems.append("stderr does not name {}: {!r}".format(missing, err[:200]))
        if problems:
            return (False, "{} guide: {}".format("with" if with_guide else "without", "; ".join(problems)))
    return True


for _mode_name, _args in (("write", []), ("--check", ["--check"])):
    TESTS.append(("invalid catalog ({}): a bad kind exits 2, names the hook and field, writes nothing".format(_mode_name),
                  (lambda a: lambda ctx: error_case(ctx, a, {"catalog": INVALID_KIND}, ["zeta-guard", "kind"]))(_args)))
    TESTS.append(("invalid catalog ({}): invalid JSON exits 2, writes nothing".format(_mode_name),
                  (lambda a: lambda ctx: error_case(ctx, a, {"catalog_text": '{"categories": [}'}))(_args)))
    TESTS.append(("invalid catalog ({}): a missing catalog.json exits 2, writes nothing".format(_mode_name),
                  (lambda a: lambda ctx: error_case(ctx, a, {"no_catalog": True}))(_args)))
    TESTS.append(("unreadable rules ({}): a folder named switch-rules.conf exits 2, writes nothing".format(_mode_name),
                  (lambda a: lambda ctx: error_case(ctx, a, {"rules": "dir"}))(_args)))
    TESTS.append(("unreadable rules ({}): a missing switch-rules.conf exits 2, writes nothing".format(_mode_name),
                  (lambda a: lambda ctx: error_case(ctx, a, {"rules": "missing"}))(_args)))

_EMPTY_HOOKS = make_catalog()
_EMPTY_HOOKS["hooks"] = []
TESTS.append(("invalid catalog (write): a catalog whose categories hold no hooks exits 2, writes nothing",
              lambda ctx: error_case(ctx, [], {"catalog": _EMPTY_HOOKS})))
_NEWLINE = make_catalog()
by_id(_NEWLINE)["xray-unlisted"]["summary"] = "two\nlines"
TESTS.append(("invalid catalog (write): a newline inside a text exits 2 naming the hook, writes nothing",
              lambda ctx: error_case(ctx, [], {"catalog": _NEWLINE}, ["xray-unlisted"])))


def bad_args_case(ctx, args):
    for with_guide in (False, True):
        old = b"previous guide\n"
        tree = ctx.tree(guide=old if with_guide else None)
        before = tree.snapshot()
        mtime = stat_key(tree.guide) if with_guide else None
        rc, out, err = ctx.run(tree, args)
        problems = []
        if rc != 2:
            problems.append("exit {}".format(rc))
        if not err.strip():
            problems.append("no usage line on stderr")
        if WROTE_LINE in out:
            problems.append("claims it wrote the guide")
        if tree.snapshot() != before or (with_guide and stat_key(tree.guide) != mtime):
            problems.append("the tree changed")
        if problems:
            return (False, "{} guide: {}".format("with" if with_guide else "without", "; ".join(problems)))
    return True


for _args in (["--bogus"], ["extra"], ["--check", "extra"], ["extra", "--check"], ["-x"], [""]):
    TESTS.append(("arguments: {!r} exits 2 with a usage line on stderr and writes nothing".format(_args),
                  (lambda a: lambda ctx: bad_args_case(ctx, a))(_args)))


@test("arguments: --check on its own does not print the 'wrote' line")
def _(ctx):
    tree = ctx.tree(guide=ctx.default_guide())
    rc, out, _err = ctx.run(tree, ["--check"])
    return (rc == 0 and WROTE_LINE not in out, "stdout {!r}".format(out))


@test("independence: the result does not depend on the working folder the script is started from")
def _(ctx):
    tree = ctx.tree()
    sub = os.path.join(tree.root, "docs")
    rc, out, _err = ctx.run(tree, cwd=sub)
    return (rc == 0 and tree.guide_bytes() == ctx.default_guide(), "exit {} stdout {!r}".format(rc, out))


# ------------------------------------------------------------------ the real repository

@test("repo: build_guide.py --check on the real repository exits 0 (docs/hooks-guide.md is current)")
def _(ctx):
    rc, out, err = run_script(SCRIPT_PATH, ["--check"], ctx.cwd)
    return (rc == 0, "exit {} stdout {!r} stderr {!r}".format(rc, out, err))


# ------------------------------------------------------------------ runner

def main():
    if not os.path.isfile(SCRIPT_PATH):
        check("script under test exists ({})".format(SCRIPT_PATH), False, "no such file")
        for name, _fn in TESTS:
            check(name, False, "script under test is missing: {}".format(SCRIPT_PATH))
        print("\nbuild_guide: {} passed, {} failed".format(passed, failed))
        return 1
    check("script under test exists ({})".format(SCRIPT_PATH), True)
    base = tempfile.mkdtemp(prefix="build-guide-test-")
    try:
        ctx = Ctx(os.path.realpath(base))
        for name, fn in TESTS:
            guarded(name, fn, ctx)
    finally:
        for path, _dirs, files in os.walk(base):
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
            for fname in files:
                try:
                    os.chmod(os.path.join(path, fname), 0o600)
                except OSError:
                    pass
        shutil.rmtree(base, ignore_errors=True)
    print("\nbuild_guide: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and not OVERRIDDEN:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
