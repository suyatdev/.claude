#!/usr/bin/env python3
"""Unit tests for skip_log.py: how the dashboard reads the record of skipped hooks and clears out old record files.
Run: /usr/bin/python3 -I hooks/lib/skip_log.test.py        (and again with Homebrew python3)

Spec: docs/features/hook-switch-visibility.md, "Contract 2 -- reading it on the dashboard". Contract 1 defines the
file these tests build by hand: <hooks dir>/state/skips/<N>.log, N = epoch seconds // 2592000, one line per skip,
six tab-separated fields (time, hook, note, event, session, call). The tests never use the launcher's code.

What it pins: the returned shape and types; the "Which dates count" table to the second (the clock is always
passed in, never read); damaged lines; the files that are read; every refusal to read (links, pipes, folders,
no permission, no rules file) and that none of them hangs; a line still being written; 300,000 lines read in
under a second; delete_old's file-name and period rules and each way it can fail.

SKIP_LOG_UNDER_TEST=<path> loads a different module (to falsify the suite against a stub); a run against an
override never writes a test marker.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Deliberately dependency-free (no pytest), like its siblings.
"""

import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
DEFAULT_MODULE = os.path.join(_HERE, "skip_log.py")
MODULE_PATH = os.environ.get("SKIP_LOG_UNDER_TEST") or DEFAULT_MODULE

PERIOD = 2592000
DAYS = 30
FAKE_NOW = 1765000000
THIS_PERIOD = FAKE_NOW // PERIOD
AHEAD = 60
MANY_LINES = 300000
READ_SECONDS = 1.0
HANG_SECONDS = 3.0
LONG_ZEROS = 240  # the longest run of zeros a file name can hold, with ".log"
RULES = b"# fixture\ndoc-guard keep\ngit-guard timer\nbroken-rule maybe\n"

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
    """Run fn() and check it returned True (or an (ok, detail) pair); an exception is a red check, never a crash."""
    try:
        result = fn()
    except Exception as exc:  # a crashing case is red, never a silent skip
        check(name, False, "raised {!r}".format(exc))
        return
    if isinstance(result, tuple):
        check(name, result[0], result[1])
    else:
        check(name, bool(result), "returned {!r}".format(result))


def load_module():
    spec = importlib.util.spec_from_file_location("skip_log_under_test", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ fixtures

class Fixtures:
    def __init__(self, root):
        self.root = root
        self._n = 0

    def hooks_dir(self, rules=RULES):
        """A fresh hooks folder with a rules file (None = no rules file) and no state folder."""
        self._n += 1
        path = os.path.join(self.root, "h{}".format(self._n))
        os.makedirs(path)
        if rules is not None:
            with open(os.path.join(path, "switch-rules.conf"), "wb") as handle:
                handle.write(rules)
        return path

    @staticmethod
    def skips(hooks):
        return os.path.join(hooks, "state", "skips")

    def log_path(self, hooks, number):
        return os.path.join(self.skips(hooks), "{}.log".format(number))

    def make_skips(self, hooks):
        os.makedirs(self.skips(hooks), exist_ok=True)
        return self.skips(hooks)

    def put_raw(self, hooks, number, data):
        """Replace file <number>.log with exactly these bytes."""
        self.make_skips(hooks)
        with open(self.log_path(hooks, number), "wb") as handle:
            handle.write(data)

    def add(self, hooks, lines, number=None, when=None):
        """Append whole lines (a str each, or bytes) to the file for their period; `number` forces the file."""
        for line in lines:
            raw = line if isinstance(line, bytes) else line.encode("utf-8")
            target = number if number is not None else (when if when is not None else THIS_PERIOD)
            self.make_skips(hooks)
            with open(self.log_path(hooks, target), "ab") as handle:
                handle.write(raw + b"\n")

    def scratch(self):
        self._n += 1
        path = os.path.join(self.root, "s{}".format(self._n))
        os.makedirs(path)
        return path


def line(when, hook="doc-guard", note="own", event="PreToolUse", session="sess-1", call="toolu_01"):
    return "\t".join((str(when), hook, note, event, session, call))


def file_for(when):
    return when // PERIOD


# ------------------------------------------------------------------ count_skips

def test_surface(sl, fx):
    guarded("surface: count_skips, delete_old and the error class are there",
            lambda: callable(getattr(sl, "count_skips", None)) and callable(getattr(sl, "delete_old", None))
            and isinstance(getattr(sl, "SkipLogUnreadable", None), type)
            and issubclass(sl.SkipLogUnreadable, Exception))
    guarded("surface: the window is 30 days", lambda: getattr(sl, "DAYS", None) == DAYS)


def test_shape(sl, fx):
    h = fx.hooks_dir()
    guarded("no skips folder yet: ready and empty, with exactly these keys",
            lambda: sl.count_skips(h, FAKE_NOW) == {"days": 30, "by_id": {}, "unreadable": 0})
    fx.make_skips(h)
    guarded("an empty skips folder: the same empty answer",
            lambda: sl.count_skips(h, FAKE_NOW) == {"days": 30, "by_id": {}, "unreadable": 0})
    fx.put_raw(h, THIS_PERIOD, b"")
    guarded("an empty log file: the same empty answer",
            lambda: sl.count_skips(h, FAKE_NOW) == {"days": 30, "by_id": {}, "unreadable": 0})

    h = fx.hooks_dir()
    times = [FAKE_NOW - 1000 - i for i in range(14)]
    fx.add(h, [line(t) for t in times])
    fx.add(h, [line(t) for t in (FAKE_NOW - 31 * 86400, FAKE_NOW - 40 * 86400, FAKE_NOW - 59 * 86400)],
           number=THIS_PERIOD - 1)
    got = sl.count_skips(h, FAKE_NOW)
    guarded("14 lines in the last 30 days and 3 older: doc-guard has count 14, last the newest, nothing else",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 14, "last": FAKE_NOW - 1000}},
                             "unreadable": 0}, got))
    guarded("every number is a plain whole int (not a float, not a bool)",
            lambda: all(type(v) is int for v in (got["days"], got["unreadable"], got["by_id"]["doc-guard"]["count"],
                                                 got["by_id"]["doc-guard"]["last"])))
    guarded("a hook with no recorded skip has no entry at all, not a zero", lambda: "git-guard" not in got["by_id"])

    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 500), line(FAKE_NOW - 100, "git-guard"), line(FAKE_NOW - 900),
               line(FAKE_NOW - 50, "git-guard", note="all")])
    got = sl.count_skips(h, FAKE_NOW)
    guarded("two hooks are counted apart; last is each hook's newest line, whatever the file order",
            lambda: (got["by_id"] == {"doc-guard": {"count": 2, "last": FAKE_NOW - 500},
                                      "git-guard": {"count": 2, "last": FAKE_NOW - 50}}, got))


def test_dates(sl, fx):
    rows = (("30 days ago", -DAYS * 86400, 1, 0),
            ("30 days and 1 second ago", -DAYS * 86400 - 1, 0, 0),
            ("29 days 23:59:59 ago", -DAYS * 86400 + 1, 1, 0),
            ("now", 0, 1, 0),
            ("59 seconds from now", 59, 1, 0),
            ("60 seconds from now", 60, 1, 0),
            ("61 seconds from now", 61, 0, 1),
            ("a day from now", 86400, 0, 1))
    for label, delta, want_count, want_unreadable in rows:
        h = fx.hooks_dir()
        when = FAKE_NOW + delta
        fx.add(h, [line(when)], number=file_for(when))
        # FAKE_NOW is mid-period, so every row lands in this period's file or the last one: both are read.

        def run(h=h, want_count=want_count, want_unreadable=want_unreadable):
            got = sl.count_skips(h, FAKE_NOW)
            count = got["by_id"].get("doc-guard", {"count": 0})["count"]
            ok = count == want_count and got["unreadable"] == want_unreadable and (
                want_count == 0 or got["by_id"]["doc-guard"]["last"] is not None)
            return ok, got
        guarded("dates: a line {} -> count {} unreadable {}".format(label, want_count, want_unreadable), run)

    h = fx.hooks_dir()
    edge = file_for(FAKE_NOW - DAYS * 86400)
    fx.add(h, [line(FAKE_NOW - DAYS * 86400)], number=edge)
    guarded("dates: the boundary moves with `now`, so the same line is old a second later",
            lambda: (sl.count_skips(h, FAKE_NOW)["by_id"].get("doc-guard", {}).get("count") == 1
                     and "doc-guard" not in sl.count_skips(h, FAKE_NOW + 1)["by_id"]))

    # A different `now`, close to the end of a period, so the 60 seconds ahead fall in the next period.
    near = (THIS_PERIOD + 1) * PERIOD - 10
    h = fx.hooks_dir()
    fx.add(h, [line(near - 5), line(near + 60)], number=THIS_PERIOD)
    got = sl.count_skips(h, near)
    guarded("dates: 10 seconds before a period ends, lines up to 60 seconds ahead still count",
            lambda: (got["by_id"].get("doc-guard", {}).get("count") == 2 and got["unreadable"] == 0, got))


def test_damaged_lines(sl, fx):
    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 10), "\t".join((str(FAKE_NOW - 20), "doc-guard", "own", "PreToolUse"))])
    got = sl.count_skips(h, FAKE_NOW)
    guarded("a line with four fields: unreadable 1, no hook's count changes",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 1, "last": FAKE_NOW - 10}},
                             "unreadable": 1}, got))

    bad = {
        "five fields": "\t".join((str(FAKE_NOW - 5), "doc-guard", "own", "PreToolUse", "s")),
        "seven fields": line(FAKE_NOW - 5) + "\textra",
        "no tabs at all": "doc-guard own PreToolUse s c",
        "an empty line": "",
        "a time that is not digits": line("abc"),
        "an empty time": line(""),
        "a time with a sign": line("+" + str(FAKE_NOW - 5)),
        "a negative time": line("-5"),
        "a time with a decimal point": line(str(FAKE_NOW - 5) + ".5"),
        "a time with a space": line(" " + str(FAKE_NOW - 5)),
        "a time in full-width digits": line("\uff11\uff12\uff13"),
        "a time of 12 digits": line("9" * 12),
        "a hook that is not in the rules": line(FAKE_NOW - 5, "ghost-guard"),
        "a hook with an empty ID": line(FAKE_NOW - 5, ""),
        "a hook with a capital letter": line(FAKE_NOW - 5, "Doc-Guard"),
        "a hook whose rule in the file is invalid": line(FAKE_NOW - 5, "broken-rule"),
        "a hook ID with a trailing carriage return": line(FAKE_NOW - 5, "doc-guard\r"),
    }
    for label, text in bad.items():
        h = fx.hooks_dir()
        fx.add(h, [text])

        def run(h=h):
            got = sl.count_skips(h, FAKE_NOW)
            return got == {"days": 30, "by_id": {}, "unreadable": 1}, got
        guarded("damaged: {} -> unreadable 1, counted nowhere".format(label), run)

    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 5, note="-", event="-", session="-", call="-")])
    fx.add(h, [line(FAKE_NOW - 6, event="-", session="-", call="-")])
    got = sl.count_skips(h, FAKE_NOW)
    guarded("a line with - in its last three fields counts like any other",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 2, "last": FAKE_NOW - 5}}, "unreadable": 0}, got))

    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 5, "\xe9-guard")])
    fx.put_raw(h, THIS_PERIOD, (line(FAKE_NOW - 5).encode() + b"\n") + b"\xff\xfe\t\t\t\t\n")
    got = sl.count_skips(h, FAKE_NOW)
    guarded("bytes that are not UTF-8 are one unreadable line, not a crash",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 1, "last": FAKE_NOW - 5}}, "unreadable": 1}, got))

    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - DAYS * 86400 - 5), line(FAKE_NOW - DAYS * 86400 - 5, "ghost-guard")], number=THIS_PERIOD - 1)
    got = sl.count_skips(h, FAKE_NOW)
    guarded("an older line is left out whatever hook it names, so it is not unreadable either",
            lambda: (got == {"days": 30, "by_id": {}, "unreadable": 0}, got))


def test_which_files(sl, fx):
    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 1)], number=THIS_PERIOD)
    fx.add(h, [line(FAKE_NOW - 2)], number=THIS_PERIOD - 1)
    fx.add(h, [line(FAKE_NOW - 3)], number=THIS_PERIOD - 2)
    fx.add(h, [line(FAKE_NOW - 4)], number=THIS_PERIOD + 1)
    fx.add(h, [line(FAKE_NOW - 5)], number="notes")
    fx.add(h, [line(FAKE_NOW - 6)], number="{}x".format(THIS_PERIOD))
    got = sl.count_skips(h, FAKE_NOW)
    guarded("only this period's file and the last one are read",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 2, "last": FAKE_NOW - 1}}, "unreadable": 0}, got))

    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 2)], number=THIS_PERIOD - 1)
    fx.add(h, [line(FAKE_NOW - 1)], number=THIS_PERIOD)
    guarded("lines from both files add up", lambda: sl.count_skips(h, FAKE_NOW)["by_id"]["doc-guard"]["count"] == 2)


def test_does_not_write(sl, fx):
    h = fx.hooks_dir()
    fx.add(h, [line(FAKE_NOW - 1), "junk"])
    before = snapshot(h)
    sl.count_skips(h, FAKE_NOW)
    guarded("count_skips changes nothing on disk", lambda: (snapshot(h) == before, "tree changed"))
    h = fx.hooks_dir()
    sl.count_skips(h, FAKE_NOW)
    guarded("count_skips does not create the skips folder", lambda: not os.path.exists(fx.skips(h)))


def snapshot(path):
    out = {}
    for folder, dirs, files in os.walk(path):
        for name in dirs + files:
            full = os.path.join(folder, name)
            info = os.lstat(full)
            digest = None
            if stat.S_ISREG(info.st_mode):
                with open(full, "rb") as handle:
                    digest = handle.read()
            out[os.path.relpath(full, path)] = (info.st_mode, info.st_mtime_ns, digest)
    return out


# ------------------------------------------------------------------ the record cannot be read

def raises_unreadable(sl, hooks, within=HANG_SECONDS):
    """(True, '') when count_skips raised SkipLogUnreadable within `within` seconds; else (False, what happened)."""
    box = {}

    def work():
        try:
            box["value"] = sl.count_skips(hooks, FAKE_NOW)
        except BaseException as exc:  # noqa: BLE001 -- reported, never swallowed
            box["error"] = exc
    thread = threading.Thread(target=work, daemon=True)
    started = time.time()
    thread.start()
    thread.join(within)
    if thread.is_alive():
        return False, "still waiting after {} s (a hang)".format(within)
    if "error" in box:
        if isinstance(box["error"], sl.SkipLogUnreadable):
            return True, ""
        return False, "raised {!r}, not SkipLogUnreadable".format(box["error"])
    return False, "returned {!r} instead of raising ({:.2f} s)".format(box["value"], time.time() - started)


def release_fifo(path):
    """Open the other end so a reader blocked on the pipe can leave."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.close(fd)
    except OSError:
        pass


def test_cannot_read(sl, fx):
    good = line(FAKE_NOW - 10)
    for label, number in (("this period's file", THIS_PERIOD), ("the last period's file", THIS_PERIOD - 1)):
        h = fx.hooks_dir()
        fx.add(h, [good], number=THIS_PERIOD)
        fx.add(h, [good], number=THIS_PERIOD - 1)
        path = fx.log_path(h, number)
        elsewhere = fx.scratch()
        target = os.path.join(elsewhere, "real.log")
        with open(target, "wb") as handle:
            handle.write((good + "\n").encode())
        os.unlink(path)
        os.symlink(target, path)
        guarded("refuses: {} is a link to a good log".format(label), lambda h=h: raises_unreadable(sl, h))

        h = fx.hooks_dir()
        fx.add(h, [good], number=THIS_PERIOD)
        fx.add(h, [good], number=THIS_PERIOD - 1)
        path = fx.log_path(h, number)
        os.unlink(path)
        os.symlink(os.path.join(elsewhere, "nowhere"), path)
        guarded("refuses: {} is a link to nothing".format(label), lambda h=h: raises_unreadable(sl, h))

        h = fx.hooks_dir()
        fx.add(h, [good], number=THIS_PERIOD)
        fx.add(h, [good], number=THIS_PERIOD - 1)
        path = fx.log_path(h, number)
        os.unlink(path)
        os.mkfifo(path)
        guarded("refuses without waiting: {} is a named pipe".format(label), lambda h=h: raises_unreadable(sl, h))
        release_fifo(path)

        h = fx.hooks_dir()
        fx.add(h, [good], number=THIS_PERIOD)
        fx.add(h, [good], number=THIS_PERIOD - 1)
        path = fx.log_path(h, number)
        os.unlink(path)
        os.mkdir(path)
        guarded("refuses: {} is a folder".format(label), lambda h=h: raises_unreadable(sl, h))

        if os.geteuid() != 0:
            h = fx.hooks_dir()
            fx.add(h, [good], number=THIS_PERIOD)
            fx.add(h, [good], number=THIS_PERIOD - 1)
            os.chmod(fx.log_path(h, number), 0o000)
            guarded("refuses: {} has no read permission".format(label), lambda h=h: raises_unreadable(sl, h))

    h = fx.hooks_dir()
    fx.add(h, [good])
    elsewhere = fx.scratch()
    os.makedirs(os.path.join(elsewhere, "real"))
    with open(os.path.join(elsewhere, "real", "{}.log".format(THIS_PERIOD)), "wb") as handle:
        handle.write((good + "\n").encode())
    shutil.rmtree(fx.skips(h))
    os.symlink(os.path.join(elsewhere, "real"), fx.skips(h))
    guarded("refuses: skips is a link to a folder with a good log", lambda: raises_unreadable(sl, h))

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    with open(fx.skips(h), "wb") as handle:
        handle.write((good + "\n").encode())
    guarded("refuses: skips is a plain file", lambda: raises_unreadable(sl, h))

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    os.mkfifo(fx.skips(h))
    guarded("refuses without waiting: skips is a named pipe", lambda: raises_unreadable(sl, h))
    release_fifo(fx.skips(h))

    if os.geteuid() != 0:
        h = fx.hooks_dir()
        fx.add(h, [good])
        os.chmod(fx.skips(h), 0o300)
        guarded("refuses: skips cannot be opened for reading", lambda: raises_unreadable(sl, h))

    h = fx.hooks_dir(rules=None)
    fx.add(h, [good])
    guarded("refuses: there is no rules file", lambda: raises_unreadable(sl, h))
    h = fx.hooks_dir(rules=None)
    os.mkdir(os.path.join(h, "switch-rules.conf"))
    fx.add(h, [good])
    guarded("refuses: the rules file is a folder", lambda: raises_unreadable(sl, h))
    guarded("refuses: there is no hooks folder at all",
            lambda: raises_unreadable(sl, os.path.join(fx.root, "no", "such", "folder")))

    h = fx.hooks_dir()
    fx.add(h, [good])
    os.mkfifo(fx.log_path(h, THIS_PERIOD - 1))
    try:
        got = raises_unreadable(sl, h)
    finally:
        release_fifo(fx.log_path(h, THIS_PERIOD - 1))
    guarded("a good log beside a bad one still gives no total", lambda: got)

    h = fx.hooks_dir()
    fx.add(h, [good], number=THIS_PERIOD - 2)
    os.mkfifo(fx.log_path(h, THIS_PERIOD - 2) + ".x")
    guarded("a file that is not read is never opened: an old or oddly named pipe changes nothing",
            lambda: (sl.count_skips(h, FAKE_NOW) == {"days": 30, "by_id": {}, "unreadable": 0}, "answered otherwise"))
    release_fifo(fx.log_path(h, THIS_PERIOD - 2) + ".x")


# ------------------------------------------------------------------ a line still being written

def test_unfinished_line(sl, fx):
    whole = line(FAKE_NOW - 10)
    h = fx.hooks_dir()
    fx.put_raw(h, THIS_PERIOD, (whole + "\n" + whole + "\n" + line(FAKE_NOW - 5)[:30]).encode())
    got = sl.count_skips(h, FAKE_NOW)
    guarded("an unfinished last line does not crash the read and is not counted, even as unreadable",
            lambda: (got == {"days": 30, "by_id": {"doc-guard": {"count": 2, "last": FAKE_NOW - 10}}, "unreadable": 0}, got))

    h = fx.hooks_dir()
    fx.put_raw(h, THIS_PERIOD, (whole + "\n" + line(FAKE_NOW - 5)).encode())
    got = sl.count_skips(h, FAKE_NOW)
    guarded("a last line with all six fields but no newline yet is not counted either",
            lambda: (got["by_id"]["doc-guard"]["count"] == 1 and got["unreadable"] == 0, got))
    with open(fx.log_path(h, THIS_PERIOD), "ab") as handle:
        handle.write(b"\n")
    guarded("the same line is counted as soon as its newline arrives",
            lambda: sl.count_skips(h, FAKE_NOW)["by_id"]["doc-guard"] == {"count": 2, "last": FAKE_NOW - 5})

    h = fx.hooks_dir()
    fx.put_raw(h, THIS_PERIOD, b"\xff\xfe\x00")
    guarded("a file that is one unfinished line of rubbish is empty, not a crash",
            lambda: sl.count_skips(h, FAKE_NOW) == {"days": 30, "by_id": {}, "unreadable": 0})

    h = fx.hooks_dir()
    fx.make_skips(h)
    path = fx.log_path(h, THIS_PERIOD)
    lines_to_write = 4000
    stop = threading.Event()

    def appender():
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            for i in range(lines_to_write):
                os.write(fd, (line(FAKE_NOW - 100 + (i % 50)) + "\n").encode())
        finally:
            os.close(fd)
            stop.set()
    thread = threading.Thread(target=appender, daemon=True)
    thread.start()
    seen = []
    errors = []
    while not stop.is_set():
        try:
            got = sl.count_skips(h, FAKE_NOW)
            seen.append((got["by_id"].get("doc-guard", {"count": 0})["count"], got["unreadable"]))
        except Exception as exc:  # noqa: BLE001 -- reported below
            errors.append(repr(exc))
    thread.join(10)
    final = sl.count_skips(h, FAKE_NOW)
    guarded("reading while another process appends whole lines: no error, never counts down, nothing unreadable",
            lambda: (not errors and all(b <= c for (b, _u), (c, _v) in zip(seen, seen[1:])) and all(u == 0 for _c, u in seen)
                     and len(seen) > 0, "errors {} reads {}".format(errors[:2], len(seen))))
    guarded("after the appender stops every line is counted",
            lambda: (final["by_id"]["doc-guard"]["count"] == lines_to_write and final["unreadable"] == 0, final))


# ------------------------------------------------------------------ speed

def test_speed(sl, fx):
    h = fx.hooks_dir()
    lines = []
    for i in range(MANY_LINES):
        lines.append("{}\t{}\town\tPreToolUse\tsession-{}\ttoolu_{}\n".format(
            FAKE_NOW - 1 - (i % 100000), "doc-guard" if i % 3 else "git-guard", i % 40, i))
    fx.put_raw(h, THIS_PERIOD, "".join(lines).encode())
    best = None
    got = None
    for _ in range(3):
        started = time.time()
        got = sl.count_skips(h, FAKE_NOW)
        elapsed = time.time() - started
        best = elapsed if best is None else min(best, elapsed)
    print("     (300,000 lines read in {:.2f} s, best of 3)".format(best))
    guarded("300,000 lines are read in under {} second".format(READ_SECONDS),
            lambda: (best < READ_SECONDS, "best of 3 took {:.2f} s".format(best)))
    guarded("and the 300,000 lines are all counted",
            lambda: (got["unreadable"] == 0 and sum(v["count"] for v in got["by_id"].values()) == MANY_LINES, got["unreadable"]))


# ------------------------------------------------------------------ delete_old

OLD = THIS_PERIOD - 2


def tree_with_files(fx, names):
    h = fx.hooks_dir()
    for name in names:
        fx.put_raw(h, name, b"x\n")
    return h


def listing(h):
    try:
        return sorted(os.listdir(fx_skips(h)))
    except OSError:
        return None


def fx_skips(h):
    return os.path.join(h, "state", "skips")


def test_delete_old(sl, fx):
    h = tree_with_files(fx, [THIS_PERIOD, THIS_PERIOD - 1, OLD, OLD - 5, "notes"])
    result = sl.delete_old(h, FAKE_NOW)
    want = sorted(["{}.log".format(THIS_PERIOD), "{}.log".format(THIS_PERIOD - 1), "notes.log"])
    guarded("delete_old: this period's file, the last one and notes.log stay; the older numbered files go",
            lambda: (listing(h) == want, listing(h)))
    guarded("delete_old: reports success", lambda: result is True)

    h = tree_with_files(fx, [THIS_PERIOD - 1, THIS_PERIOD + 1, THIS_PERIOD + 400])
    sl.delete_old(h, FAKE_NOW)
    guarded("delete_old: the previous period is the line (kept), and a later number is never deleted",
            lambda: (len(listing(h)) == 3, listing(h)))

    h = tree_with_files(fx, [OLD])
    sl.delete_old(h, FAKE_NOW)
    guarded("delete_old: one period below the previous one is deleted", lambda: listing(h) == [])
    guarded("delete_old: the folder itself is left", lambda: os.path.isdir(fx_skips(h)))

    h = fx.hooks_dir()
    fx.make_skips(h)
    names = ["007.log", "0.log", "{}.log".format(OLD), "\u0663.log", ".log", "{}.log.bak".format(OLD), "{}.LOG".format(OLD - 1),
             " {}.log".format(OLD), "{}.log ".format(OLD), "-{}.log".format(OLD), "1e3.log", "x{}.log".format(OLD),
             "{}.log".format("9" * 40), "{}.log".format("0" * LONG_ZEROS)]
    for name in names:
        with open(os.path.join(fx_skips(h), name), "wb") as handle:
            handle.write(b"x\n")
    sl.delete_old(h, FAKE_NOW)
    gone = sorted(set(names) - set(os.listdir(fx_skips(h))))
    guarded("delete_old: only ASCII digits plus .log are deleted; leading zeros are still a lower number",
            lambda: (gone == sorted(["007.log", "0.log", "{}.log".format(OLD), "{}.log".format("0" * LONG_ZEROS)]), gone))

    h = fx.hooks_dir()
    fx.make_skips(h)
    outside = fx.scratch()
    target = os.path.join(outside, "precious")
    with open(target, "wb") as handle:
        handle.write(b"precious\n")
    os.symlink(target, os.path.join(fx_skips(h), "{}.log".format(OLD)))
    os.mkdir(os.path.join(fx_skips(h), "{}.log".format(OLD - 1)))
    os.mkfifo(os.path.join(fx_skips(h), "{}.log".format(OLD - 2)))
    sl.delete_old(h, FAKE_NOW)
    guarded("delete_old: a link, a folder and a pipe with an old number are left alone, and so is where the link points",
            lambda: (listing(h) == sorted("{}.log".format(OLD - n) for n in range(3)) and os.path.exists(target),
                     listing(h)))
    guarded("delete_old: leaving those alone is not a failure", lambda: sl.delete_old(h, FAKE_NOW) is True)

    h = fx.hooks_dir()
    guarded("delete_old: no skips folder yet is fine, and creates nothing",
            lambda: sl.delete_old(h, FAKE_NOW) is True and not os.path.exists(os.path.join(h, "state")))

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    guarded("delete_old: a state folder with no skips in it is fine", lambda: sl.delete_old(h, FAKE_NOW) is True)

    h = fx.hooks_dir(rules=None)
    fx.put_raw(h, OLD, b"x\n")
    guarded("delete_old: needs no rules file", lambda: sl.delete_old(h, FAKE_NOW) is True and listing(h) == [])

    h = tree_with_files(fx, [OLD])
    sl.delete_old(h, FAKE_NOW + 3 * PERIOD)
    guarded("delete_old: the line moves with `now`", lambda: listing(h) == [])
    h = tree_with_files(fx, [THIS_PERIOD])
    sl.delete_old(h, FAKE_NOW + 2 * PERIOD)
    guarded("delete_old: so a file kept now is old two periods on", lambda: listing(h) == [])


def test_delete_old_fails(sl, fx):
    outside = fx.scratch()
    keep = os.path.join(outside, "{}.log".format(OLD))
    with open(keep, "wb") as handle:
        handle.write(b"x\n")
    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    os.symlink(outside, fx_skips(h))
    guarded("delete_old: skips is a link -> failed, and nothing under the link is deleted",
            lambda: sl.delete_old(h, FAKE_NOW) is False and os.path.exists(keep))

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    with open(fx_skips(h), "wb") as handle:
        handle.write(b"x\n")
    guarded("delete_old: skips is a file -> failed", lambda: sl.delete_old(h, FAKE_NOW) is False)

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    os.mkfifo(fx_skips(h))
    guarded("delete_old: skips is a named pipe -> failed, without waiting",
            lambda: run_within(lambda: sl.delete_old(h, FAKE_NOW) is False, HANG_SECONDS))
    release_fifo(fx_skips(h))

    h = fx.hooks_dir()
    os.makedirs(os.path.join(h, "state"))
    os.symlink(os.path.join(outside, "gone"), fx_skips(h))
    guarded("delete_old: skips is a link to nothing -> failed", lambda: sl.delete_old(h, FAKE_NOW) is False)

    if os.geteuid() != 0:
        h = tree_with_files(fx, [OLD])
        os.chmod(fx_skips(h), 0o300)
        res = sl.delete_old(h, FAKE_NOW)
        os.chmod(fx_skips(h), 0o700)
        guarded("delete_old: a folder that cannot be listed -> failed, file still there",
                lambda: (res is False and listing(h) == ["{}.log".format(OLD)], res))

        h = tree_with_files(fx, [OLD, THIS_PERIOD])
        os.chmod(fx_skips(h), 0o500)
        res = sl.delete_old(h, FAKE_NOW)
        os.chmod(fx_skips(h), 0o700)
        guarded("delete_old: a folder that does not allow deleting -> failed, files still there",
                lambda: (res is False and len(listing(h)) == 2, res))

    h = tree_with_files(fx, [OLD, OLD - 1, OLD - 2, THIS_PERIOD])
    stuck = os.path.join(fx_skips(h), "{}.log".format(OLD - 1))
    locked = subprocess.run(["/usr/bin/chflags", "uchg", stuck], capture_output=True).returncode == 0
    if locked:
        try:
            res = sl.delete_old(h, FAKE_NOW)
        finally:
            subprocess.run(["/usr/bin/chflags", "nouchg", stuck], capture_output=True)
        guarded("delete_old: one file that cannot be deleted -> failed, but the others still are deleted",
                lambda: (res is False and listing(h) == sorted(["{}.log".format(OLD - 1), "{}.log".format(THIS_PERIOD)]),
                         (res, listing(h))))
    else:
        print("skip -- one undeletable file among deletable ones: chflags is not available")

    h = tree_with_files(fx, [OLD, OLD - 1])
    real_unlink = os.unlink
    calls = []

    def vanishing_unlink(path, *args, **kwargs):
        calls.append(path)
        real_unlink(path, *args, **kwargs)  # the file is gone before the call the module makes
        return real_unlink(path, *args, **kwargs)
    os.unlink = vanishing_unlink
    try:
        res = sl.delete_old(h, FAKE_NOW)
    finally:
        os.unlink = real_unlink
    guarded("delete_old: a file that is already gone when it is deleted is not a problem",
            lambda: (res is True and listing(h) == [] and len(calls) == 2, (res, calls)))

    for label, bad in (("None", None), ("a number", 5), ("a folder that does not exist", os.path.join(fx.root, "no", "such"))):
        guarded("delete_old never raises: hooks folder is {}".format(label), lambda bad=bad: no_raise(sl, bad))


def no_raise(sl, hooks):
    try:
        res = sl.delete_old(hooks, FAKE_NOW)
    except BaseException as exc:  # noqa: BLE001 -- the point of the check
        return False, "raised {!r}".format(exc)
    return res in (True, False), res


def run_within(fn, seconds):
    box = {}
    thread = threading.Thread(target=lambda: box.setdefault("v", fn()), daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        return False, "still waiting after {} s".format(seconds)
    return box.get("v") is True, box


SUITES = (test_surface, test_shape, test_dates, test_damaged_lines, test_which_files, test_does_not_write,
          test_cannot_read, test_unfinished_line, test_speed, test_delete_old, test_delete_old_fails)


def make_writable(root):
    for folder, dirs, files in os.walk(root):
        for name in [folder] + [os.path.join(folder, f) for f in files]:
            try:
                if not os.path.islink(name):
                    os.chmod(name, 0o700)
            except OSError:
                pass


def main():
    try:
        sl = load_module()
    except Exception as exc:  # a module that will not load is one clean red check, not a traceback
        check("module under test loads ({})".format(MODULE_PATH), False, repr(exc))
        print("\nskip log unit: {} passed, {} failed".format(passed, failed))
        return 1
    check("module under test loads ({})".format(MODULE_PATH), True)
    root = os.path.realpath(tempfile.mkdtemp(prefix="skip-log-unit-"))
    try:
        fx = Fixtures(root)
        for suite in SUITES:
            try:
                suite(sl, fx)
            except Exception as exc:  # a crashing suite is red, never a silent skip
                check("{} did not crash".format(suite.__name__), False, repr(exc))
    finally:
        make_writable(root)
        shutil.rmtree(root, ignore_errors=True)
    print("\nskip log unit: {} passed, {} failed".format(passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    _rc = main()
    if _rc == 0 and MODULE_PATH == DEFAULT_MODULE:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", MARKER_SELF],
                       cwd=MARKER_ROOT, check=True)
    sys.exit(_rc)
