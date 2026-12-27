"""Builders for the engine's suites on a fake clock (engine.test.py, engine_failures.test.py): a fake clock, a fake
watcher, a machine with three sessions whose reads are fakes that keep what was asked, and `run_to`, which lets the clock
run by what `tick()` returned. Real: `store`, `Log`, `Board`, `view`, and a private folder from `tempfile.mkdtemp()`.
Not a suite itself. It uses only the engine's public interface and the files and log it writes, never a private name.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import json
import os
import shutil
import sys
import tempfile
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
# Appended, never put in front: hooks/dashboard holds a server.py of its own, and hooks/lib must not shadow the stdlib.
sys.path.append(_HERE)
sys.path.append(os.path.join(os.path.dirname(_HERE), "hooks", "lib"))

import testkit as kit  # noqa: E402
import engine  # noqa: E402
import reads  # noqa: E402
import store  # noqa: E402
from links import BY_BRANCH, Entry, FileFacts, Folder, Named  # noqa: E402
from model import Refused  # noqa: E402
from stage import Card, Pull, Pulls  # noqa: E402

expect = kit.expect

J = os.path.join
START = 1800000000
EPS = 1e-6
MAX_TICKS = 400
ROOT = "/work/example"
MAIN = ROOT + "/watched-repo"
TREES = ROOT + "/trees"
SDIR = ROOT + "/sessions"
FEATURES = "docs/features"
PICK = "extra-card"
SPECS = (("phone layout", "phone-layout"), ("search filters", "search-filters"), ("dark mode", "dark-mode"))
NOT_ANSWERED = Folder(False, None, None, Named())
NO_PULLS = Pulls((), (), False)
READS = ("list", "file", "folder", "trees", "card", "pulls", "hook", "offered", "names")
NEW_OBJECT = {"sessions": {"ok": False, "at": None}, "bell": {"ok": True, "at": None},
              "github": {"ok": False, "at": None}, "ping": None, "judges": {"ok": False, "at": None}}


# ------------------------------------------------------------------ the fake machine
class Clock:
    def __init__(self):
        self.t = float(START)

    def __call__(self):
        return self.t

    def to(self, seconds):
        self.t = START + seconds


class FakeWatcher:
    """Keeps what it was given. By default every path is watched; `dead` answers an empty set."""

    def __init__(self, world, on_path, on_exit):
        self.world, self.on_path, self.on_exit = world, on_path, on_exit

    def _note(self, name, arg=None):
        self.world.calls.append((self.world.clock(), name, arg))
        self.world.probe(name)

    def start(self):
        self._note("w.start")
        if self.world.start_raises:
            raise self.world.start_raises
        if self.world.revives:
            self.world.dead = False

    def stop(self):
        self._note("w.stop")

    def set_paths(self, paths):
        self._note("set_paths", frozenset(paths))
        if self.world.paths_raise:
            raise self.world.paths_raise
        return set() if self.world.dead else set(paths) - self.world.unwatchable

    def set_pids(self, pids):
        self._note("set_pids", frozenset(pids))
        if self.world.pids_raise:
            raise self.world.pids_raise


class World:
    """Three sessions in three worktrees, each on its own branch and naming its own feature card."""

    def __init__(self, count=3):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="board-engine-"))
        self.priv = J(self.root, "state")
        os.makedirs(J(self.priv, store.JUDGES_DIR))
        self.clock, self.calls, self.eng, self.watchers = Clock(), [], None, []
        self.config = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo", (MAIN, TREES), False)
        self.log = store.Log(self.priv, now=self.clock)
        self.during, self.raises, self.queue, self.spawns = {}, {}, [], []
        self.hold, self.spawn_raises, self.start_raises, self.pids_raise = False, None, None, None
        self.paths_raise = None  # set_paths raises this until it is None again
        self.revives = False  # a start brings a dead watcher back
        self.dead, self.unwatchable, self.probing, self.leaks, self.probed = False, set(), False, [], set()
        self.entries = [self.entry(i) for i in range(count)]
        self.disk = [e.pid for e in self.entries]  # the session files that exist, whatever the list says
        self.files, self.cards, self.offer, self.hook, self.slug = {}, {}, [PICK], (True, "on"), {}
        self.folders, self.pulls_answer, self.tree_list = {}, NO_PULLS, [MAIN] + [self.cwd(i) for i in range(count)]
        for i in range(count):
            self.point(i, SPECS[i][1])

    # -------- names
    def sid(self, i):
        return "s-%d" % i

    def pid(self, i):
        return 100 + i

    def cwd(self, i):
        return J(TREES, SPECS[i][1])

    def sessfile(self, i):
        return J(SDIR, "%d.json" % self.pid(i))

    def copy(self, i, slug):
        return J(self.cwd(i), FEATURES, slug + ".md")

    def path(self, i):
        return self.copy(i, self.slug[i])

    def entry(self, i, status="busy", cwd=None):
        return Entry(self.pid(i), START * 1000 - 5000000 + i, self.sid(i), cwd or self.cwd(i), SPECS[i][0], status, None, None)

    def point(self, i, slug, phase="implementation", left=2, branch=None, card_branch="same"):
        """Session `i`'s folder names `slug`, and that card's copy in the folder says what is given."""
        branch = branch or "feat/" + slug
        self.folders[self.cwd(i)] = Folder(True, self.cwd(i), branch, Named(slug, BY_BRANCH, phase))
        keep = branch if card_branch == "same" else card_branch
        self.cards[self.copy(i, slug)] = Card(phase, keep, "Phone layout", left, 3)
        self.slug[i] = slug

    # -------- the reads
    def _read(self, name, arg=None):
        self.calls.append((self.clock(), name, arg))
        self.probe(name)
        hook = self.during.pop(name, None)
        if hook:
            hook()
        if name in self.raises:
            raise self.raises[name]

    def probe(self, who):
        """Inside every read, call and listener a second thread must get its answer: it asks to drop a card that does not exist."""
        if not self.probing:
            return
        got = []

        def ask():
            try:
                self.eng.drop("zzzzzz", None)
            except Refused as refused:
                got.append(refused)
            except BaseException as other:
                got.append(other)
        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        thread.join(1.0)
        self.probed.add(who)
        if thread.is_alive() or len(got) != 1 or not isinstance(got[0], Refused) or got[0].status != 404:
            self.leaks.append(who)

    def r_sessions(self):
        self._read("list")
        return None if self.entries is None else list(self.entries)

    def r_session_files(self):
        self.probe("session_files")
        if "session_files" in self.raises:
            raise self.raises["session_files"]
        return SDIR, sorted(J(SDIR, "%d.json" % pid) for pid in self.disk)

    def r_file(self, entry, now):
        self._read("file", entry.session)
        return self.files.get(entry.session, FileFacts(None, False))

    def r_folder(self, cwd):
        self._read("folder", cwd)
        return self.folders.get(cwd, NOT_ANSWERED)

    def r_trees(self):
        self._read("trees")
        return None if self.tree_list is None else list(self.tree_list)

    def r_card(self, path):
        self._read("card", path)
        return self.cards.get(path)

    def r_pulls(self):
        self._read("pulls")
        return self.pulls_answer

    def r_hook(self, now):
        self._read("hook")
        return self.hook

    def r_offered(self, trees):
        self._read("offered", tuple(trees))
        return list(self.offer)

    def r_names(self, trees):
        self._read("names", tuple(trees))
        return set(self.offer)

    def reads(self):
        return reads.Reads(sessions=self.r_sessions, session_files=self.r_session_files, file=self.r_file,
                           folder=self.r_folder, trees=self.r_trees, card=self.r_card, pulls=self.r_pulls,
                           judge_hook=self.r_hook, offered=self.r_offered, names=self.r_names)

    def _watcher(self, on_path, on_exit):
        self.watchers.append(FakeWatcher(self, on_path, on_exit))
        return self.watchers[-1]

    def _spawn(self, fn):
        self.spawns.append(self.clock())
        if self.spawn_raises:
            raise self.spawn_raises
        if self.hold:
            self.queue.append(fn)
        else:
            fn()

    def release(self):
        while self.queue:
            self.queue.pop(0)()

    # -------- the engine
    def make(self):
        self.eng = engine.Engine(self.config, self.priv, self.reads(), self.log, watcher=self._watcher,
                                 now=self.clock, spawn=self._spawn)
        return self.eng

    def up(self, page=False):
        """A new engine, begun, with its first read done at time 0."""
        self.make().begin()
        run_to(self, 0)
        if page:
            self.eng.page_opened()
            run_to(self, 0)

    def add_outside(self):
        """A session in a folder the board does not show: it has a session file and no card."""
        self.entries.append(Entry(900, START * 1000, "s-out", "/work/elsewhere", "other", "busy", None, None))
        self.disk.append(900)

    def restart(self):
        self.eng.stop()
        self.make().begin()

    # -------- what happened
    def mark(self):
        return len(self.calls)

    def after(self, mark, *names):
        """The calls after `mark` with those names, or the reads if none are given."""
        return [c for c in self.calls[mark:] if c[1] in (names or READS)]

    def names(self, mark=0, *which):
        return [c[1] for c in self.after(mark, *(which or READS))]

    def args(self, mark, name):
        return [c[2] for c in self.after(mark, name)]

    def times(self, mark, name):
        return [round(c[0] - START, 3) for c in self.after(mark, name)]

    def snap(self):
        return self.eng.snapshot()

    def card_of(self, i):
        found = [c for c in self.snap()["cards"] if c["name"] == SPECS[i][0]]
        expect(len(found) == 1, "no card or two for", SPECS[i][0])
        return found[0]

    def log_lines(self):
        try:
            with open(J(self.priv, store.LOG_FILE), encoding="utf-8") as handle:
                rows = [line.split() for line in handle.read().splitlines()]
        except FileNotFoundError:
            return []
        return [(int(r[0]), r[1], dict(pair.split("=", 1) for pair in r[2:])) for r in rows if r]

    def logged(self, event):
        return [fields for _t, name, fields in self.log_lines() if name == event]

    def saved(self):
        with open(J(self.priv, store.STATE_FILE), encoding="utf-8") as handle:
            return json.load(handle)


@contextlib.contextmanager
def world(count=3):
    w = World(count)
    try:
        yield w
    finally:
        if w.eng is not None:
            w.eng.stop()
        shutil.rmtree(w.root, ignore_errors=True)


def run_to(w, seconds, quiet=True):
    """Ticks, and moves the clock by what `tick()` returned, until the clock stands at `seconds` after the start. A tick
    that returns 0 is asked again; a run of too many fails, so an engine that never settles fails the test. If the engine
    said nothing was due before `seconds` and then does work there, it asked to be woken too late."""
    end = START + seconds
    for _ in range(MAX_TICKS):
        wait = w.eng.tick()
        expect(wait >= 0, "tick returned", wait)
        now = w.clock()
        if wait <= 0:
            continue
        if wait < EPS:
            wait = EPS
        if now + wait > end + EPS:
            if end > now:
                w.clock.t = end
                before = len(w.calls)
                w.eng.tick()
                expect(len(w.calls) == before, "the engine did work at", seconds, "though it had said next at",
                       round(now + wait - START, 3))
            return
        w.clock.t = now + wait
    raise kit.Fail("tick was asked {} times and did not settle".format(MAX_TICKS))


@contextlib.contextmanager
def patched(module, **values):
    """Other values for the module's constants, for the length of a block."""
    before = {name: getattr(module, name) for name in values}
    for name, value in values.items():
        setattr(module, name, value)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(module, name, value)


def pulls_of(*open_, finished=()):
    return Pulls(tuple(open_), tuple(finished), False)


def pull(branch, state="open", draft=False, finished=None):
    return Pull(branch, state, draft, START - 1000, finished)


def listener_log(w):
    """Registers a listener that keeps the object it heard; returns that list."""
    heard = []
    w.eng.listen(lambda: heard.append(w.snap()))
    return heard


def bell(w):
    return w.snap()["health"]["bell"]
