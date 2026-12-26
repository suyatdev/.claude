#!/usr/bin/env python3
"""Tests for session-board/view.py, the last gate before the board's object leaves for a browser: `build` makes the
object of Contract 6 field by field, and `clean_name` is the rule for a session's name.
Run: /usr/bin/python3 -I session-board/view.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 6 (the object, the text under it), Contract 5 from `state.json` on, and
in Tests the exact keys of the object and the marker words. Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Part 4E; brief: .claude/tmp/sb/4e.md.

The four tests of the plan's table carry its words; the rest say what the table has no row for. The object is compared
with `kit.SPEC_OBJECT`, the example in the spec read at run time, and every other expected value stands in the test.
TEST_ONLY=<part of a name> runs only those; such a run never writes a receipt. A missing view.py turns the whole suite
red (ModuleNotFoundError), never a quiet pass.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import collections
import copy
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path; both are appended, never put in front.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import view  # noqa: E402

expect = kit.expect
test = kit.test

NOW = 1798052400
FOCUS = "Phone layout before Friday"
MARK = "ZZMARKERZZ"
NAME_LIMIT = 60
SHOWN_FIELDS = ("id", "name", "stage", "steps", "line", "still_runs", "judge", "pr", "since", "since_kind", "pin",
                "link", "check_link")
SOURCES = ("sessions", "bell", "github", "ping", "judges")
SPEC_KEYS = {"now", "reset_at", "health", "focus", "ranking", "merge", "hidden", "missed_pings", "cards"}
CONTROLS = [chr(code) for code in list(range(0x00, 0x20)) + list(range(0x7F, 0xA0))]
LINE_AND_PARAGRAPH = ["\u2028", "\u2029"]
SURROGATES = [chr(code) for code in (0xD800, 0xD83D, 0xDBFF, 0xDC00, 0xDE00, 0xDFFF)]
DIRECTION = [chr(code) for code in [0x061C, 0x200E, 0x200F] + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))]
# Next to the removed ones, and not in the lists the brief names: all stay.
STAYS = [chr(code) for code in (0x20, 0x061B, 0x061D, 0x200B, 0x200C, 0x200D, 0x2010, 0x202F, 0x2060, 0x2065,
                                0x206A, 0xA0, 0xAD, 0xFE0F, 0xFEFF, 0xE000)]
WORDS = ["caf\u00e9", "\u65e5\u672c\u8a9e", "\u05d0\u05d1\u05d2", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629"]
EMOJI = ["\U0001F600", "\U0001F469\u200d\U0001F469\u200d\U0001F467", "\u2764\ufe0f", "\U0001F3F3\ufe0f\u200d\U0001F308",
         "\U0001F1E8\U0001F1E6", "\U0001F44D\U0001F3FD"]


# ------------------------------------------------------------------ builders

def shown(**over):
    """A `Shown` with the spec's example card, and the fields in `over` changed."""
    fields = {"id": "k7Qm2x", "name": "phone layout", "stage": "planning", "steps": None, "line": "needs_approval",
              "still_runs": False, "judge": False, "pr": "draft", "since": 1798051680, "since_kind": "exact", "pin": 2,
              "link": "phone-layout", "check_link": False}
    fields.update(over)
    return view.Shown(**fields)


def good_health():
    return {"sessions": {"ok": True, "at": 1798052399}, "bell": {"ok": True, "at": 1798052399},
            "github": {"ok": True, "at": 1798052100}, "ping": {"ok": True, "at": 1798051790},
            "judges": {"ok": True, "at": 1798052399}}


def good_state(**over):
    state = {"v": 1, "reset_at": None, "focus": FOCUS,
             "cards": {"k7Qm2x": {"name": "phone layout", "job": None, "pid": 4321, "started": 1797966000000,
                                  "sessions": ["0b1f0c9e-1111-4222-8333-444455556666"], "folder_said": "old-notes",
                                  "link": {"card": "phone-layout", "over": None}, "named": "phone layout", "pin": 2,
                                  "gone": None}},
             "ranking": {"order": ["k7Qm2x"], "given": {"focus": "1d07", "k7Qm2x": "9f2c"}, "open": [], "last": "ok",
                         "at": 1798050900, "day": "2026-12-23", "calls": 4, "tokens": 8808}}
    state.update(over)
    return state


def inputs(**over):
    """The eight arguments of `build`, by name; `over` changes some."""
    given = {"now": NOW, "state": good_state(), "health": good_health(),
             "ranking": {"state": "ok", "at": 1798050900, "calls_today": 4, "tokens_today": 8808},
             "merge": {"count": 1, "no_card": 1, "at_least": False}, "hidden": 1, "missed": 0, "cards": [shown()]}
    given.update(over)
    return given


def build(given):
    return view.build(given["now"], given["state"], given["health"], given["ranking"], given["merge"],
                      given["hidden"], given["missed"], given["cards"])


def encoded(obj):
    """What the server sends: UTF-8 text. A half of an emoji makes this raise."""
    return json.dumps(obj, ensure_ascii=False).encode("utf-8").decode("utf-8")


def same_json(left, right):
    """Equal, and with the same kinds (True is not 1)."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def key_problems(got, spec):
    """What differs between the keys of `got` and of the spec's object, at the top and in every part. A health
    source or the merge that is None is left as it is: the spec lets it be null."""
    problems = []

    def same(where, part, want):
        if type(part) is not dict:
            problems.append("{} is not an object".format(where))
        elif set(part) != set(want):
            problems.append("{}: has {} but the spec has {}".format(where, sorted(part), sorted(want)))

    same("top", got, spec)
    if type(got) is not dict:
        return problems
    for name in ("health", "ranking"):
        same(name, got.get(name), spec[name])
    health = got.get("health")
    if type(health) is dict:
        for source in SOURCES:
            if health.get(source) is not None:
                same("health." + source, health.get(source), spec["health"][source])
    if got.get("merge") is not None:
        same("merge", got.get("merge"), spec["merge"])
    cards = got.get("cards")
    if type(cards) is not list:
        problems.append("cards is not a list")
        return problems
    for place, card in enumerate(cards):
        same("cards[{}]".format(place), card, spec["cards"][0])
    return problems


def nodes(obj, found):
    """The identity of every dict and list inside `obj`, itself included."""
    if type(obj) in (dict, list):
        found.add(id(obj))
    children = obj.values() if type(obj) is dict else obj if type(obj) in (list, tuple) else ()
    for child in children:
        nodes(child, found)
    return found


# ------------------------------------------------------------------ the object

@test("object: exactly the spec's keys, at the top and in every part, before and after GitHub's first answer, "
      "with and without a reset notice")
def _exact_keys():
    spec = kit.SPEC_OBJECT
    seen = 0
    for answered in (False, True):
        for reset_at in (None, 1798000000):
            for ping in (True, False):
                for count in (0, 1, 3):
                    health = good_health()
                    if not answered:
                        health["github"] = {"ok": False, "at": None}
                    if not ping:
                        health["ping"] = None
                    cards = [shown(id="c{}".format(place), name="card {}".format(place), pr=None if answered else "unknown")
                             for place in range(count)]
                    merge = {"count": 2, "no_card": 1, "at_least": True} if answered else None
                    got = build(inputs(state=good_state(reset_at=reset_at), health=health, merge=merge,
                                       missed=None if not ping else 0, cards=cards))
                    label = "answered={} reset_at={} ping={} cards={}".format(answered, reset_at, ping, count)
                    expect(not key_problems(got, spec), label, key_problems(got, spec))
                    expect(got["reset_at"] == reset_at, label, "reset_at", got["reset_at"])
                    expect(len(got["cards"]) == count, label, "cards", len(got["cards"]))
                    seen += 1
    expect(seen == 24, "every combination ran", seen)


@test("object: a record with more in it adds nothing")
def _adds_nothing():
    state = good_state(secret=MARK, focus="PRESENTFOCUS")
    record = state["cards"]["k7Qm2x"]
    record.update({"name": MARK, "job": MARK, "folder_said": MARK, "named": MARK, "extra": MARK, "sessions": [MARK, MARK],
                   "link": {"card": MARK, "over": MARK}})
    state["cards"][MARK] = dict(record, name=MARK)
    state["ranking"].update({"order": [MARK], "given": {MARK: MARK}, "open": [MARK], "last": MARK, "day": MARK,
                             "calls": 999, "tokens": 998})
    health = good_health()
    health["extra"] = {"ok": True, "at": 1, "note": MARK}
    for source in SOURCES:
        health[source] = dict(health[source], path=MARK, detail={"deep": MARK})
    ranking = {"state": "ok", "at": 1798050900, "calls_today": 4, "tokens_today": 8808, "day": MARK, "given": [MARK]}
    merge = {"count": 1, "no_card": 1, "at_least": False, "branches": [MARK], "number": MARK}
    got = build(inputs(state=state, health=health, ranking=ranking, merge=merge))
    text = encoded(got)
    expect(MARK not in text, "a marker word reached the object", text)
    expect("PRESENTFOCUS" in text, "the focus note is meant to be there: the search itself is blind", text)
    expect(not key_problems(got, kit.SPEC_OBJECT), key_problems(got, kit.SPEC_OBJECT))
    expect(got["ranking"] == {"state": "ok", "at": 1798050900, "calls_today": 4, "tokens_today": 8808},
           "the figures are the ranking's, not the state's", got["ranking"])


@test("object: the spec's example comes out as it stands")
def _example_comes_out():
    got = build(inputs())
    expect(same_json(got, kit.SPEC_OBJECT), "got", got, "spec", kit.SPEC_OBJECT)


@test("object: each part is made from the input that is meant for it")
def _right_inputs():
    health = {"sessions": {"ok": False, "at": 11}, "bell": {"ok": True, "at": 12}, "github": {"ok": False, "at": None},
              "ping": {"ok": True, "at": 14}, "judges": {"ok": False, "at": 15}}
    state = good_state(reset_at=1798000000, focus="Ship the phone layout")
    cards = [shown(id="aaaaaa", name="first", stage="building", steps="left", line="working", still_runs=True,
                   judge=True, pr="open", since=5, since_kind="at_least", pin=1, link="search-filters", check_link=True),
             shown(id="bbbbbb", name="second", stage="merged", steps="unknown", line="idle", still_runs=False,
                   judge=False, pr=None, since=None, since_kind="none", pin=None, link=None, check_link=False)]
    ranking = {"state": "capped", "at": 77, "calls_today": 24, "tokens_today": 12345}
    got = build(inputs(now=999, state=state, health=health, ranking=ranking, merge={"count": 0, "no_card": 0, "at_least": True},
                       hidden=7, missed=3, cards=cards))
    want = {"now": 999, "reset_at": 1798000000, "health": health, "focus": "Ship the phone layout",
            "ranking": {"state": "capped", "at": 77, "calls_today": 24, "tokens_today": 12345},
            "merge": {"count": 0, "no_card": 0, "at_least": True}, "hidden": 7, "missed_pings": 3,
            "cards": [{"id": "aaaaaa", "name": "first", "stage": "building", "steps": "left", "line": "working",
                       "still_runs": True, "judge": True, "pr": "open", "since": 5, "since_kind": "at_least", "pin": 1,
                       "link": "search-filters", "check_link": True},
                      {"id": "bbbbbb", "name": "second", "stage": "merged", "steps": "unknown", "line": "idle",
                       "still_runs": False, "judge": False, "pr": None, "since": None, "since_kind": "none", "pin": None,
                       "link": None, "check_link": False}]}
    expect(same_json(got, want), "got", got, "want", want)


@test("object: a ping that is None, a merge that is None and missed pings that are None stay None, and 0 stays 0")
def _nulls_stay_null():
    health = good_health()
    health["ping"] = None
    got = build(inputs(health=health, merge=None, missed=None))
    expect(got["health"]["ping"] is None, "ping", got["health"]["ping"])
    expect(got["merge"] is None, "merge", got["merge"])
    expect("missed_pings" in got and got["missed_pings"] is None, "missed_pings", got)
    expect("missed" not in got, "the input's own name is not a key", sorted(got))
    zero = build(inputs(missed=0, hidden=0))
    expect(zero["missed_pings"] == 0 and type(zero["missed_pings"]) is int, "0 is a number, not null", zero["missed_pings"])
    expect(zero["hidden"] == 0 and type(zero["hidden"]) is int, "hidden 0", zero["hidden"])
    unread = build(inputs(health=dict(good_health(), github={"ok": False, "at": None})))
    expect(unread["health"]["github"] == {"ok": False, "at": None}, "a source with no read yet", unread["health"]["github"])


@test("object: nothing but the focus note and the reset time is read from the state")
def _state_read_narrowly():
    got = build(inputs(state={"focus": "only this", "reset_at": 42}))
    expect(got["focus"] == "only this" and got["reset_at"] == 42, "focus and reset_at", got)
    expect(not key_problems(got, kit.SPEC_OBJECT), key_problems(got, kit.SPEC_OBJECT))
    expect(build(inputs(state={"focus": "", "reset_at": None}))["focus"] == "", "an empty note stays empty")


@test("object: a card with more fields than a Shown has adds nothing")
def _fat_card():
    fat = collections.namedtuple("Fat", view.Shown._fields + ("secret", "folder"))
    card = fat(*(tuple(shown()) + (MARK, "/Users/example/code")))
    got = build(inputs(cards=[card]))
    text = encoded(got)
    expect(MARK not in text and "/Users/example" not in text, "an extra field reached the object", text)
    expect(not key_problems(got, kit.SPEC_OBJECT), key_problems(got, kit.SPEC_OBJECT))


@test("object: a Shown has the thirteen fields of a card, in the spec's order")
def _shown_fields():
    expect(tuple(view.Shown._fields) == SHOWN_FIELDS, "fields", view.Shown._fields)
    expect(tuple(kit.SPEC_OBJECT["cards"][0]) == SHOWN_FIELDS, "the spec's card", tuple(kit.SPEC_OBJECT["cards"][0]))


@test("object: the cards come out in the order given, as a new list, and none is also fine")
def _card_order():
    cards = tuple(shown(id="id{}".format(n), name="card {}".format(n)) for n in (3, 1, 2))
    got = build(inputs(cards=cards))
    expect(type(got["cards"]) is list, "cards is a list, also from a tuple", type(got["cards"]))
    expect([card["id"] for card in got["cards"]] == ["id3", "id1", "id2"], "order", got["cards"])
    empty = build(inputs(cards=[]))
    expect(empty["cards"] == [] and type(empty["cards"]) is list, "no cards", empty["cards"])


@test("object: nothing given is changed, and no list or dict is shared with what was given")
def _nothing_shared():
    given = inputs(cards=[shown(), shown(id="bbbbbb", name="old notes")])  # two, so a list that is reordered shows
    given["state"]["cards"]["k7Qm2x"]["sessions"].append("another")
    before = copy.deepcopy(given)
    got = build(given)
    expect(given == before, "an argument was changed", given, before)
    mine = nodes(got, set())
    theirs = set()
    for name in ("state", "health", "ranking", "merge", "cards"):
        nodes(given[name], theirs)
    expect(not (mine & theirs), "the object shares {} list(s) or dict(s) with what it was given".format(len(mine & theirs)))
    got["health"]["sessions"]["ok"] = "changed"
    got["ranking"]["state"] = "changed"
    got["merge"]["count"] = "changed"
    got["cards"].append("changed")
    expect(given == before, "changing the object changed what it was given")


@test("object: every part is a plain dict or list, and the whole object is JSON that encodes as UTF-8")
def _plain_and_encodes():
    cards = [shown(name="half an emoji " + "\ud83d"), shown(id="bbbbbb", name="\ude00" + "x" * 70)]
    got = build(inputs(cards=cards))
    expect(type(got) is dict and type(got["health"]) is dict and type(got["ranking"]) is dict
           and type(got["merge"]) is dict and type(got["cards"]) is list, "container types")
    expect(all(type(card) is dict for card in got["cards"]), "card types")
    text = encoded(got)
    expect(json.loads(text) == got, "it does not survive a trip through JSON")
    expect(not [name for name in (card["name"] for card in got["cards"]) if any(0xD800 <= ord(c) <= 0xDFFF for c in name)],
           "a surrogate is left in a name")


@test("object: the spec's object is read at run time, and a spec that lacks it is an error")
def _spec_object_reader():
    spec = kit.SPEC_OBJECT
    expect(set(spec) == SPEC_KEYS, "top-level keys", sorted(spec))
    expect(len(spec["cards"]) == 1 and set(spec["cards"][0]) == set(SHOWN_FIELDS), "card keys", spec["cards"])
    expect(set(spec["health"]) == set(SOURCES), "health keys", sorted(spec["health"]))
    spec["now"] = "changed"
    expect(kit.SPEC_OBJECT["now"] == NOW, "each use is a new copy", kit.SPEC_OBJECT["now"])
    block = "```json\n{\"now\": 5, \"cards\": []}\n```\n"
    expect(kit.spec_object("x\nall that may ever reach a browser:\n\n" + block) == {"now": 5, "cards": []}, "a block")
    earlier = "```json\n{\"early\": 1}\n```\nall that may ever reach a browser\n```json\n{\"late\": 2}\n```\n"
    expect(kit.spec_object(earlier) == {"late": 2}, "the block after the words, not one before them")
    bad = ("no such words\n" + block,
           "all that may ever reach a browser\nand no block at all\n",
           "all that may ever reach a browser\n```json\n{\"now\": 5\n",
           "all that may ever reach a browser\n```json\n{}\n```\n",
           "all that may ever reach a browser\n```json\n[1, 2]\n```\n",
           "all that may ever reach a browser\n```json\nnot json\n```\n",
           "")
    for text in bad:
        try:
            got = kit.spec_object(text)
        except ValueError:
            continue
        expect(False, "a spec without the object gave {!r} instead of an error: {!r}".format(got, text))


@test("object: the key check itself sees an added key, a missing key, and a part that is not an object")
def _key_check_sees():
    good = build(inputs())
    expect(not key_problems(good, kit.SPEC_OBJECT), "a good object is clean")
    cases = []
    extra = copy.deepcopy(good)
    extra["secret"] = 1
    cases.append(extra)
    for part in ("health", "ranking", "merge"):
        broken = copy.deepcopy(good)
        broken[part]["secret"] = 1
        cases.append(broken)
    source = copy.deepcopy(good)
    del source["health"]["bell"]["at"]
    cases.append(source)
    card = copy.deepcopy(good)
    card["cards"][0]["secret"] = 1
    cases.append(card)
    missing = copy.deepcopy(good)
    del missing["cards"][0]["pin"]
    cases.append(missing)
    notobj = copy.deepcopy(good)
    notobj["ranking"] = [1]
    cases.append(notobj)
    for place, case in enumerate(cases):
        expect(key_problems(case, kit.SPEC_OBJECT), "case {} was not seen".format(place), case)


# ------------------------------------------------------------------ names

@test("names: 60 characters, without control and direction-changing characters, with emoji")
def _names_whole_rule():
    messy = "\u202e" + "phone\x00 \u2066layout\u200f " + "\U0001F469\u200d\U0001F469\u200d\U0001F467" + "\u2764\ufe0f" + "x" * 80
    want = "phone layout " + "\U0001F469\u200d\U0001F469\u200d\U0001F467" + "\u2764\ufe0f" + "x" * 80
    want = want[:NAME_LIMIT]
    expect(len(want) == NAME_LIMIT, "the expected name is 60 characters", len(want))
    expect(view.clean_name(messy) == want, "clean_name", view.clean_name(messy), want)
    got = build(inputs(cards=[shown(name=messy)]))
    expect(got["cards"][0]["name"] == want, "build", got["cards"][0]["name"], want)
    expect(len(got["cards"][0]["name"]) <= NAME_LIMIT, "length", len(got["cards"][0]["name"]))
    emoji = build(inputs(cards=[shown(name="\U0001F3F3\ufe0f\u200d\U0001F308 pride")]))
    expect(emoji["cards"][0]["name"] == "\U0001F3F3\ufe0f\u200d\U0001F308 pride", "an emoji of several parts", emoji["cards"][0]["name"])
    expect(encoded(got) and encoded(emoji), "the objects encode")


@test("names: a feature card's name stays whole")
def _link_stays_whole():
    link = "phone-layout-" + "w" * 120 + "\u202e\x07\u2028end"
    note = "Focus " + "n" * 190 + "\u202e\x07\n end"
    got = build(inputs(state=good_state(focus=note), cards=[shown(name="\u202e" + "n" * 90, link=link)]))
    card = got["cards"][0]
    expect(card["link"] == link, "link was changed", card["link"])
    expect(len(card["link"]) > NAME_LIMIT, "the link is longer than a session name may be", len(card["link"]))
    expect(got["focus"] == note, "the focus note was changed", got["focus"])
    expect(card["name"] == "n" * NAME_LIMIT, "while the session's name is cut and cleaned", card["name"])
    expect(build(inputs(cards=[shown(link=None)]))["cards"][0]["link"] is None, "no link stays None")


@test("names: every control character, line and paragraph separator and half of an emoji goes")
def _removed_categories():
    left = []
    for char in CONTROLS + LINE_AND_PARAGRAPH + SURROGATES:
        if view.clean_name("a" + char + "b") != "ab":
            left.append("U+{:04X}".format(ord(char)))
    expect(not left, "not removed:", left)
    expect(len(CONTROLS) == 65, "the control characters tried", len(CONTROLS))
    expect(view.clean_name("\n\r\t\x00\x1b[31mred\x7f") == "[31mred", "a mix", view.clean_name("\n\r\t\x00\x1b[31mred\x7f"))


@test("names: each direction-changing character goes, and its neighbours stay")
def _direction_characters():
    left = [("U+{:04X}".format(ord(c))) for c in DIRECTION if view.clean_name("a" + c + "b") != "ab"]
    expect(not left, "not removed:", left)
    expect(len(DIRECTION) == 12, "the direction characters tried", len(DIRECTION))
    gone = [("U+{:04X}".format(ord(c))) for c in STAYS if view.clean_name("a" + c + "b") != "a" + c + "b"]
    expect(not gone, "removed, but meant to stay:", gone)
    expect(len(STAYS) == 16, "the neighbours tried", len(STAYS))
    for word in WORDS:
        expect(view.clean_name(word) == word, "a word in another script was changed", word)


@test("names: a removed character leaves no blank, and the blanks that are there stay")
def _no_blank_left():
    expect(view.clean_name("a\u202eb\x00c\u2028d\ud83de") == "abcde", "removed", view.clean_name("a\u202eb\x00c\u2028d\ud83de"))
    expect(view.clean_name(" a  b ") == " a  b ", "spaces are not trimmed or joined", view.clean_name(" a  b "))
    expect(view.clean_name("a \u202e b") == "a  b", "the spaces around it stay", view.clean_name("a \u202e b"))


@test("names: the cut is after the cleaning, at 60 code points")
def _cut_after_cleaning():
    clean = view.clean_name
    expect(clean("a" * 60) == "a" * 60, "60 stay")
    expect(clean("a" * 61) == "a" * 60, "61 are cut to 60")
    expect(clean("a" * 500) == "a" * 60, "500 are cut to 60")
    expect(clean("\u202e" * 10 + "a" * 60) == "a" * 60, "removed ones do not count", len(clean("\u202e" * 10 + "a" * 60)))
    expect(clean("a" * 59 + "\x00" + "bc") == "a" * 59 + "b", "a control inside the first 60", clean("a" * 59 + "\x00" + "bc"))
    expect(clean("\U0001F600" * 61) == "\U0001F600" * 60, "an emoji is one code point, not two", len(clean("\U0001F600" * 61)))
    expect(len(clean("\U0001F600" * 61)) == 60, "length")
    expect(clean("a" * 59 + "\U0001F3F3\ufe0f\u200d\U0001F308") == "a" * 59 + "\U0001F3F3", "cut inside an emoji",
           clean("a" * 59 + "\U0001F3F3\ufe0f\u200d\U0001F308"))


@test("names: emoji made of several parts survive")
def _emoji_survive():
    for emoji in EMOJI:
        expect(view.clean_name(emoji) == emoji, "changed", [hex(ord(c)) for c in emoji])
        expect(view.clean_name("x" + emoji + "y") == "x" + emoji + "y", "changed inside text", [hex(ord(c)) for c in emoji])
    expect(view.clean_name("\u200d") == "\u200d" and view.clean_name("\ufe0f") == "\ufe0f", "U+200D and U+FE0F alone stay")


@test("names: nothing left is an empty text")
def _nothing_left():
    for name in ("", "\x00", "\u202e\u2066\u2069", "\n\t\r", "\ud800\udc00", "\u2028\u2029\x7f\x85"):
        got = view.clean_name(name)
        expect(got == "" and type(got) is str, "gave {!r} for {!r}".format(got, name))
    got = build(inputs(cards=[shown(name="\u202e\x00")]))
    expect(got["cards"][0]["name"] == "" and type(got["cards"][0]["name"]) is str, "build", got["cards"][0]["name"])


@test("names: half an emoji cannot stop the whole object from being sent as UTF-8")
def _half_emoji_encodes():
    names = ["\ud83d", "x\ud83d", "\ude00y", "\ud83d\ude00", "ok \ud83d" + "z" * 70]
    cards = [shown(id="id{}".format(n), name=name) for n, name in enumerate(names)]
    got = build(inputs(cards=cards))
    encoded(got)
    expect([card["name"] for card in got["cards"]] == ["", "x", "y", "", "ok " + "z" * 57], "names",
           [card["name"] for card in got["cards"]])
    raised = False
    try:
        json.dumps(cards[1].name, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raised = True
    expect(raised, "the control: a raw half of an emoji really cannot be encoded")


@test("names: build cleans the name of a card and no other field")
def _only_the_name():
    got = build(inputs(cards=[shown(name="a\u202eb", link="l\u202ek", line="needs_approval", stage="planning")]))
    card = got["cards"][0]
    expect(card["name"] == "ab", "name", card["name"])
    expect(card["link"] == "l\u202ek", "link", card["link"])
    expect(card["id"] == "k7Qm2x" and card["stage"] == "planning" and card["line"] == "needs_approval", "other fields", card)


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("view")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
