#!/usr/bin/env python3
"""Tests for session-board/order.py, the order of the cards on the board.
Run: /usr/bin/python3 -I session-board/order.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, "Contract 3 -- the order", and the "Order" bullet under Tests.
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 3, "Tests: order.test.py".

What is pinned here:
  * the order of the groups: Claude's ranking, then stage and name, then merged, then Done;
  * a pin is a place number: it holds while others come, go and change order, and a list that is
    too short puts the pins last, in the order of their numbers;
  * a drop: its numbers are places in the list the person SAW, not in the list the board has now;
  * one random test: 20,000 drops that arrive on a list that has gone stale.

A new state after a drop is made by the test itself: the pins of the Dropped value go onto the
slots, its ranking goes to arrange(). A Slot whose stage is `done` has no pin; where a card turns
Done, the test takes the pin off by hand, as the model will.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Standard library only. Run with -I, so Python does not add this folder to sys.path: the suite adds it
itself, at the END of the path.
"""

import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
from testkit import expect, test  # noqa: E402

import order  # noqa: E402  (a missing order.py is ModuleNotFoundError, and the whole suite is red)
from order import Slot  # noqa: E402

ACTIVE_STAGES = ("pr_open", "review", "building", "planning", "no_card")
RANDOM_SEED = 20261224
RANDOM_ROUNDS = 20000
RANDOM_NAMES = ("Alpha", "Bravo", "Charlie", "Delta")
MAX_CARDS = 9
MIN_CARDS = 3
# Floors for how often each kind of change must really have happened. Measured with a reference
# implementation, then lowered to about a third: a different but correct implementation cannot trip
# them, and a test that stopped exercising a change cannot pass.
FLOORS = {
    "orders": 3000, "other_drops": 3000, "releases": 1000, "ticks": 800, "adds": 800,
    "new_cards": 600, "returns": 600, "leaves": 1300,
    "final_drops": 15000, "only_order_checked": 3000, "nothing_changed_checked": 700, "pinned_cards_in_only_order": 10000,
    "changed_checked": 3000, "leave_close_up_checked": 1700, "pins_outside_seen": 300,
    "pin_numbers_taken": 100,
}


def slot(cid, stage="planning", finish=None, pin=None, name=None):
    return Slot(cid, cid if name is None else name, stage, finish, pin)


def with_pins(cards, pins):
    """The cards after a drop: the pins of the Dropped value on them, none on a Done card."""
    return tuple(c._replace(pin=None if c.stage == "done" else pins.get(c.id)) for c in cards)


def ids(cards):
    return [c.id for c in cards]


# ---------------------------------------------------------------- order of the groups

@test("order: ranked, then by stage and name, then merged, then Done, each newest finish first")
def _order_of_groups():
    cards = (
        # ranked ones: Claude's order wins over stage and name
        slot("r1", "planning", name="Zulu"),
        slot("r2", "no_card", name="Yankee"),
        # not ranked: S1, S6, S3, S2, S7, each against the order of their names
        slot("s7", "no_card", name="Aaa"),
        slot("s2", "planning", name="Bbb"),
        slot("s3", "building", name="Ccc"),
        slot("s6", "review", name="Ddd"),
        slot("s1", "pr_open", name="Eee"),
        # the same stage: by name, and the same name by ID
        slot("z9", "building", name="Apple"),
        slot("a1", "building", name="Apple"),
        slot("b0", "building", name="Berry"),
        # merged: newest finish first, the same finish by name, then by ID
        slot("m1", "merged", finish=300, name="Kiwi"),
        slot("m2", "merged", finish=400, name="Kiwi"),
        slot("m9", "merged", finish=500, name="Kiwi"),
        slot("m3", "merged", finish=100, name="Mango"),
        slot("m4", "merged", finish=100, name="Mango"),
        slot("m5", "merged", finish=100, name="Lime"),
        # Done: newest finish first, below the merged ones however new they are
        slot("d1", "done", finish=900),
        slot("d2", "done", finish=700),
        slot("d3", "done", finish=800),
    )
    # Claude's list has a card nobody has any more, and the ID of a merged card: neither moves anything
    ranked = ["ghost", "r2", "m1", "r1"]
    group_one = ["r2", "r1", "s1", "s6", "a1", "z9", "b0", "s3", "s2", "s7"]
    whole = group_one + ["m9", "m2", "m1", "m5", "m3", "m4"] + ["d1", "d3", "d2"]
    expect(order.active(cards, ranked) == group_one, "active:", order.active(cards, ranked))
    expect(order.arrange(cards, ranked) == whole, "arrange:", order.arrange(cards, ranked))
    # the order in which the cards are handed over changes nothing
    expect(order.arrange(tuple(reversed(cards)), ranked) == whole, "reversed input")
    # active() is group 1 alone, without pins: a pin on a merged card and on a ranked one change nothing
    pinned = tuple(c._replace(pin=2) if c.id == "m9" else c._replace(pin=1) if c.id == "s2" else c for c in cards)
    expect(order.active(pinned, ranked) == group_one, "active with pins:", order.active(pinned, ranked))
    # a list with no ranking at all: by stage, then name
    no_ranking = order.active(cards, [])
    expect(no_ranking == ["s1", "s6", "a1", "z9", "b0", "s3", "s2", "r1", "s7", "r2"],
           "no ranking:", no_ranking)
    expect(order.arrange((), []) == [], "no cards at all")
    # the ranking handed over is left as it was
    expect(ranked == ["ghost", "r2", "m1", "r1"], "the ranking was changed:", ranked)


# ---------------------------------------------------------------- pins

@test("pins: a place number holds while others come, go and change order")
def _pins_hold():
    a, b, c = slot("A", "building"), slot("B", "building", pin=2), slot("C", "building")
    ranked = ["A", "B", "C"]
    first = order.arrange((a, b, c), ranked)
    expect(first == ["A", "B", "C"] and first.index("B") == 1, "start:", first)
    # a new card comes (not ranked yet): B is still at 2
    d = slot("D", "planning")
    second = order.arrange((a, b, c, d), ranked)
    expect(second == ["A", "B", "C", "D"], "a card came:", second)
    # A is gone: the others close up around B
    third = order.arrange((b, c, d), ranked)
    expect(third == ["C", "B", "D"], "A gone:", third)
    # another order from Claude: B is still at 2
    fourth = order.arrange((b, c, d), ["D", "C", "B"])
    expect(fourth == ["D", "B", "C"], "another order:", fourth)
    # and a card that arrives with a better stage does not move B either
    e = slot("E", "pr_open")
    fifth = order.arrange((b, c, d, e), ["D", "C", "B"])
    expect(fifth == ["D", "B", "C", "E"], "a pr_open card came:", fifth)
    expect(all(x.index("B") == 1 for x in (first, second, third, fourth)), "B left place 2")


@test("pins: a shorter list puts them last, in the order of their numbers, until it grows again")
def _pins_short_list():
    ranked = ["A", "B", "C", "D", "E"]
    a = slot("A", "building")
    b3 = slot("B", "building", pin=3)
    c5 = slot("C", "building", pin=5)
    # 3 cards: the number 5 is beyond the list, so it takes the last place and 3 the one above it
    short = order.arrange((a, b3, c5), ranked)
    expect(short == ["A", "B", "C"], "short list:", short)
    # the numbers the other way round: the order of the numbers decides, not the order of the cards
    b5 = slot("B", "building", pin=5)
    c3 = slot("C", "building", pin=3)
    swapped = order.arrange((a, b5, c3), ranked)
    expect(swapped == ["A", "C", "B"], "numbers swapped:", swapped)
    # 4 cards: still too short for 5, and 3 fits
    four = order.arrange((a, b3, c5, slot("D", "building")), ranked)
    expect(four == ["A", "D", "B", "C"], "four cards:", four)
    # 5 cards: both are back at 3 and 5, the same Slot values as before
    grown = order.arrange((a, b3, c5, slot("D", "building"), slot("E", "building")), ranked)
    expect(grown == ["A", "D", "B", "E", "C"], "grown:", grown)
    expect(grown.index("B") == 2 and grown.index("C") == 4, "places:", grown)
    # a number from beyond the list pushes the pin inside it up by one
    two_pins = order.arrange((a, slot("B", "building", pin=2), c5), ranked)
    expect(two_pins == ["A", "B", "C"], "2 and 5 in three places:", two_pins)
    # pins that fit are not moved at all
    fits = order.arrange((slot("A", "building", pin=4), slot("B", "building", pin=2), slot("C", "building"),
                          slot("D", "building"), slot("E", "building")), ranked)
    expect(fits == ["C", "B", "D", "A", "E"], "pins 4 and 2 in five places:", fits)


# ---------------------------------------------------------------- the scenarios

@test("scenario: Claude ranks while he drags, and the pin holds")
def _scenario_ranks_while_dragging():
    a, b, c, d = (slot(x, "building") for x in "ABCD")
    cards = (a, b, c, d)
    # his screen shows A, B, C, D; Claude's new order D, C, B, A arrives while he drags A
    board_ranked = ["D", "C", "B", "A"]
    expect(order.arrange(cards, board_ranked) == ["D", "C", "B", "A"], "the board has Claude's order")
    seen = ["B", "C", "A", "D"]  # he drops A on place 3 of the list he saw
    dropped = order.drop(cards, board_ranked, "A", seen)
    expect(dropped.ranked == ["B", "C", "A", "D"], "ranked:", dropped.ranked)
    expect(dropped.pins == {"A": 3}, "pins:", dropped.pins)
    expect(dropped.newer is True, "the board had a newer order, so a ranking is due:", dropped.newer)
    after = with_pins(cards, dropped.pins)
    expect(order.arrange(after, dropped.ranked) == ["B", "C", "A", "D"], "his list wins")
    # Claude ranks A last, a new session starts and another one finishes: A is still at place 3
    e = slot("E", "planning")
    d_done = d._replace(stage="done", finish=50, pin=None)
    cards2 = (after[0], after[1], after[2], d_done, e)
    second = order.arrange(cards2, ["C", "B", "D", "A"])
    expect(second == ["C", "B", "A", "E", "D"], "after the second half:", second)
    expect(second.index("A") == 2, "A left place 3:", second)


@test("scenario: A pinned card finishes")
def _scenario_pinned_finishes():
    x = slot("X", "merged", finish=100, pin=1)
    a, b, c = slot("A", "building"), slot("B", "building", pin=3), slot("C", "building")
    ranked = ["A", "B", "C"]
    start = order.arrange((x, a, b, c), ranked)
    expect(start == ["X", "A", "B", "C"], "start:", start)
    # the session of X goes idle: X turns Done, loses its pin, and B is still at 3
    x_done = x._replace(stage="done", pin=None)
    second = order.arrange((x_done, a, b, c), ranked)
    expect(second == ["A", "C", "B", "X"], "X finished:", second)
    expect(b.pin == 3, "B's pin is a value on the slot, it must still be 3")
    # the session of A ends: B keeps its number 3, and has the last place of the numbered ones for now
    third = order.arrange((x_done, b, c), ranked)
    expect(third == ["C", "B", "X"], "A ended:", third)
    # ... for when there are three places again
    d = slot("D", "planning")
    fourth = order.arrange((x_done, b, c, d), ranked)
    expect(fourth == ["C", "D", "B", "X"], "three places again:", fourth)


@test("scenario: The last step of a pinned card is ticked")
def _scenario_last_step_ticked():
    a, b = slot("A", "building"), slot("B", "building")
    x = slot("X", "merged", finish=100, pin=1)
    ranked = ["A", "B"]
    start = order.arrange((x, a, b), ranked)
    expect(start == ["X", "A", "B"], "start:", start)
    # that step is ticked: X is Done, gray, and has no pin
    x_done = x._replace(stage="done", pin=None)
    ticked = order.arrange((x_done, a, b), ranked)
    expect(ticked == ["A", "B", "X"], "ticked:", ticked)
    # a new step is added: X is green again (merged), stands last and has no pin
    x_back = x_done._replace(stage="merged")
    expect(x_back.pin is None, "the pin does not come back")
    added = order.arrange((x_back, a, b), ranked)
    expect(added == ["A", "B", "X"], "step added:", added)


@test("scenario: Two devices drop at once")
def _scenario_two_devices():
    a, b, c = (slot(x, "building") for x in "ABC")
    cards = (a, b, c)
    board_ranked = ["A", "B", "C"]
    # one moves C to the top ...
    first = order.drop(cards, board_ranked, "C", ["C", "A", "B"])
    expect(first.ranked == ["C", "A", "B"] and first.pins == {"C": 1}, "first drop:", first)
    expect(first.newer is False, "the first one saw the board as it was:", first.newer)
    cards1 = with_pins(cards, first.pins)
    expect(order.arrange(cards1, first.ranked) == ["C", "A", "B"], "board after the first drop")
    # ... and the other, before it shows that, moves A to the bottom: its list is B, C, A
    second = order.drop(cards1, first.ranked, "A", ["B", "C", "A"])
    expect(second.ranked == ["B", "C", "A"], "second ranked:", second.ranked)
    expect(second.pins == {"A": 3, "C": 2}, "A and C are pinned, at places of the second list:", second.pins)
    expect(second.newer is True, "the board had another order:", second.newer)
    cards2 = with_pins(cards1, second.pins)
    both_screens = order.arrange(cards2, second.ranked)
    expect(both_screens == ["B", "C", "A"], "both screens show:", both_screens)


# ---------------------------------------------------------------- drop

@test("drop: a card that has gone since is skipped and the numbers stay")
def _drop_gone_card():
    a, b, c = (slot(x, "building") for x in "ABC")
    cards = (a, b, c)  # X is gone since he saw the list
    dropped = order.drop(cards, ["X", "A", "B", "C"], "B", ["X", "A", "B", "C"])
    expect(dropped.ranked == ["A", "B", "C"], "ranked without the gone one:", dropped.ranked)
    expect(dropped.pins == {"B": 3}, "B's number is its place in the list he saw, not in the filtered one:",
           dropped.pins)
    expect(dropped.newer is False, "newer:", dropped.newer)
    result = order.arrange(with_pins(cards, dropped.pins), dropped.ranked)
    expect(result == ["A", "C", "B"], "result:", result)
    # a card that turned Done since is skipped too, and its place stays counted
    y_done = slot("Y", "done", finish=40)
    cards_done = (a, b, c, y_done)
    second = order.drop(cards_done, ["A", "B", "C"], "C", ["A", "B", "Y", "C"])
    expect(second.ranked == ["A", "B", "C"], "ranked without the Done one:", second.ranked)
    expect(second.pins == {"C": 4}, "C's number is its place in his list:", second.pins)
    result2 = order.arrange(with_pins(cards_done, second.pins), second.ranked)
    expect(result2 == ["A", "B", "C", "Y"], "result with a Done card:", result2)
    # a pinned card that is in his list takes its place there, wherever its number was
    pinned_b = b._replace(pin=1)
    third = order.drop((a, pinned_b, c), ["B", "A", "C"], "A", ["X", "A", "C", "B"])
    expect(third.pins == {"A": 2, "B": 4}, "pins from the list he saw:", third.pins)
    expect(third.ranked == ["A", "C", "B"], "ranked:", third.ranked)


@test("drop: a returned card whose number is taken gets the next free one")
def _drop_returned_card():
    a, b, c = (slot(x, "building") for x in "ABC")
    r = slot("R", "building", pin=1)
    c_pinned = c._replace(pin=2)
    cards = (r, a, b, c_pinned)
    # R is not in his list; B is dropped at 1 and C, pinned, is at 2 of it: R's number 1 is taken
    dropped = order.drop(cards, ["A", "B", "C", "R"], "B", ["B", "C", "A"])
    expect(dropped.pins == {"B": 1, "C": 2, "R": 3}, "R takes the next free number:", dropped.pins)
    expect(dropped.ranked == ["B", "C", "A"], "ranked:", dropped.ranked)
    result = order.arrange(with_pins(cards, dropped.pins), dropped.ranked)
    expect(result == ["B", "C", "R", "A"], "result:", result)
    # when its own number is free, it keeps it, also beyond the end of the list
    r5 = r._replace(pin=5)
    kept = order.drop((r5, a, b, c_pinned), ["A", "B", "C", "R"], "B", ["B", "C", "A"])
    expect(kept.pins == {"B": 1, "C": 2, "R": 5}, "R keeps 5:", kept.pins)
    # next_free: the number itself if it is free, otherwise the next one up that is
    expect(order.next_free(1, {1, 2}) == 3, "next_free(1, {1, 2})")
    expect(order.next_free(2, {2, 3, 4}) == 5, "next_free(2, {2, 3, 4})")
    expect(order.next_free(4, {1, 2, 3}) == 4, "next_free(4, {1, 2, 3})")
    expect(order.next_free(3, {1, 3}) == 4, "next_free(3, {1, 3}) goes up from 3, not back to 2")
    expect(order.next_free(1, set()) == 1, "next_free(1, {})")
    # the next free one UP from its own number, not one above the highest number in use:
    # R (pin 1, not in his list) finds 1 taken by A; D is at 4 of his list; 2 is free, so R gets 2, not 5
    d4 = slot("D", "building", pin=2)
    r1 = slot("R", "building", pin=1)
    cards_d = (r1, a, b, c, d4)
    gap = order.drop(cards_d, ["A", "B", "C", "D", "R"], "A", ["A", "B", "C", "D"])
    expect(gap.pins == {"A": 1, "D": 4, "R": 2}, "R takes the free 2 below the highest, not 5:", gap.pins)
    expect(order.arrange(with_pins(cards_d, gap.pins), gap.ranked) == ["A", "R", "B", "D", "C"], "gap result")
    # and counted up from R's own number, not from 1: R has 3, which C's place in his list takes; 4 is free
    e = slot("E", "building")
    r3 = slot("R", "building", pin=3)
    c2 = c._replace(pin=2)
    from_three = order.drop((r3, a, b, c2, d4._replace(pin=None), e), ["A", "B", "C", "D", "E", "R"], "A",
                            ["A", "B", "C", "D", "E"])
    expect(from_three.pins == {"A": 1, "C": 3, "R": 4}, "R counts up from its own number 3:", from_three.pins)
    # two returned cards at once, neither in his list: R1's number 1 is taken by his list, R2's own number 2
    # is free. R2 keeps 2, and R1 goes above it, to 3 (the free 2 must not be handed to R1 as well)
    both_back = (a, b, c, slot("R1", "building", pin=1), slot("R2", "building", pin=2))
    two = order.drop(both_back, ["A", "B", "C", "R1", "R2"], "A", ["A", "B", "C"])
    expect(two.pins == {"A": 1, "R1": 3, "R2": 2}, "R2 keeps 2, R1 goes above it:", two.pins)
    expect(len(set(two.pins.values())) == 3, "two pins share a number:", two.pins)
    expect(order.arrange(with_pins(both_back, two.pins), two.ranked) == ["A", "R2", "R1", "B", "C"], "two result")


@test("drop: the same order as on the board overwrites nothing")
def _drop_same_order():
    cards = tuple(slot(x, "building") for x in "ABCD")
    ranked = ["A", "B", "C", "D"]
    same = order.drop(cards, ranked, "B", ["A", "B", "C", "D"])
    expect(same.newer is False, "newer:", same.newer)
    expect(same.ranked == ranked and same.pins == {"B": 2}, "same:", same)
    expect(order.arrange(with_pins(cards, same.pins), same.ranked) == ranked, "the board did not change")
    # with a pin already on the board, which his list agrees with
    pinned = tuple(c._replace(pin=3) if c.id == "C" else c for c in cards)
    again = order.drop(pinned, ranked, "A", ["A", "B", "C", "D"])
    expect(again.newer is False and again.pins == {"A": 1, "C": 3}, "with a pin:", again)
    # a card moved by him and nothing else changed on the board: his list is the result, nothing is newer
    moved = order.drop(cards, ranked, "D", ["D", "A", "B", "C"])
    expect(moved.newer is False and moved.pins == {"D": 1}, "moved to the top:", moved)
    expect(order.arrange(with_pins(cards, moved.pins), moved.ranked) == ["D", "A", "B", "C"], "result")
    # the other cards in another order on the board: newer
    other = order.drop(cards, ["D", "C", "B", "A"], "A", ["B", "C", "A", "D"])
    expect(other.newer is True, "another order on the board is newer:", other.newer)
    # "on the board" is the list as shown, pins included, not active(): a mere pin is no newer order
    abc = tuple(slot(x, "building") for x in "ABC")
    abc_pinned = tuple(c._replace(pin=1) if c.id == "C" else c for c in abc)
    expect(order.arrange(abc_pinned, ["A", "B", "C"]) == ["C", "A", "B"], "the board shows C, A, B")
    shown = order.drop(abc_pinned, ["A", "B", "C"], "A", ["C", "B", "A"])
    expect(shown.pins == {"A": 3, "C": 1}, "pins:", shown.pins)
    expect(shown.newer is False, "a pin alone is not a newer order:", shown.newer)
    expect(order.arrange(with_pins(abc_pinned, shown.pins), shown.ranked) == ["C", "B", "A"], "result")
    # "newer" looks at active cards only: A has turned merged since he saw the list and stands elsewhere on
    # the board (last, after the active ones) than in his list (second). B and C stand in the same order
    # on both, so it is not a newer order. He drops D.
    a_merged = slot("A", "merged", finish=70)
    quad = (a_merged, slot("B", "building"), slot("C", "building"), slot("D", "building"))
    expect(order.arrange(quad, ["B", "C", "D"]) == ["B", "C", "D", "A"], "the board shows B, C, D, A")
    since = order.drop(quad, ["B", "C", "D"], "D", ["B", "A", "C", "D"])
    expect(since.newer is False, "a card that turned merged does not make a newer order:", since.newer)
    expect(since.pins == {"D": 4} and since.ranked == ["B", "A", "C", "D"], "since:", since)
    # the same shape with the active ones really swapped is newer
    swapped = order.drop(quad, ["B", "C", "D"], "D", ["C", "A", "B", "D"])
    expect(swapped.newer is True, "B and C in another order is newer:", swapped.newer)


# ---------------------------------------------------------------- the random test

class Board(object):
    """The test's own picture of a board: slots by ID, Claude's ranking, the cards that have left."""

    def __init__(self, rng):
        self.rng = rng
        self.cards = {}
        self.ranked = []
        self.away = {}
        self.counter = 0
        self.finish = 0
        self.counts = dict((key, 0) for key in FLOORS)
        self.counts["skipped"] = 0
        for _ in range(rng.randint(6, 8)):
            self.add_card(rng.choice(("active", "active", "merged", "done")))
        self.ensure_numbered()

    def next_finish(self):
        self.finish += self.rng.randint(1, 5)  # every finish is its own number
        return self.finish

    def add_card(self, kind):
        self.counter += 1
        cid = "c{}".format(self.counter)
        name = self.rng.choice(RANDOM_NAMES)
        if kind == "active":
            card = Slot(cid, name, self.rng.choice(ACTIVE_STAGES), None, None)
        else:
            card = Slot(cid, name, kind, self.next_finish(), None)
        self.cards[cid] = card
        return card

    def ensure_numbered(self):
        if not [c for c in self.cards.values() if c.stage != "done"]:
            self.add_card("active")

    def slots(self):
        return tuple(self.cards[key] for key in sorted(self.cards))

    def active_ids(self):
        return [c.id for c in self.slots() if c.stage in ACTIVE_STAGES]

    def take_pins(self, pins):
        for cid in list(self.cards):
            card = self.cards[cid]
            self.cards[cid] = card._replace(pin=None if card.stage == "done" else pins.get(cid))


def check_shape(cards, whole):
    """Facts about any list arrange() gave, read from the inputs and not from the sort."""
    every = ids(cards)
    expect(sorted(whole) == sorted(every) and len(set(whole)) == len(every), "not each card once:", whole)
    by = dict((c.id, c) for c in cards)
    done = [i for i in whole if by[i].stage == "done"]
    count = len(done)
    expect(count == 0 or whole[-count:] == done, "Done cards are not last:", whole)
    expect([by[i].finish for i in done] == sorted((by[i].finish for i in done), reverse=True),
           "Done cards are not newest finish first:", whole)
    numbered = whole[:len(whole) - count]
    pinned = [i for i in numbered if by[i].pin is not None]
    expect([by[i].pin for i in pinned] == sorted(by[i].pin for i in pinned), "pins out of order:", whole)
    for i in pinned:
        expect(numbered.index(i) + 1 <= by[i].pin, "a pinned card sits below its number:", whole)
    if all(by[i].pin <= len(numbered) for i in pinned):
        for i in pinned:
            expect(numbered.index(i) + 1 == by[i].pin, "a pin that fits does not hold:", whole, i)
    free = [by[i] for i in numbered if by[i].pin is None]
    seen_merged = False
    last_finish = None
    for card in free:
        if card.stage == "merged":
            seen_merged = True
            expect(last_finish is None or card.finish < last_finish, "merged not newest first:", whole)
            last_finish = card.finish
        else:
            expect(not seen_merged, "an active card below a merged one:", whole)


def check_drop(board, seen, dropped_id, result):
    """The independent facts about one Dropped value; returns the cards with its pins on them."""
    cards = board.slots()
    live = dict((c.id, c) for c in cards if c.stage != "done")
    expect(isinstance(result.pins, dict) and isinstance(result.ranked, list), "wrong types:", result)
    expect(result.ranked == [i for i in seen if i in live], "ranked is not the list he saw without the gone "
           "and the Done:", result.ranked, seen)
    values = list(result.pins.values())
    expect(all(type(v) is int and v >= 1 for v in values), "a pin that is no place number:", result.pins)
    expect(len(set(values)) == len(values), "two pins share a number:", result.pins)
    pinned_now = set(c.id for c in live.values() if c.pin is not None)
    expect(set(result.pins) == {dropped_id} | pinned_now, "the pinned cards are not the dropped one and "
           "those pinned before:", result.pins)
    expect(result.pins[dropped_id] == seen.index(dropped_id) + 1, "the dropped card is not at its place")
    from_seen = set()
    for cid in result.pins:
        if cid in seen:
            expect(result.pins[cid] == seen.index(cid) + 1, "a pin is not the place in his list:", cid)
            from_seen.add(result.pins[cid])
    outside = [live[i] for i in sorted(pinned_now) if i not in seen]
    board.counts["pins_outside_seen"] += len(outside)
    for card in outside:
        others = from_seen | set(o.pin for o in outside if o.id != card.id)
        if card.pin in others:
            board.counts["pin_numbers_taken"] += 1
        else:
            expect(result.pins[card.id] == card.pin, "a pin that was free did not stay:", card.id, result.pins)
    after = with_pins(cards, result.pins)
    whole = order.arrange(after, result.ranked)
    check_shape(after, whole)
    # his list wins over the rest: cards without a pin that were active then and now keep his order
    plain = [i for i in seen if i in live and live[i].stage in ACTIVE_STAGES and i not in result.pins]
    expect([i for i in whole if i in plain] == plain, "active cards without a pin left his order:", whole, seen)
    return after, whole


def make_seen(board):
    """The list a screen showed, one card moved by him; the cards must really be on the board then."""
    rng = board.rng
    cards = board.slots()
    whole = order.arrange(cards, board.ranked)
    check_shape(cards, whole)
    by = dict((c.id, c) for c in cards)
    numbered = [i for i in whole if by[i].stage != "done"]
    tail = [i for i in whole if by[i].stage == "done"]
    moved = rng.choice(numbered)
    rest = [i for i in numbered if i != moved]
    rest.insert(rng.randint(0, len(rest)), moved)
    return rest + tail, moved, whole


def apply_drop(board):
    """Another drop, from a screen that was up to date: the board takes its pins and its ranking."""
    seen, moved, _ = make_seen(board)
    result = order.drop(board.slots(), board.ranked, moved, seen)
    after, _whole = check_drop(board, seen, moved, result)
    board.take_pins(result.pins)
    board.ranked = list(result.ranked)
    board.counts["other_drops"] += 1


def claude_orders(board):
    rng = board.rng
    wanted = board.active_ids()
    rng.shuffle(wanted)
    wanted = wanted[:rng.randint(0, len(wanted))]  # some cards are not ranked yet
    for _ in range(rng.randint(0, 2)):
        wanted.insert(rng.randint(0, len(wanted)), "gone{}".format(rng.randint(1, 9)))  # a card nobody has
    board.ranked = wanted
    board.counts["orders"] += 1


def release_pin(board):
    pinned = [c for c in board.slots() if c.pin is not None]
    if not pinned:
        return
    card = board.rng.choice(pinned)
    board.cards[card.id] = card._replace(pin=None)
    board.counts["releases"] += 1


def check_closing_up(before, after, moved):
    """When one card turns Done or comes back: the other pins keep their numbers, the rest keep their order."""
    by_before = dict((c.id, c) for c in before.cards)
    by_after = dict((c.id, c) for c in after.cards)
    for cid, card in by_after.items():
        if cid != moved:
            expect(card.pin == by_before[cid].pin, "another pin changed:", cid)

    def rest(whole, by):
        return [i for i in whole if i != moved and by[i].stage != "done" and by[i].pin is None]

    def pinned(whole, by):
        return [i for i in whole if i != moved and by[i].stage != "done" and by[i].pin is not None]

    expect(rest(after.whole, by_after) == rest(before.whole, by_before), "the others changed their order:",
           before.whole, after.whole)
    expect(pinned(after.whole, by_after) == pinned(before.whole, by_before),
           "the pinned ones changed their order:", before.whole, after.whole)
    others_done = [i for i in before.whole if i != moved and by_before[i].stage == "done"]
    expect([i for i in after.whole if i != moved and by_after[i].stage == "done"] == others_done,
           "the Done cards changed their order")


class Picture(object):
    def __init__(self, board):
        self.cards = board.slots()
        self.whole = order.arrange(self.cards, board.ranked)
        check_shape(self.cards, self.whole)


def tick_or_add(board, kind):
    rng = board.rng
    wanted, becomes = ("merged", "done") if kind == "ticks" else ("done", "merged")
    pool = [c for c in board.slots() if c.stage == wanted]
    if not pool:
        return False
    card = rng.choice(pool)
    before = Picture(board)
    board.cards[card.id] = card._replace(stage=becomes, pin=None)
    after = Picture(board)
    check_closing_up(before, after, card.id)
    board.counts[kind] += 1
    board.counts["leave_close_up_checked"] += 1
    return True


def new_or_returning(board):
    rng = board.rng
    if board.away and rng.random() < 0.5:
        cid = rng.choice(sorted(board.away))
        card = board.away.pop(cid)
        if card.pin is not None:  # a returned card whose number is taken gets the next free one
            taken = set(c.pin for c in board.slots() if c.pin is not None)
            card = card._replace(pin=order.next_free(card.pin, taken))
        board.cards[cid] = card
        board.counts["returns"] += 1
        return
    board.add_card(rng.choice(("active", "active", "merged", "done")))
    board.counts["new_cards"] += 1


def a_card_leaves(board):
    cid = board.rng.choice(sorted(board.cards))
    board.away[cid] = board.cards.pop(cid)
    board.counts["leaves"] += 1


def random_round(board):
    """One drop that arrives on a stale list. Returns after counting what was checked."""
    rng = board.rng
    seen, moved_id, _whole = make_seen(board)
    seen_cards = set(board.cards)
    structural = False  # True once more than the order and the (added) pins have changed since he saw the list
    quiet = rng.random() < 0.45
    changes = rng.randint(0, 3) if quiet else rng.randint(1, 4)
    for _ in range(changes):
        kind = rng.choice(("order", "drop") if quiet else
                          ("order", "drop", "release", "tick", "add", "new", "leave"))
        if kind == "order":
            claude_orders(board)
        elif kind == "drop":
            apply_drop(board)
        elif kind == "release":  # a pin taken off is a change of more than the order: his list may not be exact
            release_pin(board)
            structural = True
        elif kind in ("tick", "add"):
            structural = tick_or_add(board, "ticks" if kind == "tick" else "adds") or structural
        elif kind == "new":
            new_or_returning(board)
            structural = True
        elif len(board.cards) > MIN_CARDS:
            a_card_leaves(board)
            structural = True
        board.ensure_numbered()
    if set(board.cards) != seen_cards:
        structural = True
    stage_now = dict((c.id, c.stage) for c in board.slots())
    candidates = [i for i in seen if i in stage_now and stage_now[i] != "done"]
    if not candidates:
        board.counts["skipped"] += 1
        return
    # he let go of the card he moved; if that card has gone or turned Done since, the drop is of another one
    dropped_id = moved_id if moved_id in candidates else rng.choice(candidates)
    if dropped_id != moved_id:
        structural = True
    result = order.drop(board.slots(), board.ranked, dropped_id, seen)
    after, whole = check_drop(board, seen, dropped_id, result)
    board.counts["final_drops"] += 1
    if not structural:
        # only the order and the pins changed since he saw the list: no tick, no new step, no card came or went
        expect(whole == seen, "only the order and the pins changed, so the result must be the list he saw:",
               whole, seen)
        board.counts["only_order_checked"] += 1
        if changes == 0:
            expect(result.newer is False, "nothing happened since he saw the list, so nothing is newer:",
                   result.newer)
            board.counts["nothing_changed_checked"] += 1
        board.counts["pinned_cards_in_only_order"] += len([c for c in after if c.pin is not None])
    else:
        board.counts["changed_checked"] += 1
    board.take_pins(result.pins)
    board.ranked = list(result.ranked)


@test("random: 20,000 stale drops")
def _random_stale_drops():
    rng = random.Random(RANDOM_SEED)
    board = Board(rng)
    for _ in range(RANDOM_ROUNDS):
        random_round(board)
        if len(board.cards) > MAX_CARDS:
            a_card_leaves(board)
            board.ensure_numbered()
    # the checks above are only worth anything if every kind of change really came up
    low = dict((key, board.counts[key]) for key in FLOORS if board.counts[key] < FLOORS[key])
    expect(not low, "too few of these happened (name: count, floor):",
           dict((key, (value, FLOORS[key])) for key, value in low.items()), "all:", board.counts)


if __name__ == "__main__":
    rc = kit.main("order")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
