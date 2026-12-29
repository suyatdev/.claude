"""Kit for the two suites of part 6B (page_moves.test.py: dragging, and what can be read and hit; page_menu.test.py: the menu, the pin
mark, the list of feature cards and the one way that note, pin and link are sent). Not a suite itself; built on page_kit.py.

What it holds, so that neither suite has a private copy: the names and the lists of cards the tests give a page; reading the
page (`ids`, `layout`, `entries`, `active`, `trouble`); real input (`Hand`: a finger or the mouse, `press`, `click`); the menu
(`open_menu`, `pick`, `choose`); what reached the gate (`sent`, `wait_sent`, `nothing_sent`); and `lose`, which waits out the
3 seconds of a reply that did not come. A helper that only one suite uses stands in that suite.

Fingers, mouse and keys are `Input.dispatchTouchEvent`, `Input.dispatchMouseEvent` and `Input.dispatchKeyEvent`: nothing a test is
about is `dispatchEvent` from a script. A "nothing happens" wait is marked NEGATIVE.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import json
import math
import os
import sys
from typing import Callable, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this folder off sys.path; appended, never put in front

import page_kit as pk  # noqa: E402

expect, sk, card, NEGATIVE = pk.expect, pk.sk, pk.card, pk.NEGATIVE
FIXED = ["What the folder says", "No card"]
NAMES = {"a": "alpha", "b": "bravo", "c": "charlie", "d": "delta", "e": "echo", "x": "xray", "y": "yankee"}
KEY_CODES = {"ArrowDown": 40, "ArrowUp": 38, "Home": 36, "End": 35, "Escape": 27, "Tab": 9, "Enter": 13}
DRAG_PIXELS = 6  # a drag begins after 6 pixels
ANSWERS_JS = ("__net.list().filter(function (e) { return e.kind === 'fetch' && e.method === 'POST' && e.body; })"
              ".map(function (e) { return [e.path, e.status]; })")
LAYOUT_JS = ("[].map.call(document.querySelectorAll('#cards li[data-id]'), function (li) { var r = li.getBoundingClientRect(); "
             "return {id: li.getAttribute('data-id'), done: li.getAttribute('data-stage') === 'done', left: r.left + scrollX, "
             "right: r.right + scrollX, top: r.top + scrollY, bottom: r.bottom + scrollY}; })")
MENU_SHOWN_JS = "(function () { var m = document.getElementById('menu'); return !!m && !m.hidden && m.getClientRects().length > 0; })()"
ENTRIES_JS = ("[].map.call(document.querySelectorAll('#menu [role=\"menuitem\"]'), "
              "function (b) { return (b.textContent || '').trim(); })")
ACTIVE_JS = ("(function () { var a = document.activeElement, li = a && a.closest ? a.closest('#cards li[data-id]') : null; "
             "return {card: li ? li.getAttribute('data-id') : null, role: a ? a.getAttribute('data-role') : null, "
             "inMenu: !!a && !!a.closest('#menu'), text: a ? (a.textContent || '').trim() : null}; })()")


# ------------------------------------------------------------------ what a page is given, and what is read from it

def lineup(order: str = "abcd", done: str = "", **by_id) -> list:
    """Cards in this order, then the Done ones; `by_id` maps an id to the fields it differs in."""
    return ([card(i, NAMES[i], **by_id.get(i, {})) for i in order]
            + [card(i, NAMES[i], "done", line="idle", **by_id.get(i, {})) for i in done])


def sel(id_: str, role: str = "") -> str:
    return '#cards li[data-id="{}"]'.format(id_) + (' [data-role="{}"]'.format(role) if role else "")


def ids(board: pk.Board) -> list:
    return board.ev("[].map.call(document.querySelectorAll('#cards li[data-id]'), function (li) { return li.getAttribute('data-id'); })")


def trouble(board: pk.Board) -> str:
    return board.text("#trouble") or ""


def see(board: pk.Board, want: list, what: str = "his list to be drawn") -> None:
    sk.wait_for(lambda: ids(board) == want, "{} - wanted {}, the page shows {}".format(what, want, ids(board)))


def layout(board: pk.Board) -> list:
    """The numbered cards in page coordinates."""
    return [one for one in board.ev(LAYOUT_JS) if not one["done"]]


def middle(board: pk.Board, id_: str, role: str) -> tuple:
    got = board.ev("(function () { var e = document.querySelector(" + json.dumps(sel(id_, role)) + "); if (!e) return null; "
                   "var r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
    expect(got is not None, "card", id_, "has no", role, "(data-role=\"{}\")".format(role))
    return tuple(got)


def menu_shown(board: pk.Board) -> bool:
    return bool(board.ev(MENU_SHOWN_JS))


def entries(board: pk.Board) -> list:
    return board.ev(ENTRIES_JS)


def wait_entries(board: pk.Board, want: list) -> None:
    sk.wait_for(lambda: entries(board) == want, "the entries to be {} (now {})".format(want, entries(board)))


def active(board: pk.Board) -> dict:
    return board.ev(ACTIVE_JS)


def focus_on(board: pk.Board, id_: str, what: str) -> None:
    now = active(board)
    expect(now["card"] == id_ and now["role"] == "menu", what + ": the focus is on", now, "not on the menu button of card", id_)


# ------------------------------------------------------------------ real input

class Hand:
    """A finger (real touch events, several at once) or the mouse (real mouse events)."""

    def __init__(self, board: pk.Board, kind: str = "touch") -> None:
        self.board, self.kind, self.at, self.button, self.carry, self.start = board, kind, {}, "left", None, None
        if kind == "touch":
            board.tab.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

    def _send(self, kind: str, x: float, y: float, finger: int = 1, pressed: bool = True) -> None:
        if self.kind == "touch":  # touchStart and touchMove list every finger that is down; touchEnd the one that is lifted
            points = [(finger, (x, y))] if kind == "touchEnd" else sorted(self.at.items())
            touches = [{"x": a, "y": b, "id": n} for n, (a, b) in points]
            return self.board.tab.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": touches})
        buttons = (1 if self.button == "left" else 2) if pressed else 0
        button = self.button if pressed or kind != "mouseMoved" else "none"
        self.board.tab.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "clickCount": 1, "buttons": buttons, "button": button})

    def down(self, x: float, y: float, finger: int = 1, button: str = "left") -> None:
        self.button, self.at[finger] = button, (x, y)
        self.start = (x, y) if finger == 1 else self.start
        if self.kind == "mouse":
            self._send("mouseMoved", x, y, pressed=False)
        self._send("touchStart" if self.kind == "touch" else "mousePressed", x, y)

    def grab(self, id_: str) -> tuple:
        """Down on a card's handle; remembers where it stood, so that `move_to` can wait until it follows the pointer."""
        rect = [one for one in layout(self.board) if one["id"] == id_][0]
        (x, y), (sx, sy) = middle(self.board, id_, "handle"), self.board.ev("[scrollX, scrollY]")
        self.carry = (id_, rect, x + sx, y + sy)
        self.down(x, y)
        return x, y

    def move_to(self, x: float, y: float, step: float = 8, finger: int = 1) -> None:
        """In small steps, as from a hand; then until a grabbed card has caught up."""
        x0, y0 = self.at[finger]
        count = max(1, int(math.ceil(math.hypot(x - x0, y - y0) / step)))
        for i in range(1, count + 1):
            self.at[finger] = (x0 + (x - x0) * i / count, y0 + (y - y0) * i / count)
            self._send("touchMove" if self.kind == "touch" else "mouseMoved", *self.at[finger], finger)
        if self.carry and finger == 1 and math.hypot(x - self.start[0], y - self.start[1]) >= DRAG_PIXELS:
            id_, rect, px0, py0 = self.carry
            sx, sy = self.board.ev("[scrollX, scrollY]")

            def now() -> list:
                return [one for one in layout(self.board) if one["id"] == id_]

            def caught_up() -> bool:
                return bool(now() and abs(now()[0]["left"] - rect["left"] - (x + sx - px0)) < 3
                            and abs(now()[0]["top"] - rect["top"] - (y + sy - py0)) < 3)
            sk.wait_for(caught_up, "the handle of card {} to drag it: li[data-dragged], moved with the pointer to {}, {}".format(id_, x, y))

    def up(self, finger: int = 1) -> None:
        x, y = self.at.pop(finger)
        self._send("touchEnd" if self.kind == "touch" else "mouseReleased", x, y, finger, pressed=False)


def press(board: pk.Board, name: str) -> None:
    base = {"key": name, "code": name, "windowsVirtualKeyCode": KEY_CODES[name]}
    board.tab.send("Input.dispatchKeyEvent", dict(base, type="keyDown", **({"text": "\r"} if name == "Enter" else {})))
    board.tab.send("Input.dispatchKeyEvent", dict(base, type="keyUp"))


def click(board: pk.Board, x: float, y: float) -> None:
    for kind, buttons in (("mouseMoved", 0), ("mousePressed", 1), ("mouseReleased", 0)):
        board.tab.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "buttons": buttons, "clickCount": 1})


# ------------------------------------------------------------------ the menu

def pick(board: pk.Board, words: str, nth: int = 0) -> None:
    """Clicks the nth entry of that name, once the menu has it."""
    js = ("(function () { var all = [].filter.call(document.querySelectorAll('#menu [role=\"menuitem\"]'), "
          "function (b) { return (b.textContent || '').trim() === " + json.dumps(words) + "; }), b = all[" + str(nth) + "]; if (!b) return null; "
          "b.scrollIntoView({block: 'nearest'}); var r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
    click(board, *sk.wait_for(lambda: board.ev(js), "the menu to have an entry {!r} (it has {})".format(words, entries(board))))


def open_menu(board: pk.Board, id_: str) -> None:
    board.ev("document.querySelector({}).scrollIntoView({{block: 'center'}}); true".format(json.dumps(sel(id_, "menu"))))
    click(board, *middle(board, id_, "menu"))
    sk.wait_for(lambda: menu_shown(board),
                "the menu of card {} to be shown after a click on its menu button (no #menu, or it is still hidden)".format(id_))


def choose(board: pk.Board, id_: str, *words) -> None:
    """Opens a card's menu and picks these entries one after the other."""
    open_menu(board, id_)
    for word in words:
        pick(board, *((word,) if isinstance(word, str) else word))


# ------------------------------------------------------------------ what reached the gate

def sent(board: pk.Board, path: str) -> list:
    return [json.loads(call["body"]) for call in board.gate.calls(path)]


def wait_sent(board: pk.Board, path: str, count: int) -> list:
    sk.wait_for(lambda: board.gate.count(path) == count, "{} POST to {} (there are {})".format(count, path, board.gate.count(path)))
    return sent(board, path)


def nothing_sent(board: pk.Board, what: str) -> None:
    def posts() -> int:
        return len([call for call in board.gate.calls() if call["method"] == "POST" and call["has_body"]])
    before = posts()
    expect(sk.holds_for(lambda: posts() == before, NEGATIVE), what, "(NEGATIVE)")


def lose(board: pk.Board, make: Callable[[], None], board_in_time: Optional[Callable[[], None]] = None) -> None:
    """`make()` sends; nothing is said at 2.5 seconds and the words at 3.5, unless `board_in_time()` was called after 1."""
    make()
    board.wait("(" + ANSWERS_JS + ").length >= 1", "the page to send something")  # the click has been handled, so the 3 seconds have begun
    board.forward(1000)
    if board_in_time:
        board_in_time()
    board.forward(1500)
    expect(sk.holds_for(lambda: trouble(board) == "", NEGATIVE), "it said that the reply was lost after 2.5 seconds (NEGATIVE):", trouble(board))
    board.forward(1000)


def note(board: pk.Board, text: str) -> Callable[[], None]:
    """What a test hands to `lose`: types the text into the note and presses Enter."""
    def write() -> None:
        board.tab.type_into("#focus", text)
        press(board, "Enter")
    return write
