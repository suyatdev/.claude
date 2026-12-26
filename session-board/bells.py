"""What the board has the watcher watch, and what a ring from it means.

`Bells` wraps the watcher (watch.py). It keeps the sessions folder and its files, the judges folder, the paths of each
card's feature-card copies and the processes that are known, and it hands the watcher the union of all paths. A ring
arrives on the watcher's own thread, and the engine asks `means` and `knows` under the desk's lock. This class takes no
lock, and `set_pids` and `give` run without the desk's, so everything kept here is replaced whole, never changed.

Errors: the ones from `start`, `stop` and `set_pids` are caught and reported to `on_error`. An error from `set_paths`
goes up to the caller. An empty answer from `set_paths` is what tells of a watcher whose thread has died; `give` then
starts it again, once for each read (`begin_read`).
"""

import os
from typing import AbstractSet, Any, Callable, Dict, FrozenSet, NamedTuple, Optional, Sequence, Set

NOTHING, SESSION, LIST, CARD = "nothing", "session", "list", "card"
SESSION_SUFFIX = ".json"
CARD_SUFFIX = ".md"


class Meaning(NamedTuple):
    kind: str  # NOTHING, SESSION (a process's file), LIST (the list is wanted), CARD (a feature card's file)
    pid: int = 0
    name: str = ""  # the feature card's name


class Bells:
    def __init__(self, watcher: Any, judges_dir: str, on_error: Callable[[Exception], None]) -> None:
        self._watcher = watcher
        self._judges = judges_dir
        self._on_error = on_error
        self._folder: Optional[str] = None
        self._files: FrozenSet[str] = frozenset()
        self._cards: Dict[str, FrozenSet[str]] = {}
        self._pids: FrozenSet[int] = frozenset()
        self._given: FrozenSet[str] = frozenset()
        self._watched: FrozenSet[str] = frozenset()
        self._restarted = False

    # ------------------------------------------------------------------ the watcher's life
    def _call(self, call: Callable[..., None], *args: Any) -> None:
        try:
            call(*args)
        except Exception as exc:
            self._on_error(exc)

    def start(self) -> None:
        self._call(self._watcher.start)

    def stop(self) -> None:
        self._call(self._watcher.stop)

    # ------------------------------------------------------------------ what is watched
    def set_sessions(self, folder: str, files: Sequence[str]) -> None:
        self._folder, self._files = folder, frozenset(files)

    def set_card(self, key: str, paths: AbstractSet[str]) -> None:
        self._cards = {**self._cards, key: frozenset(paths)}

    def keep_cards(self, keys: AbstractSet[str]) -> None:
        self._cards = {key: paths for key, paths in self._cards.items() if key in keys}

    def set_pids(self, pids: AbstractSet[int]) -> None:
        self._pids = frozenset(pids)
        self._call(self._watcher.set_pids, self._pids)

    def wanted(self) -> Set[str]:
        """Every path that should be watched; a ring is believed only for one of these."""
        paths = {self._judges} | self._files
        if self._folder:
            paths.add(self._folder)
        for found in self._cards.values():
            paths |= found
        self._given = frozenset(paths)
        return paths

    def begin_read(self) -> None:
        self._restarted = False

    def give(self, paths: AbstractSet[str]) -> bool:
        """Hands `paths` to the watcher. True if it had to be started again for that: a watcher that is started again
        also gets the known processes, which it lost with its old thread."""
        got = self._watcher.set_paths(frozenset(paths))
        revived = not got and not self._restarted
        if revived:
            self._restarted = True
            self.stop()
            self.start()
            got = self._watcher.set_paths(frozenset(paths))
            if self._pids:
                self._call(self._watcher.set_pids, self._pids)
        self._watched = frozenset(got)
        return revived

    def lost(self) -> bool:
        """True when the sessions folder is known and the watcher does not hold it."""
        return self._folder is not None and self._folder not in self._watched

    def listening(self) -> bool:
        return self._folder is not None and self._folder in self._watched

    # ------------------------------------------------------------------ what a ring means
    def means(self, path: str) -> Meaning:
        if path not in self._given:
            return Meaning(NOTHING)
        if path == self._folder or path == self._judges:
            return Meaning(LIST)
        name = os.path.basename(path)
        if path in self._files:
            return Meaning(SESSION, pid=int(name[:-len(SESSION_SUFFIX)]))
        if any(path in found for found in self._cards.values()):
            return Meaning(CARD, name=name[:-len(CARD_SUFFIX)])
        return Meaning(NOTHING)

    def knows(self, pid: int) -> bool:
        return pid in self._pids
