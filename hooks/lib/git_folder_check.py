"""git-guard's check of the folder a line works in: refuse it, let it pass, or leave git-guard's answer as it is.

Card: docs/features/git-guard-folder-checks-and-secret-reads.md, A-R1 to A-R7 and "Contract, Part A".
Input: the command text on stdin, UTF-8. Output, one of:
  `refuse<TAB><reason>`  a forced push, or what git-guard.sh refuses in the folder of an opening `cd` or of `-C`;
  `pass`                 the whole line fits one narrow pattern of look-ups, fetches and plain readers;
  `same`                 every other line.
A crash, or more than WHOLE_CHECK_SECONDS, ends with none of them. A wrong `pass` is the dangerous mistake, so
whatever is unclear does not pass. Apart from the text, it looks on disk whether a folder is in a repository,
and it asks git-guard.sh, run again in that folder, for the answer there.

Python 3.9, standard library only.
"""

import contextlib
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys

WHOLE_CHECK_SECONDS = 10
LIB = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(os.path.dirname(LIB), "git-guard.sh")
GUARD_REFUSES = 2                                  # the one exit code of git-guard.sh that is a refusal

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
    if len(names) < 2 or _has_dollar(folder):
        return True
    path = _without_quotes(folder)
    # the shell leaves a quoted ~ as it is, so git reads it as a relative folder
    if path.startswith("~") and not folder.startswith("~/"):
        return False
    return _in_a_repository(path)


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


def _is_sed_step(step, words):
    if any(map(_has_dollar, step)) or len(words) < 3 or words[1] != "-n" or not SED_LINES.fullmatch(words[2]):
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
        return _is_sed_step(step, words)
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


# --- A-R6 and A-R7: the two refusals -----------------------------------------------------------
OPENING_CD = re.compile(r"\s*cd[ \t]+(" + WORD + r")[ \t]*(?:&&|\|\||;|\n)")   # A-R6; the path holds no $
FOLDER_CHANGERS = frozenset("cd pushd popd chdir".split())
WRITTEN_PATH = ("/", "~/")                         # how a folder that is followed starts
FORCED_PUSH = ("a forced push (--force, -f or a ref that starts with +) is refused on every branch; "
               "use --force-with-lease alone.")


def _load_classifier():
    """The reader of git lines that git-guard.sh uses. Its file name is no module name."""
    spec = importlib.util.spec_from_file_location("classify_git_command", os.path.join(LIB, "classify-git-command.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _refused_in(folder, text):
    """Why git-guard.sh refuses `text` in this folder, as one sentence; None where it does not."""
    if not _in_a_repository(folder):
        return None
    # no session_id, so the second run never reaches quiet mode or its log
    payload = json.dumps({"tool_input": {"command": text}}).encode("utf-8")
    run = subprocess.run(["bash", GUARD], input=payload, cwd=folder, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE)
    if run.returncode == 0:
        return None
    if run.returncode != GUARD_REFUSES:
        raise RuntimeError("git-guard.sh ended with {}".format(run.returncode))
    lines = run.stderr.decode("utf-8", "replace").splitlines()
    said = next((s[len("git-guard: "):] for s in lines if s.startswith("git-guard: ")), "git-guard refuses it there.")
    return "in {}: {}".format(folder if folder.isprintable() else repr(folder), said)


def _refused_behind_cd(git, line):
    """A-R6: the line behind one opening `cd`, judged in that folder."""
    opening = OPENING_CD.match(line)
    if opening is None or _has_dollar(opening[1]):
        return None
    folder, rest = _without_quotes(opening[1]), line[opening.end():]
    if not folder.startswith(WRITTEN_PATH):
        return None
    if any(word in FOLDER_CHANGERS for _assigned, words in git.segments(rest) for word in words):
        return None
    # a `..` is worked out from the text, as the shell's cd does it; git, behind -C, does not
    return _refused_in(os.path.normpath(os.path.expanduser(folder)), rest)


def refusal(line):
    """A-R6 and A-R7: the reason to refuse this line, or None."""
    git = _load_classifier()
    steps = [git.resolve_git_segment(words) for _assigned, words in git.segments(line)
             if words and git.program(words[0]) == "git"]
    # all of these first: they need no second run, which could fail and lose them
    if any(command == "push" and any(w.startswith("+") or w in git.FORCE_FLAGS for w in rest)
           for command, rest, *_unused in steps):
        return FORCED_PUSH
    for command, rest, _first, other_option, folders in steps:
        if command != "commit" or other_option is not None or len(folders) != 1:
            continue
        if folders[0].startswith(WRITTEN_PATH):
            reason = _refused_in(os.path.expanduser(folders[0]), shlex.join(["git", "commit"] + rest))
            if reason:
                return reason
    return _refused_behind_cd(git, line)


# --- the limit ---------------------------------------------------------------------------------
def _descendants(pid):
    table = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], stdout=subprocess.PIPE, check=True).stdout.split()
    pairs = list(zip(map(int, table[::2]), map(int, table[1::2])))
    found = [pid]
    for parent in found:                           # grows while it is read
        found += [child for child, its_parent in pairs if its_parent == parent]
    return found[1:]


def _out_of_time(_signal, _frame):
    """The second runs of the guard are processes of their own and would live on: end them, then this one."""
    try:
        for pid in _descendants(os.getpid()):
            with contextlib.suppress(OSError):     # it ended by itself meanwhile
                os.kill(pid, signal.SIGKILL)
    finally:
        os._exit(1)                                # without `ps` too: an `except` above may not swallow the limit


def main():
    signal.signal(signal.SIGALRM, _out_of_time)    # also replaces an inherited "ignore"
    signal.alarm(WHOLE_CHECK_SECONDS)
    line = sys.stdin.buffer.read().decode("utf-8")
    reason = refusal(line)
    answer = "refuse\t" + reason if reason else "pass" if passes(line) else "same"
    sys.stdout.buffer.write(answer.encode("utf-8", "replace"))


if __name__ == "__main__":
    main()
