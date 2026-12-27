"""What the session board knows about the cards on its page: what each card shows, and what a drop, a link choice
or a note would make of the saved state. `Board` takes what the engine has read (the session list, a folder, a
feature card's copy, GitHub's pull requests). It reads no file, starts no program and looks at no clock: the time
comes in as `now`. The rules live in stage.py, order.py and links.py; this file calls them and repeats none.

`state` is always replaced and never changed. Each `see_*` puts a new one in `board.state`; `drop`, `choose` and
`note` return one and leave the board as it was. The engine saves a returned state first and only then sets
`board.state` to it, so the board works with a `state` that was put there from outside.

Spec: docs/features/session-board.md, Contracts 1 to 3, the state.json paragraph of Contract 5, the checks of
Contract 6. Standard library only, Python 3.9.
"""

import copy
from typing import AbstractSet, Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple, Union

import links
import stage
import store
from links import Entry, FileFacts, Folder, Named
from order import Slot, arrange, next_free
from order import drop as order_drop
from stage import Card, Pulls
from store import Config
from view import Shown

RETURN_KEEPS_PIN_SECONDS = 900
AWAY_KEPT_SECONDS = 30 * 24 * 3600
NO_FILE = FileFacts(None, False)

Rec = Dict[str, Any]
Cards = Dict[str, Rec]
State = Dict[str, Any]

# Each refusal is a row of Contract 6's checks table: status, code, and a sentence that holds no name, ID or folder.
GONE = (404, "card_gone", "That card is no longer on the board.")
IS_DONE = (400, "bad_request", "That card is done, so it has no place number.")
MISFIT = (400, "bad_request", "That order does not fit the board.")


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        Exception.__init__(self, status, code, message)
        self.status, self.code, self.message = status, code, message


class Facts(NamedTuple):
    entry: Entry
    file: FileFacts
    judge: Optional[int]
    seen: Optional[int]  # the time of "at least"
    branch: Optional[str]
    named: Named
    card: Optional[Card]  # the last one given to see_card, also if it no longer counts


class Seen(NamedTuple):
    new: Set[str]
    changed: Set[str]
    moved: Set[str]  # another folder


class _Row(NamedTuple):
    stage: str
    steps: Optional[str]
    line: str
    still_runs: bool
    judge: bool
    pr: Optional[str]
    finish: Optional[int]
    since: Optional[int]
    since_kind: str
    link: Optional[str]
    card: Optional[Card]  # the feature card that counts, None if it was read for another link
    check_link: bool


class _Taken(NamedTuple):
    cards: Cards
    on_page: Dict[str, Entry]
    stayed: List[str]
    returned: List[str]


# ------------------------------------------------------------------ the records, from a read of the list

def _new_record(item: Entry) -> Rec:
    return {"name": item.name, "job": item.job, "pid": item.pid, "started": item.started,
            "sessions": [item.session], "folder_said": None, "link": None, "named": None, "pin": None, "gone": None}


def _known_record(rec: Rec, item: Entry, now: int) -> Rec:
    changes: Rec = {"name": item.name, "pid": item.pid, "started": item.started, "gone": None}
    if item.job is not None:
        changes["job"] = item.job
    if item.session not in rec["sessions"]:
        changes["sessions"] = rec["sessions"] + [item.session]
    if rec["gone"] is not None and now - rec["gone"] > RETURN_KEEPS_PIN_SECONDS:
        changes["pin"] = None
    return dict(rec, **changes)


def _without_old(cards: Cards, now: int) -> Cards:
    return {key: rec for key, rec in cards.items() if rec["gone"] is None or now - rec["gone"] <= AWAY_KEPT_SECONDS}


def _take_over(cards: Cards, entries: Sequence[Entry], now: int) -> _Taken:
    got = links.match(cards, entries)
    cards = dict(cards)
    on_page: Dict[str, Entry] = {}
    stayed: List[str] = []
    returned: List[str] = []
    for item, key in zip(entries, got):
        if key is None:
            key = store.new_id(cards)
            cards[key] = _new_record(item)
        else:
            (returned if cards[key]["gone"] is not None else stayed).append(key)
            cards[key] = _known_record(cards[key], item, now)
        on_page[key] = item
    return _Taken(cards, on_page, stayed, returned)


def _mark_left(cards: Cards, on_page: Mapping[str, Entry], now: int) -> Cards:
    return {key: dict(rec, gone=now) if key not in on_page and rec["gone"] is None else rec
            for key, rec in cards.items()}


def _settled_pins(cards: Cards, stayed: Sequence[str], returned: Sequence[str]) -> Dict[str, int]:
    """The pin of every pinned card on the page, no two alike. Cards that stayed keep theirs; a returned one whose
    number is taken gets the next one that no card on the page holds."""
    held = set(cards[key]["pin"] for key in [*stayed, *returned] if cards[key]["pin"] is not None)
    settled: Set[int] = set()
    pins: Dict[str, int] = {}
    for group in (stayed, returned):
        pinned = sorted((key for key in group if cards[key]["pin"] is not None), key=lambda k: (cards[k]["pin"], k))
        for key in pinned:
            number = cards[key]["pin"]
            if number in settled:
                number = next_free(number, held | settled)
            settled.add(number)
            pins[key] = number
    return pins


def _with_pins(cards: Cards, pins: Mapping[str, int]) -> Cards:
    return {key: dict(rec, pin=pins[key]) if key in pins else rec for key, rec in cards.items()}


# ------------------------------------------------------------------ the facts, from a read of the list

def _read_facts(before: Mapping[str, Facts], on_page: Mapping[str, Entry], files: Mapping[str, FileFacts],
                judges: Mapping[str, int], now: int, first_read: bool) -> Tuple[Dict[str, Facts], Seen]:
    facts: Dict[str, Facts] = {}
    new: Set[str] = set()
    changed: Set[str] = set()
    moved: Set[str] = set()
    for key, item in on_page.items():
        file = files.get(item.session, NO_FILE)
        judge = judges.get(item.session)
        old = before.get(key)
        if old is None:
            new.add(key)
            facts[key] = Facts(item, file, judge, None if first_read else now, None, Named(), None)
            continue
        was = (old.entry.status, old.entry.waiting_for, old.file.shell)
        is_changed = was != (item.status, item.waiting_for, file.shell)
        if is_changed:
            changed.add(key)
        if old.entry.cwd != item.cwd:
            moved.add(key)
        facts[key] = old._replace(entry=item, file=file, judge=judge, seen=now if is_changed else old.seen)
    return facts, Seen(new, changed, moved)


# ------------------------------------------------------------------ what a card shows

def _row(fact: Facts, rec: Rec, read_for: Optional[str], pulls: Optional[Pulls]) -> _Row:
    item = fact.entry
    judge = fact.judge is not None
    line, still = stage.line_of(item.status, item.waiting_for, fact.file.shell, judge)
    since, since_kind = stage.since_of(line, fact.file.since, fact.judge, fact.seen)
    link = links.linked(rec)
    card = fact.card if link is not None and read_for == link else None
    pull, finish = stage.pull_for(card.branch if card is not None else None, fact.branch, pulls)
    kind, steps = stage.stage_of(line, pull, link is not None, card)
    return _Row(kind, steps, line, still, judge, pull, finish, since, since_kind, link, card,
                links.asks(rec, fact.named, item.name))


def _slots(state: State, facts: Mapping[str, Facts], rows: Mapping[str, _Row]) -> List[Slot]:
    return [Slot(key, facts[key].entry.name, row.stage, row.finish, state["cards"][key]["pin"])
            for key, row in rows.items()]


def _ends_pin(key: str, rows: Mapping[str, _Row], unsettled: AbstractSet[str]) -> bool:
    return key in rows and key not in unsettled and rows[key].stage == stage.STAGE_DONE


def _without_done_pins(state: State, rows: Mapping[str, _Row], unsettled: AbstractSet[str]) -> State:
    cards = {key: dict(rec, pin=None) if _ends_pin(key, rows, unsettled) else rec for key, rec in state["cards"].items()}
    return dict(state, cards=cards)


def _shown(key: str, fact: Facts, rec: Rec, row: _Row) -> Shown:
    pin = None if row.stage == stage.STAGE_DONE else rec["pin"]
    return Shown(key, fact.entry.name, row.stage, row.steps, row.line, row.still_runs, row.judge, row.pr, row.since,
                 row.since_kind, pin, row.link, row.check_link)


def _check_drop(id: str, order: Sequence[str], rows: Mapping[str, _Row]) -> None:
    if len(set(order)) != len(order) or id not in order:
        raise Refused(*MISFIT)
    if id not in rows:
        raise Refused(*GONE)
    if rows[id].stage == stage.STAGE_DONE:
        raise Refused(*IS_DONE)


class Board:
    def __init__(self, config: Config, state: State) -> None:
        self.config = config  # Task 11 uses it
        self.state = state
        self.facts: Dict[str, Facts] = {}
        self.pulls: Optional[Pulls] = None
        self.hidden = 0
        self._has_read = False
        # The last branch that each folder gave, kept by folder so that a folder that does not answer keeps it.
        self._branch_of_cwd: Dict[str, Optional[str]] = {}
        # The link a card's feature card was read for. A card read for another link must not count: it would show
        # the stage and steps of a feature that the card no longer belongs to, and a wrong stage is a guess. It
        # goes with the card's facts when the card leaves the page.
        self._card_read_for: Dict[str, Optional[str]] = {}
        # A card that the list called new, changed or moved looks as its feature card was before that change, so
        # a Done stage seen before its own card is read is a guess and must not end its pin. see_card settles it.
        self._unsettled: Set[str] = set()

    def _page(self, state: State) -> List[str]:
        return [key for key in self.facts if key in state["cards"] and state["cards"][key]["gone"] is None]

    def _rows(self, state: State) -> Dict[str, _Row]:
        return {key: _row(self.facts[key], state["cards"][key], self._card_read_for.get(key), self.pulls)
                for key in self._page(state)}

    def _put(self, state: State) -> None:
        self.state = _without_done_pins(state, self._rows(state), self._unsettled)

    def unsettled(self) -> Set[str]:
        """The cards on the page whose feature card has not been read since the list said they are new, changed or
        moved."""
        return set(self._unsettled)

    def see_sessions(self, entries: Sequence[Entry], hidden: int, files: Mapping[str, FileFacts],
                     judges: Mapping[str, int], now: int) -> Seen:
        state = copy.deepcopy(self.state)
        taken = _take_over(_without_old(state["cards"], now), entries, now)
        cards = _mark_left(taken.cards, taken.on_page, now)
        state["cards"] = _with_pins(cards, _settled_pins(cards, taken.stayed, taken.returned))
        self.facts, seen = _read_facts(self.facts, taken.on_page, files, judges, now, not self._has_read)
        self._card_read_for = {key: link for key, link in self._card_read_for.items() if key in self.facts}
        self._unsettled = {key for key in self._unsettled | seen.new | seen.changed | seen.moved if key in self.facts}
        self.hidden = hidden
        self._has_read = True
        self._put(state)
        return seen

    def see_folder(self, id: str, folder: Folder) -> bool:
        if id not in self._page(self.state):
            return False
        state = copy.deepcopy(self.state)
        before = links.linked(state["cards"][id])
        fact = self.facts[id]
        cwd = fact.entry.cwd
        if folder.answered:
            self._branch_of_cwd[cwd] = folder.branch
            state["cards"][id] = links.observe(state["cards"][id], folder.named, fact.entry.name)
            facts = {k: f._replace(branch=folder.branch) if f.entry.cwd == cwd else f for k, f in self.facts.items()}
            facts[id] = facts[id]._replace(named=folder.named)
        else:
            facts = {**self.facts, id: fact._replace(branch=self._branch_of_cwd.get(cwd), named=Named())}
        self.facts = facts
        self._put(state)
        return links.linked(state["cards"][id]) != before

    def see_card(self, id: str, card: Optional[Card]) -> None:
        if id not in self._page(self.state):
            return
        state = copy.deepcopy(self.state)
        self.facts = {**self.facts, id: self.facts[id]._replace(card=card)}
        self._card_read_for[id] = links.linked(state["cards"][id])
        self._unsettled.discard(id)
        self._put(state)

    def see_pulls(self, pulls: Pulls) -> None:
        self.pulls = pulls
        self._put(copy.deepcopy(self.state))

    def shown(self) -> List[Shown]:
        rows = self._rows(self.state)
        listed = arrange(_slots(self.state, self.facts, rows), self.state["ranking"]["order"])
        return [_shown(key, self.facts[key], self.state["cards"][key], rows[key]) for key in listed]

    def merge(self) -> Optional[Dict[str, Any]]:
        branches: Set[str] = set()
        for key, row in self._rows(self.state).items():
            card_branch = row.card.branch if row.card is not None else None
            branches.update(b for b in (self.facts[key].branch, card_branch) if b is not None)
        return stage.merge_count(self.pulls, branches)

    def drop(self, id: str, order: Optional[Sequence[str]]) -> State:
        rows = self._rows(self.state)
        state = copy.deepcopy(self.state)
        if order is None:
            if id not in rows:
                raise Refused(*GONE)
            state["cards"][id]["pin"] = None
            return state
        _check_drop(id, order, rows)
        dropped = order_drop(_slots(self.state, self.facts, rows), self.state["ranking"]["order"], id, order)
        state["cards"] = {key: dict(rec, pin=dropped.pins.get(key)) if key in rows else rec
                          for key, rec in state["cards"].items()}
        state["ranking"]["order"] = list(dropped.ranked)
        if dropped.newer:
            state["ranking"]["given"] = {}
            state["ranking"]["open"] = []
        state["reset_at"] = None
        return state

    def choose(self, id: str, card: Union[str, bool, None]) -> State:
        if id not in self._page(self.state):
            raise Refused(*GONE)
        state = copy.deepcopy(self.state)
        rec = state["cards"][id]
        named, name = self.facts[id].named, self.facts[id].entry.name
        if card is True:
            state["cards"][id] = links.keep(rec, named, name)
            return state
        state["cards"][id] = links.take_back(rec, named, name) if card is None else links.pick(rec, card, named, name)
        state["reset_at"] = None
        return state

    def note(self, text: str) -> State:
        return dict(copy.deepcopy(self.state), focus=text, reset_at=None)
