"""The last gate before the session board's object reaches a browser.

`build` is the one place that decides what a browser may see: it makes the object of Contract 6 of
docs/features/session-board.md, field by field, by name. Nothing is copied as a whole record, so a field that is added
to the state, to a source's health or to a `Shown` later stays out until someone puts it here on purpose. It reads no
file, starts no program and looks at no clock.

`clean_name` is the rule for a session's name. The names of feature cards (`link`) and the focus note are not cleaned:
the page sends the first back, and the second is his own text.
"""

import unicodedata
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

NAME_LIMIT = 60
# Cc controls, Cs halves of an emoji, Zl and Zp line and paragraph separators.
REMOVED_CATEGORIES = frozenset(("Cc", "Cs", "Zl", "Zp"))
# The direction-changing characters, as inclusive ranges: ALM, LRM and RLM, the embeddings and overrides, the isolates.
DIRECTION_RANGES: Tuple[Tuple[int, int], ...] = (
    (0x061C, 0x061C),
    (0x200E, 0x200F),
    (0x202A, 0x202E),
    (0x2066, 0x2069),
)


class Shown(NamedTuple):
    id: str
    name: str
    stage: str
    steps: Optional[str]
    line: str
    still_runs: bool
    judge: bool
    pr: Optional[str]
    since: Optional[int]
    since_kind: str
    pin: Optional[int]
    link: Optional[str]
    check_link: bool


def _removed(char: str) -> bool:
    code = ord(char)
    if any(first <= code <= last for first, last in DIRECTION_RANGES):
        return True
    return unicodedata.category(char) in REMOVED_CATEGORIES


def clean_name(name: str) -> str:
    # U+200D and U+FE0F are not removed: they join the parts of one emoji. A half of an emoji (Cs) must go, because
    # JSON can carry it but UTF-8 cannot. The cut comes after the cleaning, so removed characters take no room.
    return "".join(char for char in name if not _removed(char))[:NAME_LIMIT]


def _card(card: Shown) -> Dict[str, Any]:
    return {
        "id": card.id,
        "name": clean_name(card.name),
        "stage": card.stage,
        "steps": card.steps,
        "line": card.line,
        "still_runs": card.still_runs,
        "judge": card.judge,
        "pr": card.pr,
        "since": card.since,
        "since_kind": card.since_kind,
        "pin": card.pin,
        "link": card.link,
        "check_link": card.check_link,
    }


def _source(read: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": read["ok"], "at": read["at"]}


def _health(health: Dict[str, Any]) -> Dict[str, Any]:
    ping = health["ping"]  # the only source that may be None: it is until GitHub's bell ships
    return {
        "sessions": _source(health["sessions"]),
        "bell": _source(health["bell"]),
        "github": _source(health["github"]),
        "ping": None if ping is None else _source(ping),
        "judges": _source(health["judges"]),
    }


def _ranking(ranking: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "state": ranking["state"],
        "at": ranking["at"],
        "calls_today": ranking["calls_today"],
        "tokens_today": ranking["tokens_today"],
    }


def _merge(merge: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if merge is None:
        return None
    return {"count": merge["count"], "no_card": merge["no_card"], "at_least": merge["at_least"]}


def build(now: int, state: Dict[str, Any], health: Dict[str, Any], ranking: Dict[str, Any],
          merge: Optional[Dict[str, Any]], hidden: int, missed: Optional[int],
          cards: Sequence[Shown]) -> Dict[str, Any]:
    shown_cards: List[Dict[str, Any]] = [_card(card) for card in cards]
    return {
        "now": now,
        "reset_at": state["reset_at"],
        "health": _health(health),
        "focus": state["focus"],
        "ranking": _ranking(ranking),
        "merge": _merge(merge),
        "hidden": hidden,
        "missed_pings": missed,
        "cards": shown_cards,
    }
