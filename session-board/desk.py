"""What the board knows now, whether it is saved, and who hears of it. The one lock lives here.

The lock guards the model (`board`), the health marks and the last object. `state.json` is the only file written while
it is held; no read, no listener, no call of the watcher and no log line for a read runs under it. It is re-entrant so
that the small methods here can be used inside a larger step that the engine wants to be one, but `publish` must be
called without it: the listeners it calls run outside.

An object is made after a read, a GitHub answer, a drop, a note and a late bell. If it differs from the last one in
anything but `now`, every listener is called once. Until a local read with a good list has ended, an object that would
carry cards is not made (the state is still saved), or a card would say "Check link" for a moment without need.
"""

import copy
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import store
import view
from model import Board, Refused, State
from store import Config, Log

WRITE_FAILED = (500, "write_failed", "The board could not save that. Nothing was changed.")
RANKING = {"state": "off", "at": None, "calls_today": 0, "tokens_today": 0}  # until Task 11
MARKED = ("sessions", "bell", "github", "judges")
FIRST_HEALTH = {
    "sessions": {"ok": False, "at": None},
    "bell": {"ok": True, "at": None},
    "github": {"ok": False, "at": None},
    "judges": {"ok": False, "at": None},
    "ping": None,
}


def error_place(exc: BaseException) -> Tuple[str, str, int]:
    """The type of the error, and the base name and line of the innermost frame: never its text."""
    trace = exc.__traceback__
    while trace is not None and trace.tb_next is not None:
        trace = trace.tb_next
    if trace is None:
        return type(exc).__name__, "none", 0
    return type(exc).__name__, os.path.basename(trace.tb_frame.f_code.co_filename), trace.tb_lineno


class Desk:
    def __init__(self, config: Config, folder: str, log: Log, now: Callable[[], float]) -> None:
        self.lock = threading.RLock()
        self.board = Board(config, store.load_state(folder, int(now())))
        self._folder = folder
        self._log = log
        self._now = now
        self._saved: State = self.board.state  # a state is replaced, never changed, so this is a record of it
        self._health: Dict[str, Any] = FIRST_HEALTH
        self._listeners: List[Callable[[], None]] = []
        self._closed = False
        self._ready = False
        self._last: Dict[str, Any] = self._build(self.board.shown())

    # ------------------------------------------------------------------ the marks
    def mark(self, name: str, ok: bool, at: Optional[int] = None) -> None:
        """Sets one health mark; `at` None keeps the time that mark had."""
        with self.lock:
            kept = self._health[name]["at"] if at is None else at
            self._health = {**self._health, name: {"ok": ok, "at": kept}}

    def ready(self) -> None:
        """A local read with a good list has ended: objects with cards may be made."""
        with self.lock:
            self._ready = True

    def oops(self, exc: BaseException) -> None:
        kind, name, line = error_place(exc)
        self._log.line("error", type=kind, file=name, line=line)

    # ------------------------------------------------------------------ the object
    def _build(self, cards: Sequence[view.Shown]) -> Dict[str, Any]:
        board = self.board
        return view.build(int(self._now()), board.state, self._health, RANKING, board.merge(), board.hidden, None, cards)

    def _save_state(self) -> Optional[OSError]:
        if self.board.state == self._saved:
            return None
        try:
            store.save_state(self._folder, self.board.state)
        except OSError as exc:
            return exc
        self._saved = self.board.state
        return None

    def publish(self) -> None:
        with self.lock:
            failed = self._save_state()
            cards = self.board.shown()
            made = None if cards and not self._ready else self._build(cards)
            is_new = made is not None and dict(made, now=0) != dict(self._last, now=0)
            if made is not None:
                self._last = made
            heard = [] if self._closed or not is_new else list(self._listeners)
            marks = {name: int(self._health[name]["ok"]) for name in MARKED}
        if failed is not None:
            self.oops(failed)
        if made is None:
            return
        self._log.health(ping="off", **marks)
        for fn in heard:
            self._tell(fn)

    def _tell(self, fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception as exc:
            self.oops(exc)

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return dict(copy.deepcopy(self._last), now=int(self._now()))

    def listen(self, fn: Callable[[], None]) -> Callable[[], None]:
        """`fn` is called after every new object; the function returned stops that."""
        with self.lock:
            self._listeners = self._listeners + [fn]

        def stop() -> None:
            with self.lock:
                self._listeners = [one for one in self._listeners if one is not fn]
        return stop

    def close(self) -> None:
        with self.lock:
            self._closed = True
            self._listeners = []

    # ------------------------------------------------------------------ what he does
    def _change(self, make: Callable[[], State], publish: bool) -> None:
        """Saves what `make` returns, and only then puts it in place. A failed save changes nothing and is a 500."""
        failed: Optional[OSError] = None
        with self.lock:
            new = make()
            try:
                store.save_state(self._folder, new)
            except OSError as exc:
                failed = exc
            else:
                self.board.state, self._saved = new, new
        if failed is not None:
            self.oops(failed)
            raise Refused(*WRITE_FAILED)
        if publish:
            self.publish()

    def drop(self, id: str, order: Optional[Sequence[str]]) -> None:
        self._change(lambda: self.board.drop(id, order), True)

    def note(self, text: str) -> None:
        self._change(lambda: self.board.note(text), True)

    def choose(self, id: str, card: Union[str, bool, None]) -> None:
        """No object here: the page hears of a choice after the read of that one card."""
        self._change(lambda: self.board.choose(id, card), False)
