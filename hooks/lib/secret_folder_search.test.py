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
    "nest/.env", "nest/low/notes.txt",              # shortcut/in is a link to nest/low
    "repo/proj/.env", "repo/sub/notes.txt",         # repo holds a bare .git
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
    os.makedirs(os.path.join(root, "shortcut"))
    os.symlink(os.path.join(root, "nest", "low"), os.path.join(root, "shortcut", "in"))
    for name in ("objects", "refs"):
        os.makedirs(os.path.join(root, "repo", ".git", name))
    with open(os.path.join(root, "repo", ".git", "HEAD"), "w") as handle:
        handle.write("ref: refs/heads/main\n")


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
    "plain grep reads the folder it is given, one level deep (Mark, rule 1)": (
        ("proj", "grep -n KEY ."),
        ("", "grep -n KEY *"),
        ("", "grep KEY proj"),
        ("", "grep -n KEY clean proj"),
        ("", "grep -n KEY proj/"),
        ("", "grep -n -e KEY proj"),
        ("", "grep -n -f clean/notes.txt proj"),
        ("", "grep -n KEY upper"),
        ("clean", "grep -n KEY ../proj"),
        ("clean", "grep -n KEY <root>/proj"),
        ("", "cd proj && grep -n KEY ."),
        ("", "grep -n KEY pro*"),
        ("clean", "grep -n KEY ../pro*"),
        ("", "grep -n KEY many/*"),
        ("proj", "ls | grep KEY ."),
        ("", "grep -n --exclude=.env KEY proj3"),
        ("", "grep -n --exclude=.env KEY proj4"),
        ("clean", 'W=<root>/proj; grep -n KEY "$W"'),
        ("clean", 'grep -n KEY "$HOME/proj"'),
        ("clean", 'cd "$D" && grep -n KEY .'),           # surely a folder, and not clear which
    ),
    "grep -d recurse is grep -r": (
        ("", "grep -n -d recurse KEY deep"),
        ("", "/usr/bin/grep -n -d recurse KEY deep"),
        ("", "grep -n --directories=recurse KEY deep"),
    ),
    "braces in a search folder (review 2)": (
        ("clean", "grep -rn KEY ../{proj,nosuch}"),
        ("clean", "grep -rn KEY ../{clean,proj}"),
        ("clean", "grep -n KEY ../{clean,proj}"),
        ("clean", "rg KEY ../{clean,proj}"),
        ("clean", "find ../{clean,proj} -type f -exec cat {} +"),
    ),
    "find: only a filter in front of the first -exec counts (review 4)": (
        ("", "find proj -type f -exec cat {} + -name '*.txt'"),
        ("", "find proj -type f -exec cat {} \\; -name '*.txt'"),
        ("", "find proj -type f -exec cat {} + -not -name '.e*'"),
    ),
    "grep --include is also compared with the path as typed (review 5)": (
        ("", "egrep -rn --include='*deep*' KEY deep"),
        ("", "/usr/bin/grep -rn --include='*deep*' KEY deep"),
        ("", "timeout 9 grep -rn --include='*deep*' KEY deep"),
        ("clean", "/usr/bin/grep -rn --include='*deep*' KEY ../deep"),
    ),
    ".. behind a link is the parent of the link's target (review 8)": (
        ("", "cd shortcut/in && grep -rn KEY .."),
        ("", "cd shortcut/in && rg KEY .."),
    ),
    "a search behind a wrapper written as a path (review 9)": (
        ("clean", "/usr/bin/time -l grep -rn KEY ../proj"),
        ("clean", "/usr/bin/nohup grep -rn KEY ../proj"),
    ),
    "git grep from the top of the repository (review, contrived)": (
        ("repo/sub", "git grep --untracked KEY -- ':/proj'"),
    ),
    "a folder filled in from $HOME or the line holds a listed file (Mark, rule 2)": (
        ("clean", 'W=<root>/proj; grep -rn KEY "$W"'),
        ("clean", 'W=<root>/proj; cd "$W" && grep -rn KEY'),
        ("clean", 'grep -rn KEY "$HOME/proj"'),
        ("clean", "grep -rn KEY ${HOME}/proj"),
        ("clean", 'HOME=<root>/proj; grep -rn KEY "$HOME"'),
    ),
    "a variable that does not count as a plain value set on the line (Mark, rule 2)": (
        ("clean", 'W=$(pwd); grep -rn KEY "$W"'),
        ("clean", 'W="$(pwd)"; grep -rn KEY "$W"'),
        ("clean", 'W=`pwd`; grep -rn KEY "$W"'),
        ("clean", 'W=<root>/clean; W=<root>/clean/src; grep -rn KEY "$W"'),
        ("clean", 'W=<root>/clean; read -r W; grep -rn KEY "$W"'),
        ("clean", 'W=<root>/clean grep -rn KEY "$W"'),
        ("clean", 'grep -rn KEY "$W"; W=<root>/clean'),
        ("clean", 'for W in <root>/clean; do grep -rn KEY "$W"; done'),
        ("clean", 'W=<root>/clea*; grep -rn KEY "$W"'),
        ("clean", 'W=<root>/{clean,tmpl}; grep -rn KEY "$W"'),
        ("clean", 'W=$OTHER/clean; grep -rn KEY "$W"'),
        ("clean", 'W=$HOME/clean; grep -rn KEY "$W"'),
        ("clean", 'grep -rn KEY "$HOME_DIR/clean"'),
    ),
    "rg that does not only read a pipe (Mark, rule 3)": (
        ("", "ls | rg KEY proj"),
        ("proj", "false || rg KEY"),
        ("proj", "true && rg KEY"),
        ("proj", "true; rg KEY"),
        ("proj", "true\nrg KEY"),
        ("proj", "true & rg KEY"),
        ("proj", "rg KEY | head"),
        ("proj", "ls | rg fix; rg KEY"),
        ("proj", "ls | wc -l\nrg KEY"),
        ("proj", "(ls | wc -l); rg KEY"),
        ("proj", "echo 'a | b' && rg KEY"),
        ("proj", "find . -type f | xargs rg KEY"),
        ("proj", "rg --files; rg KEY"),
        ("", "rg --files-with-matches KEY proj"),
        ("", "rg --files-without-match KEY proj"),
    ),
    "find -exec of a command that reads": (
        ("proj", "find . -exec grep -r KEY {} +"),
        ("", "find . -name proj -exec grep -r KEY {} +"),
        ("", "find . -name proj -exec grep -R KEY {} +"),
        ("", "find . -name proj -exec rg KEY {} +"),
        ("proj", "find . -name __pycache__ -exec rm -rf {} + -o -type f -exec cat {} +"),
    ),
    "searches the round 1 mutations showed untested": (
        ("clean", "env grep -rn KEY ../proj"),
        ("clean", "sudo -u nobody grep -rn KEY ../proj"),
        ("clean", "if grep -rn KEY ../proj; then :; fi"),
        ("clean", "rgrep KEY ../proj"),
        ("clean", "grep -rn $(printf KEY) ../proj"),
        ("", "rg -ug '!.env' KEY proj"),
        ("", "find proj ! ! -name '.e*' -type f -exec cat {} +"),
        ("", "find proj \\( -type f \\) -exec cat {} +"),
        ("", "cat deep/**/app.*"),
    ),
    "rg: a later --json cancels --files and prints file text (review round 2, O2)": (
        ("proj", "rg --hidden --files --json ."),
        ("proj", "rg --hidden --json --files ."),
    ),
    "a variable followed by `:` or `[` is not filled in (review round 2, O3)": (
        ("clean", "W=../proj/a.py; grep -rn KEY $W:h"),
        ("clean", 'W=../proj/a.py; grep -rn KEY "$W:h"'),
        ("clean", "W=../proj/a.py; grep -rn KEY $W[1,-1]"),
    ),
    "a variable the line does not surely give (round 2 mutations)": (
        ("clean", 'W=src; for W in <root>/proj; do :; done; grep -rn KEY "$W"'),
        ("clean", 'W=src; unset W; grep -rn KEY "$W"'),
        ("clean", 'W=src; printf -v W %s <root>/proj; grep -rn KEY "$W"'),
        ("clean", 'W=src; declare W=<root>/proj; grep -rn KEY "$W"'),
        ("clean", 'W=src; export W="$X"; grep -rn KEY "$W"'),
        ("clean", 'W=src; W+=/../../proj; grep -rn KEY "$W"'),
        ("clean", 'W=src; W[1]=../proj; grep -rn KEY "$W"'),
        ("clean", 'W=src; eval "$X"; grep -rn KEY "$W"'),
        ("clean", 'W=src; . ./x.sh; grep -rn KEY "$W"'),
        ("clean", '(W=src); grep -rn KEY "$W"'),
        ("clean", 'if false; then\nW=src\nfi\ngrep -rn KEY "$W"'),
        ("clean", 'f() { true; W=<root>/clean; }; grep -rn KEY "$W"'),
        ("clean", 'echo `true; W=src; true`; grep -rn KEY "$W"'),
        ("clean", 'false && W=src; grep -rn KEY "$W"'),
        ("clean", 'W=src | cat; grep -rn KEY "$W"'),
        ("clean", 'W=src & grep -rn KEY "$W"'),
        ("clean", 'W=src true; grep -rn KEY "$W"'),
        ("clean", 'HOME=$X; grep -rn KEY "$HOME/clean"'),
    ),
    "searches the round 2 mutations showed untested": (
        ("proj", "ls | rg KEY < /dev/null"),
        ("proj", "ls | grep -rn KEY"),
        ("", "find . -maxdepth 1 -name proj -exec grep -d recurse KEY {} \\;"),
        ("repo/sub", "git grep --untracked KEY -- ':(top)proj'"),
        ("", "/usr/bin/grep -rn --include='dee*' KEY de*"),
        ("clean", "grep -rn KEY " + "{a,b}" * 20),
        ("clean", 'cd "$D" && grep -n KEY proj/'),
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
    "plain grep: what it does not read (Mark, rule 1)": (
        ("", "grep -n KEY deep"),
        ("", "grep -n KEY de*"),
        ("", "grep -n KEY many"),
        ("proj", "grep KEY"),
        ("proj", "cat notes.txt | grep KEY"),
        ("proj", "ls | grep -A 3 KEY"),
        ("proj", "grep -n KEY notes.txt"),
        ("proj", "grep -n -m 1 KEY notes.txt"),
        ("proj", "grep -n KEY *"),
        ("", "grep -n KEY clean"),
        ("", "grep -n KEY tmpl"),
        ("", "grep -n --exclude=.env KEY proj"),
        ("proj", "grep -n --exclude=.env KEY ."),
        ("", "grep -n proj clean/notes.txt"),
        # Only Claude's own `grep` function reads a folder without -r; these say "Is a directory" (measured).
        ("", "egrep -n KEY proj"),
        ("", "fgrep -n KEY proj"),
        ("", "/usr/bin/grep -n KEY proj"),
    ),
    "plain grep over a word the text does not make clear (Mark, rule 1)": (
        ("proj", 'grep -n KEY "$F"'),
        ("proj", 'grep -c KEY "$DIR/notes.txt"'),
        ("proj", 'for f in notes.txt a.py; do grep -n KEY "$f"; done'),
    ),
    "braces in a search folder, no listed piece": (
        ("", "grep -rn KEY {clean,tmpl}"),
        ("", "grep -rn KEY {clean,clean/src}"),
    ),
    "find: -exec that reads nothing": (
        ("proj", "find . -name __pycache__ -exec rm -rf {} +"),
        ("proj", "find . -name __pycache__ -exec rm -r {} \\;"),
        ("proj", "find . -type d -name node_modules -prune -exec rm -rf {} +"),
        ("proj", "find . -name '*.pyc' -exec rm -f {} +"),
    ),
    "the folder filled in from $HOME or the line is clean (Mark, rule 2)": (
        ("proj", 'W=<root>/clean; grep -rn KEY "$W"'),
        ("proj", 'W="<root>/clean"; grep -rn KEY "${W}/src"'),
        ("proj", 'grep -rn KEY "$HOME/clean"'),
        ("proj", "grep -rn KEY ${HOME}/clean"),
        ("proj", 'cd "$HOME/clean" && grep -rn KEY'),
        ("proj", 'W=<root>/clean; cd "$W" && grep -rn KEY'),
        ("proj", "W=<root>/clean && rg KEY $W"),
        ("proj", 'W=<root>/clean\nrg KEY "$W"'),
        ("proj", 'W=<root>/clean; find "$W" -type f -exec cat {} +'),
    ),
    "rg that reads a pipe, and rg --files (Mark, rule 3)": (
        ("proj", "git log --oneline | rg fix"),
        ("proj", "git log | rg -A 3 fix"),
        ("proj", "ls | rg notes"),
        ("proj", "cat notes.txt |& rg KEY"),
        ("proj", "ls 2>&1 | rg -i -e KEY"),
        ("proj", "ps aux | rg -m 5 -g '*.py' node"),
        ("proj", "ls |\nrg KEY"),
        ("proj", "ls | rg KEY | head"),
        ("proj", "(cd src && ls) | rg fix"),
        ("proj", "cd src && ls | rg b"),
        ("proj", "rg --files"),
        ("proj", "rg --files | head -50"),
        ("proj", "rg --files -g '*.py'"),
        ("", "rg --files proj"),
        ("clean", "rg --files ../proj"),
    ),
    "searches the round 1 mutations showed untested": (
        ("proj", "rg --version"),
        ("proj", "find -L ../clean -type f -exec cat {} +"),
        ("", "find proj -name '*.txt' -exec cat {} + -name notes.txt"),
        ("", "cd shortcut/in && grep -rn KEY ."),
        ("", "egrep -rn --include='*deep*' KEY clean"),
        ("", "grep -rn 2>/dev/null proj clean"),
    ),
    "a filled variable with a path behind it is still followed (review round 2, O3)": (
        ("proj", 'W=<root>/clean; grep -rn KEY "$W/src"'),
    ),
    "pipes, variables, filters and -exec the round 2 mutations showed untested": (
        ("proj", "(ls)| rg fix"),
        ("proj", "ls | \nrg fix"),
        ("proj", "ls | rg $(echo fix)"),
        ("proj", '{ ls; }; W=<root>/clean; grep -rn KEY "$W"'),
        ("proj", 'export W=<root>/clean; grep -rn KEY "$W"'),
        ("proj", 'if true; then :; fi; W=<root>/clean; grep -rn KEY "$W"'),
        ("proj", 'W=<root>/clean; git -C "$W" grep --untracked KEY'),
        ("", "grep -d skip KEY proj"),
        ("clean", "grep --include='*.{ts,js}' KEY notes.txt"),
        ("proj", "grep -d recurse KEY ../clean"),
        ("proj", "find . -type f -exec ls -la {} +"),
        ("proj", "find . -name '*.txt' -exec rm -r {} \\; -exec cat {} \\;"),
        ("proj", "find . -type f -exec /bin/rm {} +"),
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

    # An exclude alone does not help there, so the first advice is the one that does.
    ran, got = ask(refusal, "unclear folder reason", "grep -rn KEY $(pwd)/src", os.path.join(root, "clean"))
    if ran:
        check("the reason for an unclear folder says to write the folder out",
              is_reason(got) and "write the folder out" in got, "got {!r}".format(got))

    # `git grep` has no exclude of its own; grep, rg and find do.
    ran, got = ask(refusal, "git grep reason", "git grep --untracked KEY proj", root)
    if ran:
        text = got if isinstance(got, str) else ""
        check("the reason for git grep says: drop --untracked or --no-index, or a smaller folder",
              is_reason(got) and "drop --untracked or --no-index" in text and "smaller folder" in text
              and "with an exclude" not in text, "got {!r}".format(got))
    for command in ("grep -rn KEY proj", "rg KEY proj", "find proj -type f -exec cat {} +"):
        ran, got = ask(refusal, command, command, root)
        if ran:
            check("the reason still offers an exclude: {!r}".format(command),
                  is_reason(got) and "with an exclude" in got, "got {!r}".format(got))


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


# ------------------------------------------------------------------ time, depth, long paths

TIME_LIMIT_SECONDS = 2.0
CHILD_TIMEOUT_SECONDS = 10
MEMORY_LIMIT_MB = 150
MAXRSS_PER_MB = 1024 * 1024 if sys.platform == "darwin" else 1024   # bytes on macOS, KB elsewhere
# A child process, so that an input that hangs is one red check and not a hung suite.
CHILD = """
import resource, sys, time
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
sys.path.append(sys.argv[2])
import secret_reads
command = sys.stdin.read()
start = time.monotonic()
secret_reads.refusal(command, sys.argv[3])
print(time.monotonic() - start, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""
SLOW_INPUTS = (
    ("a brace word of 50,000 commas, never closed, with a *", "cat {" + "a," * 50000 + "*"),
    ("a 100 KB JSON body as an argument",
     "curl -d '{" + ",".join('"k{0}":{0}'.format(i) for i in range(8000)) +
     ",\"z\":{\"q\":\"*\"}}' http://x.invalid"),
    ("20,000 lines with an unclosed <<X", "\n".join("echo <<X{}".format(i) for i in range(20000))),
)
# Small to type, large once the check writes it out (review round 2, O4): memory counts too.
BIG_INPUTS = (
    ("a 5 KB value filled in 600 times in one wildcard word", "A=" + "x" * 5000 + "; cat " + "$A" * 600 + "*"),
    ("3,000 variables in front of 3,000 (",
     "".join("A{}=x;".format(i) for i in range(3000)) + "(" * 3000 + "ls" + ")" * 3000),
)


def test_time(refusal, search, root):
    """The answer comes in time. Which answer is not asserted."""
    args = [sys.executable, "-I", "-c", CHILD, MODULE_DIR, _HERE, os.path.join(root, "clean")]
    rows = [(label, command, False) for label, command in SLOW_INPUTS]
    for label, command, weigh in rows + [(label, command, True) for label, command in BIG_INPUTS]:
        limits = "2 seconds and {} MB".format(MEMORY_LIMIT_MB) if weigh else "2 seconds"
        name = "answers in under {}: {}".format(limits, label)
        try:
            done = subprocess.run(args, input=command, capture_output=True, text=True,
                                  timeout=CHILD_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            check(name, False, "no answer within {} seconds".format(CHILD_TIMEOUT_SECONDS))
            continue
        if done.returncode != 0:
            check(name, False, "the child failed: " + done.stderr.strip()[-300:])
            continue
        took, peak = (float(part) for part in done.stdout.split())
        peak /= MAXRSS_PER_MB
        check(name, took < TIME_LIMIT_SECONDS and (not weigh or peak < MEMORY_LIMIT_MB),
              "took {:.1f} seconds, peak memory {:.0f} MB".format(took, peak))


def test_nested_exec(refusal, search, root):
    name = "find with 1,100 nested -exec is refused and does not raise"
    ran, got = ask(refusal, name, "find . " + "-exec find " * 1100, os.path.join(root, "proj"))
    if ran:
        check(name, is_reason(got), "want a one-line reason, got {!r}".format(got))


def test_long_path(refusal, search, root):
    """A reason that shortens a long path still shows the listed file's name."""
    listed = "zz-needle.secret"
    folder = os.path.join(root, "long", *["a-folder-with-a-fairly-long-name"] * 8)
    os.makedirs(folder)
    with open(os.path.join(folder, listed), "w") as handle:
        handle.write("KEY DUMMY\n")
    for label, command in (("a search", "grep -rn KEY " + folder),
                           ("a wildcard", "cat " + folder + "/zz-*"),
                           ("a named file", "cat " + os.path.join(folder, listed))):
        name = "the reason for {} under a very long path names the file".format(label)
        ran, got = ask(refusal, name, command, os.path.join(root, "clean"))
        if ran:
            check(name, is_reason(got) and listed in got, "got {!r}".format(got))


SUITES = (test_tables, test_limits, test_messages, test_names_only, test_time, test_nested_exec,
          test_long_path)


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
