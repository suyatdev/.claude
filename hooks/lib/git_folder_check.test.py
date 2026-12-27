#!/usr/bin/env python3
"""Tests for git_folder_check.py, which decides whether a `git -C` line of look-ups and fetches may go
through without git-guard's question. Run: /usr/bin/python3 hooks/lib/git_folder_check.test.py

Card: docs/features/git-guard-folder-checks-and-secret-reads.md, A-R1 to A-R4, "Contract, Part A",
"Scenarios" and "Test plan". Wrongly answering "pass" is the dangerous mistake.

Four parts: the written rows (git_folder_check-cases-*.tsv), the table of A-R2 written out here,
main() as a child process, and a small fixed-seed slice of the real-git tests (git_folder_check_live.py,
which also runs them at full size by hand). The two refusals (A-R6, A-R7) are rows of their own,
git_folder_check-cases-refusals.tsv, run through main().

GIT_FOLDER_CHECK_UNDER_TEST=<path> loads another module (to run stand-ins and mutants against the tests).
--written-only and --live-only run one half, --list also names every row that holds. None of these
writes a test marker.

Python 3.9, standard library only (no pytest), like its siblings.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
sys.path.insert(0, _HERE)

import git_folder_check_live as live  # noqa: E402  (path must be set first)
import git_folder_check_rig as rigs  # noqa: E402

DEFAULT_MODULE = os.path.join(_HERE, "git_folder_check.py")
MODULE_PATH = os.path.abspath(os.environ.get("GIT_FOLDER_CHECK_UNDER_TEST") or DEFAULT_MODULE)
CASE_FILES = ["git_folder_check-cases-{}.tsv".format(name) for name in ("card", "pattern", "steps", "words")]
REFUSAL_FILE = "git_folder_check-cases-refusals.tsv"
STAND_IN = re.compile(r"<(feat|main|plain|other|missing|tmp|newline|tab|cr|nbsp)>")
LIVE_LINES = 1200
LIVE_SEED = 1

# The first row of the table in A-R2, letter for letter.
READ_COMMANDS = ("status log diff show rev-parse rev-list ls-files ls-tree cat-file merge-base for-each-ref "
                 "check-ignore").split()
PLAIN_OPTIONS = ("-- -e -n -p -q -r -s -t -v -sb --abbrev-ref --all --branch --cached --count --error-unmatch "
                 "--first-parent --git-common-dir --git-dir --ignored --is-ancestor --left-right --merges "
                 "--name-only --name-status --no-merges --numstat --oneline --porcelain --quiet --short "
                 "--show-toplevel --staged --stat --verify").split()
NUMBER_OPTIONS = ["-1", "-25", "-U0", "-U12"]
VALUE_OPTIONS = ("--count --date --diff-filter --format --short --since --sort --stat --until "
                 "--untracked-files --word-diff").split()
UNLISTED_OPTIONS = ("--output=x --output -o --ext-diff --textconv --no-index --exec=x --upload-pack=x -O/x "
                    "--open-files-in-pager=x --filters -f -d --force -U --stdin -n5 -1a --onelines --oneline=1 "
                    "--quiet=x --abbrev-ref=strict -pz --help - --batch --follow -S -w --web").split()
UNLISTED_COMMANDS = ("commit push reset checkout switch stash tag shortlog blame reflog update-ref merge-tree "
                     "add rm clean remote pull clone init rebase merge describe show-ref symbolic-ref diff-tree "
                     "cherry-pick revert apply gc notes bisect var help submodule Status LOG -C").split()
DIFF_LEAVES = (["/etc/hosts", "a"], ["~/x", "~/y"], ["../x"], ["a", "../b"], ["a/../../b"], [".."], ["a/.."],
               ["--", "/x"], ["--stat", "-p", "--", "/x", "/y"])
DIFF_STAYS = (["main..HEAD"], ["main...HEAD"], ["HEAD~1..HEAD"], ["a.js", "sub/b.js"], ["HEAD.."], ["..HEAD"])

counts = {"passed": 0, "failed": 0}
LIST_ALL = "--list" in sys.argv


def check(ok, label, detail=""):
    counts["passed" if ok else "failed"] += 1
    if not ok:
        print("FAIL -- {}{}".format(label, "  ({})".format(detail) if detail else ""))
    elif LIST_ALL:
        print("ok   -- " + label)


def load():
    """The module under test, or None after one clear failure."""
    if not os.path.isfile(MODULE_PATH):
        check(False, "no module under test at " + MODULE_PATH)
        return None
    try:
        spec = importlib.util.spec_from_file_location("git_folder_check_under_test", MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:
        check(False, "module under test does not load: " + MODULE_PATH, repr(exc))
        return None
    missing = [name for name in ("passes", "is_look_up", "main") if not callable(getattr(module, name, None))]
    if missing:
        check(False, "module under test lacks " + ", ".join(missing))
        return None
    return module


def build_world(rig):
    """The rig's repositories, and what only the written rows need."""
    os.makedirs(rig.root + "/other")
    for name in ("feat", "docs"):
        rig.setup_git(".", "clone", "-q", rig.root + "/f", rig.root + "/other/" + name)
    rig.setup_git(".", "clone", "-q", rig.root + "/f", rig.root + "/home/feat")
    os.makedirs(rig.root + "/home/notrepo/a")
    os.makedirs(rig.root + "/plain/b", exist_ok=True)
    rigs.isolate(rig.root + "/home", os.path.dirname(rig.root))
    # passes() runs inside a repository, so that a relative folder would be found if it were looked up
    os.chdir(rig.root + "/f")


def check_fixtures(rig):
    def in_repository(folder):
        run = subprocess.run([rig.git, "-C", folder, "rev-parse", "--git-dir"], capture_output=True)
        return run.returncode == 0

    check(bool(re.fullmatch(r"[A-Za-z0-9._/+-]+", rig.root)), "fixture: the temporary folder is a plain word",
          rig.root)
    for name, want in (("f", True), ("m", True), ("f/sub", True), ("home/feat", True), ("plain", False),
                       ("other", False), ("home/notrepo", False), (".", False)):
        check(in_repository(os.path.join(rig.root, name)) is want,
              "fixture: {} is {}in a repository".format(name, "" if want else "not "))
    for name in ("missing", "home/missing", "plain/nowhere"):
        check(not os.path.exists(os.path.join(rig.root, name)), "fixture: {} does not exist".format(name))


def filler(rig):
    values = {"feat": rig.root + "/f", "main": rig.root + "/m", "plain": rig.root + "/plain",
              "other": rig.root + "/other", "missing": rig.root + "/missing", "tmp": rig.root,
              "newline": "\n", "tab": "\t", "cr": "\r", "nbsp": "\u00a0"}
    return lambda text: STAND_IN.sub(lambda match: values[match[1]], text)


def answer(label, want, function, *args):
    try:
        got = function(*args)
    except Exception as exc:
        check(False, label, "raised {!r}".format(exc))
        return False
    check(got is want, label, "" if got is want else "want {}, got {!r}".format(want, got))
    return got is want


def check_written_rows(module, fill):
    accepted = 0
    for name in CASE_FILES:
        with open(os.path.join(_HERE, name), encoding="utf-8") as handle:
            rows = [line.rstrip("\n") for line in handle]
        for number, row in enumerate(rows, 1):
            if not row or row.startswith("#"):
                continue
            want, rule, text = row.split("\t", 2)
            label = "{}:{} [{}] {} {!r}".format(name[len("git_folder_check-"):], number, rule, want, text)
            if want in ("pass", "ask"):
                held = answer(label, want == "pass", module.passes, fill(text))
            elif want in ("yes", "no"):
                words = fill(text).split(" ")
                held = answer(label, want == "yes", module.is_look_up, words[0], words[1:])
            else:
                check(False, label, "unknown kind of row")
                continue
            accepted += held and want in ("pass", "yes")
    check(accepted > 0, "written rows: at least one line was accepted as it should be")


def table_rows():
    """(rule, want, command, words) for every command and option of the first row of the A-R2 table."""
    rule = "A-R2 first table row"
    for command in READ_COMMANDS:
        yield rule, True, command, []
        yield rule, True, command, ["HEAD", "a.js"]
        for option in PLAIN_OPTIONS + NUMBER_OPTIONS:
            yield rule, True, command, [option, "HEAD"]
        for name in VALUE_OPTIONS:
            yield rule + ": a value with =", True, command, [name + "=x"]
            # "a value only with =" only keeps the pattern small: a word swallowed as the value
            # would still have to be on the list if it starts with -
            if name not in PLAIN_OPTIONS:
                yield rule + ": a value only with =", False, command, [name, "x"]
        for option in UNLISTED_OPTIONS:
            yield rule + ": no other option", False, command, [option]
            yield rule + ": no other option, also behind --", False, command, ["--", option]
    for command in UNLISTED_COMMANDS:
        yield "A-R2 no other command", False, command, []
        yield "A-R2 no other command", False, command, ["HEAD"]
    for words in DIFF_LEAVES:
        yield "A-R2 diff names nothing outside its folder", False, "diff", words
    for words in DIFF_STAYS:
        yield "A-R2 diff: a range is not such a word", True, "diff", words


def check_table(module):
    for rule, want, command, words in table_rows():
        label = "[{}] {} is_look_up({!r}, {!r})".format(rule, "yes" if want else "no", command, words)
        answer(label, want, module.is_look_up, command, list(words))


def check_child_process(rig, fill):
    """main(): the text on stdin, `pass` or `same` on stdout."""
    def run(data):
        return subprocess.run([sys.executable, MODULE_PATH], input=data, capture_output=True, timeout=30,
                              cwd=rig.root + "/f")

    rows = (
        ("pass", "one look-up", "git -C <feat> log -3<newline>"),
        ("pass", "two lines", 'git -C <feat> status<newline>echo "$(git -C <feat> log -1)"'),
        ("pass", "text outside ASCII in single quotes", "ls 'é'"),
        ("same", "a new branch", "git -C <feat> branch newname"),
        ("same", "the second line is read too", "git -C <feat> status<newline>git -C <feat> branch newname"),
        ("same", "diff in no repository", "git -C <plain> diff m o"),
    )
    for want, name, text in rows:
        got = run(fill(text).encode("utf-8"))
        ok = got.returncode == 0 and got.stdout.decode("utf-8", "replace").strip() == want
        check(ok, "[main] {}: {}".format(want, name),
              "" if ok else "exit {}, stdout {!r}, stderr {!r}".format(
                  got.returncode, got.stdout[:80], got.stderr[-200:]))
    # A crash is fine here, the guard then keeps its question. `pass` is not.
    for name, data in (("empty input", b""),
                       ("input that is not UTF-8", fill("git -C <feat> log '").encode() + b"\xff'"),
                       ("bytes that are no text", b"\xff\xfe\x00")):
        got = run(data)
        check(got.stdout.strip() != b"pass", "[main] never pass: " + name, repr(got.stdout[:80]))


def refusal_world(rig):
    """The folders of git_folder_check-cases-refusals.tsv, and the text that stands for each."""
    values = {"feat": rig.root + "/f", "main": rig.root + "/m", "plain": rig.root + "/plain",
              "missing": rig.root + "/missing", "tmp": rig.root, "newline": "\n", "tab": "\t"}
    for name in ("docs", "detached"):
        values[name] = rig.root + "/" + name
        shutil.copytree(values["main"], values[name], symlinks=True)
        rig.setup_git(name, "reset", "-q", "--hard")
    shutil.copytree(values["main"], rig.root + "/home/m", symlinks=True)
    rig.setup_git("detached", "switch", "-q", "--detach", "HEAD")
    for name, staged in (("docs", "docs/a.md"), ("detached", "a.js")):
        with open(os.path.join(values[name], staged), "a") as handle:
            handle.write("staged\n")
        rig.setup_git(name, "add", staged)
    values["link"] = values["main"] + "/link"       # <link>/.. is <main> in the text, <feat> on disk
    os.symlink(values["feat"] + "/sub", values["link"])

    def staged_in(name):
        return rig.setup_git(name, "diff", "--cached", "--name-only").decode().split()

    check(staged_in("m") == ["a.js"] and staged_in("docs") == ["docs/a.md"] and staged_in("detached") == ["a.js"]
          and staged_in("home/m") == ["a.js"], "fixture: each refusal folder has the files staged that it should")
    return lambda text: re.sub("<(" + "|".join(values) + ")>", lambda match: values[match[1]], text)


def check_refusals(rig):
    """main() on the two refusals: `refuse<TAB><reason>`, and `pass` or `same` on the lines beside them."""
    fill = refusal_world(rig)
    with open(os.path.join(_HERE, REFUSAL_FILE), encoding="utf-8") as handle:
        rows = [(number, row.split("\t", 2)) for number, row in enumerate(handle.read().split("\n"), 1)
                if row and not row.startswith("#")]

    def run(row):
        return subprocess.run([sys.executable, MODULE_PATH], input=fill(row[1][2]).encode("utf-8"),
                              capture_output=True, timeout=60, cwd=rig.root + "/f")

    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
        for (number, (want, rule, text)), got in zip(rows, pool.map(run, rows)):
            out = got.stdout.decode("utf-8", "replace")
            word, _tab, reason = out.partition("\t")
            ok = got.returncode == 0 and (word == "refuse" and bool(reason.strip()) if want == "refuse"
                                          else out.strip() == want)
            check(ok, "refusals.tsv:{} [{}] {} {!r}".format(number, rule, want, text),
                  "" if ok else "exit {}, stdout {!r}, stderr {!r}".format(got.returncode, out[:80],
                                                                           got.stderr[-200:]))
    return fill


def check_reasons(rig, fill):
    """The reason names the folder. A name with a control character is shown, never sent out raw."""
    odd = rig.root + "/od\x1bd"
    shutil.copytree(fill("<main>"), odd, symlinks=True)
    rows = (
        ("the folder of the cd", "cd <main> && git commit -m x", "in {}: ".format(fill("<main>"))),
        ("an odd name, shown safely", "git -C '" + odd + "' commit -m x", "od\\x1bd"),
    )
    for name, text, named in rows:
        got = subprocess.run([sys.executable, MODULE_PATH], input=fill(text).encode("utf-8"),
                             capture_output=True, timeout=60, cwd=rig.root + "/f")
        out = got.stdout.decode("utf-8", "replace")
        check(out.startswith("refuse\t") and named in out and "\x1b" not in out,
              "[main] the reason names {}".format(name), repr(out[:200]))


def first_changes(changed):
    shortest = sorted(changed, key=lambda item: len(item[1]))[:8]
    return "; ".join("{}: {!r} -> {}".format(shell, text[:160], bad) for shell, text, bad in shortest)


def check_live_slice():
    workers = min(8, os.cpu_count() or 1)
    problems = rigs.selfcheck()
    check(not problems, "[real git] every known harmful line is seen as harm", "; ".join(problems[:5]))

    tally, changed = live.run_sweep(MODULE_PATH, seed=LIVE_SEED, workers=workers)
    idle = [name for name in live.READ_COMMANDS + sorted(live.OWN_OPTIONS) if not tally["command " + name]]
    check(not idle, "[real git sweep] every listed command ran at least once", "never ran: " + " ".join(idle))
    check(not changed, "[real git sweep] no accepted form changes anything but what fetch brings",
          first_changes(changed))
    print("sweep slice: {} runs, {} forms changed something".format(tally["runs"], len(changed)))

    tally, changed = live.run_seeded(MODULE_PATH, workers=workers)
    check(tally["passed"] > 0, "[real git seeded lines] some of the fixed lines passed and ran")
    check(not changed, "[real git seeded lines] none that passes changes anything", first_changes(changed))
    print("seeded lines: {} tried, {} passed, {} changed something".format(
        tally["lines"], tally["passed"], len({item[1] for item in changed})))

    tally, changed = live.run_lines(MODULE_PATH, LIVE_LINES, LIVE_SEED, workers=workers)
    for kind in ("mixed", "variables", "jumble"):
        check(tally["passed " + kind] > 0, "[real git lines] some {} lines passed and ran".format(kind))
    check(not changed, "[real git lines] no passing line changes anything but what fetch brings",
          first_changes(changed))
    print("made-up lines: {} tried, {} passed, {} runs, {} changed something".format(
        tally["lines"], tally["passed"], tally["runs"], len({item[1] for item in changed})))


def main():
    module = load()
    if module is not None:
        kept_environment, kept_folder = dict(os.environ), os.getcwd()
        rig = rigs.Rig()
        try:
            build_world(rig)
            fill = filler(rig)
            if "--live-only" not in sys.argv:
                check_fixtures(rig)
                check_written_rows(module, fill)
                check_table(module)
                check_child_process(rig, fill)
                check_reasons(rig, check_refusals(rig))
            if "--written-only" not in sys.argv:
                check_live_slice()
        except Exception as exc:  # a crashing check is a red check, never a silent skip
            check(False, "the suite did not crash", repr(exc))
        finally:
            os.chdir(kept_folder)
            os.environ.clear()
            os.environ.update(kept_environment)
            rig.close()
    print("\ngit folder check: {} passed, {} failed".format(counts["passed"], counts["failed"]))
    return 1 if counts["failed"] or not counts["passed"] else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_PATH == DEFAULT_MODULE and len(sys.argv) == 1:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
