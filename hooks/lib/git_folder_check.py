"""May a line of git look-ups, fetches and plain readers go through without git-guard's `git -C` question?

Card: docs/features/git-guard-folder-checks-and-secret-reads.md, A-R1 to A-R4 and "Contract, Part A".
Input: the command text on stdin, UTF-8. Output: `pass` when the whole line fits one narrow pattern,
`same` for every other line. A crash, or more than WHOLE_CHECK_SECONDS, ends with neither. A wrong `pass`
is the dangerous mistake, so whatever is unclear does not pass. Apart from the text, the only thing looked
at is whether the folder of a `git diff` is in a repository.

Python 3.9, standard library only.
"""

import os
import re
import signal
import subprocess
import sys

WHOLE_CHECK_SECONDS = 10

# --- A-R1: the pattern, as the card writes it --------------------------------------------------
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
AFTER = r"(?=[ \t\n;|/\")]|\Z)"                                # what may stand behind a variable
DOLLAR = r"\$(?:(?:" + NAME + r"|\?)" + AFTER + r"|\([^()]*\))"
SINGLE = r"'[^']*'"
DOUBLE = r'"(?:[^\'"$`\\]|' + DOLLAR + r')*"'
WORD = (r"(?:~/)?(?:[A-Za-z0-9._/:,@%+-]|(?<=[A-Za-z0-9])[=~^]|" + SINGLE + "|" + DOUBLE + "|" + DOLLAR
        + r")+")
TOKEN = re.compile(
    r"(?P<space>[ \t]+)|(?P<cut>&&|\|\||[|;\n])"
    r"|(?:(?P<quiet>2?>[ ]?/dev/null|2>&1)|(?P<set>[A-Z][A-Z0-9]?=(?:" + WORD + r")?)|(?P<word>" + WORD + r"))"
    r"(?=[ \t\n;|&]|\Z)")

INSIDE = re.compile(SINGLE + r"|\$\(([^()]*)\)")   # single quotes first: a $( inside them is only text
QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")
ASSIGNMENT = None                                  # stands in a step for a NAME=value

# --- A-R2 and A-R3: git ------------------------------------------------------------------------
READS = ("status log diff show rev-parse rev-list ls-files ls-tree cat-file merge-base for-each-ref "
         "check-ignore").split()
READ_OPTIONS = re.compile(
    r"--|-[0-9]+|-U[0-9]+|-[enpqrstv]|-sb|--(?:abbrev-ref|all|branch|cached|count|error-unmatch|first-parent"
    r"|git-common-dir|git-dir|ignored|is-ancestor|left-right|merges|name-only|name-status|no-merges|numstat|oneline"
    r"|porcelain|quiet|short|show-toplevel|staged|stat|verify)"
    r"|--(?:count|date|diff-filter|format|short|since|sort|stat|until|untracked-files|word-diff)=.*", re.S)
GREP_OPTIONS = re.compile(r"--|--cached|-[EFGHILPchilnoqvwe]+|-[ABC][0-9]+")
NO_OPTIONS = re.compile(r"(?!)")                   # matches nothing
REMOTE_OPTIONS = re.compile(r"--heads|--branches|--tags|--refs|--exit-code|-q|--quiet")
FETCH_OPTIONS = re.compile(r"-q|--quiet|-v|--verbose|-p|--prune|-t|--tags|--no-tags|--all|--dry-run")
OPTIONS = {
    **dict.fromkeys(READS, READ_OPTIONS),
    "grep": GREP_OPTIONS,
    "hash-object": NO_OPTIONS,
    "ls-remote": REMOTE_OPTIONS,
    "fetch": FETCH_OPTIONS,
}
BRANCH_OPTIONS = re.compile(r"-a|-r|-v|-vv|--all|--remotes|--show-current|--(?:format|sort)=.*", re.S)
BRANCH_FILTERS = ("--contains", "--merged", "--no-merged")
REMOTE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
CONFIG_KEY = re.compile(r"(?i)(?:core|merge|pull|push|rebase|user)\.[a-z0-9._-]+")
LEAVES_FOLDER = re.compile(r"[/~]|(?:.*/)?\.\.(?:/|\Z)", re.S)
FOLDER_VARIABLE = re.compile(r'"\$' + NAME + '"')
UNSAFE_IN_FOLDER = re.compile(r"[=^]|(?<!^)~")     # zsh can read these as instructions

# --- A-R4: programs beside a look-up -----------------------------------------------------------
READERS = frozenset("cat cd cut date echo grep head ls pwd readlink stat tail tr wc".split())
SED_LINES = re.compile(r"[0-9]+(?:,[0-9]+)?p")
GH_VIEWS = re.compile(r"pr (?:view|list|checks|diff|status)|run (?:view|list|watch)|issue (?:view|list)|repo view")
GH_BROWSER = re.compile(r"--web|-[A-Za-z]*w")


def is_look_up(command, words):
    """A-R2 and A-R3: `git <command> <words>` in a listed form. The words come without their quotes."""
    if command == "worktree":
        return words in (["list"], ["list", "--porcelain"])
    if command == "config":
        return len(words) == 2 and words[0] == "--get" and CONFIG_KEY.fullmatch(words[1]) is not None
    if command == "branch":
        return _is_branch_listing(words)
    options = OPTIONS.get(command)
    if options is None or not all(options.fullmatch(w) for w in words if w.startswith("-")):
        return False
    others = [w for w in words if not w.startswith("-")]
    if command == "diff":
        return not any(map(LEAVES_FOLDER.match, words))
    if command == "ls-remote":                     # without a remote name git prints the address
        return bool(others) and REMOTE.fullmatch(others[0]) is not None
    if command == "fetch":
        return all(map(REMOTE.fullmatch, others[:1])) and all(map(REF.fullmatch, others[1:]))
    return True


def _is_branch_listing(words):
    """A name behind most options creates a branch, so only these forms count."""
    dashed = [w for w in words if w.startswith("-")]
    others = [w for w in words if not w.startswith("-")]
    if words[:1] == ["--list"]:
        return len(dashed) == 1
    if words and words[0] in BRANCH_FILTERS:
        return len(dashed) == 1 and len(others) < 2
    return not others and all(BRANCH_OPTIONS.fullmatch(w) for w in dashed)


def _without_quotes(word):
    return QUOTED.sub(lambda match: (match[1] or "") + (match[2] or ""), word)


def _has_dollar(word):
    return "$" in re.sub(SINGLE, "", word)


def _is_folder(word):
    """A-R2: a written path, or exactly "$NAME" with the quotes."""
    if FOLDER_VARIABLE.fullmatch(word):
        return True
    return not _has_dollar(word) and not UNSAFE_IN_FOLDER.search(QUOTED.sub("", word))


def _in_a_repository(folder):
    """Looked up on disk. A relative folder is not: it would depend on where this process runs."""
    folder = os.path.expanduser(folder)
    if not folder.startswith("/"):
        return False
    try:
        found = subprocess.run(["git", "rev-parse", "--git-dir"], cwd=folder, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:                                # no such folder
        return False
    return found.returncode == 0


def _may_diff_in(folder, words):
    """A-R2: outside a repository git compares any two files, so a written folder is looked up."""
    names = [w for w in words if not w.startswith("-")]
    return len(names) < 2 or _has_dollar(folder) or _in_a_repository(_without_quotes(folder))


def _is_git_step(step, words):
    at = 1
    if step[1:2] == ["-C"]:
        if len(step) < 3 or not _is_folder(step[2]):
            return False
        at = 3
    if len(step) <= at or any(map(_has_dollar, step[at:])):
        return False
    command, rest = step[at], words[at + 1:]
    if at == 3 and command == "diff" and not _may_diff_in(step[2], rest):
        return False
    return is_look_up(command, rest)


def _is_gh_step(step, words):
    if any(map(_has_dollar, step)) or any(map(GH_BROWSER.match, words)):
        return False
    return GH_VIEWS.fullmatch(" ".join(step[1:3])) is not None


def _is_sed_step(words):
    if len(words) < 3 or words[1] != "-n" or not SED_LINES.fullmatch(words[2]):
        return False
    return not any(w.startswith("-") for w in words[3:])


def _may_stand(step):
    """A-R2 to A-R4: one step that runs a program, as its words are written."""
    words = [_without_quotes(w) for w in step]
    program = step[0]
    if program == "git":
        return _is_git_step(step, words)
    if program == "gh":
        return _is_gh_step(step, words)
    if program == "sed":
        return _is_sed_step(words)
    return program in READERS


def _substitutions_pass(text, inside):
    """Every $(...) in a word passes as a line of its own, and holds no further one."""
    return all(part[1] is None or (not inside and passes(part[1], inside=True)) for part in INSIDE.finditer(text))


def _steps(line, inside):
    """The line cut into its steps, or None where it does not fit the pattern."""
    steps, at = [[]], 0
    while at < len(line):
        token = TOKEN.match(line, at)
        if token is None or not _substitutions_pass(token["word"] or token["set"] or "", inside):
            return None
        at = token.end()
        if token["cut"]:
            steps.append([])
        elif token["set"]:
            steps[-1].append(ASSIGNMENT)
        elif token["word"]:
            steps[-1].append(token["word"])
        elif token["quiet"] and steps[-1][-1:] in ([], [ASSIGNMENT]):
            return None                            # output needs a word before it in its step
    return [step for step in steps if step]


def passes(line, inside=False):
    """A-R1: there is a step, the line fits the pattern, and every step may stand."""
    steps = _steps(line, inside)
    return bool(steps) and all(
        step == [ASSIGNMENT] or (ASSIGNMENT not in step and _may_stand(step)) for step in steps)


def main():
    # An inherited "ignore" would switch the limit off. The default action ends the process.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(WHOLE_CHECK_SECONDS)
    line = sys.stdin.buffer.read().decode("utf-8")
    sys.stdout.write("pass" if passes(line) else "same")


if __name__ == "__main__":
    main()
