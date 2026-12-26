"""The bell on this Mac (spec Contract 4, "Bell and reads"): rings when a watched file or folder changes or when a
watched process ends, so that nothing has to poll.

One daemon thread waits on one kqueue with no time limit. Files and folders are opened with O_EVTONLY and watched for
WRITE, EXTEND, DELETE and RENAME, never ATTRIB, so a read cannot ring its own bell. Two things the kernel stays silent
about are found by `set_paths` instead: a folder above a watched file that was renamed, and a file that was replaced
between `os.open` and the registration. What `set_paths` and `set_pids` find is put on a list and the thread is woken
through a pipe, so every callback runs on that one thread and never inside a call of ours.

Locking: one lock guards every map and the queue. It is held for system calls that cannot wait (open, stat, kevent with no
time limit) and never while a callback runs or while `stop` waits for the thread. Events are looked up one at a time, just
before their callback, by a number of their own (`udata`), never by file number, which the system hands out again. A
second lock only keeps `start` and `stop` from running at once. Standard library only; Python 3.9.
"""

import os
import resource
import select
import threading
from typing import AbstractSet, Callable, Dict, List, NamedTuple, Optional, Set, Tuple

O_EVTONLY = 0x8000  # the system's "open only to be told about changes"; os has no name for it
OPEN_FLAGS = O_EVTONLY | os.O_NONBLOCK  # non-blocking, so a named pipe cannot hold the board up
OPEN_TRIES = 3  # a file replaced again and again is left out after this many opens
VNODE_NOTES = select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME
GONE_NOTES = select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME
BATCH = 64
DEFAULT_LIMIT = 4096
PATH_RING = "path"
EXIT_RING = "exit"

Ring = Tuple[str, object]


class _File(NamedTuple):
    path: str
    fd: int
    ident: int
    dev: int
    ino: int


def raise_file_limit(want: int = DEFAULT_LIMIT) -> int:
    """Raises the soft limit of open files to `want`, at most the hard one, never lowers it; returns the soft limit."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = want if hard == resource.RLIM_INFINITY else min(want, hard)
    if target <= soft:
        return soft
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except (OSError, ValueError):
        return soft
    return resource.getrlimit(resource.RLIMIT_NOFILE)[0]


def _close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass  # a descriptor of ours that is already closed: nothing left to release


def _file_id(stat_result: os.stat_result) -> Tuple[int, int]:
    return (stat_result.st_dev, stat_result.st_ino)


class Watcher:
    """Rings `on_path(path)` for a watched path that changed, vanished or was replaced, and `on_exit(pid)` for a watched
    process that ended or was already gone, once each.

    Both callbacks run only on the watcher's own thread, never while one of its locks is held, so a callback may call
    `set_paths` or `set_pids`. A callback must not raise, and must not call `start` or `stop`: `stop` waits for the thread
    that is running the callback, so `stop` must not be called under a lock that a callback takes (`set_paths` and
    `set_pids` are safe under it). Before `start` and after `stop`, `set_paths` answers with an empty set and `set_pids`
    does nothing; when `stop` has returned, no callback comes any more. If the thread has died, `set_paths` also answers
    with an empty set and opens nothing, until `stop` and `start` bring the watcher back.
    """

    def __init__(self, on_path: Callable[[str], None], on_exit: Callable[[int], None]) -> None:
        self._on_path = on_path
        self._on_exit = on_exit
        self._life = threading.Lock()
        self._lock = threading.Lock()
        self._running = False
        self._thread = None  # type: Optional[threading.Thread]
        self._kq = None  # type: Optional[select.kqueue]
        self._wake_r = -1
        self._wake_w = -1
        self._next_id = 1
        self._files = {}  # type: Dict[str, _File]
        self._by_id = {}  # type: Dict[int, _File]
        self._pids = {}  # type: Dict[int, int]
        self._gone = set()  # type: Set[int]
        self._owed = []  # type: List[Ring]

    # -------------------------------------------------------------- life
    def start(self) -> None:
        with self._life:
            if self._running:
                return
            kq = select.kqueue()
            ends = []  # type: List[int]
            try:
                ends.extend(os.pipe())
                for end in ends:
                    os.set_blocking(end, False)
                kq.control([select.kevent(ends[0], select.KQ_FILTER_READ, select.KQ_EV_ADD)], 0, 0)
                thread = threading.Thread(target=self._loop, args=(kq, ends[0]), name="board-watch", daemon=True)
                with self._lock:
                    self._kq, self._wake_r, self._wake_w, self._running = kq, ends[0], ends[1], True
                    self._thread = thread
                thread.start()
            except BaseException:
                with self._lock:
                    self._running = False
                    self._forget_all()
                    self._kq = self._thread = None
                kq.close()
                for end in ends:
                    _close(end)
                raise

    def stop(self) -> None:
        with self._life:
            with self._lock:
                if not self._running:
                    return
                self._running = False
                self._forget_all()
                kq, read_end, write_end, thread = self._kq, self._wake_r, self._wake_w, self._thread
                self._kq, self._thread = None, None
                self._wake()
            if thread is not None:
                thread.join()
            kq.close()
            _close(read_end)
            _close(write_end)

    def _forget_all(self) -> None:
        for watched in list(self._files.values()):
            self._drop(watched)
        self._pids.clear()
        self._gone.clear()
        self._owed = []

    def _wake(self) -> None:
        try:
            os.write(self._wake_w, b"x")
        except BlockingIOError:
            pass  # the pipe is full, so a wake-up is already waiting

    # -------------------------------------------------------------- what is watched
    def set_paths(self, paths: AbstractSet[str]) -> Set[str]:
        """Watches exactly `paths` and returns the ones that really are watched now."""
        with self._lock:
            if not self._running or self._thread is None or not self._thread.is_alive():
                return set()
            self._owed = [ring for ring in self._owed if ring[0] != PATH_RING or ring[1] in paths]
            for path in [path for path in self._files if path not in paths]:
                self._drop(self._files[path])
            return {path for path in paths if self._hold(path)}

    def set_pids(self, pids: AbstractSet[int]) -> None:
        """Watches exactly `pids`. Only a vanished process is read as "gone"; any other error is raised."""
        with self._lock:
            if not self._running:
                return
            self._owed = [ring for ring in self._owed if ring[0] != EXIT_RING or ring[1] in pids]
            self._gone.intersection_update(pids)
            for pid in [pid for pid in self._pids if pid not in pids]:
                self._unwatch_pid(pid)
            for pid in pids:
                if pid not in self._pids and pid not in self._gone:
                    self._watch_pid(pid)

    def _hold(self, path: str) -> bool:
        current = self._files.get(path)
        if current is not None:
            if self._same_file(path, current):
                return True
            self._drop(current)
            self._owed.append((PATH_RING, path))
            self._wake()
        return self._open(path)

    @staticmethod
    def _same_file(path: str, watched: _File) -> bool:
        try:
            return _file_id(os.stat(path)) == (watched.dev, watched.ino)
        except (OSError, ValueError):
            return False

    def _open(self, path: str) -> bool:
        for _attempt in range(OPEN_TRIES):
            try:
                fd = os.open(path, OPEN_FLAGS)
            except (OSError, ValueError):
                return False
            kept = False
            try:
                kept = self._attach(path, fd)
            except (OSError, ValueError):
                return False
            finally:
                if not kept:
                    _close(fd)
            if kept:
                return True
        return False

    def _attach(self, path: str, fd: int) -> bool:
        """Registers `fd`, then checks that `path` still names the file it opened; False means it was replaced."""
        ident = self._next_id
        self._next_id += 1
        flags = select.KQ_EV_ADD | select.KQ_EV_CLEAR
        self._kq.control([select.kevent(fd, select.KQ_FILTER_VNODE, flags, VNODE_NOTES, 0, ident)], 0, 0)
        opened, now = _file_id(os.fstat(fd)), _file_id(os.stat(path))
        if opened != now:
            return False
        watched = _File(path, fd, ident, opened[0], opened[1])
        self._files[path] = watched
        self._by_id[ident] = watched
        return True

    def _drop(self, watched: _File) -> None:
        del self._files[watched.path]
        del self._by_id[watched.ident]
        _close(watched.fd)

    def _watch_pid(self, pid: int) -> None:
        ident = self._next_id
        self._next_id += 1
        flags = select.KQ_EV_ADD | select.KQ_EV_ONESHOT
        try:
            self._kq.control([select.kevent(pid, select.KQ_FILTER_PROC, flags, select.KQ_NOTE_EXIT, 0, ident)], 0, 0)
        except ProcessLookupError:
            self._gone.add(pid)
            self._owed.append((EXIT_RING, pid))
            self._wake()
            return
        self._pids[pid] = ident

    def _unwatch_pid(self, pid: int) -> None:
        del self._pids[pid]
        try:
            self._kq.control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_DELETE)], 0, 0)
        except (FileNotFoundError, ProcessLookupError):
            pass  # it ended first, and a one-shot watch is gone once it has rung

    # -------------------------------------------------------------- the thread
    def _loop(self, kq: "select.kqueue", wake_r: int) -> None:
        while True:
            events = kq.control(None, BATCH, None)
            if any(event.filter == select.KQ_FILTER_READ for event in events):
                self._drain(wake_r)
            for event in events:
                alive, ring = self._take(event)
                if not alive:
                    return
                self._ring(ring)
            while True:
                alive, ring = self._take(None)
                if not alive:
                    return
                if ring is None:
                    break
                self._ring(ring)

    @staticmethod
    def _drain(wake_r: int) -> None:
        try:
            while os.read(wake_r, 4096):
                pass
        except BlockingIOError:
            pass  # the pipe is empty

    def _take(self, event: Optional["select.kevent"]) -> Tuple[bool, Optional[Ring]]:
        """(still running, the ring to make). An event is read now, not when it was fetched, so a path or process that has
        left the set in between rings nothing."""
        with self._lock:
            if not self._running:
                return False, None
            if event is not None:
                return True, self._read(event)
            return True, self._owed.pop(0) if self._owed else None

    def _read(self, event: "select.kevent") -> Optional[Ring]:
        if event.filter == select.KQ_FILTER_PROC:
            pid = event.ident
            if self._pids.get(pid) != event.udata:
                return None
            del self._pids[pid]
            self._gone.add(pid)
            return (EXIT_RING, pid)
        watched = self._by_id.get(event.udata)
        if watched is None:
            return None
        if event.fflags & GONE_NOTES:
            self._drop(watched)
        return (PATH_RING, watched.path)

    def _ring(self, ring: Optional[Ring]) -> None:
        if ring is None:
            return
        kind, value = ring
        if kind == PATH_RING:
            self._on_path(value)  # type: ignore[arg-type]
        else:
            self._on_exit(value)  # type: ignore[arg-type]
