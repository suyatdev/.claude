#!/usr/bin/env python3
"""Tests for session-board/collect.py, every read the board makes on this Mac: the session list, a session's own file,
a folder's branch and feature card, the worktrees, and the feature cards themselves. (`run` is in collect_run.test.py.)
Run: /usr/bin/python3 -I session-board/collect.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 1 ("A command that still runs", "Times", "A feature card's header" and
"steps", "Pull request"), Contract 2, Contract 4 (limits, `<digits>.json`), the `GET /api/links` row of Contract 6, and
in Tests the points on the word `shell`, steps, and "Bell and reads". Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Part 4D; brief: .claude/tmp/sb/4d.md.

The tests of the plan's table carry its words; the rest say what the table has no row for. `claude`, `gh` and `git` are
fake scripts from `fake_tool` passed in through `Tools`, or the real /usr/bin/git on a `Repo`; the real `claude` and `gh`
are never started. Session files are copies of the recorded ones with other values. TEST_ONLY=<part of a name> runs only
those; such a run never writes a receipt. A missing collect.py turns the whole suite red (ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import builtins
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path; both are appended, never put in front.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import stage  # noqa: E402
import links  # noqa: E402
import collect  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
NOW = 1798211000
DEEP = b"[" * 100000  # nested too deep for json, which then raises a RecursionError, not a ValueError
MIB = 1024 * 1024
SMALL_LIMIT = 0.3
QUICK = 3.0  # a call that has to give up must be back within this
HANG_BOUND = 3.0
GONE = links.Folder(False, None, None, links.Named())
NO_FACTS = links.FileFacts(None, False)
SHELL_ENTRY, SHELL_SINCE = 4, 1798210116
HAS_NO_ROOT = os.geteuid() != 0
RECORDER = ('printf "lock=%s\\tcwd=%s\\targs=" "$GIT_OPTIONAL_LOCKS" "$(pwd -P)" >> "$0.calls"\n'
            'printf "%s\\037" "$@" >> "$0.calls"\nprintf "\\n" >> "$0.calls"\n')


# ------------------------------------------------------------------ builders

@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-collect-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@contextlib.contextmanager
def patched(**values):
    before = {name: getattr(collect, name) for name in values}
    for name, value in values.items():
        setattr(collect, name, value)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(collect, name, value)


@contextlib.contextmanager
def set_env(name, value):
    before = os.getenv(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = before


def bounded(fn, *args):
    """Calls `fn`, and fails the test instead of hanging it when `fn` does not come back."""
    box = []
    worker = threading.Thread(target=lambda: box.append(fn(*args)), daemon=True)
    worker.start()
    worker.join(HANG_BOUND)
    expect(not worker.is_alive(), "the call did not come back within", HANG_BOUND, "seconds")
    return box[0]


def release(pipe):
    """Lets a reader that is stuck on a named pipe go, so a failed test does not leave a hung thread."""
    with contextlib.suppress(OSError):
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))


def put(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as out:
        out.write(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def dumped(data):
    return json.dumps(data, separators=(",", ":")).encode("utf-8")


def card_text(phase="review", branch=None, ticked=0, left=0, title="Example feature"):
    head = ["---"] + (["phase: " + phase] if phase else []) + ["branch: " + (branch or "none"), "---"]
    return "\n".join(head + ["# " + title, ""] + ["- [x] done step"] * ticked + ["- [ ] open step"] * left + [""])


def sized(total, head=None, tail="- [ ] last step"):
    """A card of exactly `total` bytes whose last line is a step."""
    head = head or card_text()
    return head + "x" * (total - len(head.encode("utf-8")) - 1 - len(tail)) + "\n" + tail


def tools(claude="/nonexistent/claude", git="/nonexistent/git"):
    return collect.Tools(claude, "/nonexistent/gh", git)


def real_git():
    return tools(git=kit.GIT)


def entry_of(line):
    return links.Entry(line.get("pid"), line["startedAt"], line["sessionId"], line["cwd"], line["name"],
                       line.get("status"), line.get("waitingFor"), line.get("id"))


def agents():
    return kit.fixture("agents")


def fake_claude(root, answer=b"", rc=0, nap=0):
    path = J(root, "claude")
    put(path + ".out", answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8"))
    body = 'printf "%s\\n" "$@" > "$0.args"\n' + ("sleep {}\n".format(nap) if nap else "") + 'cat "$0.out"\nexit {}'.format(rc)
    return kit.fake_tool(path, body)


def listed(answer, rc=0):
    with scratch() as root:
        return collect.sessions(tools(fake_claude(root, answer, rc)))


def recording_git(root, before=""):
    """A git that notes each call (locks variable, folder, arguments) and then runs the real one; `before` is shell
    that may end the call first."""
    return kit.fake_tool(J(root, "git"), RECORDER + before + 'exec {} "$@"'.format(kit.GIT))


def calls_of(git):
    got = []
    if not os.path.exists(git + ".calls"):
        return got
    with open(git + ".calls", encoding="utf-8") as handle:
        for line in handle.read().splitlines():
            lock, cwd, args = line.split("\t", 2)
            got.append({"lock": lock[5:], "cwd": cwd[4:], "args": args[5:].split("\x1f")[:-1]})
    return got


@contextlib.contextmanager
def watching_opens():
    """Notes every os.open (path, flags), builtins.open and listing of a folder, each as (path, first other argument)."""
    seen = {"os_open": [], "open": [], "listed": []}
    hooks = (("os_open", os, "open"), ("open", builtins, "open"), ("listed", os, "listdir"), ("listed", os, "scandir"))
    real = [getattr(owner, attr) for _kind, owner, attr in hooks]

    def wrap(kind, fn):
        def noted(path=".", *args, **kwargs):
            seen[kind].append((os.fspath(path),) + args[:1])
            return fn(path, *args, **kwargs)
        return noted

    for (kind, owner, attr), fn in zip(hooks, real):
        setattr(owner, attr, wrap(kind, fn))
    try:
        yield seen
    finally:
        for (_kind, owner, attr), fn in zip(hooks, real):
            setattr(owner, attr, fn)


def seed(repo):
    """The main checkout holds two cards that name no branch, pushed: `alpha` (planning) and `gamma` (review)."""
    repo.write(repo.main, "docs/features/alpha.md", card_text("planning", None, left=1))
    repo.write(repo.main, "docs/features/gamma.md", card_text("review"))
    repo.publish()


def session_files(root, pid=4104, source="session-shell", edit=None):
    data = kit.fixture(source)
    if edit:
        edit(data)
    return put(J(root, "{}.json".format(pid)), dumped(data))


# ------------------------------------------------------------------ names, limits, paths

@test("limits: the session list gets 5 seconds and each git call 2")
def _limits():
    expect(collect.SESSIONS_SECONDS == 5 and collect.GIT_SECONDS == 2, collect.SESSIONS_SECONDS, collect.GIT_SECONDS)


@test("tools: the defaults are three full paths")
def _default_tools():
    want = collect.Tools(os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/gh", "/usr/bin/git")
    expect(collect.TOOLS == want, collect.TOOLS)


@test("path: collect adds hooks/lib and hooks/dashboard to sys.path, at the end, and nothing else")
def _sys_path():
    code = ("import importlib.util, json, sys; sys.path.append({!r}); before = list(sys.path); import collect; "
            "print(json.dumps([before, sys.path, importlib.util.find_spec('server').origin]))").format(_HERE)
    proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30)
    expect(proc.returncode == 0, "collect cannot be imported on its own:", proc.stderr[-200:])
    before, after, server = json.loads(proc.stdout)
    want = [os.path.realpath(J(_ROOT, "hooks", name)) for name in ("lib", "dashboard")]
    expect([os.path.realpath(item) for item in after[-2:]] == want, "the last two are not lib, dashboard:", after[-3:])
    expect(after[:-2] == before, "sys.path before them changed:", before, after)
    expect(os.path.realpath(server) == os.path.realpath(J(_HERE, "server.py")), "`server` is not the board's:", server)


@test("sessions_dir: follows the home folder at each call")
def _sessions_dir():
    with kit.home() as first:
        expect(collect.sessions_dir() == J(first, ".claude", "sessions"), collect.sessions_dir())
    with kit.home() as second:
        expect(collect.sessions_dir() == J(second, ".claude", "sessions"), collect.sessions_dir())


# ------------------------------------------------------------------ sessions

@test("sessions: Task 1's recorded list gives one entry per line, without a pid for a job without a process")
def _recorded_list():
    with scratch() as root:
        claude = fake_claude(root, agents())
        got = collect.sessions(tools(claude))
        with open(claude + ".args") as handle:
            expect(handle.read().split("\n")[:-1] == ["agents", "--json"], "the call is `claude agents --json`")
    expect(got == [entry_of(line) for line in agents()], "got", got)
    expect(got[0] == links.Entry(4100, 1796225800743, "0b1f0c9e-1111-4222-8333-444455556660",
                                 "/tmp/home/code/watched-repo", "phone layout", "idle", None, None), got[0])
    expect(got[1].status == "waiting" and got[1].waiting_for == "permission prompt", got[1])
    expect(got[5] == links.Entry(4105, 1796228307850, "0b1f0c9e-1111-4222-8333-444455556665",
                                 "/tmp/home/.worktrees/watched-repo/f", "weekly digest", "idle", None, "x"), got[5])
    expect(got[6] == links.Entry(None, 1787571695707, "0b1f0c9e-1111-4222-8333-444455556666",
                                 "/tmp/home/.worktrees/watched-repo/g", "tag editor", None, None, "x"), got[6])
    expect(all(type(item.started) is int for item in got), "started stays a whole number of milliseconds")


@test("sessions: a line without an ID, a folder, a start or a name is left out")
def _required_fields():
    good = agents()[0]
    texts = (None, "", 5, True, ["x"], {"a": 1})
    numbers = (None, "1796225800743", True, False, 1.5, [])
    for key, values in (("sessionId", texts), ("cwd", texts), ("name", texts), ("startedAt", numbers)):
        for value in ("<missing>",) + values:
            line = dict(agents()[1])
            if value == "<missing>":
                del line[key]
            else:
                line[key] = value
            expect(listed([line, good]) == [entry_of(good)], "{} = {!r}: the bad line is out, the good one stays".format(key, value))
    expect(listed([1, "x", None, [], good]) == [entry_of(good)], "a line that is no object")


@test("sessions: a line with a pid that is no whole number of at least 1 is left out")
def _pid_values():
    good = agents()[0]
    for bad in (0, -1, True, False, "4100", 4100.5, []):
        line = dict(agents()[1], pid=bad)
        expect(listed([line, good]) == [entry_of(good)], "pid {!r}".format(bad))
    one = dict(agents()[1], pid=1)
    expect(listed([one]) == [entry_of(one)], "pid 1 is a pid")
    expect(listed([agents()[6]])[0].pid is None, "no pid is allowed")
    expect(listed([dict(agents()[1], pid=None)]) == [entry_of(dict(agents()[1], pid=None))], "a pid of null is a missing one")


@test("sessions: a status, a waitingFor or an id that is not text is None and the line stays")
def _text_options():
    for key, field in (("status", "status"), ("waitingFor", "waiting_for"), ("id", "job")):
        for bad in (5, True, ["x"], {"a": 1}, 1.5):
            line = dict(agents()[1], **{key: bad})
            got = listed([line])
            expect(got is not None and len(got) == 1, key, bad, "took the line out")
            expect(getattr(got[0], field) is None, key, bad, "was kept:", got[0])
            expect(got[0].session == line["sessionId"] and got[0].name == line["name"], "the rest of the line is as it was")


@test("sessions: not JSON, no list, or a list in which no line fits is a failed read; an empty list is not")
def _failed_reads():
    for answer in (b"", b"not json", b"[1, 2", b"{}", b'{"sessions": []}', b"null", b'"x"', b"7", b"true", DEEP):
        expect(listed(answer) is None, "answer", answer[:40])
    expect(listed([1, "x", None, {}, {"sessionId": "a"}, dict(agents()[0], name="")]) is None, "a list with no line that fits")
    expect(listed([]) == [], "an empty list is an answer")
    expect(listed(b" [ ] \n") == [], "an empty list with blanks")


@test("sessions: a claude that fails, is missing or is too slow is a failed read")
def _claude_fails():
    expect(listed(agents(), rc=1) is None, "a failed exit with a good list")
    expect(collect.sessions(tools("/nonexistent/claude")) is None, "missing")
    with scratch() as root:
        began = time.time()
        with patched(SESSIONS_SECONDS=SMALL_LIMIT):
            expect(collect.sessions(tools(fake_claude(root, agents(), nap=30))) is None, "no answer in time")
        expect(time.time() - began < QUICK, "it gave up after", time.time() - began, "seconds")


@test("sessions: a line whose process is gone stays, because the list is the answer")
def _gone_process():
    proc = subprocess.Popen(["/usr/bin/true"])
    proc.wait()
    line = dict(agents()[0], pid=proc.pid)
    expect(listed([line]) == [entry_of(line)], "a line for a process that ended was dropped")


# ------------------------------------------------------------------ a session's own file

@test("session file: Task 1's recorded file says that a command still runs")
def _recorded_shell():
    with scratch() as root:
        session_files(root)
        got = collect.session_file(root, entry_of(agents()[SHELL_ENTRY]), NOW)
    expect(got == links.FileFacts(SHELL_SINCE, True), got)
    expect(type(got.since) is int, "since is whole seconds")


@test("session file: the recorded idle, busy and waiting files do not say it")
def _recorded_others():
    for source, number, since in (("session-idle", 0, 1796225801), ("session-busy", 3, 1798210441),
                                  ("session-waiting", 1, 1798210493)):
        with scratch() as root:
            entry = entry_of(agents()[number])
            session_files(root, entry.pid, source)
            expect(collect.session_file(root, entry, NOW) == links.FileFacts(since, False), source)


@test("session file: another session ID, no file, not JSON, a list, another word or none")
def _unfitting_files():
    entry = entry_of(agents()[SHELL_ENTRY])
    with scratch() as root:
        def facts(edit=None, raw=None):
            folder = tempfile.mkdtemp(dir=root)
            if raw is None:
                session_files(folder, edit=edit)
            else:
                put(J(folder, "4104.json"), raw)
            return collect.session_file(folder, entry, NOW)

        expect(facts(lambda data: data.update(sessionId="another")) == NO_FACTS, "another session ID")
        expect(facts(lambda data: data.pop("sessionId")) == NO_FACTS, "no session ID")
        expect(facts(lambda data: data.update(sessionId=7)) == NO_FACTS, "a session ID that is no text")
        expect(collect.session_file(tempfile.mkdtemp(dir=root), entry, NOW) == NO_FACTS, "no file")
        for raw in (b"", b"{", b"[]", b"null", b"7", b'"shell"', b'[{"status": "shell"}]', DEEP):
            expect(facts(raw=raw) == NO_FACTS, "content", raw[:40])
        expect(facts(lambda data: data.update(status="tool")) == links.FileFacts(SHELL_SINCE, False), "another word")
        expect(facts(lambda data: data.update(status=5)) == links.FileFacts(SHELL_SINCE, False), "a word that is no text")
        expect(facts(lambda data: data.pop("status")) == links.FileFacts(SHELL_SINCE, False), "no word: the time still counts")


@test("session file: a time before the start or after now is no time")
def _time_range():
    entry = entry_of(agents()[SHELL_ENTRY])
    start = entry.started
    cases = [(start - 1, None), (start, start // 1000), (start + 500, start // 1000), (start + 5000, (start + 5000) // 1000),
             (NOW * 1000, NOW), (NOW * 1000 + 999, NOW), ((NOW + 1) * 1000, None), (NOW * 1000 * 10, None), (0, None), (-5, None)]
    with scratch() as root:
        for value, since in cases:
            session_files(root, edit=lambda data, value=value: data.update(statusUpdatedAt=value))
            expect(collect.session_file(root, entry, NOW) == links.FileFacts(since, True),
                   "statusUpdatedAt", value, "gave", collect.session_file(root, entry, NOW))
        for value in (None, "1798210116710", True, 1.5, [], "<missing>"):
            def edit(data, value=value):
                data.pop("statusUpdatedAt", None) if value == "<missing>" else data.update(statusUpdatedAt=value)

            session_files(root, edit=edit)
            expect(collect.session_file(root, entry, NOW) == links.FileFacts(None, True), "statusUpdatedAt", value)


@test("session file: bytes that are not UTF-8, a named pipe, a folder, no permission or over 1 MiB make it unreadable")
def _unreadable_files():
    entry = entry_of(agents()[SHELL_ENTRY])
    good = dumped(kit.fixture("session-shell"))
    with scratch() as root:
        target = J(root, "4104.json")
        put(target, good.replace(b'"export button"', b'"\xff"'))
        expect(collect.session_file(root, entry, NOW) == NO_FACTS, "bytes that are not UTF-8")
        base = json.loads(good.decode("utf-8"))
        base["pad"] = ""
        room = MIB - len(dumped(base))
        base["pad"] = "x" * room
        put(target, dumped(base))
        expect(os.path.getsize(target) == MIB, "the test file is not 1 MiB")
        expect(collect.session_file(root, entry, NOW) == links.FileFacts(SHELL_SINCE, True), "exactly 1 MiB is read")
        base["pad"] += "x"
        put(target, dumped(base))
        expect(collect.session_file(root, entry, NOW) == NO_FACTS, "one byte more is not read")
        os.unlink(target)
        os.mkfifo(target)
        try:
            expect(bounded(collect.session_file, root, entry, NOW) == NO_FACTS, "a named pipe")
        finally:
            release(target)
        os.unlink(target)
        os.mkdir(target)
        expect(collect.session_file(root, entry, NOW) == NO_FACTS, "a folder")
        os.rmdir(target)
        if HAS_NO_ROOT:
            put(target, good)
            os.chmod(target, 0)
            expect(collect.session_file(root, entry, NOW) == NO_FACTS, "no permission")


@test("session file: no pid gives FileFacts(None, False), and nothing is opened")
def _no_pid():
    entry = entry_of(agents()[6])
    with scratch() as root:
        for bait in ("None", "0", "4104"):
            put(J(root, bait + ".json"), dumped(kit.fixture("session-shell")))
        collect.session_file(root, entry, NOW)
        with watching_opens() as seen:
            got = collect.session_file(root, entry, NOW)
    expect(got == NO_FACTS, got)
    expect(seen["os_open"] == [] and seen["open"] == [] and seen["listed"] == [], "it touched the disk:", seen)


@test("session file: only <digits>.json is ever opened")
def _only_digits_json():
    entry = entry_of(agents()[SHELL_ENTRY])
    other = entry_of(agents()[0])
    pipes = ("4104.key", "abc.json", ".key")
    with scratch() as root:
        target = session_files(root)
        for name in pipes:
            os.mkfifo(J(root, name))
        for name in ("4104.json.bak", "notes.json", "04104.json"):
            put(J(root, name), dumped(kit.fixture("session-shell")))
        try:
            collect.session_file(root, entry, NOW)  # loads whatever the first call imports, before anything is counted
            with watching_opens() as seen:
                got = bounded(collect.session_file, root, entry, NOW)
                missing = bounded(collect.session_file, root, other, NOW)
        finally:
            for name in pipes:
                release(J(root, name))
    expect(got == links.FileFacts(SHELL_SINCE, True) and missing == NO_FACTS, got, missing)
    paths = {path for path, *_rest in seen["os_open"] + seen["open"]}
    expect(paths == {target, J(root, "4100.json")}, "these were opened:", sorted(paths))
    expect(seen["listed"] == [], "the folder was listed:", seen["listed"])
    expect(all(flags & os.O_NONBLOCK for _path, flags in seen["os_open"]), "a file was opened without O_NONBLOCK")


# ------------------------------------------------------------------ a feature card

@test("card: a step at the end of 500 KB counts; exactly 1 MiB is read; one byte more, a missing file or a folder is None")
def _card_sizes():
    with scratch() as root:
        filler = "filler line of a long feature card\n"
        body = card_text("review", "feat/example-1", ticked=2) + filler * (500000 // len(filler)) + "- [ ] last step\n"
        got = collect.read_card(put(J(root, "big.md"), body))
        expect(got == stage.Card("review", "feat/example-1", "Example feature", 1, 2), got)
        expect(collect.read_card(put(J(root, "exact.md"), sized(MIB))) == stage.Card("review", None, "Example feature", 1, 0),
               "exactly 1 MiB")
        expect(os.path.getsize(J(root, "exact.md")) == MIB, "the test file is not 1 MiB")
        expect(collect.read_card(put(J(root, "over.md"), sized(MIB + 1))) is None, "one byte more")
        expect(collect.read_card(J(root, "absent.md")) is None, "a missing file")
        os.mkdir(J(root, "folder.md"))
        expect(collect.read_card(J(root, "folder.md")) is None, "a folder")


@test("card: the steps are the lines that STRICT_RE takes")
def _card_steps():
    with scratch() as root:
        steps = "- [ ]\n- [ ]no space\n-  [ ] two spaces\n- [-] dropped\n  - [x] nested and ticked\n- [ ] open\n"
        got = collect.read_card(put(J(root, "steps.md"), card_text(left=0) + steps))
        expect(got == stage.Card("review", None, "Example feature", 1, 1), got)


@test("card: bytes that are not UTF-8 are replaced, not refused")
def _card_bad_bytes():
    with scratch() as root:
        text = card_text("implementation", "feat/example-1", left=1).replace("open step", "open \udcff step")
        path = put(J(root, "odd.md"), text.encode("utf-8", "surrogateescape"))
        expect(collect.read_card(path) == stage.Card("implementation", "feat/example-1", "Example feature", 1, 0), "the card")


@test("card: a named pipe and a file nobody may read are None, and nothing waits")
def _card_unreadable():
    with scratch() as root:
        pipe = J(root, "pipe.md")
        os.mkfifo(pipe)
        try:
            expect(bounded(collect.read_card, pipe) is None, "a named pipe")
        finally:
            release(pipe)
        if HAS_NO_ROOT:
            closed = put(J(root, "closed.md"), card_text())
            os.chmod(closed, 0)
            expect(collect.read_card(closed) is None, "no permission")


@test("card: nothing is cached, a changed file is read again even with the same size and time")
def _card_not_cached():
    with scratch() as root:
        path = put(J(root, "same.md"), card_text(title="Alpha"))
        stamp = os.stat(path)
        expect(collect.read_card(path).title == "Alpha", "the first read")
        put(path, card_text(title="Bravo"))
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        expect(collect.read_card(path).title == "Bravo", "the second read gave the old card")


# ------------------------------------------------------------------ the folder

@test("folder: on a card's branch, by its branch, also from a subfolder")
def _by_branch():
    with kit.Repo() as repo:
        seed(repo)
        tree = repo.worktree("phone layout", "feat/phone-layout")
        repo.write(tree, "docs/features/phone-layout.md", card_text("review", "feat/phone-layout"))
        repo.commit(tree)
        repo.write(tree, "docs/features/alpha.md", card_text("building", None))
        want = links.Folder(True, tree, "feat/phone-layout", links.Named("phone-layout", "branch", "review"))
        expect(collect.folder(real_git(), tree, repo.main) == want, collect.folder(real_git(), tree, repo.main))
        sub = J(tree, "backend")
        os.makedirs(sub)
        expect(collect.folder(real_git(), sub, repo.main) == want, "from a subfolder:", collect.folder(real_git(), sub, repo.main))


@test("folder: the only changed card, whether committed, staged, changed or untracked")
def _only_changed():
    with kit.Repo() as repo:
        seed(repo)
        for how in ("committed", "staged", "changed"):
            tree = repo.worktree(how, "feat/" + how)
            repo.write(tree, "docs/features/alpha.md", card_text("implementation", None, left=1))
            if how == "committed":
                repo.commit(tree)
            elif how == "staged":
                repo.git(tree, "add", "docs/features/alpha.md")
            want = links.Folder(True, tree, "feat/" + how, links.Named("alpha", "change", "implementation"))
            expect(collect.folder(real_git(), tree, repo.main) == want, how, collect.folder(real_git(), tree, repo.main))
        for name in ("untracked card", "café"):
            tree = repo.worktree(name, "feat/" + name.split()[0])
            repo.write(tree, "docs/features/{}.md".format(name), card_text("review"))
            expect(collect.folder(real_git(), tree, repo.main).named == links.Named(name, "change", "review"), name)
        noisy = repo.worktree("noisy", "feat/noisy")
        repo.write(noisy, "docs/features/alpha.md", card_text("implementation", None, left=1))
        repo.commit(noisy)
        repo.write(noisy, "docs/features/alpha.spec.md", "a spec")
        repo.write(noisy, "docs/features/deep/n.md", card_text("review"))
        repo.write(noisy, "docs/features/notes.txt", "notes")
        repo.write(noisy, "docs/elsewhere.md", "elsewhere")
        os.unlink(J(noisy, "docs/features/gamma.md"))
        expect(collect.folder(real_git(), noisy, repo.main).named == links.Named("alpha", "change", "implementation"),
               "a .spec.md, a file in a subfolder, another file and a deleted card do not count:",
               collect.folder(real_git(), noisy, repo.main))


@test("folder: a detached checkout has answered, and has no branch")
def _detached():
    with kit.Repo() as repo:
        seed(repo)
        tree = repo.worktree("detached")
        expect(collect.folder(real_git(), tree, repo.main) == links.Folder(True, tree, None, links.Named()), "nothing changed")
        repo.write(tree, "docs/features/beta.md", card_text("planning", None, left=1))
        got = collect.folder(real_git(), tree, repo.main)
        expect(got == links.Folder(True, tree, None, links.Named("beta", "change", "planning")), "a changed card:", got)


@test("folder: no repo, a deleted folder, git missing or slower than 2 seconds has not answered")
def _not_answered():
    with kit.Repo() as repo, scratch() as root:
        seed(repo)
        tree = repo.worktree("one", "feat/one")
        plain = J(root, "plain")
        os.mkdir(plain)
        gone = J(root, "gone")
        expect(collect.folder(real_git(), plain, repo.main) == GONE, "no repo")
        expect(collect.folder(real_git(), gone, repo.main) == GONE, "a folder that is gone")
        expect(collect.folder(tools(git=J(root, "no-git")), tree, repo.main) == GONE, "git missing")
        put(J(root, "flat-git"), "#!/bin/sh\n")
        expect(collect.folder(tools(git=J(root, "flat-git")), tree, repo.main) == GONE, "git that cannot run")
        slow = kit.fake_tool(J(root, "slow-git"), "sleep 30")
        began = time.time()
        with patched(GIT_SECONDS=SMALL_LIMIT):
            expect(collect.folder(tools(git=slow), tree, repo.main) == GONE, "git that is too slow")
        expect(time.time() - began < QUICK, "it gave up after", time.time() - began, "seconds")
        expect(collect.folder(real_git(), tree, repo.main).answered, "the control: this folder does answer")


@test("folder: a repo with no commit has not answered")
def _unborn():
    with kit.Repo() as repo, scratch() as root:
        fresh = J(root, "fresh")
        os.mkdir(fresh)
        repo.git(fresh, "init", "-b", "main")
        expect(collect.folder(real_git(), fresh, repo.main) == GONE, collect.folder(real_git(), fresh, repo.main))


@test("folder: git never takes a lock in the session's folder")
def _no_locks():
    with kit.Repo() as repo, scratch() as root, set_env("GIT_OPTIONAL_LOCKS", "1"):
        seed(repo)
        tree = repo.worktree("one", "feat/one")
        git = recording_git(root)
        got = collect.folder(tools(git=git), tree, repo.main)
        calls = calls_of(git)
        expect(got.answered and len(calls) == 3, "three calls in a folder that names no card by its branch:", len(calls))
        expect([call["lock"] for call in calls] == ["0"] * 3, "GIT_OPTIONAL_LOCKS in each call:", [c["lock"] for c in calls])
        expect({call["cwd"] for call in calls} == {tree}, "each call runs in the session's folder:", calls)


@test("folder: the three calls are the ones of the plan")
def _the_calls():
    with kit.Repo() as repo, scratch() as root:
        seed(repo)
        tree = repo.worktree("one", "feat/one")
        git = recording_git(root)
        collect.folder(tools(git=git), tree, repo.main)
        top, diff, others = [call["args"] for call in calls_of(git)]
        expect(top == ["rev-parse", "--show-toplevel", "--symbolic-full-name", "HEAD"], top)
        expect(diff[0] == "diff" and {"--name-only", "-z", "--no-renames", "--diff-filter=d", "--merge-base", "origin/main"}
               <= set(diff) and diff[-2:] == ["--", ":/docs/features"], diff)
        expect(others[0] == "ls-files" and {"--others", "--exclude-standard", "--full-name", "-z"} <= set(others)
               and others[-2:] == ["--", ":/docs/features"], others)


@test("folder: the changed-card calls are not made on a card's branch, nor in the main checkout, however main is spelled")
def _calls_skipped():
    with kit.Repo() as repo, scratch() as root:
        seed(repo)
        git = recording_git(root)
        branch_tree = repo.worktree("phone layout", "feat/phone-layout")
        repo.write(branch_tree, "docs/features/phone-layout.md", card_text("review", "feat/phone-layout"))
        collect.folder(tools(git=git), branch_tree, repo.main)
        expect(len(calls_of(git)) == 1, "on a card's branch:", len(calls_of(git)))
        repo.write(repo.main, "docs/features/beta.md", card_text("planning", None, left=1))
        os.makedirs(J(repo.main, "sub"))
        os.symlink(repo.main, J(root, "link"))
        for spelled, cwd in ((repo.main, repo.main), (J(root, "link"), repo.main), (repo.main.upper(), repo.main),
                             (repo.main + "/", repo.main), (repo.main, J(repo.main, "sub"))):
            before = len(calls_of(git))
            got = collect.folder(tools(git=git), cwd, spelled)
            expect(got.answered and got.top == repo.main and got.named == links.Named(), "main spelled", spelled, "gave", got)
            expect(len(calls_of(git)) - before == 1, "main spelled", spelled, "asked for changed cards")
        control = repo.worktree("control", "feat/control")
        repo.write(control, "docs/features/beta.md", card_text("planning", None, left=1))
        expect(collect.folder(tools(git=git), control, repo.main).named == links.Named("beta", "change", "planning"),
               "the control: another folder with the same change does name it")


@test("folder: a branch with slashes keeps them all")
def _slashes():
    with kit.Repo() as repo:
        seed(repo)
        for branch in ("feat/phone-layout", "feat/deep/er/still"):
            tree = repo.worktree(branch.replace("/", " "), branch)
            repo.write(tree, "docs/features/phone-layout.md", card_text("review", branch))
            got = collect.folder(real_git(), tree, repo.main)
            expect(got.branch == branch and got.named == links.Named("phone-layout", "branch", "review"), branch, got)


@test("folder: no origin/main, or one of the two changed-card calls failing, names no card by a change, but has answered")
def _half_answers():
    with kit.Repo(origin=False) as repo:
        tree = repo.worktree("one", "feat/one")
        repo.write(tree, "docs/features/beta.md", card_text("planning", None, left=1))
        got = collect.folder(real_git(), tree, repo.main)
        expect(got == links.Folder(True, tree, "feat/one", links.Named()), "no origin/main:", got)
    with kit.Repo() as repo, scratch() as root:
        seed(repo)
        tree = repo.worktree("one", "feat/one")
        repo.write(tree, "docs/features/alpha.md", card_text("implementation", None, left=1))
        repo.write(tree, "docs/features/beta.md", card_text("planning", None, left=1))
        for failing, other in (("ls-files", "diff"), ("diff", "ls-files")):
            git = recording_git(J(root, failing), 'case "$1" in {}) exit 1;; esac\n'.format(failing))
            got = collect.folder(tools(git=git), tree, repo.main)
            expect(got == links.Folder(True, tree, "feat/one", links.Named()), failing, "failing:", got)
            expect([call["args"][0] for call in calls_of(git)] == ["rev-parse", "diff", "ls-files"], "the calls made")
        expect(collect.folder(real_git(), tree, repo.main).named == links.Named(), "the control: two changed cards name none")


@test("folder: only direct .md files that are not .spec.md are cards")
def _which_files():
    with kit.Repo() as repo:
        seed(repo)
        tree = repo.worktree("one", "feat/dup")
        for rel in ("dup.md", "dup.spec.md", "deep/dup.md", "notes.md.txt"):
            repo.write(tree, "docs/features/" + rel, card_text("review", "feat/dup"))
        want = links.Folder(True, tree, "feat/dup", links.Named("dup", "branch", "review"))
        expect(collect.folder(real_git(), tree, repo.main) == want, collect.folder(real_git(), tree, repo.main))
        spaced = repo.worktree("two", "feat/search-filters")
        repo.write(spaced, "docs/features/search filters.md", card_text("implementation", "feat/search-filters"))
        expect(collect.folder(real_git(), spaced, repo.main).named == links.Named("search filters", "branch", "implementation"),
               "a card with a space in its name")


# ------------------------------------------------------------------ the worktrees and their copies

@test("trees: the main checkout first, git's order, and a folder that is gone is left out")
def _trees():
    with kit.Repo() as repo:
        names = ["zeta", "two words", "alpha"]
        made = [repo.worktree(name, "feat/" + name.replace(" ", "-")) for name in names]
        listing = repo.git(repo.main, "worktree", "list", "--porcelain")
        in_git_order = [line[len("worktree "):] for line in listing.splitlines() if line.startswith("worktree ")]
        expect(in_git_order[0] == repo.main and sorted(in_git_order) == sorted([repo.main] + made), in_git_order)
        expect(collect.trees(real_git(), repo.main) == in_git_order, collect.trees(real_git(), repo.main))
        shutil.rmtree(made[1])
        want = [path for path in in_git_order if path != made[1]]
        expect(collect.trees(real_git(), repo.main) == want, "a folder that is gone:", collect.trees(real_git(), repo.main))


@test("trees: git that fails, is missing or is too slow gives None, and takes no lock")
def _trees_failing():
    with kit.Repo() as repo, scratch() as root, set_env("GIT_OPTIONAL_LOCKS", "1"):
        expect(collect.trees(real_git(), root) is None, "not a repo")
        expect(collect.trees(real_git(), J(root, "gone")) is None, "a folder that is gone")
        expect(collect.trees(tools(git=J(root, "no-git")), repo.main) is None, "git missing")
        with patched(GIT_SECONDS=SMALL_LIMIT):
            expect(collect.trees(tools(git=kit.fake_tool(J(root, "slow"), "sleep 30")), repo.main) is None, "too slow")
        git = recording_git(root)
        expect(collect.trees(tools(git=git), repo.main) == [repo.main], "the control")
        calls = calls_of(git)
        expect(len(calls) == 1 and calls[0]["lock"] == "0" and calls[0]["cwd"] == repo.main, calls)
        expect(calls[0]["args"] == ["worktree", "list", "--porcelain", "-z"], calls[0]["args"])


@test("copies: one for each worktree that has the file, in the order given; an unreadable one has no card")
def _copies():
    with scratch() as root:
        first, second, third = (J(root, name) for name in ("first tree", "second", "third"))
        card = stage.Card("review", "feat/one", "Example feature", 1, 1)
        put(J(first, "docs/features/search filters.md"), card_text("review", "feat/one", ticked=1, left=1))
        put(J(second, "docs/features/search filters.md"), sized(MIB + 1))
        os.makedirs(J(third, "docs/features"))
        for tree in (first, second):
            put(J(tree, "docs/features/x.spec.md"), card_text())
        expect(collect.copies([third, second, first, J(root, "gone")], "search filters") ==
               [links.Copy(second, None), links.Copy(first, card)], collect.copies([third, second, first], "search filters"))
        os.makedirs(J(first, "docs/features/odd.md"))
        os.mkfifo(J(second, "docs/features/odd.md"))
        try:
            expect(bounded(collect.copies, [first, second], "odd") == [links.Copy(first, None), links.Copy(second, None)],
                   "a folder and a named pipe are copies without a card")
        finally:
            release(J(second, "docs/features/odd.md"))
        for name in ("x.spec", "deep/n", "../features/search filters", "search filters.md", "nothing"):
            expect(collect.copies([first, second], name) == [], "the name", name)


@test("offered: unfinished first, each part by name, one name once, no .spec.md")
def _offered():
    with scratch() as root:
        one, two, empty = J(root, "one"), J(root, "two"), J(root, "empty")
        os.makedirs(J(empty, "docs"))
        cards = [(one, "alpha", card_text("review")), (one, "bravo", card_text("review", left=1)),
                 (one, "charlie", card_text("implementation")), (one, "delta", sized(MIB + 1)),
                 (one, "echo", card_text("planning", left=1)), (two, "echo", card_text("review", ticked=2)),
                 (one, "foxtrot", card_text(None)), (two, "search filters", card_text("review", ticked=1)),
                 (one, "golf", card_text("review")), (two, "golf", card_text("review")),
                 (one, "lima", sized(MIB + 1)), (two, "lima", card_text("review", ticked=1)),
                 (one, "hotel.spec", card_text("planning", left=1)), (one, "deep/india", card_text("planning")),
                 (two, "juliet.txt", "not a card"),
                 (two, "kilo", card_text("planning", left=1)), (one, "kilo", card_text("review"))]  # the best copy comes last
        for tree, name, text in cards:
            put(J(tree, "docs/features", name + ("" if name.endswith(".txt") else ".md")), text)
        want = ["bravo", "charlie", "delta", "foxtrot", "alpha", "echo", "golf", "kilo", "lima", "search filters"]
        expect(collect.offered([two, J(root, "gone"), empty, one]) == want, collect.offered([two, empty, one]))
        expect(collect.offered([]) == [], "no worktree")


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("collect")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
