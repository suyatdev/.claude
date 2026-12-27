"""What the session board wants to read, and when each wish falls due: pure arithmetic on a time that comes in as `now`.

A bell or a page writes a wish down (`ring_*`, `page_opened`, `choice`); the engine's `tick` asks which wishes are due
(`take_local`, `github_start`, `late_due`), does the reading, and writes what it learned back (`github_end`, `read_ended`,
`waits_after_list`). Nothing here starts a thread, takes a lock, opens a file or looks at a clock, so the caller guards
a `Plan` with its own lock.

The four waits are read from this module when they are used, so a suite may change them.
"""

from typing import Dict, Iterable, Optional, Set

SETTLE, BACKUP, GITHUB_GAP, LATE_BELL = 0.3, 300, 10, 5
INF = float("inf")
WHY_ORDER = ("start", "page", "choice", "bell", "backup")
LIST, FOLDERS, PULLS = "list", "folders", "pulls"
FULL_READS = (LIST, FOLDERS, PULLS)


class Wish:
    """What the next local read is for. `pids` are the processes that rang (a session file or an exit); `rings` holds the
    time of the last ring of each session file among them."""

    def __init__(self) -> None:
        self.list = False
        self.full = False
        self.pids: Set[int] = set()
        self.rings: Dict[int, float] = {}
        self.names: Set[str] = set()
        self.chosen: Set[str] = set()
        self.why: Set[str] = set()

    def reason(self) -> str:
        return next(word for word in WHY_ORDER if word in self.why)

    def absorb(self, newer: "Wish") -> None:
        """Adds what `newer` was asked for; a ring time of `newer` wins."""
        self.list, self.full = self.list or newer.list, self.full or newer.full
        self.pids |= newer.pids
        self.rings.update(newer.rings)
        self.names |= newer.names
        self.chosen |= newer.chosen
        self.why |= newer.why

    def last_ring(self, among: Set[int]) -> Optional[float]:
        times = [when for pid, when in self.rings.items() if pid in among]
        return max(times) if times else None


class Plan:
    def __init__(self) -> None:
        self.pages = 0
        self._wish = Wish()
        self._wish_due: Optional[float] = None
        self._github_due: Optional[float] = None
        self._github_started: Optional[float] = None
        self._github_running = False
        self._github_why = "page"
        self._last_full: Dict[str, Optional[float]] = {kind: None for kind in FULL_READS}
        self._rung: Dict[int, float] = {}
        self._late: Dict[int, float] = {}
        self._previous_list: Optional[float] = None  # when the list read before the latest one was started
        self._this_list: Optional[float] = None

    # ------------------------------------------------------------------ the local read
    def _ask(self, why: str, due: float) -> None:
        self._wish.why.add(why)
        self._wish_due = due if self._wish_due is None else min(self._wish_due, due)

    def begin(self, now: float) -> None:
        self._wish.list = self._wish.full = True
        self._ask("start", now)

    def ring_list(self, now: float) -> None:
        self._wish.list = True
        self._ask("bell", now + SETTLE)

    def _ring_process(self, pid: int, now: float) -> None:
        self.ring_list(now)
        self._wish.pids.add(pid)
        self._rung[pid] = now
        self._late.pop(pid, None)

    def ring_session(self, pid: int, now: float) -> None:
        self._ring_process(pid, now)
        self._wish.rings[pid] = now

    def ring_exit(self, pid: int, now: float) -> None:
        self._ring_process(pid, now)

    def ring_card(self, name: str, now: float) -> None:
        self._wish.names.add(name)
        self._ask("bell", now + SETTLE)

    def choice(self, card: str, now: float) -> None:
        self._wish.chosen.add(card)
        self._ask("choice", now)

    def page_opened(self, now: float) -> None:
        self.pages += 1
        self._wish.list = self._wish.full = True
        self._ask("page", now)
        self._want_github(now, "page")

    def page_closed(self) -> None:
        self.pages = max(0, self.pages - 1)

    def backups(self, now: float) -> None:
        """While a page is open, each kind of full read that ended BACKUP seconds ago or more becomes a wish. GitHub's
        is left alone while a request runs: its BACKUP seconds start again when that request has ended."""
        if not self.pages:
            return
        if self._is_old(LIST, now):
            self._wish.list = True
            self._ask("backup", now)
        if self._is_old(FOLDERS, now):
            self._wish.full = True
            self._ask("backup", now)
        if self._is_old(PULLS, now) and not self._github_running:
            self._want_github(now, "backup")

    def _is_old(self, kind: str, now: float) -> bool:
        last = self._last_full[kind]
        return last is not None and (last > now or now - last >= BACKUP)

    def take_local(self, now: float) -> Optional[Wish]:
        """The wish, if it is due, and a new empty one in its place: a bell from now on causes one more read."""
        if self._wish_due is None or now < self._wish_due:
            return None
        taken = self._wish
        self._wish, self._wish_due = Wish(), None
        return taken

    def put_back(self, lost: Wish, failed: float, pause: float) -> None:
        """A read of `lost` failed at `failed`: it is due again `pause` seconds later, together with what was asked since.
        For the backups it ended the kinds of full read it was for, so none comes before that retry."""
        for kind, wanted in ((LIST, lost.list), (FOLDERS, lost.full)):
            if wanted:
                self.read_ended(kind, failed)
        lost.absorb(self._wish)
        self._wish = lost
        retry_at = failed + pause
        self._wish_due = retry_at if self._wish_due is None else min(self._wish_due, retry_at)

    def read_ended(self, kind: str, ended: float) -> None:
        self._last_full[kind] = ended

    # ------------------------------------------------------------------ GitHub
    def _want_github(self, now: float, why: str) -> None:
        """A request waits for its gap, but a gap that starts in the future (the clock was set back) holds nothing back.
        A request already written down keeps its time unless this one is earlier."""
        started = self._github_started
        due = now if started is None or started > now else max(now, started + GITHUB_GAP)
        first = self._github_due is None
        if first or due < self._github_due:
            self._github_due = due
        if first or why == "page":
            self._github_why = why

    def github_start(self, now: float) -> Optional[str]:
        """The reason for a request that is due now, or None. One at a time, so none while one runs."""
        if self._github_due is None or now < self._github_due or self._github_running:
            return None
        self._github_running, self._github_started, self._github_due = True, now, None
        return self._github_why

    def github_end(self, ended: float) -> None:
        """A wish that came while the request ran keeps its own time and can start only from now on."""
        self._github_running = False
        self._last_full[PULLS] = ended

    # ------------------------------------------------------------------ late bells
    def list_started(self, now: float) -> None:
        self._previous_list, self._this_list = self._this_list, now

    def waits_after_list(self, changed: Iterable[int], on_page: Set[int], ended: float) -> None:
        """A process whose status changed, and that has not rung since the list before this one was started, waits for
        its ring until `ended` plus LATE_BELL. Only processes that are still on the page keep a wait or a ring time."""
        for pid in changed:
            if self._previous_list is not None and self._rung.get(pid, -INF) < self._previous_list:
                self._late[pid] = ended + LATE_BELL
        self._late = {pid: due for pid, due in self._late.items() if pid in on_page}
        self._rung = {pid: when for pid, when in self._rung.items() if pid in on_page}

    def late_due(self, now: float) -> bool:
        """True if a wait for a ring has run out; those waits are over."""
        over = [pid for pid, due in self._late.items() if now >= due]
        for pid in over:
            del self._late[pid]
        return bool(over)

    # ------------------------------------------------------------------ the clock
    def next(self, now: float) -> float:
        """Seconds until the next due thing, never below 0, INF if there is none."""
        times = list(self._late.values())
        if self._wish_due is not None:
            times.append(self._wish_due)
        if self._github_due is not None and not self._github_running:
            times.append(self._github_due)
        if self.pages:
            asked = self._github_running or self._github_due is not None
            times.extend(last + BACKUP for kind, last in self._last_full.items()
                         if last is not None and not (kind == PULLS and asked))
        return max(0.0, min(times) - now) if times else INF
