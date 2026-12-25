"""The order of the cards on the session board, and what dropping a card does to it. Pure functions over plain
values: no file, no clock. Nothing here changes an argument; each function returns a new list or tuple.

Spec: docs/features/session-board.md, Contract 3 ("the order"). Standard library only, Python 3.9.

The list, from the top: active cards in Claude's order, then those it has not ranked yet by stage and name;
then merged cards, newest finish first; then Done cards, newest finish first. A pin is a place number among
the first two groups; a Done card has none. Imports only the stage names from stage.py, beside it.
"""

from typing import AbstractSet, Dict, List, NamedTuple, Optional, Sequence, Set

from stage import STAGE_BUILDING, STAGE_DONE, STAGE_MERGED, STAGE_NO_CARD, STAGE_PLANNING, STAGE_PR_OPEN, \
    STAGE_REVIEW

# Cards Claude has not ranked yet stand in this order of stages (S1, S6, S3, S2, S7 of Contract 1).
UNRANKED_STAGE_ORDER = (STAGE_PR_OPEN, STAGE_REVIEW, STAGE_BUILDING, STAGE_PLANNING, STAGE_NO_CARD)
FIRST_PLACE = 1


class Slot(NamedTuple):
    id: str
    name: str
    stage: str
    finish: Optional[int]
    pin: Optional[int]


class Dropped(NamedTuple):
    ranked: List[str]        # the list he saw, without the cards that have gone or turned Done
    pins: Dict[str, int]     # every pin on the board after the drop, by card ID
    newer: bool              # the board had another order of the cards that both lists hold


def _is_active(card: Slot) -> bool:
    return card.stage not in (STAGE_DONE, STAGE_MERGED)


def _unranked_key(card: Slot):
    # A stage this file has no place for goes after the known ones rather than failing.
    known = UNRANKED_STAGE_ORDER.index(card.stage) if card.stage in UNRANKED_STAGE_ORDER \
        else len(UNRANKED_STAGE_ORDER)
    return known, card.name, card.id


def _finish_key(card: Slot):
    return -(card.finish or 0), card.name, card.id


def active(cards: Sequence[Slot], ranked: Sequence[str]) -> List[str]:
    """Group 1 alone, without pins: Claude's order, then the cards it has not ranked, by stage and name."""
    place_in_ranking: Dict[str, int] = {}
    for index, card_id in enumerate(ranked):
        place_in_ranking.setdefault(card_id, index)
    live = [card for card in cards if _is_active(card)]
    ranked_cards = sorted((c for c in live if c.id in place_in_ranking), key=lambda c: place_in_ranking[c.id])
    unranked_cards = sorted((c for c in live if c.id not in place_in_ranking), key=_unranked_key)
    return [card.id for card in ranked_cards + unranked_cards]


def _pinned_places(numbered: Sequence[str], by_id: Dict[str, Slot]) -> Dict[int, str]:
    """Place -> card ID for the pinned cards, placed from the bottom up.

    A number beyond the end of the list cannot be kept, so each pin, from the highest number down, takes the
    lower of its own number and the place above the one given before it. That is what makes a short list put
    the pins last in the order of their numbers, and what lets them come back when the list grows again.
    """
    pinned = sorted((by_id[i] for i in numbered if by_id[i].pin is not None and by_id[i].pin >= FIRST_PLACE),
                    key=lambda c: (-(c.pin or 0), c.id))
    places: Dict[int, str] = {}
    limit = len(numbered)
    for card in pinned:
        place = min(card.pin or 0, limit)
        places[place] = card.id
        limit = place - 1
    return places


def arrange(cards: Sequence[Slot], ranked: Sequence[str]) -> List[str]:
    """All IDs from the top: the numbered cards with their pins held, then the Done ones."""
    by_id = {card.id: card for card in cards}
    merged = [c.id for c in sorted((c for c in cards if c.stage == STAGE_MERGED), key=_finish_key)]
    done = [c.id for c in sorted((c for c in cards if c.stage == STAGE_DONE), key=_finish_key)]
    numbered = active(cards, ranked) + merged
    places = _pinned_places(numbered, by_id)
    pinned_ids = set(places.values())
    free = iter(card_id for card_id in numbered if card_id not in pinned_ids)
    listed = [places[place] if place in places else next(free)
              for place in range(FIRST_PLACE, len(numbered) + FIRST_PLACE)]
    return listed + done


def next_free(pin: int, taken: AbstractSet[int]) -> int:
    """The number itself if nobody holds it, else the next one up that nobody holds."""
    number = pin
    while number in taken:
        number += 1
    return number


def _places_in(seen: Sequence[str]) -> Dict[str, int]:
    places: Dict[str, int] = {}
    for index, card_id in enumerate(seen):
        places.setdefault(card_id, index + FIRST_PLACE)
    return places


def _renumbered_pins(cards: Sequence[Slot], dropped: str, places: Dict[str, int]) -> Dict[str, int]:
    """The dropped card and every pinned card that his list holds take their place there. A pinned card that
    his list does not hold (it came back, or he never saw it) keeps its number, or the next free one if his
    list has taken it. "Free" counts the numbers of the other such cards too, so a free number stays."""
    pinned = sorted((c for c in cards if c.stage != STAGE_DONE and c.pin is not None and c.id != dropped),
                    key=lambda c: (c.pin or 0, c.id))
    pins = {dropped: places[dropped]}
    outside = []
    for card in pinned:
        if card.id in places:
            pins[card.id] = places[card.id]
        else:
            outside.append(card)
    from_list = set(pins.values())
    reserved: Set[int] = from_list | set(c.pin or 0 for c in outside)
    for card in outside:
        number = card.pin or 0
        if number in from_list:
            number = next_free(number, reserved)
            reserved.add(number)
        pins[card.id] = number
    return pins


def _is_newer(cards: Sequence[Slot], ranked: Sequence[str], dropped: str, seen: Sequence[str]) -> bool:
    """Do the active cards that both lists hold, without the dropped one, stand in another order on the board
    (the list as shown, pins included) than in his?"""
    both = set(c.id for c in cards if _is_active(c)) & set(seen)
    both.discard(dropped)
    on_board = [i for i in arrange(cards, ranked) if i in both]
    in_his = [i for i in seen if i in both]
    return on_board != in_his


def drop(cards: Sequence[Slot], ranked: Sequence[str], dropped: str, seen: Sequence[str]) -> Dropped:
    """He let go of `dropped` in the list `seen`. `cards` is the board now, `ranked` its ranking; his list wins."""
    places = _places_in(seen)
    if dropped not in places:
        raise ValueError("the dropped card is not in the list he saw")
    live = set(c.id for c in cards if c.stage != STAGE_DONE)
    return Dropped(
        ranked=[card_id for card_id in seen if card_id in live],
        pins=_renumbered_pins(cards, dropped, places),
        newer=_is_newer(cards, ranked, dropped, seen),
    )
