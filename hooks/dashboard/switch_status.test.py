#!/usr/bin/env python3
"""Tests for hooks/dashboard/switch_status.py, the helper the status line asks which hooks are switched off.
Run: /usr/bin/python3 -I hooks/dashboard/switch_status.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-switch-visibility.md, "Contract 3 -- the status line" (the table of texts and "The
helper"). Every case builds a small throwaway tree (settings.json, a catalog, the switch rules, stub hook
scripts, and COPIES of run-hook.sh, hook_state.py, hook_switches.py and catalog.py), runs the real helper
from it as a subprocess, and reads its two lines. Nothing here touches a real note under any hooks/state/.
The helper judges the tree it sits in, so each case judges only its own fixture.

What it pins: the output form (exit 0 with two ASCII lines, or exit 1 with nothing on stdout and one fixed line
on stderr that quotes no file); every row of the table in its order; the "stays off" count; the clock text
(local, 12-hour, no leading zero, whatever the locale); that it writes only Python's compiled copies, under
hooks/state/pycache; the 1-second limit on the launcher's self-check (and LauncherProbe's optional argument);
and the signal handling that keeps a cancelled redraw from leaving a launcher behind.

SWITCH_STATUS_UNDER_TEST=<path to a switch_status.py> runs a different helper (to falsify this suite against a
broken copy); a run against an override never writes a test marker.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types.
Deliberately dependency-free (no pytest), like its siblings.
"""

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
DEFAULT_HELPER = os.path.join(_HERE, "switch_status.py")
HELPER_PATH = os.path.abspath(os.environ.get("SWITCH_STATUS_UNDER_TEST") or DEFAULT_HELPER)
LAUNCHER_SOURCE = os.path.join(MARKER_ROOT, "hooks", "run-hook.sh")
CHECKER_SOURCE = os.path.join(MARKER_ROOT, "hooks", "lib", "launcher-check.sh")
SWITCHES_SOURCE = os.path.join(MARKER_ROOT, "hooks", "lib", "hook_switches.py")
STATE_SOURCE = os.path.join(_HERE, "hook_state.py")
CATALOG_SOURCE = os.path.join(_HERE, "catalog.py")
SYSTEM_PYTHON = "/usr/bin/python3"
HOMEBREW_PYTHON = "/opt/homebrew/bin/python3"

STATES = ("running", "switched-off", "not-running", "blocking")
TEXT_ALL_BROKEN = "all switchable hooks: may not be running"
TEXT_BLOCKING = "hook launcher: blocking all commands"
LAUNCHER_LIMIT_SECONDS = 1
DEFAULT_LIMIT_SECONDS = 2
# An odd number, so a stray hung launcher is easy to spot in ps.
HANG_SECONDS = 3137

# (id, script, kind, rule). Order is the catalog order. no-rule-guard has no rule, so it can never be switched.
FIXTURE_HOOKS = [
    ("git-guard", "git-guard.sh", "switchable", "timer"),
    ("worktree-guard", "worktree-guard.sh", "switchable", "timer"),
    ("doc-guard", "doc-guard.sh", "switchable", "keep"),
    ("judge-guard", "judge-guard.sh", "switchable", "keep"),
    ("no-rule-guard", "no-rule-guard.sh", "switchable", None),
    ("create-worktree", "create-worktree.sh", "always-on", None),
]

passed = failed = 0
TESTS = []  # (name, fn)
_CLEANUP_PIDS = []  # process groups a test started, killed at the end whatever happened


class Fail(Exception):
    pass


def expect(cond, *detail):
    if not cond:
        raise Fail(" ".join(str(d) for d in detail) or "expectation failed")


def test(name):
    def deco(fn):
        TESTS.append((name, fn))
        return fn
    return deco


def run_one(name, fn):
    global passed, failed
    try:
        fn()
    except Fail as exc:
        failed += 1
        print("FAIL - {}: {}".format(name, exc))
    except Exception as exc:  # a crash in a test is a red test, never a silent skip
        failed += 1
        print("FAIL - {}: crashed with {}: {}".format(name, type(exc).__name__, exc))
    else:
        passed += 1
        print("ok   - {}".format(name))


# ------------------------------------------------------------------ the fixture tree

def _catalog():
    hooks = []
    for hook_id, script, kind, _rule in FIXTURE_HOOKS:
        hooks.append({
            "id": hook_id, "script": script, "name": hook_id.replace("-", " ").title(), "category": "safety",
            "kind": kind, "kind_reason": "" if kind == "switchable" else "It has no switch.",
            "events": ["PreToolUse"], "when": "When it runs.", "summary": "Does {}.".format(hook_id),
            "details": ["One paragraph."], "effect": "blocks", "bypass": "", "if_off": "Nothing is checked.",
            "examples": [{"title": "t", "you_or_claude": "You run it.", "hook": "It says no.", "result": "Stopped."}]})
    return {"categories": [{"id": "safety", "title": "Safety", "blurb": "Keeps things safe."}], "hooks": hooks}


def _settings():
    entries = []
    for hook_id, script, kind, _rule in FIXTURE_HOOKS:
        base = "$HOME/.claude/hooks/"
        command = base + script if kind == "always-on" else "{0}run-hook.sh {0}{1}".format(base, script)
        entries.append({"type": "command", "command": command})
    return {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": entries}]}}


def _rules():
    return "\n".join(["# fixture rules"] + ["{} {}".format(h[0], h[3]) for h in FIXTURE_HOOKS if h[3]] + [""])


class Tree:
    """<base>/copy is the tree root (settings.json and hooks/); <base>/decoy is the helper's working folder."""

    def __init__(self, base):
        self.base = base
        self.root = os.path.join(base, "copy")
        self.hooks = os.path.join(self.root, "hooks")
        self.dash = os.path.join(self.hooks, "dashboard")
        self.switches = os.path.join(self.hooks, "state", "switches")
        self.pycache = os.path.join(self.hooks, "state", "pycache")
        self.helper = os.path.join(self.dash, "switch_status.py")
        self.decoy = os.path.join(base, "decoy")
        self.home = os.path.join(base, "home")
        for folder in (self.dash, os.path.join(self.hooks, "lib"), self.decoy, self.home):
            os.makedirs(folder, exist_ok=True)

    def put(self, rel, text, mode=0o644):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, mode)
        return path

    def build(self, settings=None, catalog=None, rules=None):
        shutil.copy2(LAUNCHER_SOURCE, os.path.join(self.hooks, "run-hook.sh"))
        shutil.copy2(CHECKER_SOURCE, os.path.join(self.hooks, "lib", "launcher-check.sh"))
        shutil.copy2(SWITCHES_SOURCE, os.path.join(self.hooks, "lib", "hook_switches.py"))
        for source in (STATE_SOURCE, CATALOG_SOURCE):
            shutil.copy2(source, self.dash)
        if os.path.isfile(HELPER_PATH):
            shutil.copy2(HELPER_PATH, self.helper)
        for _hook_id, script, _kind, _rule in FIXTURE_HOOKS:
            self.put("hooks/" + script, "#!/bin/bash\nexit 0\n", 0o755)
        self.put("settings.json", json.dumps(settings if settings is not None else _settings()))
        self.put("hooks/catalog.json", json.dumps(catalog if catalog is not None else _catalog()))
        self.put("hooks/switch-rules.conf", rules if rules is not None else _rules())
        # A decoy a helper that read the current folder would trip over.
        self.put("../decoy/settings.json", "not json CANARY-DECOY")
        self.put("../decoy/hooks/catalog.json", "not json CANARY-DECOY")

    def settings(self):
        with open(os.path.join(self.root, "settings.json")) as handle:
            return json.load(handle)

    def write_settings(self, settings):
        self.put("settings.json", json.dumps(settings))

    def launcher(self, text, mode=0o755):
        self.put("hooks/run-hook.sh", text, mode)

    def note(self, name, text):
        os.makedirs(self.switches, mode=0o700, exist_ok=True)
        path = os.path.join(self.switches, name)
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, 0o600)

    def until(self, name, epoch):
        self.note(name, "until {}\n".format(epoch))

    def launcher_pid(self):
        try:
            with open(os.path.join(self.hooks, "launcher.pid")) as handle:
                return int(handle.read().strip() or "0") or None
        except (OSError, ValueError):
            return None

    def snapshot(self):
        """Every entry under the tree except Python's compiled copies: kind, mode, content hash."""
        out = {}
        for folder, dirs, files in os.walk(self.root):
            if os.path.normpath(folder) == os.path.normpath(self.pycache):
                dirs[:] = []
                continue
            for name in dirs + files:
                path = os.path.join(folder, name)
                if os.path.normpath(path) == os.path.normpath(self.pycache):
                    continue
                info = os.lstat(path)
                key = os.path.relpath(path, self.root)
                if stat.S_ISREG(info.st_mode):
                    with open(path, "rb") as handle:
                        out[key] = ("file", stat.S_IMODE(info.st_mode), hashlib.sha256(handle.read()).hexdigest())
                else:
                    out[key] = ("other", stat.S_IMODE(info.st_mode))
        return out

    def stray_pycache(self):
        """Compiled-copy folders anywhere in the tree except the one place the helper may write them."""
        found = []
        for folder, dirs, _files in os.walk(self.root):
            for name in dirs:
                path = os.path.join(folder, name)
                if name == "__pycache__":
                    found.append(os.path.relpath(path, self.root))
        return found


@contextlib.contextmanager
def tree(**build_args):
    base = tempfile.mkdtemp(prefix="switch-status-test-")
    made = Tree(base)
    made.build(**build_args)
    try:
        yield made
    finally:
        pid = made.launcher_pid()
        if pid:
            kill_group(pid)
        for folder, dirs, files in os.walk(base):
            for name in dirs + files:
                try:
                    os.chmod(os.path.join(folder, name), 0o700)
                except OSError:
                    pass
        shutil.rmtree(base, ignore_errors=True)


def kill_group(pid):
    for target in (lambda: os.killpg(pid, signal.SIGKILL), lambda: os.kill(pid, signal.SIGKILL)):
        try:
            target()
        except OSError:
            pass


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A child that has exited but not been waited for still answers signal 0; ask ps whether it is a zombie.
    status = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(status) and not status.startswith("Z")


# ------------------------------------------------------------------ running the helper

class Result:
    def __init__(self, rc, out, err):
        self.rc, self.out, self.err = rc, out, err
        self.state = self.text = None


PRINTABLE = re.compile(r"[\x20-\x7e]*")
ERROR_LINE = re.compile(r"switch_status\.py: (cannot read settings\.json|cannot read hooks/catalog\.json|"
                        r"unexpected error \([A-Za-z_]+\))")


def check_form(result):
    """The contract's output form, applied to every run: a failure here fails whichever test ran it."""
    if result.rc == 0:
        expect(result.err == "", "stderr was not empty on success:", repr(result.err))
        lines = result.out.split("\n")
        expect(len(lines) == 3 and lines[2] == "", "not exactly two lines ending in a newline:", repr(result.out))
        for line in lines[:2]:
            expect(PRINTABLE.fullmatch(line) is not None, "a line is not plain printable ASCII:", repr(line))
        expect(lines[0] in STATES, "line 1 is not one of the four words:", repr(lines[0]))
        result.state, result.text = lines[0], lines[1]
        return result
    expect(result.rc == 1, "exit code is neither 0 nor 1:", result.rc, repr(result.err))
    expect(result.out == "", "stdout is not empty on an error:", repr(result.out))
    expect(result.err.endswith("\n") and "\n" not in result.err[:-1] and ERROR_LINE.fullmatch(result.err[:-1]),
           "stderr is not exactly one of the fixed lines:", repr(result.err))
    return result


def helper_env(made, extra=None):
    env = {"PATH": "/usr/bin:/bin", "HOME": made.home, "TZ": "UTC"}
    env.update(extra or {})
    return env


def helper_command(made, python=None):
    return [python or sys.executable, "-I", "-X", "pycache_prefix=" + made.pycache, made.helper]


def run(made, extra_env=None, python=None, form=True, timeout=30):
    proc = subprocess.run(helper_command(made, python), stdin=subprocess.DEVNULL, capture_output=True,
                          cwd=made.decoy, env=helper_env(made, extra_env), timeout=timeout)
    result = Result(proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace"))
    return check_form(result) if form else result


def answer(made, **kwargs):
    result = run(made, **kwargs)
    expect(result.rc == 0, "the helper failed:", result.rc, repr(result.err))
    return result.state, result.text


def expect_answer(made, want, label="", **kwargs):
    """Run the helper once and compare its (line 1, line 2) with `want`; a (state, None) want compares line 1 only."""
    got = answer(made, **kwargs)
    ok = got == want if want[1] is not None else got[0] == want[0]
    expect(ok, label, "got", got, "want", want)
    return got


def spawn(made, extra_env=None):
    """Start the helper in its own process group; the caller signals it and collects the answer."""
    proc = subprocess.Popen(helper_command(made), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, cwd=made.decoy, env=helper_env(made, extra_env),
                            start_new_session=True)
    _CLEANUP_PIDS.append(proc.pid)
    return proc


def wait_for_launcher(made, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = made.launcher_pid()
        if pid:
            return pid
        time.sleep(0.02)
    raise Fail("the launcher never started within {} seconds".format(timeout))


# ------------------------------------------------------------------ launcher stubs

HANG = "#!/bin/bash\necho $$ > \"${0%/*}/launcher.pid\"\nexec sleep " + str(HANG_SECONDS) + "\n"
HANG_IGNORING_TERM = ("#!/bin/bash\necho $$ > \"${0%/*}/launcher.pid\"\ntrap '' TERM\n"
                      "while :; do sleep 1; done\n")
EXIT_2 = "#!/bin/bash\nexit 2\n"
EXIT_3 = "#!/bin/bash\nexit 3\n"
SYNTAX_ERROR = "#!/bin/bash\nif then\n"
# Reports the signal dispositions it started with, then answers like a healthy self-check.
REPORT_DISPOSITIONS = """#!/usr/bin/python3
import os, signal
names = ("SIGTERM", "SIGINT", "SIGHUP")
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "dispositions.txt"), "w") as handle:
    # Python installs its own SIGINT handler at start-up unless SIGINT arrived ignored, so only "ignored" matters.
    handle.write(" ".join("{}={}".format(n, "ignored" if signal.getsignal(getattr(signal, n)) == signal.SIG_IGN else "not-ignored")
                          for n in names))
raise SystemExit(47)
"""


# ------------------------------------------------------------------ times

SECONDS_PER_MINUTE = 60
SECONDS_PER_DAY = 86400


def tz_showing(epoch, hour, minute):
    """A POSIX TZ string under which `epoch` reads as hour:minute local time. epoch must be a whole minute."""
    assert epoch % SECONDS_PER_MINUTE == 0
    delta = (hour * 3600 + minute * 60 - epoch % SECONDS_PER_DAY) % SECONDS_PER_DAY
    if delta > SECONDS_PER_DAY // 2:
        delta -= SECONDS_PER_DAY
    sign = "-" if delta >= 0 else "+"  # POSIX writes zones east of UTC with a minus sign
    return "XXX{}{}:{:02d}".format(sign, abs(delta) // 3600, abs(delta) % 3600 // 60)


def check_tz(epoch, tz, hour, minute):
    """Does the system agree that `epoch` is hour:minute in `tz`? Checked with date(1), not with the helper."""
    shown = subprocess.run(["/bin/date", "-r", str(epoch), "+%H:%M"], capture_output=True, text=True,
                           env={"TZ": tz, "PATH": "/usr/bin:/bin"}).stdout.strip()
    expect(shown == "{:02d}:{:02d}".format(hour, minute), "fixture check: TZ", tz, "shows", shown)


def whole_minute_ahead(seconds):
    return (int(time.time()) // SECONDS_PER_MINUTE) * SECONDS_PER_MINUTE + seconds


class Clock:
    """An all-off time of 4:10 PM two hours from now, and the zone that makes it read so."""

    def __init__(self):
        self.all_until = whole_minute_ahead(7200)
        self.tz = tz_showing(self.all_until, 16, 10)
        check_tz(self.all_until, self.tz, 16, 10)
        self.env = {"TZ": self.tz}

    def at(self, minutes_from_all):
        return self.all_until + minutes_from_all * SECONDS_PER_MINUTE


# ================================================================== output form and errors

@test("a healthy tree with no note: two lines, running and an empty second line")
def _():
    with tree() as made:
        expect_answer(made, ("running", ""))


@test("the helper judges its own tree and never the folder it is run from")
def _():
    with tree() as made:
        expect(os.path.isfile(os.path.join(made.decoy, "settings.json")), "fixture check: the decoy exists")
        expect_answer(made, ("running", ""))


@test("settings.json that is not valid JSON: exit 1, nothing on stdout, one fixed line, the canary not quoted")
def _():
    with tree() as made:
        made.put("settings.json", '{"CANARY-9": ')
        result = run(made, form=False)
        expect(result.rc == 1 and result.out == "", result.rc, repr(result.out))
        expect(result.err == "switch_status.py: cannot read settings.json\n", repr(result.err))
        expect("CANARY" not in result.out + result.err)


@test("settings.json missing, a folder, a JSON list, or not UTF-8: the same fixed line")
def _():
    for label, setup in (("missing", lambda m: os.remove(os.path.join(m.root, "settings.json"))),
                         ("a list", lambda m: m.put("settings.json", '["CANARY-9"]')),
                         ("a string", lambda m: m.put("settings.json", '"CANARY-9"')),
                         ("not UTF-8", lambda m: open(os.path.join(m.root, "settings.json"), "wb").write(b"\xff\xfeCANARY-9"))):
        with tree() as made:
            setup(made)
            result = run(made, form=False)
            expect(result.rc == 1 and result.out == "", label, result.rc, repr(result.out))
            expect(result.err == "switch_status.py: cannot read settings.json\n", label, repr(result.err))


@test("a deeply nested settings.json is an error line, not a traceback")
def _():
    with tree() as made:
        made.put("settings.json", "[" * 100000 + "CANARY-9")
        result = run(made, form=False)
        expect(result.rc == 1 and result.out == "", result.rc, repr(result.out))
        expect(result.err == "switch_status.py: cannot read settings.json\n", repr(result.err))


@test("the catalog missing or broken: 'cannot read hooks/catalog.json', the canary not quoted")
def _():
    for label, setup in (("missing", lambda m: os.remove(os.path.join(m.hooks, "catalog.json"))),
                         ("not JSON", lambda m: m.put("hooks/catalog.json", "{ CANARY-9")),
                         ("wrong shape", lambda m: m.put("hooks/catalog.json", '{"hooks": "CANARY-9"}'))):
        with tree() as made:
            setup(made)
            result = run(made, form=False)
            expect(result.rc == 1 and result.out == "", label, result.rc, repr(result.out))
            expect(result.err == "switch_status.py: cannot read hooks/catalog.json\n", label, repr(result.err))


@test("any other error: 'unexpected error (KeyError)' with the type only, the message not quoted")
def _():
    with tree() as made:
        module = os.path.join(made.hooks, "lib", "hook_switches.py")
        with open(module, "a") as handle:
            handle.write("\n\ndef all_off_until(*args, **kwargs):\n    raise KeyError('CANARY-9')\n")
        result = run(made, form=False)
        expect(result.rc == 1 and result.out == "", result.rc, repr(result.out))
        expect(result.err == "switch_status.py: unexpected error (KeyError)\n", repr(result.err))


@test("stdout stays empty when it fails late: nothing is printed before the answer is complete")
def _():
    with tree() as made:
        module = os.path.join(made.hooks, "lib", "hook_switches.py")
        with open(module, "a") as handle:
            handle.write("\n\ndef all_off_until(*args, **kwargs):\n    raise ValueError('CANARY-9')\n")
        made.until("git-guard", whole_minute_ahead(3600))
        result = run(made, form=False)
        expect(result.out == "" and result.rc == 1, result.rc, repr(result.out))
        expect(result.err == "switch_status.py: unexpected error (ValueError)\n", repr(result.err))


@test("a rules file that is missing or a folder: the helper still succeeds and no hook is off")
def _():
    for label, setup in (("missing", lambda m: os.remove(os.path.join(m.hooks, "switch-rules.conf"))),
                         ("a folder", lambda m: (os.remove(os.path.join(m.hooks, "switch-rules.conf")),
                                                 os.mkdir(os.path.join(m.hooks, "switch-rules.conf"))))):
        with tree() as made:
            setup(made)
            made.until("git-guard", whole_minute_ahead(3600))
            expect_answer(made, ("running", ""), label)


@test("the helper also runs on the other Python, with the same answer")
def _():
    pythons = [p for p in (SYSTEM_PYTHON, HOMEBREW_PYTHON) if os.path.exists(p)]
    expect(len(pythons) >= 1, "no python found")
    clock = Clock()
    for python in pythons:
        with tree() as made:
            made.until("git-guard", clock.all_until)
            got = answer(made, python=python, extra_env=clock.env)
            expect(got == ("switched-off", "git-guard: off until 4:10 PM"), python, got)


# ================================================================== line 1: git-guard

@test("line 1 is 'running' when git-guard is on, even while another hook is off")
def _():
    with tree() as made:
        made.note("doc-guard", "keep\n")
        expect_answer(made, ("running", "doc-guard: kept off"))


@test("line 1 is 'switched-off' for git-guard's own note and for the all-off note, and an expired note is ignored")
def _():
    clock = Clock()
    with tree() as made:
        made.until("git-guard", clock.all_until)
        expect_answer(made, ("switched-off", None), extra_env=clock.env)
    with tree() as made:
        made.until("all", clock.all_until)
        expect_answer(made, ("switched-off", None), extra_env=clock.env)
    with tree() as made:
        made.until("git-guard", int(time.time()) - 100)
        expect_answer(made, ("running", ""), "an expired note must not count")


@test("line 1 is 'not-running' for git-guard missing from settings.json, its script missing, or not executable")
def _():
    def drop_git_guard(made):
        settings = made.settings()
        entries = settings["hooks"]["PreToolUse"][0]["hooks"]
        settings["hooks"]["PreToolUse"][0]["hooks"] = [e for e in entries if "git-guard.sh" not in e["command"]]
        made.write_settings(settings)

    for label, setup in (("not in settings.json", drop_git_guard),
                         ("script missing", lambda m: os.remove(os.path.join(m.hooks, "git-guard.sh"))),
                         ("not executable", lambda m: os.chmod(os.path.join(m.hooks, "git-guard.sh"), 0o644))):
        with tree() as made:
            setup(made)
            expect_answer(made, ("not-running", ""), label)


@test("line 1 is 'not-running' when disableAllHooks is true")
def _():
    with tree() as made:
        settings = made.settings()
        settings["disableAllHooks"] = True
        made.write_settings(settings)
        state, _text = answer(made)
        expect(state == "not-running", state)


@test("line 1 is 'not-running' when git-guard is not in the catalog at all")
def _():
    catalog = _catalog()
    catalog["hooks"] = [h for h in catalog["hooks"] if h["id"] != "git-guard"]
    with tree(catalog=catalog) as made:
        expect_answer(made, ("not-running", None))


@test("a note on git-guard that does nothing (settings.json runs it without the launcher) leaves it 'running'")
def _():
    # The note cannot stop a hook that does not go through the launcher, so git-guard really is running.
    with tree() as made:
        settings = made.settings()
        for entry in settings["hooks"]["PreToolUse"][0]["hooks"]:
            if "git-guard.sh" in entry["command"]:
                entry["command"] = "$HOME/.claude/hooks/git-guard.sh"
        made.write_settings(settings)
        made.until("git-guard", whole_minute_ahead(3600))
        expect_answer(made, ("running", ""))


# ================================================================== the launcher, and the order of the table

@test("a launcher whose self-check exits 2: line 1 'blocking' and the blocking text")
def _():
    with tree() as made:
        made.launcher(EXIT_2)
        expect_answer(made, ("blocking", TEXT_BLOCKING))
    with tree() as made:
        made.launcher(SYNTAX_ERROR)
        expect_answer(made, ("blocking", TEXT_BLOCKING))


@test("a launcher that fails any other way: 'not-running' and 'all switchable hooks: may not be running'")
def _():
    for label, text, mode in (("exit 3", EXIT_3, 0o755), ("not executable", EXIT_3, 0o644),
                              ("empty", "", 0o755), ("not a launcher at all", "#!/bin/bash\nexit 0\n", 0o755)):
        with tree() as made:
            made.launcher(text, mode)
            expect_answer(made, ("not-running", TEXT_ALL_BROKEN), label)


@test("a launcher that is missing: 'not-running' and the all-broken text")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "run-hook.sh"))
        expect_answer(made, ("not-running", TEXT_ALL_BROKEN))


@test("the self-check script missing alone: the launcher still works but every switchable hook shows as broken")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "lib", "launcher-check.sh"))
        expect_answer(made, ("not-running", TEXT_ALL_BROKEN))


@test("the blocking text beats every note, and the all-broken text beats the notes too (first row wins)")
def _():
    clock = Clock()
    for launcher, want in ((EXIT_2, ("blocking", TEXT_BLOCKING)), (EXIT_3, ("not-running", TEXT_ALL_BROKEN))):
        with tree() as made:
            made.launcher(launcher)
            made.until("all", clock.all_until)
            made.note("doc-guard", "keep\n")
            made.until("git-guard", clock.at(-70))
            expect_answer(made, want, extra_env=clock.env)


@test("'blocking' needs a hook that counts as not working: disableAllHooks with an exit-2 launcher is not 'blocking'")
def _():
    with tree() as made:
        made.launcher(EXIT_2)
        settings = made.settings()
        settings["disableAllHooks"] = True
        made.write_settings(settings)
        state, text = answer(made)
        expect(state == "not-running" and text != TEXT_BLOCKING, "got", (state, text))


@test("'blocking' needs the launcher to be asked: an exit-2 launcher nobody is routed through is not 'blocking'")
def _():
    with tree(settings={"hooks": {}}) as made:
        made.launcher(EXIT_2)
        expect_answer(made, ("not-running", ""))


@test("the all-broken text needs a hook that can be switched: with the rules file unreadable, a broken launcher says nothing")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "switch-rules.conf"))
        made.launcher(EXIT_3)
        expect_answer(made, ("not-running", ""))


@test("the rules file unreadable and a launcher whose self-check exits 2: still the blocking text")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "switch-rules.conf"))
        made.launcher(EXIT_2)
        expect_answer(made, ("blocking", TEXT_BLOCKING))


@test("the all-broken text needs EVERY switchable hook to be not working: a missing git-guard.sh alone is not enough")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "git-guard.sh"))
        made.note("doc-guard", "keep\n")
        expect_answer(made, ("not-running", "doc-guard: kept off"))


@test("a hook that is not working is not 'off': a keep note on a hook whose script is missing shows no segment")
def _():
    with tree() as made:
        os.remove(os.path.join(made.hooks, "doc-guard.sh"))
        made.note("doc-guard", "keep\n")
        expect_answer(made, ("running", ""))


# ================================================================== the texts

@test("no hook off: no segment")
def _():
    with tree() as made:
        expect_answer(made, ("running", ""))


@test("an expired note and a malformed note: no segment")
def _():
    with tree() as made:
        made.until("doc-guard", int(time.time()) - 5)
        made.note("judge-guard", "until soon\n")
        made.note("worktree-guard", "keep\n")  # a timer hook cannot be kept off, so this note does nothing
        expect_answer(made, ("running", ""))


@test("a note that does nothing because settings.json runs the hook without the launcher: no segment")
def _():
    with tree() as made:
        settings = made.settings()
        for entry in settings["hooks"]["PreToolUse"][0]["hooks"]:
            if "doc-guard.sh" in entry["command"]:
                entry["command"] = "$HOME/.claude/hooks/doc-guard.sh"
        made.write_settings(settings)
        made.note("doc-guard", "keep\n")
        expect_answer(made, ("running", ""))


@test("one hook off: 'doc-guard: kept off' and 'git-guard: off until 4:10 PM'")
def _():
    clock = Clock()
    with tree() as made:
        made.note("doc-guard", "keep\n")
        expect_answer(made, ("running", "doc-guard: kept off"), extra_env=clock.env)
    with tree() as made:
        made.until("doc-guard", clock.all_until)
        expect_answer(made, ("running", "doc-guard: off until 4:10 PM"), extra_env=clock.env)
    with tree() as made:
        made.until("git-guard", clock.all_until)
        expect_answer(made, ("switched-off", "git-guard: off until 4:10 PM"), extra_env=clock.env)


@test("several off, one on a timer: '3 hooks off, next back 4:10 PM' (the earliest end, kept ones not counted)")
def _():
    clock = Clock()
    with tree() as made:
        made.note("doc-guard", "keep\n")
        made.until("git-guard", clock.all_until)
        made.until("judge-guard", clock.at(50))
        got = answer(made, extra_env=clock.env)
        expect(got == ("switched-off", "3 hooks off, next back 4:10 PM"), got)
    with tree() as made:  # the earliest is not the first in catalog order
        made.until("git-guard", clock.at(50))
        made.until("judge-guard", clock.all_until)
        got = answer(made, extra_env=clock.env)
        expect(got == ("switched-off", "2 hooks off, next back 4:10 PM"), got)


@test("several off, all kept off: '2 hooks kept off'")
def _():
    with tree() as made:
        made.note("doc-guard", "keep\n")
        made.note("judge-guard", "keep\n")
        expect_answer(made, ("running", "2 hooks kept off"))


@test("all-off with nothing else: 'all switchable hooks off until 4:10 PM'")
def _():
    clock = Clock()
    with tree() as made:
        made.until("all", clock.all_until)
        got = answer(made, extra_env=clock.env)
        expect(got == ("switched-off", "all switchable hooks off until 4:10 PM"), got)


ALL_OFF_ROWS = (
    # label, notes as (name, minutes after the all-off time or "keep"), the text after "until 4:10 PM"
    ("doc-guard kept off, git-guard's own timer ends 70 minutes earlier (3:00 PM)",
     (("doc-guard", "keep"), ("git-guard", -70)), ", then 1 stays off"),
    ("doc-guard's own timer ends 50 minutes later (5:00 PM)", (("doc-guard", 50),), ", then 1 stays off"),
    ("doc-guard kept off, git-guard's own timer ends 50 minutes later (5:00 PM)",
     (("doc-guard", "keep"), ("git-guard", 50)), ", then 2 stay off"),
    ("a timer that ends at the same minute as all-off does not stay off", (("doc-guard", 0),), ""),
    ("a keep note on a hook that cannot be kept off does not count", (("git-guard", "keep"),), ""),
)


@test("all-off with hooks that stay off: the count follows kept-off hooks and later timers")
def _():
    clock = Clock()
    for label, notes, tail in ALL_OFF_ROWS:
        with tree() as made:
            made.until("all", clock.all_until)
            for name, when in notes:
                if when == "keep":
                    made.note(name, "keep\n")
                else:
                    made.until(name, clock.at(when))
            got = answer(made, extra_env=clock.env)
            want = "all switchable hooks off until 4:10 PM" + tail
            expect(got[1] == want, label, "got", repr(got[1]), "want", repr(want))


@test("the clock text is local, 12-hour, no leading zero, minutes padded (12:05 AM, 12:00 PM, 9:07 AM, 11:59 PM)")
def _():
    epoch = whole_minute_ahead(3600)
    for hour, minute, want in ((0, 5, "12:05 AM"), (12, 0, "12:00 PM"), (9, 7, "9:07 AM"), (23, 59, "11:59 PM"),
                               (12, 59, "12:59 PM"), (1, 0, "1:00 AM"), (13, 30, "1:30 PM")):
        zone = tz_showing(epoch, hour, minute)
        check_tz(epoch, zone, hour, minute)
        with tree() as made:
            made.until("git-guard", epoch)
            got = answer(made, extra_env={"TZ": zone})
            expect(got[1] == "git-guard: off until " + want, "got", repr(got[1]), "want", want)


@test("the clock text does not depend on the locale")
def _():
    clock = Clock()
    for locale in ("C", "POSIX", "ja_JP.UTF-8", "de_DE.UTF-8", "tr_TR.UTF-8", "fr_FR.ISO8859-1"):
        with tree() as made:
            made.until("git-guard", clock.all_until)
            env = dict(clock.env, LC_ALL=locale, LANG=locale, LC_TIME=locale)
            got = answer(made, extra_env=env)
            expect(got[1] == "git-guard: off until 4:10 PM", locale, "got", repr(got[1]))


@test("every text the table can give is plain printable ASCII on two lines (form is checked on every run)")
def _():
    clock = Clock()
    with tree() as made:
        made.until("all", clock.all_until)
        made.note("doc-guard", "keep\n")
        for _ in range(2):
            run(made, extra_env=clock.env)


# ================================================================== writes

@test("it writes nothing but Python's compiled copies, and those only under hooks/state/pycache")
def _():
    clock = Clock()
    with tree() as made:
        made.until("git-guard", clock.all_until)
        made.note("doc-guard", "keep\n")
        before = made.snapshot()
        for _ in range(2):
            run(made, extra_env=clock.env)
        after = made.snapshot()
        expect(before == after, "the tree changed:", sorted(set(after.items()) ^ set(before.items())))
        expect(made.stray_pycache() == [], "a __pycache__ folder appeared:", made.stray_pycache())
        expect(os.path.isdir(made.pycache), "no compiled copies went to hooks/state/pycache")


# ================================================================== the 1-second limit and LauncherProbe

def load_probe_module(made):
    """hook_state from the fixture tree, so importing it leaves nothing beside the real sources."""
    sys.dont_write_bytecode = True
    for folder in (os.path.join(made.hooks, "lib"), made.dash):
        if folder not in sys.path:
            sys.path.insert(0, folder)
    sys.modules.pop("hook_state", None)
    sys.modules.pop("hook_switches", None)
    spec = importlib.util.spec_from_file_location("hook_state", os.path.join(made.dash, "hook_state.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules["hook_state"] = module
    spec.loader.exec_module(module)
    return module


@test("with a launcher that hangs, the answer comes after 1 second and before 2")
def _():
    with tree() as made:
        made.launcher(HANG)
        started = time.monotonic()
        got = answer(made)
        elapsed = time.monotonic() - started
        expect(got == ("not-running", TEXT_ALL_BROKEN), "got", got)
        expect(LAUNCHER_LIMIT_SECONDS - 0.05 <= elapsed < DEFAULT_LIMIT_SECONDS - 0.05,
               "took {:.2f} seconds, wanted at least 1 and under 2".format(elapsed))
        pid = made.launcher_pid()
        expect(pid is not None and not alive(pid), "the hung launcher was left running:", pid)


@test("LauncherProbe: no argument still waits 2 seconds and says so; an argument sets the limit and the text names it")
def _():
    with tree() as made:
        made.launcher(HANG)
        module = load_probe_module(made)
        started = time.monotonic()
        short = module.LauncherProbe(made.hooks, 1)()
        short_elapsed = time.monotonic() - started
        expect(short is not None and not short.blocking, short)
        expect("did not finish within 1 seconds" in short.reason, short.reason)
        expect(short_elapsed < DEFAULT_LIMIT_SECONDS - 0.05, "a limit of 1 took", short_elapsed)
        started = time.monotonic()
        default = module.LauncherProbe(made.hooks)()
        default_elapsed = time.monotonic() - started
        expect("did not finish within 2 seconds" in default.reason, default.reason)
        expect(default_elapsed >= DEFAULT_LIMIT_SECONDS - 0.05, "the default limit took only", default_elapsed)


@test("LauncherProbe: a limit of 3 names 3, and a launcher that answers in time is unaffected by the limit")
def _():
    with tree() as made:
        module = load_probe_module(made)
        expect(module.LauncherProbe(made.hooks, 1)() is None, "a healthy launcher should answer None")
        made.launcher(EXIT_2)
        blocked = module.LauncherProbe(made.hooks, 1)()
        expect(blocked.blocking and "exited 2" in blocked.reason, blocked)
        made.launcher(HANG)
        started = time.monotonic()
        three = module.LauncherProbe(made.hooks, 3)()
        expect("did not finish within 3 seconds" in three.reason, three.reason)
        expect(time.monotonic() - started >= 2.9, "a limit of 3 did not wait 3 seconds")


# ================================================================== signals

@test("a SIGTERM, SIGINT or SIGHUP while the launcher hangs does not stop the helper: it answers normally")
def _():
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        with tree() as made:
            made.launcher(HANG)
            proc = spawn(made)
            wait_for_launcher(made)
            os.kill(proc.pid, sig)
            out, err = proc.communicate(timeout=15)
            result = check_form(Result(proc.returncode, out.decode(), err.decode()))
            expect(result.state == "not-running" and result.text == TEXT_ALL_BROKEN,
                   sig.name, "got", (result.state, result.text))


@test("a cancelled redraw: an ordinary hung launcher dies from the SIGTERM itself, long before the 1-second limit")
def _():
    # Told apart from SIG_IGN: a helper that ignored SIGTERM would hand that to the launcher, which would then
    # survive the signal and be stopped only by the helper's own time limit, a full second later.
    with tree() as made:
        made.launcher(HANG)
        proc = spawn(made)
        pid = wait_for_launcher(made)
        sent = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        os.kill(pid, signal.SIGTERM)
        proc.communicate(timeout=15)
        elapsed = time.monotonic() - sent
        expect(elapsed < 0.7, "the helper needed {:.2f} seconds after the SIGTERM; the launcher did not die from it".format(elapsed))
        expect(not alive(pid), "the launcher is still running")


@test("the launcher does not start with SIGTERM, SIGINT or SIGHUP ignored")
def _():
    with tree() as made:
        made.launcher(REPORT_DISPOSITIONS)
        expect_answer(made, ("running", ""), "the self-check stub should read as healthy")
        with open(os.path.join(made.hooks, "dispositions.txt")) as handle:
            seen = handle.read().strip()
        expect(seen == "SIGTERM=not-ignored SIGINT=not-ignored SIGHUP=not-ignored", "the launcher started with", seen)


@test("a launcher that ignores SIGTERM is stopped by the helper's own limit, and nothing is left running")
def _():
    with tree() as made:
        made.launcher(HANG_IGNORING_TERM)
        proc = spawn(made)
        pid = wait_for_launcher(made)
        time.sleep(0.1)
        os.kill(proc.pid, signal.SIGTERM)
        os.kill(pid, signal.SIGTERM)
        out, err = proc.communicate(timeout=15)
        result = check_form(Result(proc.returncode, out.decode(), err.decode()))
        expect(result.text == TEXT_ALL_BROKEN, "got", result.text)
        expect(not alive(pid), "the launcher that ignores SIGTERM is still running")
        stray = subprocess.run(["ps", "-A", "-o", "pgid=,command="], capture_output=True, text=True).stdout
        expect(not any(line.split(None, 1)[0] == str(pid) for line in stray.splitlines() if line.strip()),
               "something is left in the launcher's process group")


# ------------------------------------------------------------------ run

def main():
    for name, fn in TESTS:
        run_one(name, fn)
    for pid in _CLEANUP_PIDS:
        kill_group(pid)
    print("\nswitch_status: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and HELPER_PATH == DEFAULT_HELPER:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF], cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
