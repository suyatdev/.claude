#!/usr/bin/env python3
"""Unit tests for secret_folder_search.py: recursive searches, their filters, search folders and limits.
Run: /usr/bin/python3 -I hooks/lib/secret_folder_search.test.py        (and again with Homebrew python3)

Spec: docs/features/git-guard-folder-checks-and-secret-reads.md, B-R2 (last two rows), "Search filters",
"The rg rule" and "Limits of the folder search".

Everything goes through secret_reads.refusal(command, cwd) -> None or a one-line reason. The only names of
secret_folder_search used directly are MAX_ENTRIES and MAX_SECONDS, which are read at call time.

The filter answers that rest on what a tool really reads were measured with neutral names on macOS 27.2.1
(BSD grep 2.6.0, its find, and Claude Code's rg).

Every file is a dummy in this test's own temporary folder, and HOME points at that folder.

SECRET_READS_UNDER_TEST=<folder> loads secret_reads.py and secret_folder_search.py from there (to falsify
the suite against a stub); a run against an override never writes a test marker.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import builtins
import importlib
import io
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
MODULE_DIR = os.path.abspath(os.environ.get("SECRET_READS_UNDER_TEST") or _HERE)

SMALL_FOLDER_FILES = 30
SLOW_FOLDER_FILES = 3000

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok   -- {}".format(name))
    else:
        failed += 1
        print("FAIL -- {}\n    {}".format(name, detail))


# Every file below is a dummy.
FILES = (
    "proj/.env", "proj/notes.txt", "proj/a.py", "proj/docs/x.md", "proj/src/b.py",
    "proj2/.env/key", "proj2/a.py",                 # a listed FOLDER
    "proj3/.ENV", "proj3/a.py",                     # another letter case
    "proj4/.env", "proj4/app.secret", "proj4/a.py",
    "clean/notes.txt", "clean/src/a.ts", "clean/docs/x",
    "deep/a/b/c/app.secret",
    "many/one/.env", "many/two/notes.txt",
    "tmpl/.env.example", "tmpl/a.py",
    "upper/APP.Secret",
    "folded/my.secrets/key",
)


def build(root):
    bulk = tuple("big/f{}".format(i) for i in range(SMALL_FOLDER_FILES))
    bulk += tuple("big2/f{}".format(i) for i in range(SMALL_FOLDER_FILES))
    bulk += tuple("slow/f{}".format(i) for i in range(SLOW_FOLDER_FILES))
    for name in FILES + bulk:
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write("KEY DUMMY\n")


# ------------------------------------------------------------------ rows: (folder, command)
# The folder is the one Claude Code reports, relative to the fixture root ("" is the root).
# "<root>" in a command stands for the fixture root.

REFUSED = {
    "grep over a folder that holds a listed file": (
        ("", "grep -rn KEY proj"),
        ("", "grep -R KEY proj"),
        ("", "grep --recursive KEY proj"),
        ("", "grep KEY proj -r"),
        ("", "grep -n -r KEY proj"),
        ("", "egrep -r KEY proj"),
        ("", "fgrep -r KEY proj"),
        ("", "/usr/bin/grep -r KEY proj"),
        ("", "grep -rnA3 KEY proj"),
        ("", "grep -rn KEY deep"),
        ("", "grep -rn KEY upper"),
        ("", "grep -rn KEY folded"),
        ("", "true && grep -rn KEY proj | head"),
        ("clean", "grep -rn KEY src; grep -rn KEY ../proj"),
    ),
    "the folder comes from the reported folder or a cd": (
        ("proj", "grep -rn KEY ."),
        ("proj", "rg KEY"),
        ("clean", "grep -rn KEY <root>/proj"),
        ("clean", "cd ../proj && grep -rn KEY"),
        ("", "cd proj && grep -rn src"),                 # "src" is the pattern, not the folder
        ("proj", "grep -rn KEY nosuchfolder"),
        ("clean", "grep -rn KEY ~/proj"),
    ),
    "the folder is not clear from the text": (
        ("clean", 'grep -rn KEY "$D"'),
        ("clean", 'cd "$D" && grep -rn KEY'),
        ("clean", 'cd "$D" && rg KEY'),
    ),
    "a wildcard folder is filled in, and every match counts": (
        ("", "grep -rn KEY many/*"),
        ("", "grep -rn KEY clean many/*"),
        ("", "grep -rn KEY pro*"),
        ("clean", "grep -rn KEY ../pro*"),
        ("clean", "rg KEY ../many/*/"),
        ("", "find many/* -type f -exec cat {} +"),
    ),
    "an option with a separate value: the current folder is searched too": (
        ("", "cd proj && grep -rn -A 3 KEY"),
        ("", "cd proj && grep -rn -A 3 notes.txt"),
        ("proj", "grep -rn -A 3 KEY ../clean"),
        ("proj", "grep -rn -m 5 KEY ../clean"),
        ("proj", "rg -A 3 KEY ../clean"),
        ("proj", "rg -g '*.py' KEY ../clean"),
    ),
    "rg": (
        ("", "rg KEY proj"),
        ("", "rg -t json KEY proj"),
        ("", "rg -uu KEY proj"),
        ("", "rg -. KEY proj"),
        ("", "rg -ng '*' KEY proj"),
        ("", "rg -g '*' KEY proj"),
        ("", "rg -g '*.py' KEY proj"),
        ("", "rg --glob='.*' KEY proj"),
        ("", "rg --iglob '*ENV*' KEY proj"),
        ("", "cd proj && rg --hidden -g '!x' KEY"),
        ("", "rg -g '!.env' KEY proj3"),
        ("", "rg -g '!.env' KEY proj4"),
    ),
    "rg: a '!' glob does not count next to another filter": (
        ("", "rg --iglob '*' -g '!.env' KEY proj"),
        ("", "rg -g '!.env' -g '*' KEY proj"),
        ("", "rg -g '!.env' --glob-case-insensitive KEY proj"),
        ("", "rg -g '!.env' --type py KEY proj"),
        ("", "rg -g '!.env' --type-not js KEY proj"),
        ("", "rg -g '!.env' -tpy KEY proj"),
        ("", "rg -g '!.env' -T py KEY proj"),
        ("", "rg -g '!.env' --ignore-file notes.txt KEY proj"),
    ),
    "rg: a glob that is unclear or holds a slash": (
        ("", "rg -g '!proj/.env' KEY proj"),
        ("", "rg -g '!**/.env' KEY proj"),
        ("", "rg -g '!{.env}' KEY proj"),
        ("", "rg -g '![.]env' KEY proj"),
        ("", "rg -g '!.env/' KEY proj"),
    ),
    "find -exec": (
        ("", "find proj -type f -exec cat {} +"),
        ("", "find proj -type f -exec head -1 {} \\;"),
        ("", "cd proj && find . -type f -exec cat {} +"),
        ("", "find proj -name '*.txt' -o -type f -exec cat {} +"),
        ("", "find proj -name '*.txt' -or -type f -exec cat {} +"),
        ("", "find proj -name '*.txt' , -type f -exec cat {} +"),
        ("", "find proj -not -name '.e*' -o -type f -exec cat {} +"),
        ("", "find proj2 -type f -not -name '.e*' -exec cat {} +"),     # files inside the folder
        ("", "find proj3 -type f -not -name '.e*' -exec cat {} +"),     # another letter case
    ),
    "git grep --no-index or --untracked": (
        ("", "git grep --no-index KEY proj"),
        ("clean", "git grep --no-index KEY <root>/proj"),
        ("proj", "git grep --untracked KEY"),
        ("clean", "cd ../proj && git grep --no-index KEY"),
        ("clean", "git -C ../proj grep --untracked KEY"),
    ),
    "a filter that leaves the listed file in does not count": (
        ("", "grep -rn --include=.env KEY proj"),
        ("", "grep -rn --exclude=.env KEY proj2"),
        ("", "grep -rn --exclude=.env KEY proj3"),
        ("", "grep -rn --exclude=.env KEY proj4"),
        ("", "grep -rn --exclude-dir=.env KEY proj"),
        ("", "grep -rn --exclude=.env --include='*' KEY proj"),
        ("", "grep -rn --include='a/*' KEY proj"),
        ("", "grep -rn --exclude='x/.e*' KEY proj"),
        ("", "grep -rn --exclude-dir='x/.env' KEY proj2"),
        ("", "grep -rn KEY proj -- --exclude=.env"),
        ("", "rg --hidden KEY proj -- -g '!.env'"),
    ),
    "a filter that is not clear from the text": (
        ("", "grep -rn --include='*.{env,txt}' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='!.env' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='a{b,c}' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='[ab]' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='a\\b' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='a,b' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude='a b' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude-dir=docs/ KEY proj"),
        ("", "grep -rn --include='*.txt' --exclude=.env KEY proj"),     # the two greps disagree
        ("", "find proj -name '*.{py,txt}' -exec cat {} +"),
        ("", "find proj -name '[an]*' -exec cat {} +"),
    ),
}

PASSED = {
    "a filter leaves the listed file out": (
        ("", "grep -rn --exclude=.env KEY proj"),
        ("", "grep -rn --exclude='.e*' KEY proj"),
        ("", "grep -rn --exclude=.env --exclude-dir=docs KEY proj"),
        ("", "grep -rn --exclude-dir=.env KEY proj2"),
        ("", "grep -rn --exclude=.env --exclude='*.secret' KEY proj4"),
        ("", "rg -g '!.env' KEY proj"),
        ("", "rg --hidden --glob='!.env' KEY proj"),
        ("", "rg --glob '!.env' KEY proj"),
        ("", "rg -n -i -g '!.env' KEY proj"),
        ("", "cd proj && rg -g '!.env' KEY"),
        ("", "find proj -type f -not -name '.e*' -exec cat {} +"),
        ("", "find proj -type f ! -name '.e*' -exec cat {} +"),
    ),
    "a filter picks only other files": (
        ("", "grep -rn --include='*.txt' KEY proj"),
        ("", "grep -rn --include='**/*.py' KEY proj"),                  # compared behind the last /
        ("", "find proj -name '*.txt' -exec cat {} +"),
        ("", "find proj -name notes.txt -exec cat {} \\;"),
    ),
    "a folder with no listed file": (
        ("", "grep -rn KEY clean"),
        ("", "rg KEY clean"),
        ("", "grep -rn KEY tmpl"),
        ("", "find clean -type f -exec cat {} +"),
        ("clean", "grep -rn KEY ."),
        ("clean", "rg KEY"),
        ("clean", "grep -rn KEY src"),
        ("clean", "grep -rn KEY nosuch"),
        ("clean", 'grep -rn "$PAT" src'),
        ("proj", "grep -rn KEY <root>/clean"),
        ("", "grep -rn KEY clea*"),
        ("clean", "git grep --no-index KEY"),
        ("clean", "git grep --untracked KEY src"),
    ),
    "-e, -f, -g '!...' and a joined value do not add the current folder": (
        ("proj", "grep -rn KEY ../clean"),
        ("proj", "grep -rn -A3 KEY ../clean"),
        ("proj", "grep -rn -e KEY ../clean"),
        ("proj", "grep -rn -f ../clean/notes.txt ../clean"),
        ("proj", "rg -g '!x' KEY ../clean"),
    ),
    "not a recursive search": (
        ("", "grep -n KEY proj/notes.txt"),
        ("", "grep -rn KEY proj/notes.txt"),
        ("", "ls -R proj"),
        ("", "find proj -type f"),
        ("", "find proj -name '*.py'"),
        ("proj", "git grep KEY"),
        ("proj", "git log --oneline"),
    ),
}


def ask(refusal, label, command, cwd):
    """(True, result), or (False, None) after a red check for a crash."""
    try:
        return True, refusal(command, cwd)
    except Exception as exc:  # a crashing row is red, never a silent skip
        check(label, False, "raised {!r}".format(exc))
        return False, None


def is_reason(got):
    return isinstance(got, str) and bool(got.strip()) and "\n" not in got.strip()


def expect(refusal, root, folder, command, want_refused, label):
    cwd = os.path.join(root, folder) if folder else root
    ran, got = ask(refusal, label, command.replace("<root>", root), cwd)
    if not ran:
        return
    if want_refused:
        check("refused -- " + label, is_reason(got), "want a one-line reason, got {!r}".format(got))
    else:
        check("passes -- " + label, got is None, "want None, got {!r}".format(got))


def test_tables(refusal, search, root):
    for table, want in ((REFUSED, True), (PASSED, False)):
        for group, rows in table.items():
            for folder, command in rows:
                expect(refusal, root, folder, command, want,
                       "{}: {!r} in {}".format(group, command, folder or "."))


def test_limits(refusal, search, root):
    got = (getattr(search, "MAX_ENTRIES", None), getattr(search, "MAX_SECONDS", None))
    ran, small = ask(refusal, "default limits", "grep -rn KEY big", root)
    if ran:
        check("default limits are 50000 entries and 2.0 seconds, and a small clean folder passes",
              got == (50000, 2.0) and small is None, "constants {!r}, result {!r}".format(got, small))
    old = got
    try:
        search.MAX_ENTRIES = 3
        for command in ("grep -rn KEY big", "rg KEY big", "find big -type f -exec cat {} +",
                        "git grep --no-index KEY big", "cat big/*"):
            expect(refusal, root, "", command, True, "past the entry limit: {!r}".format(command))
        expect(refusal, root, "clean", "cat notes.txt", False, "a tiny limit stops no plain command")

        search.MAX_ENTRIES = SMALL_FOLDER_FILES * 3 // 2    # one folder of the two fits, both do not
        for command in ("grep -rn KEY big", "grep -rn KEY big2"):
            expect(refusal, root, "", command, False, "within the limit: {!r}".format(command))
        for command in ("grep -rn KEY big big2", "grep -rn KEY big; grep -rn KEY big2",
                        "cat big/*; grep -rn KEY big2"):
            expect(refusal, root, "", command, True, "one limit for the whole line: {!r}".format(command))

        search.MAX_ENTRIES = 50000
        expect(refusal, root, "", "grep -rn KEY slow", False, "a large clean folder within both limits")
        search.MAX_SECONDS = 0.0
        expect(refusal, root, "", "grep -rn KEY slow", True, "past the time limit")
    finally:
        search.MAX_ENTRIES, search.MAX_SECONDS = old


def test_messages(refusal, search, root):
    """A refusal for a limit, or for something not clear, says how to go on."""
    def says_how(label, command, cwd):
        ran, got = ask(refusal, label, command, cwd)
        if ran:
            text = got.lower() if isinstance(got, str) else ""
            check(label + " says: a smaller folder or an exclude",
                  is_reason(got) and "smaller" in text and "exclude" in text, "got {!r}".format(got))

    old = getattr(search, "MAX_ENTRIES", None)
    try:
        search.MAX_ENTRIES = 3
        says_how("limit refusal", "grep -rn KEY big", root)
    finally:
        search.MAX_ENTRIES = old
    says_how("unclear-filter refusal", "grep -rn --exclude=.env --exclude='[ab]' KEY proj", root)
    says_how("unclear-folder refusal", 'grep -rn KEY "$D"', os.path.join(root, "clean"))


def test_names_only(refusal, search, root):
    """The search reads names and never opens a file."""
    opened = []
    real = (builtins.open, io.open, os.open)

    def watch(function):
        def wrapper(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)) and os.fsdecode(path).startswith(root):
                opened.append(os.fsdecode(path))
            return function(path, *args, **kwargs)
        return wrapper

    try:
        builtins.open, io.open, os.open = watch(real[0]), watch(real[1]), watch(real[2])
        ran, got = ask(refusal, "names only", "grep -rn KEY proj", root)
    finally:
        builtins.open, io.open, os.open = real
    if ran:
        check("a search finds the listed file without opening any file", is_reason(got) and not opened,
              "result {!r}, opened {!r}".format(got, opened))


SUITES = (test_tables, test_limits, test_messages, test_names_only)


def load():
    sys.path.insert(0, MODULE_DIR)
    sys.path.append(_HERE)  # shell_segments and secret_names, when a stub folder does not hold them
    modules = [importlib.import_module(name) for name in ("secret_reads", "secret_folder_search")]
    for module in modules:
        if os.path.dirname(os.path.abspath(module.__file__)) != MODULE_DIR:
            raise ImportError("{} loaded from {}, not {}".format(module.__name__, module.__file__, MODULE_DIR))
    return modules


def main():
    try:
        reads, search = load()
        refusal = reads.refusal
    except Exception as exc:  # a module that will not load is one clean red check, not a traceback
        check("both modules load from {}".format(MODULE_DIR), False, repr(exc))
        print("\nsecret folder search unit: {} passed, {} failed".format(passed, failed))
        return 1
    check("both modules load from {}".format(MODULE_DIR), True)
    root = os.path.realpath(tempfile.mkdtemp(prefix="folder-search-unit-"))
    old_home = os.environ.get("HOME")
    try:
        build(root)
        os.environ["HOME"] = root  # "~" never reaches the real home folder
        for suite in SUITES:
            try:
                suite(refusal, search, root)
            except Exception as exc:  # a crashing suite is red, never a silent skip
                check("{} did not crash".format(suite.__name__), False, repr(exc))
    finally:
        if old_home is not None:
            os.environ["HOME"] = old_home
        shutil.rmtree(root, ignore_errors=True)
    print("\nsecret folder search unit: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_DIR == _HERE:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
