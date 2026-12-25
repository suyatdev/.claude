"""The rules of Contract 2 of the session board: which session list entry is which card, which feature card a
folder names, what a read of the folder does to a card's record, what his pick and "Check link" do, and which
copy of a feature card answers. Pure functions over plain values: no file, no command, no clock. A record that
goes in is never changed; a new one comes out, equal to it when nothing changes, and every key it holds stays.

Spec: docs/features/session-board.md, Contract 2 and, in Contract 5, the paragraph on state.json.
Standard library only, Python 3.9.
"""

import copy
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple, Union

from stage import PHASE_PLANNING, PHASES, Card

BY_BRANCH = "branch"
BY_CHANGE = "change"
NO_CARD_PICK = False  # `link.card` for "No card"

Rec = Dict[str, Any]


class Entry(NamedTuple):
    pid: Optional[int]
    started: int
    session: str
    cwd: str
    name: str
    status: Optional[str]
    waiting_for: Optional[str]
    job: Optional[str]


class FileFacts(NamedTuple):
    since: Optional[int]
    shell: bool


class Named(NamedTuple):
    card: Optional[str] = None
    by: Optional[str] = None  # branch, change
    phase: Optional[str] = None


class Folder(NamedTuple):
    answered: bool
    top: Optional[str]
    branch: Optional[str]
    named: Named


class Copy(NamedTuple):
    tree: str
    card: Optional[Card]


# ------------------------------------------------------------------ which entries are shown

def _under(cwd: str, folder: str) -> bool:
    here = cwd.casefold()
    top = folder.casefold().rstrip("/")
    return here == top or here.startswith(top + "/")


def on_page(entries: Sequence[Entry], folders: Sequence[str]) -> Tuple[List[Entry], int]:
    shown: List[Entry] = []
    hidden = 0
    for item in entries:
        if not any(_under(item.cwd, folder) for folder in folders):
            continue
        if item.pid is None:
            hidden += 1
        else:
            shown.append(item)
    return shown, hidden


# ------------------------------------------------------------------ which entry is which card

def _by_job(rec: Rec, item: Entry) -> bool:
    return item.job is not None and rec["job"] == item.job


def _by_process(rec: Rec, item: Entry) -> bool:
    return item.pid is not None and rec["pid"] == item.pid and rec["started"] == item.started


def _by_session(rec: Rec, item: Entry) -> bool:
    return item.session in rec["sessions"]


_SIGNS: Tuple[Callable[[Rec, Entry], bool], ...] = (_by_job, _by_process, _by_session)


def _claim(cards: Mapping[str, Rec], entries: Sequence[Entry], sign: Callable[[Rec, Entry], bool],
           got: List[Optional[str]], taken: set) -> None:
    for index, item in enumerate(entries):
        if got[index] is not None:
            continue
        for key, rec in cards.items():
            if key not in taken and sign(rec, item):
                got[index] = key
                taken.add(key)
                break


def _claim_by_name(cards: Mapping[str, Rec], entries: Sequence[Entry],
                   got: List[Optional[str]], taken: set) -> None:
    for index, item in enumerate(entries):
        if got[index] is not None:
            continue
        fits = [key for key, rec in cards.items() if key not in taken and rec["name"] == item.name]
        if len(fits) == 1:
            got[index] = fits[0]
            taken.add(fits[0])


def match(cards: Mapping[str, Rec], entries: Sequence[Entry]) -> List[Optional[str]]:
    got: List[Optional[str]] = [None] * len(entries)
    taken: set = set()
    for sign in _SIGNS:
        _claim(cards, entries, sign, got, taken)
    _claim_by_name(cards, entries, got, taken)
    return got


# ------------------------------------------------------------------ which feature card the folder names

def folder_names(branch: Optional[str], cards: Mapping[str, Card], changed: Sequence[str],
                 is_main: bool) -> Named:
    on_branch = [name for name, card in cards.items() if branch is not None and card.branch == branch]
    if len(on_branch) == 1:
        return Named(on_branch[0], BY_BRANCH, cards[on_branch[0]].phase)
    distinct = list(dict.fromkeys(changed))
    if is_main or len(distinct) != 1:
        return Named()
    card = cards.get(distinct[0])
    return Named(distinct[0], BY_CHANGE, card.phase if card is not None else None)


# ------------------------------------------------------------------ what a read of the folder does

def _with(rec: Rec, **changes: Any) -> Rec:
    got = copy.deepcopy(rec)
    got.update(changes)
    return got


def _has_pick(rec: Rec) -> bool:
    return rec["link"] is not None


def _plans_another(named: Named, picked: Union[str, bool, None]) -> bool:
    return named.card is not None and named.phase == PHASE_PLANNING and named.card != picked


def _over(named: Named, picked: Union[str, bool]) -> Optional[str]:
    return named.card if _plans_another(named, picked) else None


def observe(rec: Rec, named: Named, name: str) -> Rec:
    card = named.card
    if card is None:
        return copy.deepcopy(rec)
    new_card = card != rec["folder_said"]
    if named.by == BY_BRANCH and new_card:
        return _with(rec, folder_said=card, link=None, named=name)
    if _has_pick(rec):
        return copy.deepcopy(rec)
    if named.by == BY_CHANGE and new_card:
        return _with(rec, folder_said=card, named=name)
    if not new_card:
        return _with(rec, named=name)
    return copy.deepcopy(rec)


def pick(rec: Rec, card: Union[str, bool], named: Named, name: str) -> Rec:
    return _with(rec, link={"card": card, "over": _over(named, card)}, named=name)


def keep(rec: Rec, named: Named, name: str) -> Rec:
    if _has_pick(rec):
        card = rec["link"]["card"]
        return _with(rec, link={"card": card, "over": _over(named, card)}, named=name)
    if rec["folder_said"] is not None:
        return _with(rec, named=name)
    return copy.deepcopy(rec)


def take_back(rec: Rec, named: Named, name: str) -> Rec:
    said = named.card if named.card is not None else rec["folder_said"]
    return _with(rec, link=None, folder_said=said, named=name if said is not None else rec["named"])


def linked(rec: Rec) -> Optional[str]:
    if _has_pick(rec):
        return rec["link"]["card"] or None
    return rec["folder_said"]


# ------------------------------------------------------------------ "Check link"

def asks(rec: Rec, named: Named, name: str) -> bool:
    renamed = name != rec["named"]
    if _has_pick(rec):
        return _asks_under_pick(rec["link"], named, renamed)
    if rec["folder_said"] is not None:
        return renamed and named.card != rec["folder_said"]
    return False


def _asks_under_pick(link: Dict[str, Any], named: Named, renamed: bool) -> bool:
    new_planning = _plans_another(named, link["card"]) and named.card != link["over"]
    if link["card"] is NO_CARD_PICK:
        return new_planning or (_plans_another(named, link["card"]) and renamed)
    return renamed or new_planning


def own_copy_answers(rec: Rec, named: Named) -> bool:
    return not _has_pick(rec) and named.card is not None


# ------------------------------------------------------------------ which copy answers

def _rank(card: Card) -> Tuple[int, int, int, bool]:
    phase = PHASES.index(card.phase) + 1 if card.phase in PHASES else 0
    return phase, card.ticked, card.left, card.branch is not None


def best_copy(copies: Sequence[Copy]) -> Optional[Copy]:
    best: Optional[Copy] = None
    for copy_ in copies:
        if copy_.card is None:
            continue
        if best is None or best.card is None or _rank(copy_.card) > _rank(best.card):
            best = copy_
    return best
