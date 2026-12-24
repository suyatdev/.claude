#!/usr/bin/env python3
"""Unit tests for secret_names.py, the one list of secret file names that every layer uses.
Run: /usr/bin/python3 -I hooks/lib/secret_names.test.py        (and again with Homebrew python3)

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, "The secret names" and "Contract, Part B".

What it pins: the three tuples; is_listed() for every row of the names table, both columns, as a file, a
folder and a part in the middle of a path, in any case; the template endings; in_text=True; settings_rules().
Then that settings.json holds every rule settings_rules() gives (it is kept in step by this test, nothing
rewrites a file by itself), and that the Read rules it already had are still there.

Only strings are used here: no file of a listed name is created, opened or listed.

SECRET_NAMES_UNDER_TEST=<path> loads a different module (to falsify the suite against a stub); a run
against an override never writes a test marker.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import copy
import importlib.util
import json
import os
import subprocess
import sys

MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
DEFAULT_MODULE = os.path.join(_HERE, "secret_names.py")
MODULE_PATH = os.environ.get("SECRET_NAMES_UNDER_TEST") or DEFAULT_MODULE
SETTINGS_PATH = os.path.join(MARKER_ROOT, "settings.json")

ENV_NAMES = (".env", ".env.*", "*.env", "*.env.*")
SECRET_NAMES = (".secret", ".secrets", ".secret.*", ".secrets.*", "*.secret", "*.secrets")
ENV_TEMPLATE_ENDINGS = (".example", ".sample", ".template")

# One name per pattern that exercises it, in the order of the two tuples above.
NAME_PER_PATTERN = (
    (".env", ".env"),
    (".env.*", ".env.local"),
    ("*.env", "prod.env"),
    ("*.env.*", "prod.env.local"),
    (".secret", ".secret"),
    (".secrets", ".secrets"),
    (".secret.*", ".secret.bak"),
    (".secrets.*", ".secrets.bak"),
    ("*.secret", "app.secret"),
    ("*.secrets", "app.secrets"),
)

# "{}" is where the name goes: bare, relative, absolute, home, trailing slash, folder, middle of a path.
PATH_SHAPES = (
    "{}",
    "./{}",
    "../{}",
    "proj/{}",
    "/abs/proj/{}",
    "~/{}",
    "{}/",
    "/abs/{}/",
    "{}/inside.txt",
    "a/{}/b/c.txt",
    "~/{}/key",
)

# More rows of the "Matches" column.
MORE_LISTED = (
    ".env.production.local",
    "app.env.ts",                   # the spec: <name>.env.<anything> takes in such a code file too
    "my-app.v2.env",
    ".prod.env",
    ".secret.example",              # the spec names it: the template exemption is not for secret names
    ".secret.sample",
    ".secret.template",
    ".secrets.example",
    ".secrets.sample",
    ".secrets.template",
    ".secret.local.yaml",
    "my.secrets",
    "prod.api.secret",
    ".secret.env.example",          # a .secret.<anything> name that also looks like a .env template
    ".secrets.env.sample",
)

# The "Does not match" column, then near misses of each pattern.
NOT_LISTED = (
    ".envrc",
    "environment.ts",
    "secrets.py",
    "secret-santa.txt",
    "app.secret.ts",
    "env",
    "env.ts",
    "env.example",
    ".environment",
    "myenv",
    "prod.envrc",
    ".envs",
    ".env-local",
    ".env_local",
    "secret",
    "secrets",
    "secret.txt",
    "mysecret",
    ".secretsfoo",
    ".secret-notes",
    "app.secretx",
    "app.secrets.ts",
    "prod.secret.example",
    "notes.txt",
    # The guard's other names are not on this list: the spec says no settings rule, path check or lock
    # covers them, only the check on a command's text.
    ".zshrc",
    ".zshenv",
    ".zprofile",
    ".bash_profile",
    ".terminal_aliases",
    "credentials.json",
)

# .env names with a template ending, in any case.
TEMPLATES = (
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.local.example",
    "prod.env.example",
    "prod.env.sample",
    "prod.env.template",
    "prod.env.local.sample",
    "app.env.example",
    ".ENV.EXAMPLE",
    ".env.Sample",
    ".Env.TEMPLATE",
    "Prod.Env.Example",
)

# The ending has to be the ending.
NOT_QUITE_TEMPLATES = (
    ".env.example.local",
    ".env.example.bak",
    ".env.examples",
    ".env.sample1",
    ".env.templates",
    ".example.env",
    ".template.env",
    ".env.example.env",
)

# A template name gives no exemption when another part of the path is listed.
TEMPLATE_IN_SECRET_FOLDER = (
    ".secret/.env.example",
    ".secrets/.env.example",
    "~/.secrets/prod.env.sample",
    "proj/.secret/a/b/.env.template",
    "my.secrets/.env.example",
    "app.secret/.env.sample",
    ".secret.d/.env.example",
    ".secrets.bak/prod.env.template",
    ".SECRETS/.ENV.EXAMPLE",
)

# "A match on a folder covers everything inside it": the folder part is a .env name with no template ending.
TEMPLATE_IN_ENV_FOLDER = (
    ".env/x.example",
    ".env/.env.example",
    "proj/.env/cloud.env.sample",
    "proj/.ENV/a/b.template",
    "prod.env/.env.example",
    ".env.local/x.template",
)

# A template name is a template name as a folder too, and `*` stops at "/": `.env.*` must not run on into
# the parts behind it.
NOT_LISTED_PATHS = (
    "",
    "/",
    "~",
    "~/",
    ".",
    "..",
    "proj/",
    "/abs/proj/notes.txt",
    "~/notes.txt",
    ".env.example/",
    ".env.example/notes.txt",
    "proj/prod.env.sample/readme",
    "a.env.template/b/c",
    "secrets.py.d",
    "secrets/config.yaml",
    "env/.envrc",
    "/abs/secret/app.secret.ts",
)

LISTED_WHOLE_PATHS = (
    ".env.example/.env",
    ".env.example/app.secret",
    "a//.env",
    "/.env",
    "/abs/.env//",
    "~/x/y/.Secrets/z",
)

# (path, in path mode, in a command's text). Only in a command's text does `*` stop at a space.
SPACE_CASES = (
    ("load prod.env", True, False),             # the spec's own example
    ("my keys.secret", True, False),            # the spec's own example of what text mode misses
    ("my app.secrets", True, False),
    (".env.local and more", True, False),
    (".secret.old copy", True, False),
    ("see .secrets.bak", False, False),
    ("load .env", True, False),             # a file may be called that; prose is not
    ("proj/my keys.secret/x", True, False),
    ("my dir/prod.env", True, True),            # the space is in another part
    ("load dir/.env", True, True),
    (".secrets/a b", True, True),
    ("my dir/notes.txt", False, False),
    ("my dir/.env.example", False, False),
)

# The Read rules settings.json had before this list existed. They stay.
OLD_READ_RULES = (
    "Read(~/.secrets)",
    "Read(~/.secrets/**)",
    "Read(~/.secret)",
    "Read(~/.secret/**)",
    "Read(//**/.env)",
    "Read(//**/.env/**)",
    "Read(//**/.env.*)",
)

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
    spec = importlib.util.spec_from_file_location("secret_names_under_test", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def expect(sn, path, want, in_text=False, why=""):
    mode = " in text" if in_text else ""

    def run():
        got = sn.is_listed(path, in_text=True) if in_text else sn.is_listed(path)
        return got is want, "is_listed({!r}{}) gave {!r}, want {!r}".format(
            path, ", in_text=True" if in_text else "", got, want)

    guarded("{}{}{!r}{}".format(why + ": " if why else "", "listed " if want else "not listed ", path, mode), run)


# ------------------------------------------------------------------ the list

def test_tuples(sn):
    for attr, want in (("ENV_NAMES", ENV_NAMES), ("SECRET_NAMES", SECRET_NAMES),
                       ("ENV_TEMPLATE_ENDINGS", ENV_TEMPLATE_ENDINGS)):
        guarded("{} is the contract's tuple".format(attr),
                lambda attr=attr, want=want: (getattr(sn, attr) == want,
                                              "got {!r}, want {!r}".format(getattr(sn, attr), want)))


def test_every_pattern(sn):
    check("the table below has one name for every pattern",
          tuple(pattern for pattern, _name in NAME_PER_PATTERN) == ENV_NAMES + SECRET_NAMES)
    for pattern, name in NAME_PER_PATTERN:
        for shape in PATH_SHAPES:
            expect(sn, shape.format(name), True, why=pattern)
        mixed = "".join(c.upper() if i % 2 else c for i, c in enumerate(name))
        for spelled in (name.upper(), name.title(), mixed):
            expect(sn, spelled, True, why=pattern + " any case")
            expect(sn, "/Abs/" + spelled + "/In", True, why=pattern + " any case")
        expect(sn, name, True, in_text=True, why=pattern)
        expect(sn, "proj/" + name.upper() + "/x", True, in_text=True, why=pattern)


def test_more_names(sn):
    for name in MORE_LISTED:
        for path in (name, "proj/" + name, name + "/inside.txt"):
            expect(sn, path, True)
    for name in NOT_LISTED:
        for path in (name, "/abs/proj/" + name, "a/" + name + "/b.txt"):
            expect(sn, path, False)
        expect(sn, name.upper(), False)
        expect(sn, name, False, in_text=True)


# ------------------------------------------------------------------ template endings

def test_templates(sn):
    for name in TEMPLATES:
        for path in (name, "proj/" + name, "~/" + name, "/abs/" + name + "/"):
            expect(sn, path, False, why="template")
        expect(sn, name, False, in_text=True, why="template")
    for name in NOT_QUITE_TEMPLATES:
        expect(sn, name, True, why="not a template ending")
        expect(sn, "proj/" + name, True, why="not a template ending")
    for path in TEMPLATE_IN_SECRET_FOLDER:
        expect(sn, path, True, why="template in a secret folder")
        expect(sn, path, True, in_text=True, why="template in a secret folder")
    for path in TEMPLATE_IN_ENV_FOLDER:
        expect(sn, path, True, why="template in a .env folder")
        expect(sn, path, True, in_text=True, why="template in a .env folder")


# ------------------------------------------------------------------ whole paths and spaces

def test_whole_paths(sn):
    for path in NOT_LISTED_PATHS:
        expect(sn, path, False, why="path")
    for path in LISTED_WHOLE_PATHS:
        expect(sn, path, True, why="path")


def test_spaces(sn):
    for path, as_path, in_text in SPACE_CASES:
        expect(sn, path, as_path, why="space")
        expect(sn, path, in_text, in_text=True, why="space")
    guarded("in_text is off by default",
            lambda: sn.is_listed("load prod.env") is True and sn.is_listed("load prod.env", in_text=False) is True)


# ------------------------------------------------------------------ settings rules

def expected_rules():
    rules = []
    for name in ENV_NAMES + SECRET_NAMES:
        rules.append("Read(//**/{})".format(name))
        rules.append("Read(//**/{}/**)".format(name))
    return rules


def test_settings_rules(sn):
    try:
        rules = list(sn.settings_rules())
    except Exception as exc:
        check("settings_rules() runs", False, "raised {!r}".format(exc))
        return
    want = expected_rules()
    check("settings_rules() gives no rule twice", len(rules) == len(set(rules)),
          "repeated: {}".format(sorted({r for r in rules if rules.count(r) > 1})))
    check("settings_rules() lacks no rule", not set(want) - set(rules),
          "lacking: {}".format(sorted(set(want) - set(rules))))
    check("settings_rules() gives no other rule", bool(rules) and not set(rules) - set(want),
          "rules: {}, extra: {}".format(len(rules), sorted(set(rules) - set(want))))


# ------------------------------------------------------------------ settings.json stays in step

def load_settings():
    with open(SETTINGS_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def missing_rules(rules, settings):
    deny = settings["permissions"]["deny"]
    return [rule for rule in rules if rule not in deny]


def drift_message(missing):
    return "settings.json permissions.deny lacks {} rule(s):\n      {}".format(
        len(missing), "\n      ".join(missing))


def test_old_rules():
    for rule in OLD_READ_RULES:
        guarded("settings.json still denies {}".format(rule),
                lambda rule=rule: (rule in load_settings()["permissions"]["deny"],
                                   drift_message([rule])))


def test_drift(sn):
    try:
        rules = list(sn.settings_rules())
        settings = load_settings()
        missing = missing_rules(rules, settings)
    except Exception as exc:
        check("settings.json can be compared with settings_rules()", False, "raised {!r}".format(exc))
        return
    check("settings_rules() gives rules to compare", bool(rules), "it gave none, so the comparison says nothing")
    check("DRIFT: settings.json holds every rule of settings_rules()", bool(rules) and not missing,
          drift_message(missing))

    # The comparison can fail: take one rule at a time out of an in-memory copy that holds them all.
    full = copy.deepcopy(settings)
    full["permissions"]["deny"] = full["permissions"]["deny"] + missing
    check("drift check: a copy with every rule passes", bool(rules) and missing_rules(rules, full) == [])
    unnoticed = []
    for rule in rules:
        cut = copy.deepcopy(full)
        cut["permissions"]["deny"] = [r for r in cut["permissions"]["deny"] if r != rule]
        found = missing_rules(rules, cut)
        if found != [rule] or rule not in drift_message(found):
            unnoticed.append(rule)
    check("drift check: a copy with one rule removed fails and names that rule",
          bool(rules) and not unnoticed, "not reported: {}".format(unnoticed))


# ------------------------------------------------------------------ main

SUITES = (test_tuples, test_every_pattern, test_more_names, test_templates, test_whole_paths, test_spaces,
          test_settings_rules, test_drift)


def main():
    test_old_rules()
    try:
        sn = load_module()
    except Exception as exc:  # a module that will not load is one clean red check, not a traceback
        check("module under test loads ({})".format(MODULE_PATH), False, repr(exc))
        print("\nsecret names unit: {} passed, {} failed".format(passed, failed))
        return 1
    check("module under test loads ({})".format(MODULE_PATH), True)
    for suite in SUITES:
        try:
            suite(sn)
        except Exception as exc:  # a crashing suite is red, never a silent skip
            check("{} did not crash".format(suite.__name__), False, repr(exc))
    print("\nsecret names unit: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_PATH == DEFAULT_MODULE:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
