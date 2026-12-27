#!/usr/bin/env python3
"""Hook-level tests of the folder check in git-guard.sh. Run: /usr/bin/python3 hooks/git-guard-folders.test.py

Card: docs/features/git-guard-folder-checks-and-secret-reads.md, A-R6, A-R7, "Contract, Part A",
"What could slip through" and "Scenarios". The module's own tests are in lib/git_folder_check.test.py.

Three parts: the written rows (git-guard-folders-cases-*.tsv), the contract between the guard and the
check (with stand-in modules in copies of the hooks folder, never the real one), and the 10 seconds.

GIT_GUARD_HOOKS_UNDER_TEST=<hooks folder> tests another git-guard.sh and its lib/ (stand-ins, mutants).
--list also names every check that holds. git-guard.test.sh runs this suite with --list and counts its
lines, with a pinned total.

No test marker: this suite has no paired subject. Python 3.9, standard library only.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

import git_guard_folders_rig as rigs  # noqa: E402  (path must be set first)

HOOKS = os.path.abspath(os.environ.get("GIT_GUARD_HOOKS_UNDER_TEST") or HERE)
CASE_FILES = ["git-guard-folders-cases-{}.tsv".format(name) for name in ("fixes", "scenarios", "gaps")]
WORKERS = min(8, os.cpu_count() or 1)
LIST_ALL = "--list" in sys.argv
# A check that hangs must be ended after 10 seconds: not much before, and in any case well before the
# stand-in stops sleeping.
SLOW_SLEEP_SECONDS = 25
SLOW_AT_LEAST, SLOW_AT_MOST = 8, 16
MARK = "XYZZY made-up reason"

counts = {"passed": 0, "failed": 0}


def check(ok, label, detail=""):
    counts["passed" if ok else "failed"] += 1
    if not ok:
        print("FAIL \u2014 {}{}".format(label, "  ({})".format(detail) if detail else ""))
    elif LIST_ALL:
        print("ok   \u2014 " + label)


def seen(result):
    text = (result.reason or result.err or result.out).strip().replace("\n", " / ")
    return "got {}, rc={} {}".format(result.kind, result.rc, text[:150])


class Want:
    """One run of one tree on one line, and what has to come back."""

    def __init__(self, label, kind, line, tree=HOOKS, session="feat", quiet=False, holds="", pythonpath="",
                 caller=()):
        self.label = "{} [{}{}] {!r}".format(label, kind, ", quiet on" if quiet else "", line)
        self.kind, self.line, self.tree, self.session = kind, line, tree, session
        self.quiet, self.holds, self.pythonpath, self.caller = quiet, holds, pythonpath, caller

    def run(self, rig):
        return rig.run(self.tree, rig.fill(self.line), self.session, self.quiet, self.pythonpath, self.caller)

    def judge(self, result):
        check(result.kind == self.kind and self.holds in result.reason, self.label, seen(result))


def run_all(rig, pool, wants):
    for want, result in zip(wants, pool.map(lambda want: want.run(rig), wants)):
        want.judge(result)


# --- the written rows ---------------------------------------------------------------------------
def written_rows():
    wants = []
    for name in CASE_FILES:
        now = {"@session": "feat", "@pythonpath": "", "@quiet": ""}      # a row "@name value" changes one
        with open(os.path.join(HERE, name), encoding="utf-8") as handle:
            rows = handle.read().split("\n")
        for number, row in enumerate(rows, 1):
            if row.startswith("@"):
                words = row.split() + [""]
                if words[0] not in now:
                    raise rigs.Harness("{}:{}: unknown setting {!r}".format(name, number, words[0]))
                now[words[0]] = words[1]
            elif row and not row.startswith("#"):
                kind, rule, line = row.split("\t", 2)
                if kind not in ("refused", "ask", "silent"):
                    raise rigs.Harness("{}:{}: unknown kind of row {!r}".format(name, number, kind))
                label = "{}:{} {}".format(name[len("git-guard-folders-cases-"):], number, rule)
                for quiet in (False, True) if kind == "refused" else (now["@quiet"] == "on",):
                    wants.append(Want(label, kind, line, session=now["@session"], quiet=quiet,
                                      pythonpath=now["@pythonpath"]))
    return wants


def quiet_rows():
    """`git-guard quiet` silences today's question and nothing else."""
    rows = (
        ("silent", "quiet: a feature-branch commit, as today", "git -C <feat> commit -m x"),
        ("silent", "quiet: a feature-branch push, as today", "git -C <feat> push origin HEAD"),
        ("silent", "quiet: a look-up", "git -C <feat> log -1"),
        ("ask", "quiet: a documentation commit on main", "git -C <docs> commit -m x"),
        ("ask", "quiet: a lease push on main", "git -C <main> push --force-with-lease origin HEAD"),
        ("refused", "quiet never clears the refusal", "git -C <main> commit -m x"),
        ("refused", "quiet: add and commit on main", "git -C <main> add a.js && git -C <main> commit -m x -- a.js"),
        ("refused", "quiet: a forced push on a feature branch", "git -C <feat> push --force origin HEAD"),
    )
    return [Want(label, kind, line, quiet=True) for kind, label, line in rows]


def check_quiet_log(rig):
    """The check runs before quiet mode: a line that passes leaves no line in the quiet log."""
    for line, lines_added in (("git -C <feat> log -1", 0), ("git -C <feat> commit -m x", 1)):
        before = rig.quiet_log_lines()
        result = rig.run(HOOKS, rig.fill(line), quiet=True)
        added = rig.quiet_log_lines() - before
        check(result.kind == "silent" and added == lines_added,
              "quiet log: {} line(s) for {!r}".format(lines_added, line),
              "{} added, {}".format(added, seen(result)))


def check_secret_guard(rig):
    """A-R5: the look-up that git-guard lets through is refused by secret-command-guard."""
    # the second line is the control: a guard that refuses everything, or never looks, shows up
    for template, want in (("git -C <feat> show HEAD:.env", 2), ("git -C <feat> show HEAD:a.js", 0)):
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": rig.paths["feat"],
                              "tool_input": {"command": rig.fill(template)}})
        result = rig.run_hook([os.path.join(HERE, "secret-command-guard.sh")], payload, rig.paths["feat"])
        check(result.rc == want and "DUMMY" not in result.out + result.err,
              "A-R5: secret-command-guard answers rc {} for {!r}".format(want, template), seen(result))


def check_bash_only():
    """Also open: the guard is registered for the Bash tool only."""
    with open(os.path.join(HERE, "..", "settings.json"), encoding="utf-8") as handle:
        settings = json.load(handle)
    matchers = [entry.get("matcher") for entries in settings["hooks"].values() for entry in entries
                for hook in entry["hooks"] if hook.get("command", "").endswith("/git-guard.sh")]
    check(matchers == ["Bash"], "also open: git-guard sees only the Bash tool", "matchers {}".format(matchers))


def check_folder_switched_later(rig):
    """Also open: the folder is judged as it is at the time of the check."""
    line = rig.fill("cd <race> && git commit -m x")
    before = rig.run(HOOKS, line)
    rig.git(rig.paths["race"], "switch", "-q", "main")
    after = rig.run(HOOKS, line)
    check(before.kind == "silent", "also open: judged while the folder is on a feature branch", seen(before))
    check(after.kind == "refused", "the same line once the folder is on main", seen(after))


def reason_wants():
    """Python apart from the folder, and a reader of the command that fails: what the reason holds."""
    rows = (
        ("reader fails: half a surrogate pair beside a forced push", "git push --force origin HEAD # <half>",
         "feat", "git-guard:"),
        ("reader fails: half a surrogate pair on any line", "echo <half>", "feat", "git-guard:"),
        ("apart: types.py, git that only prints is told so", "git --version commit -m x", "typed", "--version"),
    )
    return [Want(label, "refused", line, session=session, holds=holds, quiet=quiet)
            for label, line, session, holds in rows for quiet in (False, True)]


# --- the contract between git-guard.sh and the check --------------------------------------------
def stand_in(body):
    return "import sys\ntext = sys.stdin.buffer.read()\n" + body + "\n"


def says(answer):
    return stand_in("sys.stdout.write({!r})".format(answer))


BROKEN = {
    "crashes": stand_in("raise RuntimeError('made-up crash')"),
    "says pass, then fails": stand_in("sys.stdout.write('pass')\nsys.stdout.flush()\nsys.exit(1)"),
    "says yes": says("yes"),
    "says nothing": says(""),
    "says refused": says("refused"),
    "is missing": "",
}
BROKEN_ROWS = (
    ("ask", "-C line: today's answer", "git -C <feat> status"),
    ("ask", "-C commit on main: today's answer", "git -C <main> commit -m x"),
    ("broken", "cd, then commit", "cd <main> && git commit -m x"),
    ("broken", "a commit", "git commit -m x"),
    ("broken", "a push", "git push origin HEAD"),
    ("refused", "a refusal of today stands", "cd <main> && git push --force"),
    ("silent", "the check does not run: a look-up", "git status"),
    ("silent", "the check does not run: no git", "ls -la"),
)


def contract_wants(rig):
    wants = []
    for number, (name, module) in enumerate(sorted(BROKEN.items())):
        tree = rig.copy_hooks(HOOKS, "broken{}".format(number), module)
        wants += [Want("check {}: {}".format(name, rule), kind, line, tree) for kind, rule, line in BROKEN_ROWS]
        wants.append(Want("check {}: quiet still silences today's question".format(name), "silent",
                          "git -C <feat> commit -m x", tree, quiet=True))
        wants.append(Want("check {}: quiet does not silence the broken-check question".format(name), "broken",
                          "cd <main> && git commit -m x", tree, quiet=True))
    return wants + second_run_wants(rig) + answer_wants(rig)


def guard_that(rig, name, folder, does):
    """A copy of the hooks whose git-guard.sh does `does` instead when it is run in <folder>."""
    tree = rig.copy_hooks(HOOKS, name)
    os.rename(tree + "/git-guard.sh", tree + "/git-guard.real.sh")
    rigs.write(tree + "/git-guard.sh", "#!/usr/bin/env bash\n"
               "if [ \"$(pwd -P)\" = '{}' ]; then\n  {}\nfi\n"
               "exec bash \"$(dirname \"$0\")/git-guard.real.sh\"\n".format(rig.paths[folder], does), 0o755)
    return tree


def second_run_wants(rig):
    """A second run that ends with neither 0 nor 2 is neither an allow nor a refusal: the check is broken."""
    tree = guard_that(rig, "fails", "main", "exit 1")
    rows = (
        ("broken", "cd, then commit", "cd <main> && git commit -m x"),
        ("broken", "cd, then push", "cd <main> && git push origin HEAD"),
        ("ask", "-C commit: today's question", "git -C <main> commit -m x"),
        ("silent", "the second run that works is still heard", "cd <feat> && git commit -m x"),
    )
    return [Want("second run fails: {}".format(rule), kind, line, tree) for kind, rule, line in rows]


def answer_wants(rig):
    passing = rig.copy_hooks(HOOKS, "pass", says("pass"))
    same = rig.copy_hooks(HOOKS, "same", says("same"))
    refusing = rig.copy_hooks(HOOKS, "refuse", says("refuse\t" + MARK))
    wants = []

    def add(tree, name, kind, line, **extra):
        wants.append(Want("check answers {}".format(name), kind, line, tree, **extra))

    add(passing, "pass: a -C line goes through", "silent", "git -C <main> commit -m x")
    add(passing, "pass: a -C look-up goes through", "silent", "git -C <feat> status")
    add(passing, "pass: a commit without -C goes on as today", "silent", "git commit -m x")
    add(passing, "pass: it cannot undo a forced-push refusal", "refused", "git -C <feat> status; git push --force")
    add(passing, "pass: it cannot undo a main refusal", "refused", "git commit -m x", session="main")
    add(passing, "pass: nor one for an unreadable line", "refused", "git -C <feat> log 'x")
    add(same, "same: today's question", "ask", "git -C <feat> status")
    add(same, "same: today's question on main too", "ask", "git -C <main> commit -m x")
    add(same, "same: quiet mode still applies", "silent", "git -C <feat> status", quiet=True)
    add(same, "same: a commit without -C", "silent", "git commit -m x")
    for quiet in (False, True):
        add(refusing, "refuse: on a -C line", "refused", "git -C <feat> status", quiet=quiet, holds=MARK)
        add(refusing, "refuse: on a commit", "refused", "cd <feat> && git commit -m x", quiet=quiet, holds=MARK)
        add(refusing, "refuse: on a push", "refused", "git push origin HEAD", quiet=quiet, holds=MARK)
    add(refusing, "refuse: the check does not run without a -C question, commit or push", "silent", "git status")
    add(refusing, "refuse: the words alone are no commit", "silent", "echo git commit")
    return wants


def check_when_it_runs(rig):
    """The text goes to the check on stdin, on the lines of the contract and no others."""
    log = rig.root + "/runs.log"
    module = stand_in("open({!r}, 'ab').write(text + b'\\0')\nsys.stdout.write('same')".format(log))
    tree = rig.copy_hooks(HOOKS, "recording", module)
    rows = (
        (True, "a -C line", "git -C <feat> log -1"),
        (True, "another global option", "git --git-dir=<feat>/.git log -1"),
        (True, "a commit", "git commit -m 'a b'"),
        (True, "a commit behind a step, two lines", "cd <feat><newline>git add a.js && git commit -m x"),
        (True, "a push", "git push origin HEAD"),
        (False, "a plain look-up", "git status"),
        (False, "no git", "ls -la"),
        (False, "git only as text", "echo git commit"),
    )
    for runs, name, template in rows:
        if os.path.exists(log):
            os.remove(log)
        line = rig.fill(template)
        rig.run(tree, line)
        got = b""
        if os.path.exists(log):
            with open(log, "rb") as handle:
                got = handle.read()
        check(got == (line.encode() + b"\0" if runs else b""),
              "the check {} on {}".format("gets the text" if runs else "does not run", name),
              "it got {!r}".format(got[:120]))


# --- the 10 seconds -------------------------------------------------------------------------------
class Slow:
    """The real check, in a tree whose git-guard.sh hangs when it is run again in one folder."""

    def __init__(self, rig):
        self.marker = rig.root + "/slow.pids"
        self.tree = guard_that(rig, "slow", "slow",
                               "echo $$ >> '{}'\n  exec sleep {}".format(self.marker, SLOW_SLEEP_SECONDS))
        self.wants = [
            Want("over 10 seconds, no -C question: asks and says broken", "broken",
                 "cd <slow> && git commit -m x", self.tree),
            Want("over 10 seconds, -C line: today's answer", "ask", "git -C <slow> commit -m x", self.tree),
            Want("over 10 seconds, the caller blocks SIGALRM: asks and says broken", "broken",
                 "cd <slow> && git commit -m x", self.tree, caller=rigs.BLOCKS_ALRM),
        ]

    def judge(self, futures):
        for want, future in zip(self.wants, futures):
            result = future.result()
            want.judge(result)
            check(SLOW_AT_LEAST <= result.seconds <= SLOW_AT_MOST,
                  "{}: ended by the limit".format(want.label),
                  "{:.1f} s, want {} to {}".format(result.seconds, SLOW_AT_LEAST, SLOW_AT_MOST))
        reached_then_end(self.marker, len(self.wants), "fixture: the slow second run was reached by each line")


def reached_then_end(marker, times, label):
    """The hanging program wrote its process number each time it started. What still runs is ended."""
    try:
        with open(marker) as handle:
            pids = [int(word) for word in handle.read().split()]
    except FileNotFoundError:
        pids = []
    check(len(pids) == times, label, "reached {} time(s)".format(len(pids)))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


class NoPs:
    """The check where `ps` cannot be started and git hangs: the 10 seconds hold, with no answer."""

    CALLERS = (("as usual", []),
               ("the caller ignores SIGALRM", ["/bin/sh", "-c", "trap '' ALRM; exec \"$@\"", "sh"]))

    def __init__(self, rig):
        self.rig, self.marker, self.path = rig, rig.root + "/hang.pids", rig.root + "/no-ps"
        self.tree = rig.copy_hooks(HOOKS, "no-ps-hooks")
        rigs.write(self.path + "/git", "#!/bin/sh\necho $$ >> '{}'\nexec /bin/sleep {}\n".format(
            self.marker, SLOW_SLEEP_SECONDS), 0o755)

    def run(self, prefix):
        started = time.monotonic()
        got = subprocess.run(prefix + [sys.executable, self.tree + "/lib/git_folder_check.py"],
                             input=self.rig.fill("cd <main> && git commit -m x").encode(),
                             cwd=self.rig.paths["feat"], env=dict(self.rig.env, PATH=self.path),
                             capture_output=True, timeout=rigs.HOOK_LIMIT_SECONDS)
        return got, time.monotonic() - started

    def judge(self, futures):
        check(shutil.which("ps", path=self.path) is None, "fixture: no `ps` is on that PATH")
        for (name, _prefix), future in zip(self.CALLERS, futures):
            got, seconds = future.result()
            answer = got.stdout.decode("utf-8", "replace").split("\t")[0].strip()
            check(answer not in ("pass", "same", "refuse"), "over 10 seconds, no `ps`, {}: no answer".format(name),
                  "answered {!r}, stderr {!r}".format(answer, got.stderr[-200:]))
            check(SLOW_AT_LEAST <= seconds <= SLOW_AT_MOST,
                  "over 10 seconds, no `ps`, {}: ended by the limit".format(name),
                  "{:.1f} s, want {} to {}".format(seconds, SLOW_AT_LEAST, SLOW_AT_MOST))
        reached_then_end(self.marker, len(self.CALLERS), "fixture: the hanging git was reached each time")


def main():
    rig = rigs.Rig()
    try:
        rig.build()
        with ThreadPoolExecutor(5) as waiting, ThreadPoolExecutor(WORKERS) as pool:
            slow, no_ps = Slow(rig), NoPs(rig)
            futures = [waiting.submit(want.run, rig) for want in slow.wants]
            hanging = [waiting.submit(no_ps.run, prefix) for _name, prefix in NoPs.CALLERS]
            run_all(rig, pool, written_rows() + quiet_rows() + reason_wants())
            for name, ran, result in rig.folder_code_runs(HOOKS):
                check(not ran, "apart: no code of {} runs".format(name), "json.py ran, " + seen(result))
            run_all(rig, pool, contract_wants(rig))
            check_quiet_log(rig)
            check_secret_guard(rig)
            check_bash_only()
            check_folder_switched_later(rig)
            check_when_it_runs(rig)
            slow.judge(futures)
            no_ps.judge(hanging)
    except Exception as exc:  # a crashing check is a red check, never a silent skip
        check(False, "the suite did not crash", repr(exc))
    finally:
        rig.close()
    print("\ngit-guard folders: {} passed, {} failed".format(counts["passed"], counts["failed"]))
    return 1 if counts["failed"] or not counts["passed"] else 0


if __name__ == "__main__":
    sys.exit(main())
