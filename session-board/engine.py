"""In which order the session board reads, and what it does with the answers.

Bells and pages only write a wish down (when.py) and wake the loop; `tick` is the one place that reads. A local read
goes: the list (the paths are given to the watcher first), then the folders and the feature cards of the sessions that
are wanted (the watcher gets their card paths before the cards are read, or a change in between would be lost).
GitHub is asked in a thread of its own, one request at a time. Every read goes through `reads.Reads`; the model, the
lock, the saved state and the listeners are in desk.py, the watcher's paths in bells.py.

Nothing that reads, calls a listener or calls the watcher runs under the desk's lock.

Spec: docs/features/session-board.md, Contract 4 and Contract 6, Observability. Standard library only, Python 3.9.
"""

import os
import threading
import time
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple, Union

import collect
import links
import store
import when
from bells import CARD, LIST, SESSION, Bells
from desk import Desk
from links import Copy, Entry, Folder
from model import Refused, Seen
from reads import Reads, safe
from stage import Card, Pulls
from store import Config, Log
from watch import Watcher
from when import INF, Plan, Wish

ERROR_PAUSE = 5
LONGEST_PAUSE = 300
LONGEST_WAIT = 60
NOT_OFFERED = (400, "bad_request", "That feature card is not there any more.")
CARD_SUFFIX = ".md"


class _Look(NamedTuple):
    name: Optional[str]  # the feature card the card is linked to
    own_top: Optional[str]  # the folder whose own copy alone answers, or None when every worktree's copy must be read


def _spawn(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="board-github", daemon=True).start()


def _milliseconds(started: float, ended: float) -> int:
    return int((ended - started) * 1000)


def _copy_paths(look: _Look, trees: Sequence[str]) -> List[Tuple[str, str]]:
    if look.name is None:
        return []
    places = [look.own_top] if look.own_top is not None else list(trees)
    return [(tree, os.path.join(tree, collect.FEATURES, look.name + CARD_SUFFIX)) for tree in places]


class Engine:
    def __init__(self, config: Config, folder: str, reads: Reads, log: Log, watcher: Any = Watcher,
                 now: Callable[[], float] = time.time, spawn: Callable[[Callable[[], None]], None] = _spawn) -> None:
        self.config = config
        self.folder = folder
        self.log = log
        self.now = now
        self._spawn = spawn
        self.desk = Desk(config, folder, log, now)
        self.reads = safe(reads, self.desk.oops)
        self.bells = Bells(watcher(self.rang, self.exited), os.path.join(folder, store.JUDGES_DIR), self.desk.oops)
        self.plan = Plan()
        self._wake = threading.Condition()
        self._poked = False
        self._pause: Optional[float] = None  # the last pause after a failed local read; None after a good read
        self._stopped = False
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ life
    def begin(self) -> None:
        """All that `start` does but the thread: the watcher starts, and the first read is written down."""
        self.bells.start()
        with self.desk.lock:
            self.plan.begin(self.now())

    def start(self) -> None:
        self.begin()
        self._thread = threading.Thread(target=self._loop, name="board-engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self.desk.lock:
            self._stopped = True
        self.desk.close()
        self._poke()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join()
        self.bells.stop()

    def _poke(self) -> None:
        with self._wake:
            self._poked = True
            self._wake.notify_all()

    def _loop(self) -> None:
        while not self._stopped:
            try:
                wait = self.tick()
            except Exception as exc:
                self.desk.oops(exc)
                wait = ERROR_PAUSE
            with self._wake:
                if not self._poked and not self._stopped:
                    self._wake.wait(None if wait == INF else min(wait, LONGEST_WAIT))
                self._poked = False

    # ------------------------------------------------------------------ bells and pages
    def rang(self, path: str) -> None:
        now = self.now()
        with self.desk.lock:
            if self._stopped:
                return
            meaning = self.bells.means(path)
            if meaning.kind == SESSION:
                self.plan.ring_session(meaning.pid, now)
            elif meaning.kind == LIST:
                self.plan.ring_list(now)
            elif meaning.kind == CARD:
                self.plan.ring_card(meaning.name, now)
            else:
                return
        self._poke()

    def exited(self, pid: int) -> None:
        now = self.now()
        with self.desk.lock:
            if self._stopped or not self.bells.knows(pid):
                return
            self.plan.ring_exit(pid, now)
        self._poke()

    def page_opened(self) -> None:
        with self.desk.lock:
            self.plan.page_opened(self.now())
        self._poke()

    def page_closed(self) -> None:
        with self.desk.lock:
            self.plan.page_closed()

    # ------------------------------------------------------------------ the clock
    def tick(self) -> float:
        """Does what is due, in this order: backups become wishes, GitHub, the local read, the late bells. Returns the
        seconds until the next due thing."""
        if self._stopped:
            return INF
        with self.desk.lock:
            now = self.now()
            self.plan.backups(now)
            why = self.plan.github_start(now)
            wish = self.plan.take_local(now)
        if why is not None:
            self._start_github(now, why)
        if wish is not None:
            self._local_or_retry(wish, now)
        self._late_bells()
        with self.desk.lock:
            return self.plan.next(self.now())

    def _local_or_retry(self, wish: Wish, now: float) -> None:
        try:
            self._local(wish, now)
        except Exception:
            with self.desk.lock:
                self._pause = ERROR_PAUSE if self._pause is None else min(self._pause * 2, LONGEST_PAUSE)
                self.plan.put_back(wish, self.now(), self._pause)
            raise
        self._pause = None

    def _late_bells(self) -> None:
        with self.desk.lock:
            ran_out = self.plan.late_due(self.now())
        if ran_out:
            self.desk.mark("bell", False)
            self.desk.publish()

    # ------------------------------------------------------------------ GitHub
    def _start_github(self, started: float, why: str) -> None:
        try:
            self._spawn(lambda: self._github_done(started, why, self.reads.pulls()))
        except Exception as exc:
            self.desk.oops(exc)
            self._github_done(started, why, None)

    def _github_done(self, started: float, why: str, pulls: Optional[Pulls]) -> None:
        try:
            self._github_handle(started, why, pulls)
        except Exception as exc:
            self.desk.oops(exc)
            self._poke()

    def _github_handle(self, started: float, why: str, pulls: Optional[Pulls]) -> None:
        ended = self.now()
        with self.desk.lock:
            if self._stopped:
                return
            self.plan.github_end(ended)
            self.desk.mark("github", pulls is not None, int(ended) if pulls is not None else None)
            if pulls is not None:
                self.desk.board.see_pulls(pulls)
        self.log.line("github", why=why, ms=_milliseconds(started, ended), ok=pulls is not None)
        self.desk.publish()
        self._poke()

    # ------------------------------------------------------------------ the local read
    def _local(self, wish: Wish, started: float) -> None:
        self.bells.begin_read()
        ok, seen = self._list(wish, started) if wish.list else (True, None)
        self._cards(self._wanted(wish))
        ended = self.now()
        with self.desk.lock:
            if wish.full:
                self.plan.read_ended(when.FOLDERS, ended)
            on_page = len(self.desk.board.facts)
        if wish.list and ok:
            self.desk.ready()
        self.desk.publish()
        changed = 0 if seen is None else len(seen.new | seen.changed | seen.moved)
        self.log.line("read", why=wish.reason(), ms=_milliseconds(started, ended), ok=ok, cards=on_page, changed=changed)

    def _watch(self) -> None:
        with self.desk.lock:
            paths = self.bells.wanted()
        revived = self.bells.give(paths)
        if revived:
            self.log.line("watch", restarted=1)
        if revived or self.bells.lost():
            self.desk.mark("bell", False)

    def _list(self, wish: Wish, started: float) -> Tuple[bool, Optional[Seen]]:
        folder, files = self.reads.session_files()
        with self.desk.lock:
            self.bells.set_sessions(folder, files)
        self._watch()
        before = store.judge_times(self.folder)
        entries = self.reads.sessions()
        seen, steady = (None, set()) if entries is None else self._take_list(entries, started, before)
        hook_ok = bool(self.reads.judge_hook(int(started))[0])
        ended = self.now()
        with self.desk.lock:
            self._mark_list(wish, entries is not None, hook_ok, started, ended, steady)
        self.desk.publish()
        return entries is not None, seen

    def _take_list(self, entries: Sequence[Entry], started: float, before: Dict[str, int]) -> Tuple[Seen, Set[int]]:
        """Gives the list to the model. Also returns the processes whose card changed and is still the same process:
        those are the ones that owe a ring."""
        shown, hidden = links.on_page(entries, self.config.folders)
        files = {item.session: self.reads.file(item, int(started)) for item in shown}
        after = store.judge_times(self.folder)
        board = self.desk.board
        with self.desk.lock:
            was = {key: fact.entry.pid for key, fact in board.facts.items()}
            seen = board.see_sessions(shown, hidden, files, after, int(started))
            self.bells.keep_cards(set(board.facts))
            steady = {board.facts[key].entry.pid for key in seen.changed if was.get(key) == board.facts[key].entry.pid}
        self.bells.set_pids({item.pid for item in shown})
        living = {item.session for item in entries} | (set(after) - set(before))
        store.forget_judges(self.folder, living)
        return seen, {pid for pid in steady if pid is not None}

    def _mark_list(self, wish: Wish, ok: bool, hook_ok: bool, started: float, ended: float,
                   steady: Set[int]) -> None:
        """What the list read taught the marks. Under the lock."""
        self.desk.mark("sessions", ok, int(ended) if ok else None)
        self.desk.mark("judges", hook_ok, int(ended) if hook_ok else None)
        self.plan.read_ended(when.LIST, ended)
        on_page = {fact.entry.pid for fact in self.desk.board.facts.values()}
        if ok:
            self.plan.list_started(started)
            self.plan.waits_after_list(steady, on_page, ended)
        rang = wish.last_ring(on_page)
        if rang is not None:
            self.desk.mark("bell", self.bells.listening(), int(rang))

    def _wanted(self, wish: Wish) -> Set[str]:
        """The cards whose folder and feature card are read: all for a full read, else those whose feature card has not
        been read since the list called them new, changed or moved, whose process rang, whose feature card rang, or
        that he chose for."""
        with self.desk.lock:
            board = self.desk.board
            on_page = set(board.facts)
            if wish.full:
                return on_page
            found = wish.chosen & on_page
            found |= board.unsettled() & on_page
            found |= {key for key in on_page if board.facts[key].entry.pid in wish.pids}
            found |= {key for key in on_page if links.linked(board.state["cards"][key]) in wish.names}
            return found

    def _cards(self, wanted: Set[str]) -> None:
        board = self.desk.board
        with self.desk.lock:
            cwd_of = {key: board.facts[key].entry.cwd for key in wanted}
        folders = {cwd: self.reads.folder(cwd) for cwd in sorted(set(cwd_of.values()))}
        looks = {key: self._look(key, folders[cwd_of[key]]) for key in sorted(wanted)}
        needs_trees = any(look.name is not None and look.own_top is None for look in looks.values())
        trees = (self.reads.trees() or []) if needs_trees else []
        places = {key: _copy_paths(look, trees) for key, look in looks.items()}
        with self.desk.lock:
            for key, found in places.items():
                self.bells.set_card(key, {path for _tree, path in found})
        self._watch()
        answers: Dict[str, Optional[Card]] = {}
        for key, found in places.items():
            for _tree, path in found:
                if path not in answers:
                    answers[path] = self.reads.card(path)
            best = links.best_copy([Copy(tree, answers[path]) for tree, path in found])
            self._see_card(key, looks[key].name, best.card if best is not None else None)

    def _look(self, key: str, folder: Folder) -> _Look:
        with self.desk.lock:
            self.desk.board.see_folder(key, folder)
            rec = self.desk.board.state["cards"][key]
            own = links.own_copy_answers(rec, folder.named)
            return _Look(links.linked(rec), folder.top if own else None)

    def _see_card(self, key: str, name: Optional[str], card: Optional[Card]) -> None:
        """The answer counts only for the link it was read for: he may have chosen another while the card was read."""
        with self.desk.lock:
            if links.linked(self.desk.board.state["cards"][key]) == name:
                self.desk.board.see_card(key, card)

    # ------------------------------------------------------------------ the object, and what he does
    def snapshot(self) -> Dict[str, Any]:
        return self.desk.snapshot()

    def listen(self, fn: Callable[[], None]) -> Callable[[], None]:
        return self.desk.listen(fn)

    def offered(self) -> List[str]:
        trees = self.reads.trees()
        return [] if trees is None else self.reads.offered(trees)

    def drop(self, id: str, order: Optional[Sequence[str]]) -> None:
        self.desk.drop(id, order)

    def note(self, text: str) -> None:
        self.desk.note(text)

    def _card_names(self) -> Set[str]:
        trees = self.reads.trees()
        return set() if trees is None else self.reads.names(trees)

    def choose(self, id: str, card: Union[str, bool, None]) -> None:
        if isinstance(card, str) and card not in self._card_names():
            raise Refused(*NOT_OFFERED)
        self.desk.choose(id, card)
        with self.desk.lock:
            self.plan.choice(id, self.now())
        self._poke()
