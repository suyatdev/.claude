#!/usr/bin/env python3
"""Tests for hooks/dashboard/catalog.py, the validator for hooks/catalog.json.
Run: /usr/bin/python3 -I hooks/dashboard/catalog.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-dashboard.md, "Contract 3 -- the catalog". Two parts:
  * unit tests: one valid fixture catalog built in code, accepted by validate()/load(); then one mutation
    per rule of the catalog.json shape, each of which must raise CatalogError (and, where a hook is at
    fault, name that hook's ID and the field).
  * repo tests (names start "repo"): the real hooks/catalog.json against the real hooks/switch-rules.conf,
    settings.json and the hook scripts on disk.

CATALOG_UNDER_TEST=<path to a catalog.py> loads a different module (to falsify the suite against a stub);
a run against an override never writes a test marker. A module that is missing or does not import turns
every test red, it does not stop the suite with 0 tests.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import contextlib
import copy
import importlib.util
import io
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
DEFAULT_MODULE = os.path.join(_HERE, "catalog.py")
MODULE_PATH = os.getenv("CATALOG_UNDER_TEST") or DEFAULT_MODULE

HOOKS_DIR = os.path.join(ROOT, "hooks")
SETTINGS_PATH = os.path.join(ROOT, "settings.json")
RULES_PATH = os.path.join(HOOKS_DIR, "switch-rules.conf")
CATALOG_PATH = os.path.join(HOOKS_DIR, "catalog.json")

HOOK_KEYS = ("id", "script", "name", "category", "kind", "kind_reason", "events", "when", "summary",
             "details", "effect", "examples", "if_off", "bypass")
CATEGORY_KEYS = ("id", "title", "blurb")
EXAMPLE_KEYS = ("title", "you_or_claude", "hook", "result")
KINDS = ("switchable", "always-on", "outside", "not-connected")
EFFECTS = ("blocks", "asks", "reminds", "works-quietly")
# Fields that hold one non-empty string on every hook; kind_reason and bypass are handled separately.
PLAIN_STRING_FIELDS = ("script", "name", "when", "summary", "if_off")

EXPECTED_SWITCHABLE = 23
EXPECTED_ALWAYS_ON = {"create-worktree", "verify-hook-wiring"}
EXPECTED_NOT_CONNECTED = {"checkpoint-before-modify", "require-project-standards",
                          "scan-invisible-unicode", "session-start"}
EXPECTED_OUTSIDE = 3
EXPECTED_TOTAL = 32

passed = failed = 0
TESTS = []  # (name, fn(cat, tmp)) in definition order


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


# ------------------------------------------------------------------ module under test

def load_module():
    spec = importlib.util.spec_from_file_location("catalog_under_test", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ the valid fixture

def make_valid():
    """A catalog that is valid by the written rules: all four kinds, all four effects, 1/2/3 examples."""
    def ex(tag):
        return {"title": "Example {}".format(tag), "you_or_claude": "You run `cmd {}`.".format(tag),
                "hook": "It stops with a message about {}.".format(tag),
                "result": "Nothing changes ({}).".format(tag)}
    return {
        "categories": [
            {"id": "safety", "title": "Secrets and outside code", "blurb": "Keeps secrets in."},
            {"id": "other", "title": "Other apps and plugins", "blurb": "Not run from this folder."},
        ],
        "hooks": [
            {"id": "alpha-guard", "script": "alpha-guard.sh", "name": "Alpha guard", "category": "safety",
             "kind": "switchable", "kind_reason": "", "events": ["PreToolUse"],
             "when": "Before a shell command runs.", "summary": "Stops one bad thing.",
             "details": ["It looks at the command.", "It lets harmless commands through (caf\u00e9)."],
             "effect": "blocks", "examples": [ex("a")], "if_off": "Bad things are not stopped.",
             "bypass": "Put `ALPHA_EXEMPT=why` before the command."},
            {"id": "beta-make", "script": "beta-make.sh", "name": "Beta maker", "category": "safety",
             "kind": "always-on", "kind_reason": "Breaking it would stop every session.",
             "events": ["WorktreeCreate", "WorktreeRemove"], "when": "When a worktree is made.",
             "summary": "Makes the folder.", "details": ["One paragraph."], "effect": "asks",
             "examples": [ex("b1"), ex("b2"), ex("b3")], "if_off": "It cannot be turned off.",
             "bypass": ""},
            {"id": "live-handoff", "script": "handoff/live-handoff.sh", "name": "Live handoff",
             "category": "other", "kind": "switchable", "kind_reason": "", "events": ["UserPromptSubmit"],
             "when": "When you send a prompt.", "summary": "Keeps notes.", "details": ["Para A.", "Para B."],
             "effect": "reminds", "examples": [ex("c1"), ex("c2")], "if_off": "Notes go stale.",
             "bypass": ""},
            {"id": "gamma-app", "script": "Installed by the Gamma app, outside this folder",
             "name": "Gamma app", "category": "other", "kind": "outside",
             "kind_reason": "Another program owns it.", "events": [], "when": "When Gamma says so.",
             "summary": "Gamma's own thing.", "details": ["Not ours."], "effect": "works-quietly",
             "examples": [ex("d")], "if_off": "Gamma stops working.", "bypass": ""},
            {"id": "delta-idle2", "script": "delta-idle2.sh", "name": "Delta idle", "category": "safety",
             "kind": "not-connected", "kind_reason": "No settings entry runs it.", "events": [],
             "when": "Never, today.", "summary": "Unplugged.", "details": ["Waiting."], "effect": "blocks",
             "examples": [ex("e")], "if_off": "Nothing: it never runs.", "bypass": ""},
        ],
    }


def H(data, hook_id):
    for hook in data["hooks"]:
        if hook["id"] == hook_id:
            return hook
    raise KeyError(hook_id)


def C(data, cat_id):
    for cat in data["categories"]:
        if cat["id"] == cat_id:
            return cat
    raise KeyError(cat_id)


def names_token(message, token):
    """True when token appears in message as a whole word (so `kind` is not satisfied by `kind_reason`)."""
    return re.search(r"(?<![\w-])" + re.escape(token) + r"(?![\w-])", message) is not None


def expect_error(cat, data, tokens=(), label=""):
    """validate(data) must raise CatalogError whose message names every token."""
    try:
        cat.validate(data)
    except cat.CatalogError as exc:
        message = str(exc)
        missing = [t for t in tokens if not names_token(message, t)]
        return (not missing, "CatalogError {!r} does not name {}".format(message, missing))
    return (False, "validate() accepted it{}".format(" ({})".format(label) if label else ""))


def expect_error_load(cat, path, tokens=()):
    try:
        cat.load(path)
    except cat.CatalogError as exc:
        message = str(exc)
        missing = [t for t in tokens if not names_token(message, t)]
        return (not missing, "CatalogError {!r} does not name {}".format(message, missing))
    return (False, "load() returned instead of raising")


# ------------------------------------------------------------------ unit: the module surface

@test("surface: CatalogError is an Exception subclass")
def _(cat, tmp):
    return isinstance(cat.CatalogError, type) and issubclass(cat.CatalogError, Exception)


@test("surface: KINDS, EFFECTS, CATEGORY_FIELDS, HOOK_FIELDS, EXAMPLE_FIELDS are tuples with the contract values")
def _(cat, tmp):
    pairs = [("KINDS", KINDS), ("EFFECTS", EFFECTS), ("CATEGORY_FIELDS", CATEGORY_KEYS),
             ("HOOK_FIELDS", HOOK_KEYS), ("EXAMPLE_FIELDS", EXAMPLE_KEYS)]
    for name, want in pairs:
        got = getattr(cat, name)
        if not isinstance(got, tuple) or set(got) != set(want) or len(got) != len(want):
            return (False, "{} = {!r}, want the members of {!r}".format(name, got, want))
    return True


@test("surface: MAX_EXAMPLES is 3")
def _(cat, tmp):
    return cat.MAX_EXAMPLES == 3


# ------------------------------------------------------------------ unit: accepted input

@test("accept: the valid fixture (all four kinds, all four effects, 1/2/3 examples) validates and returns None")
def _(cat, tmp):
    return cat.validate(make_valid()) is None


@test("accept: validate does not modify the catalog it is given")
def _(cat, tmp):
    data = make_valid()
    before = copy.deepcopy(data)
    cat.validate(data)
    return data == before


@test("accept: validate and load print nothing, accepted or rejected")
def _(cat, tmp):
    out, err = io.StringIO(), io.StringIO()
    path = write_catalog_file(tmp, make_valid(), "quiet.json")
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        cat.validate(make_valid())
        cat.load(path)
        for bad in ({"categories": [], "hooks": "x"}, None):
            try:
                cat.validate(bad)
            except cat.CatalogError:
                pass
        try:
            cat.load(os.path.join(tmp, "nope.json"))
        except cat.CatalogError:
            pass
    return (out.getvalue() == "" and err.getvalue() == "",
            "stdout {!r} stderr {!r}".format(out.getvalue(), err.getvalue()))


@test("accept: an empty bypass is allowed")
def _(cat, tmp):
    data = make_valid()
    H(data, "alpha-guard")["bypass"] = ""
    cat.validate(data)
    return True


@test("accept: ids made of letters-digits groups joined by single hyphens ('x', 'a1-b2-c3', '9')")
def _(cat, tmp):
    for good in ("x", "a1-b2-c3", "9"):
        data = make_valid()
        H(data, "delta-idle2")["id"] = good
        cat.validate(data)
    return True


@test("accept: Markdown (backticks, pipes, angle brackets) and non-ASCII text in strings")
def _(cat, tmp):
    data = make_valid()
    hook = H(data, "alpha-guard")
    hook["summary"] = "Uses `code`, a | pipe, <b>tags</b>, and caf\u00e9 \u2014 \u65e5\u672c."
    cat.validate(data)
    return True


@test("accept: a hook may be in the same category as another, and a category may hold several hooks")
def _(cat, tmp):
    data = make_valid()
    return sum(1 for h in data["hooks"] if h["category"] == "safety") == 3 and cat.validate(data) is None


# ------------------------------------------------------------------ unit: load()

def write_catalog_file(tmp, data, name="catalog.json"):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    return path


def bad_file(tmp, name, data):
    path = os.path.join(tmp, name)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


@test("load: a valid file comes back as an equal dict")
def _(cat, tmp):
    data = make_valid()
    return cat.load(write_catalog_file(tmp, data)) == data


@test("load: reads UTF-8 whatever the locale says (non-ASCII text survives)")
def _(cat, tmp):
    data = make_valid()
    path = bad_file(tmp, "utf8.json", json.dumps(data, ensure_ascii=False).encode("utf-8"))
    got = cat.load(path)
    return got["hooks"][0]["details"][1].endswith("(caf\u00e9).")


@test("load: runs validate (an invalid catalog file raises CatalogError naming the hook and field)")
def _(cat, tmp):
    data = make_valid()
    H(data, "alpha-guard")["kind"] = "bogus"
    return expect_error_load(cat, write_catalog_file(tmp, data, "invalid-kind.json"), ["alpha-guard", "kind"])


@test("load: invalid JSON raises CatalogError")
def _(cat, tmp):
    return expect_error_load(cat, bad_file(tmp, "bad.json", b'{"categories": [}'))


@test("load: an empty file raises CatalogError")
def _(cat, tmp):
    return expect_error_load(cat, bad_file(tmp, "empty.json", b""))


@test("load: bytes that are not UTF-8 raise CatalogError")
def _(cat, tmp):
    text = json.dumps(make_valid(), ensure_ascii=False).replace("Keeps secrets in.", "Keeps caf\u00e9 in.")
    return expect_error_load(cat, bad_file(tmp, "latin1.json", text.encode("latin-1")))


@test("load: JSON that is not an object raises CatalogError")
def _(cat, tmp):
    for i, text in enumerate((b"[]", b"null", b'"x"', b"7")):
        res = expect_error_load(cat, bad_file(tmp, "top{}.json".format(i), text))
        if not res[0]:
            return (False, "{!r}: {}".format(text, res[1]))
    return True


@test("load: a missing file raises CatalogError, not OSError")
def _(cat, tmp):
    return expect_error_load(cat, os.path.join(tmp, "no-such-file.json"))


@test("load: a folder where the file should be raises CatalogError")
def _(cat, tmp):
    path = os.path.join(tmp, "a-folder.json")
    os.mkdir(path)
    return expect_error_load(cat, path)


@test("load: a file the user may not read raises CatalogError")
def _(cat, tmp):
    path = write_catalog_file(tmp, make_valid(), "locked.json")
    os.chmod(path, 0o000)
    try:
        if os.access(path, os.R_OK):  # running as root: chmod cannot lock the file, nothing to measure
            return (False, "cannot lock a file in this environment (running as root?)")
        return expect_error_load(cat, path)
    finally:
        os.chmod(path, 0o600)


# ------------------------------------------------------------------ unit: one mutation per rule

def mutation(name, tokens, fn):
    """Register: apply fn(data) to a fresh valid catalog; validate must then raise, naming `tokens`."""
    def run(cat, tmp):
        data = make_valid()
        fn(data)
        return expect_error(cat, data, tokens, name)
    TESTS.append(("reject: " + name, run))


def _set(hook_id, key, value):
    def apply(d):
        H(d, hook_id)[key] = value
    return apply


def _pop(hook_id, key):
    return lambda d: H(d, hook_id).pop(key)


# top level
mutation("top level: an extra key", ["colour"], lambda d: d.update({"colour": 1}))
mutation("top level: 'categories' missing", ["categories"], lambda d: d.pop("categories"))
mutation("top level: 'hooks' missing", ["hooks"], lambda d: d.pop("hooks"))
mutation("top level: 'categories' is a dict", ["categories"], lambda d: d.update({"categories": {}}))
mutation("top level: 'categories' is a string", ["categories"], lambda d: d.update({"categories": "x"}))
mutation("top level: 'hooks' is a dict", ["hooks"], lambda d: d.update({"hooks": {}}))
mutation("top level: 'hooks' is null", ["hooks"], lambda d: d.update({"hooks": None}))
mutation("top level: no hooks at all (every category is then unused)", [], lambda d: d.update({"hooks": []}))
mutation("top level: no categories at all (every hook's category is then unknown)", [],
         lambda d: d.update({"categories": []}))


def _non_dict_top(value):
    def run(cat, tmp):
        return expect_error(cat, value, [], repr(value))
    return run


for _value in ([], None, "text", 7, True):
    TESTS.append(("reject: top level is {!r}, not an object".format(_value), _non_dict_top(_value)))

# categories
mutation("category: key 'blurb' missing", ["safety", "blurb"], lambda d: C(d, "safety").pop("blurb"))
mutation("category: key 'title' missing", ["safety", "title"], lambda d: C(d, "safety").pop("title"))
mutation("category: key 'id' missing", ["id"], lambda d: C(d, "safety").pop("id"))
mutation("category: an extra key", ["safety", "colour"], lambda d: C(d, "safety").update({"colour": "red"}))
mutation("category: an element that is not an object", [], lambda d: d["categories"].append("safety"))
for _key in CATEGORY_KEYS:
    mutation("category: empty '{}'".format(_key), [_key] if _key == "id" else ["safety", _key],
             (lambda k: lambda d: C(d, "safety").update({k: ""}))(_key))
    for _bad in (5, True, None, ["x"]):
        mutation("category: '{}' is {!r}, not a string".format(_key, _bad), [_key],
                 (lambda k, b: lambda d: C(d, "safety").update({k: b}))(_key, _bad))
mutation("category: a newline inside the blurb", ["safety", "blurb"],
         lambda d: C(d, "safety").update({"blurb": "line one\nline two"}))
mutation("category: a carriage return inside the title", ["safety", "title"],
         lambda d: C(d, "safety").update({"title": "Secrets\rand code"}))
mutation("category: duplicate category id", ["other", "id"],
         lambda d: d["categories"].append({"id": "other", "title": "Again", "blurb": "Twice."}))
mutation("category: a category no hook uses", ["unused-cat"],
         lambda d: d["categories"].append({"id": "unused-cat", "title": "Unused", "blurb": "Nobody."}))

# hook: key set
for _key in HOOK_KEYS:
    mutation("hook: key '{}' missing".format(_key), ["alpha-guard", _key] if _key != "id" else ["id"],
             (lambda k: lambda d: H(d, "alpha-guard").pop(k))(_key))
mutation("hook: an extra key", ["alpha-guard", "colour"], _set("alpha-guard", "colour", "red"))
mutation("hook: an element that is not an object", [], lambda d: d["hooks"].append("alpha-guard"))
mutation("hook: duplicate hook id", ["alpha-guard", "id"],
         lambda d: d["hooks"].append(dict(copy.deepcopy(H(d, "alpha-guard")), name="Copy")))

# hook: id
for _bad_id in ("Bad_Id", "UPPER", "-lead", "trail-", "double--dash", "has space", "dot.id", "slash/id", ""):
    mutation("hook: id {!r} does not match the pattern".format(_bad_id), ["id"],
             _set("delta-idle2", "id", _bad_id))
for _bad in (5, True, None, ["x"]):
    mutation("hook: id is {!r}, not a string".format(_bad), ["id"], _set("delta-idle2", "id", _bad))

# hook: plain non-empty strings
for _field in PLAIN_STRING_FIELDS:
    mutation("hook: empty '{}'".format(_field), ["alpha-guard", _field], _set("alpha-guard", _field, ""))
    for _bad in (5, True, None, ["x"], {"a": 1}):
        mutation("hook: '{}' is {!r}, not a string".format(_field, _bad), ["alpha-guard", _field],
                 _set("alpha-guard", _field, _bad))
    mutation("hook: a newline inside '{}'".format(_field), ["alpha-guard", _field],
             _set("alpha-guard", _field, "one\ntwo"))
    mutation("hook: a carriage return inside '{}'".format(_field), ["alpha-guard", _field],
             _set("alpha-guard", _field, "one\rtwo"))
    mutation("hook: a CRLF inside '{}'".format(_field), ["alpha-guard", _field],
             _set("alpha-guard", _field, "one\r\ntwo"))

# hook: category, kind, effect
mutation("hook: category is not one of the category ids", ["alpha-guard", "category"],
         _set("alpha-guard", "category", "nowhere"))
mutation("hook: category is an empty string", ["alpha-guard", "category"], _set("alpha-guard", "category", ""))
mutation("hook: category is a number", ["alpha-guard", "category"], _set("alpha-guard", "category", 3))
mutation("hook: category is a list holding a valid id", ["alpha-guard", "category"],
         _set("alpha-guard", "category", ["safety"]))
for _bad in ("bogus", "Switchable", "ALWAYS-ON", "always_on", "not connected", "", 5, True, None, ["switchable"]):
    mutation("hook: kind {!r} is not one of the four".format(_bad), ["alpha-guard", "kind"],
             _set("alpha-guard", "kind", _bad))
for _bad in ("bogus", "Switchable", "ALWAYS-ON", "always_on", "not connected", "", 5, True, None, ["switchable"]):
    # Same bad kind, but with a kind_reason and events that fit a wired non-switchable hook, so no other
    # rule can reject it by accident: only the check on the kind itself can.
    def _bad_kind_consistent(d, bad=_bad):
        hook = H(d, "alpha-guard")
        hook["kind"] = bad
        hook["kind_reason"] = "Some reason."
    mutation("hook: kind {!r} is not one of the four (reason and events otherwise consistent)".format(_bad),
             ["alpha-guard", "kind"], _bad_kind_consistent)
for _bad in ("bogus", "block", "Blocks", "works_quietly", "quiet", "", 5, True, None, ["blocks"]):
    mutation("hook: effect {!r} is not one of the four".format(_bad), ["alpha-guard", "effect"],
             _set("alpha-guard", "effect", _bad))

# hook: kind_reason is empty if and only if the hook is switchable
mutation("kind_reason: a switchable hook with a reason", ["alpha-guard", "kind_reason"],
         _set("alpha-guard", "kind_reason", "Why not."))
for _hook_id, _kind in (("beta-make", "always-on"), ("gamma-app", "outside"), ("delta-idle2", "not-connected")):
    mutation("kind_reason: a {} hook with an empty reason".format(_kind), [_hook_id, "kind_reason"],
             _set(_hook_id, "kind_reason", ""))
    mutation("kind_reason: a {} hook with a newline in the reason".format(_kind), [_hook_id, "kind_reason"],
             _set(_hook_id, "kind_reason", "two\nlines"))
for _bad in (5, True, None, ["x"]):
    mutation("kind_reason: {!r} is not a string (non-switchable hook)".format(_bad), ["beta-make", "kind_reason"],
             _set("beta-make", "kind_reason", _bad))
    mutation("kind_reason: {!r} is not a string (switchable hook)".format(_bad), ["alpha-guard", "kind_reason"],
             _set("alpha-guard", "kind_reason", _bad))
mutation("kind_reason: a switchable hook turned always-on without giving a reason", ["alpha-guard", "kind_reason"],
         _set("alpha-guard", "kind", "always-on"))
mutation("kind_reason: an always-on hook turned switchable keeps its reason", ["beta-make", "kind_reason"],
         _set("beta-make", "kind", "switchable"))

# hook: events is empty if and only if the hook is outside / not-connected
mutation("events: an outside hook with events", ["gamma-app", "events"], _set("gamma-app", "events", ["PreToolUse"]))
mutation("events: a not-connected hook with events", ["delta-idle2", "events"],
         _set("delta-idle2", "events", ["SessionStart"]))
mutation("events: a switchable hook with no events", ["alpha-guard", "events"], _set("alpha-guard", "events", []))
mutation("events: an always-on hook with no events", ["beta-make", "events"], _set("beta-make", "events", []))
mutation("events: a duplicate event name", ["alpha-guard", "events"],
         _set("alpha-guard", "events", ["PreToolUse", "Stop", "PreToolUse"]))
mutation("events: the same name twice and nothing else", ["beta-make", "events"],
         _set("beta-make", "events", ["Stop", "Stop"]))
for _bad in ("PreToolUse", 5, True, None, {"PreToolUse": 1}):
    mutation("events: {!r} is not a list".format(_bad), ["alpha-guard", "events"], _set("alpha-guard", "events", _bad))
for _bad in (5, True, None, ["PreToolUse"]):
    mutation("events: a list holding {!r}".format(_bad), ["alpha-guard", "events"],
             _set("alpha-guard", "events", ["PreToolUse", _bad]))
mutation("events: a newline inside an event name", ["alpha-guard", "events"],
         _set("alpha-guard", "events", ["Pre\nToolUse"]))
mutation("events: a carriage return inside an event name", ["alpha-guard", "events"],
         _set("alpha-guard", "events", ["Pre\rToolUse"]))

# hook: details
mutation("details: an empty list", ["alpha-guard", "details"], _set("alpha-guard", "details", []))
mutation("details: an empty string in the list", ["alpha-guard", "details"], _set("alpha-guard", "details", [""]))
mutation("details: an empty string among good ones", ["alpha-guard", "details"],
         _set("alpha-guard", "details", ["Fine.", "", "Fine too."]))
for _bad in ("one paragraph", 5, True, None, {"a": "b"}):
    mutation("details: {!r} is not a list".format(_bad), ["alpha-guard", "details"], _set("alpha-guard", "details", _bad))
for _bad in (5, True, None, ["nested"]):
    mutation("details: a list holding {!r}".format(_bad), ["alpha-guard", "details"],
             _set("alpha-guard", "details", ["Fine.", _bad]))
mutation("details: a newline inside a paragraph", ["alpha-guard", "details"],
         _set("alpha-guard", "details", ["Fine.", "two\nlines"]))
mutation("details: a carriage return inside a paragraph", ["alpha-guard", "details"],
         _set("alpha-guard", "details", ["two\rlines"]))

# hook: examples
mutation("examples: an empty list (one is the fewest)", ["alpha-guard", "examples"], _set("alpha-guard", "examples", []))


def _four_examples(d):
    hook = H(d, "beta-make")
    hook["examples"] = hook["examples"] + [copy.deepcopy(hook["examples"][0])]


mutation("examples: four (three is the most)", ["beta-make", "examples"], _four_examples)
for _bad in ("an example", 5, True, None, {"title": "x"}):
    mutation("examples: {!r} is not a list".format(_bad), ["alpha-guard", "examples"], _set("alpha-guard", "examples", _bad))
for _bad in ("an example", 5, None, ["x"]):
    mutation("examples: a list holding {!r}, not an object".format(_bad), ["alpha-guard", "examples"],
             _set("alpha-guard", "examples", [_bad]))
for _key in EXAMPLE_KEYS:
    mutation("examples: key '{}' missing".format(_key), ["alpha-guard", "examples"],
             (lambda k: lambda d: H(d, "alpha-guard")["examples"][0].pop(k))(_key))
    mutation("examples: empty '{}'".format(_key), ["alpha-guard", "examples"],
             (lambda k: lambda d: H(d, "alpha-guard")["examples"][0].update({k: ""}))(_key))
    for _bad in (5, True, None, ["x"]):
        mutation("examples: '{}' is {!r}, not a string".format(_key, _bad), ["alpha-guard", "examples"],
                 (lambda k, b: lambda d: H(d, "alpha-guard")["examples"][0].update({k: b}))(_key, _bad))
    mutation("examples: a newline inside '{}'".format(_key), ["alpha-guard", "examples"],
             (lambda k: lambda d: H(d, "alpha-guard")["examples"][0].update({k: "a\nb"}))(_key))
    mutation("examples: a carriage return inside '{}'".format(_key), ["alpha-guard", "examples"],
             (lambda k: lambda d: H(d, "alpha-guard")["examples"][0].update({k: "a\rb"}))(_key))
mutation("examples: an extra key in an example", ["alpha-guard", "examples"],
         lambda d: H(d, "alpha-guard")["examples"][0].update({"colour": "red"}))
mutation("examples: a bad second example is found too", ["beta-make", "examples"],
         lambda d: H(d, "beta-make")["examples"][1].update({"result": ""}))
mutation("examples: a bad third example is found too", ["beta-make", "examples"],
         lambda d: H(d, "beta-make")["examples"][2].pop("hook"))

# hook: bypass (may be empty, must be a string without a newline)
for _bad in (5, True, None, ["x"]):
    mutation("bypass: {!r} is not a string".format(_bad), ["alpha-guard", "bypass"], _set("alpha-guard", "bypass", _bad))
mutation("bypass: a newline inside it", ["alpha-guard", "bypass"], _set("alpha-guard", "bypass", "a\nb"))
mutation("bypass: a carriage return inside it", ["alpha-guard", "bypass"], _set("alpha-guard", "bypass", "a\rb"))
mutation("bypass: a newline on a hook that comes later in the list is found too",
         ["live-handoff", "bypass"], _set("live-handoff", "bypass", "x\ny"))


# ------------------------------------------------------------------ repo: the real catalog

def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def real_hooks():
    return read_json(CATALOG_PATH)["hooks"]


def ids_of_kind(hooks, kind):
    return set(h["id"] for h in hooks if h["kind"] == kind)


def rules_ids():
    ids = []
    with open(RULES_PATH, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#"):
                ids.append(line.split()[0])
    return set(ids)


def settings_commands():
    """[(event, command)] for every command hook in the real settings.json."""
    out = []
    for event, groups in read_json(SETTINGS_PATH).get("hooks", {}).items():
        for group in groups:
            for hook in group.get("hooks", []):
                if "command" in hook:
                    out.append((event, hook["command"]))
    return out


LAUNCHER_RE = re.compile(r"\$HOME/\.claude/hooks/run-hook\.sh\s+(\S+\.sh)")


def launcher_ids():
    ids = set()
    for _event, command in settings_commands():
        for match in LAUNCHER_RE.finditer(command):
            ids.add(os.path.basename(match.group(1))[:-len(".sh")])
    return ids


def events_for_script(script):
    pattern = re.compile(r"hooks/" + re.escape(script) + r"(?![\w./-])")
    return set(event for event, command in settings_commands() if pattern.search(command))


def diff_detail(label_a, a, label_b, b):
    return "only in {}: {}; only in {}: {}".format(label_a, sorted(a - b), label_b, sorted(b - a))


@test("repo R1a: the IDs in hooks/switch-rules.conf are exactly the catalog's switchable IDs")
def _(cat, tmp):
    rules, cat_ids = rules_ids(), ids_of_kind(real_hooks(), "switchable")
    return (rules == cat_ids, diff_detail("rules", rules, "catalog", cat_ids))


@test("repo R1b: the catalog's switchable IDs are exactly the IDs settings.json routes through run-hook.sh")
def _(cat, tmp):
    routed, cat_ids = launcher_ids(), ids_of_kind(real_hooks(), "switchable")
    return (routed == cat_ids, diff_detail("settings.json", routed, "catalog", cat_ids))


@test("repo R1c: the three sets (rules, catalog switchable, launcher-routed) are non-empty and equal")
def _(cat, tmp):
    a, b, c = rules_ids(), ids_of_kind(real_hooks(), "switchable"), launcher_ids()
    return (bool(a) and a == b == c, "rules {} / catalog {} / settings {}".format(len(a), len(b), len(c)))


@test("repo R2a: 23 switchable hooks")
def _(cat, tmp):
    n = len(ids_of_kind(real_hooks(), "switchable"))
    return (n == EXPECTED_SWITCHABLE, "found {}".format(n))


@test("repo R2b: the always-on hooks are exactly create-worktree and verify-hook-wiring")
def _(cat, tmp):
    got = ids_of_kind(real_hooks(), "always-on")
    return (got == EXPECTED_ALWAYS_ON, diff_detail("catalog", got, "expected", EXPECTED_ALWAYS_ON))


@test("repo R2c: the not-connected hooks are exactly the four named in the spec")
def _(cat, tmp):
    got = ids_of_kind(real_hooks(), "not-connected")
    return (got == EXPECTED_NOT_CONNECTED, diff_detail("catalog", got, "expected", EXPECTED_NOT_CONNECTED))


@test("repo R2d: 3 outside hooks")
def _(cat, tmp):
    n = len(ids_of_kind(real_hooks(), "outside"))
    return (n == EXPECTED_OUTSIDE, "found {}".format(n))


@test("repo R2e: 32 hooks in all, and every hook ID is distinct")
def _(cat, tmp):
    hooks = real_hooks()
    return (len(hooks) == EXPECTED_TOTAL and len(set(h["id"] for h in hooks)) == len(hooks),
            "{} hooks, {} distinct IDs".format(len(hooks), len(set(h["id"] for h in hooks))))


@test("repo R3: each switchable and always-on hook lists exactly the events whose settings.json commands run its script")
def _(cat, tmp):
    bad = []
    wired = [h for h in real_hooks() if h["kind"] in ("switchable", "always-on")]
    for hook in wired:
        want = events_for_script(hook["script"])
        if set(hook["events"]) != want:
            bad.append("{}: catalog {} vs settings.json {}".format(hook["id"], sorted(hook["events"]), sorted(want)))
    return (bool(wired) and not bad, "; ".join(bad) or "no switchable or always-on hooks in the catalog")


@test("repo R3b: the ID of every hook that has a script is that script's file name without .sh")
def _(cat, tmp):
    bad = []
    hooks = real_hooks()
    for hook in hooks:
        if hook["kind"] == "outside":
            continue
        want = os.path.basename(hook["script"])
        want = want[:-3] if want.endswith(".sh") else want
        if hook["id"] != want:
            bad.append("{}: script {}".format(hook["id"], hook["script"]))
    return (bool(hooks) and not bad, "; ".join(bad) or "empty catalog")


@test("repo R4: every not-connected hook's script exists under hooks/ and settings.json registers it nowhere")
def _(cat, tmp):
    bad = []
    nc = [h for h in real_hooks() if h["kind"] == "not-connected"]
    for hook in nc:
        if not os.path.isfile(os.path.join(HOOKS_DIR, hook["script"])):
            bad.append("{}: hooks/{} missing".format(hook["id"], hook["script"]))
        found = events_for_script(hook["script"])
        if found:
            bad.append("{}: registered under {}".format(hook["id"], sorted(found)))
    return (bool(nc) and not bad, "; ".join(bad) or "no not-connected hooks in the catalog")


@test("repo R5: every switchable and always-on hook's script exists under hooks/ and is executable")
def _(cat, tmp):
    bad = []
    wired = [h for h in real_hooks() if h["kind"] in ("switchable", "always-on")]
    for hook in wired:
        path = os.path.join(HOOKS_DIR, hook["script"])
        if not (os.path.isfile(path) and os.access(path, os.X_OK)):
            bad.append("hooks/{}".format(hook["script"]))
    return (bool(wired) and not bad, "missing or not executable: {}".format(bad) if bad else "no wired hooks")


@test("repo R6: load(hooks/catalog.json) succeeds")
def _(cat, tmp):
    data = cat.load(CATALOG_PATH)
    return isinstance(data, dict) and set(data) == {"categories", "hooks"}


# ------------------------------------------------------------------ runner

def run_tests(cat, tmp):
    for name, fn in TESTS:
        guarded(name, fn, cat, tmp)


def main():
    try:
        cat = load_module()
    except BaseException as exc:  # a missing or broken module is every test red, not a crash
        check("module under test loads ({})".format(MODULE_PATH), False, repr(exc))
        for name, _fn in TESTS:
            check(name, False, "module under test does not load ({}): {!r}".format(MODULE_PATH, exc))
        print("\ncatalog: {} passed, {} failed".format(passed, failed))
        return 1
    check("module under test loads ({})".format(MODULE_PATH), True)
    tmp = tempfile.mkdtemp(prefix="catalog-test-")
    try:
        run_tests(cat, os.path.realpath(tmp))
    finally:
        for path, _dirs, files in os.walk(tmp):
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
            for fname in files:
                try:
                    os.chmod(os.path.join(path, fname), 0o600)
                except OSError:
                    pass
        shutil.rmtree(tmp, ignore_errors=True)
    print("\ncatalog: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_PATH == DEFAULT_MODULE:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
