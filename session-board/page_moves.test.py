#!/usr/bin/env python3
"""Tests for session-board/index.html, part 6B: dragging. A card is held by its handle with a finger or the mouse, and the page
scrolls by itself at the edges. Plus what can be read and hit on the menu, the marks and the handle. The menu, the pin mark, the list
of feature cards and the one way that note, pin and link are sent are in page_menu.test.py; what both need is in moves_kit.py.
Headless Chrome against the real server.py with a FakeEngine.
Run: /usr/bin/python3 -I session-board/page_moves.test.py        (and again with Homebrew python3.14)
Spec: docs/features/session-board.md, Contracts 3, 6 and 9. Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 6, Part 6B.
Fingers, mouse and keys are real input (`Input.dispatch...`). A "nothing happens" wait is marked NEGATIVE. Where a card must land, the
plan's rule is worked out here from the rectangles at the start (`landing`), not read from the page. No receipt (a timing suite with no
partner file); without Chrome each test is skipped, by name. TEST_ONLY=<part of a name> runs those. Python 3.9: no `match`, no `X | Y`.
"""

import os
import sys
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this folder off sys.path; appended, never put in front

import page_kit as pk  # noqa: E402
from moves_kit import (  # noqa: E402
    FIXED, Hand, choose, click, ids, layout, lineup, middle, nothing_sent, open_menu, pick, press, see, sent, wait_entries, wait_sent)

kit, expect, test, sk = pk.kit, pk.expect, pk.kit.test, pk.sk
card, obj_of, NEGATIVE = pk.card, pk.obj_of, pk.NEGATIVE
EDGE, SAFE = 60, 70  # the page scrolls within EDGE of an edge; a test that does not want that stays SAFE away
HTML_NAME, HTML_LINK = "<img src=x onerror=window.__pwned=1>", "<img src=y onerror=window.__pwned=2>&amp;</script><b id=pwn>q</b>"
WATCH_JS = ("window.__seen = []; new MutationObserver(function (rs) { rs.forEach(function (r) { window.__seen.push(r.attributeName); }); }).observe("
            "document.getElementById('cards'), {subtree: true, attributes: true, "
            "attributeFilter: ['data-dragged', 'data-drop', 'data-drop-last']}); ")
TOUCH_ACTIONS_JS = (WATCH_JS + "(function () { var s = {}, q = function (r) { return document.querySelector('#cards li[data-id=\"c3\"]' + "
                    "(r ? ' [data-role=\"' + r + '\"]' : '')); }; "
                    "['handle', 'name', 'pin', 'menu', ''].forEach(function (r) { s[r || 'card'] = getComputedStyle(q(r)).touchAction; }); "
                    "return s; })()")
TOOLS_JS = ("[].map.call(document.querySelectorAll('.tools button'), function (b) { var r = b.getBoundingClientRect(), h = document.elementFromPoint("
            "r.left + r.width / 2, r.top + r.height / 2); "
            "return [b.closest('li').getAttribute('data-id'), b.getAttribute('data-role'), r.width, r.height, h === b]; })")
LOOK_JS = ("(function () { var last = [].filter.call(document.querySelectorAll('#cards li[data-id]'), function (li) { "
           "return li.getAttribute('data-stage') !== 'done' && !li.hasAttribute('data-dragged'); }).pop(), "
           "shown = [].slice.call(document.querySelectorAll('li[data-dragged], li[data-drop]')); "
           "if (last && document.getElementById('cards').hasAttribute('data-drop-last')) shown.push(last); "
           "return shown.map(function (e) { var s = getComputedStyle(e); "
           "return s.boxShadow !== 'none' || s.outlineStyle !== 'none' || s.transform !== 'none' || "
           "getComputedStyle(e, '::after').content !== 'none' || "
           "getComputedStyle(e, '::before').content !== 'none'; }); })()")
# How a card or the list looks: the box (outline, shadow, border) and everything else a mark could change. Read before, during and after.
LOOKS_JS = ("(function () { var box = ['outlineStyle', 'outlineWidth', 'outlineColor', 'outlineOffset', 'boxShadow', 'borderTopStyle', "
            "'borderTopWidth', 'borderTopColor', 'borderRightStyle', 'borderRightWidth', 'borderRightColor', 'borderBottomStyle', "
            "'borderBottomWidth', 'borderBottomColor', 'borderLeftStyle', 'borderLeftWidth', 'borderLeftColor'], "
            "more = ['backgroundColor', 'transform', 'opacity', 'color'], out = {}; "
            "function read(e, props) { var s = getComputedStyle(e); return props.map(function (p) { return s[p]; }).concat("
            "[getComputedStyle(e, '::before').content, getComputedStyle(e, '::after').content]).join('|'); } "
            "function look(e) { return {box: read(e, box), all: read(e, box.concat(more))}; } "
            "out.cards = look(document.getElementById('cards')); "
            "[].forEach.call(document.querySelectorAll('#cards li[data-id]'), function (li) { out[li.getAttribute('data-id')] = look(li); }); "
            "return out; })()")
LEFT_JS = ("(function () { var out = []; [].forEach.call(document.querySelectorAll('#cards li[data-id]'), function (li) { "
           "var id = li.getAttribute('data-id'); if (li.hasAttribute('data-dragged')) out.push('data-dragged on ' + id); "
           "if (li.hasAttribute('data-drop')) out.push('data-drop on ' + id); "
           "if (li.style.transform !== '' || getComputedStyle(li).transform !== 'none') out.push('a transform on ' + id); }); "
           "if (document.getElementById('cards').hasAttribute('data-drop-last')) out.push('data-drop-last on #cards'); return out; })()")
BOOM = "boom-6b"  # the message of the one error the test makes the page throw
THROW_ONCE_JS = ("(function () { var real = Element.prototype.setAttribute; window.__threw = 0; "
                 "Element.prototype.setAttribute = function (name) { if (name === 'data-drop' && !window.__threw) { "
                 "Element.prototype.setAttribute = real; window.__threw = 1; throw new Error('" + BOOM + "'); } "
                 "return real.apply(this, arguments); }; })()")
MENU_BOX_JS = ("(function () { var m = document.getElementById('menu'), r = m.getBoundingClientRect(), s = getComputedStyle(m); "
               "return {left: r.left, top: r.top, right: r.right, bottom: r.bottom, w: innerWidth, h: innerHeight, "
               "scrolls: m.scrollHeight > m.clientHeight "
               "&& /auto|scroll/.test(s.overflowY), page: document.documentElement.scrollWidth}; })()")
LOW_ENTRIES_JS = ("[].filter.call(document.querySelectorAll('#menu [role=\"menuitem\"]'), "
                  "function (b) { return b.getBoundingClientRect().height < 44; }).length")
CROWD = [card("c{}".format(i), "card {}".format(i)) for i in range(30)]
GONE, STATUS_404 = "That card is not on the board any more.", "the server responded with a status of 404"
PINS_JS = ("[].reduce.call(document.querySelectorAll('#cards li[data-id]'), function (out, li) { "
           "var p = li.querySelector('[data-role=\"pin\"]'); "
           "if (p) out[li.getAttribute('data-id')] = [(p.textContent || '').trim(), p.getAttribute('aria-label')]; return out; }, {})")
HANDLES_JS = ("[].map.call(document.querySelectorAll('#cards li[data-id] [data-role=\"handle\"]'), "
              "function (h) { return [h.getAttribute('tabindex'), h.getAttribute('aria-hidden')]; })")
NO_PIN = ["", "Not pinned"]


# ------------------------------------------------------------------ what is read from the page while a card is held

def scroll_y(board: pk.Board) -> float:
    return board.ev("scrollY")


def after(order: list, held: str):
    """The card `held` lands in front of."""
    return order[order.index(held) + 1] if order.index(held) + 1 < len(order) else None


def landing(rects: list, held: str, px: float, py: float) -> list:
    # The plan's rule, from the rectangles at the start (page coordinates): before the first other card whose lower edge the pointer
    # is above and, in that card's row, left of its middle; below all of them it is the last number.
    others = [one for one in rects if one["id"] != held]
    for i, one in enumerate(others):
        if py < one["bottom"] and (py < one["top"] or px < (one["left"] + one["right"]) / 2):
            return [o["id"] for o in others[:i]] + [held] + [o["id"] for o in others[i:]]
    return [o["id"] for o in others] + [held]


def aim(board: pk.Board, rects: list, held: str, before) -> tuple:
    """(x, y) on the screen where `held` lands before the card `before` (None: last), and the list."""
    others, (sx, sy) = [one for one in rects if one["id"] != held], board.ev("[scrollX, scrollY]")
    target = [one for one in others if one["id"] == before]
    x, y = (target[0]["left"] + 6, (target[0]["top"] + target[0]["bottom"]) / 2) if target else (100, others[-1]["bottom"] + 25)
    return x - sx, y - sy, landing(rects, held, x, y)


def calm(board: pk.Board) -> list:
    """Numbered cards on the screen and far enough from both edges that holding one there starts no scrolling."""
    return board.ev("(function () { var top = document.getElementById('top').getBoundingClientRect().bottom, out = []; "
                    "[].forEach.call(document.querySelectorAll('#cards li[data-id]'), function (li) { var r = li.getBoundingClientRect(); "
                    "if (li.getAttribute('data-stage') !== 'done' && r.top > top + SAFE && r.bottom < innerHeight - SAFE) "
                    "out.push(li.getAttribute('data-id')); }); return out; })()".replace("SAFE", str(SAFE)))


def marks(board: pk.Board) -> dict:
    return board.ev("({dragged: [].map.call(document.querySelectorAll('li[data-dragged]'), function (l) { return l.getAttribute('data-id'); }), "
                    "drop: [].map.call(document.querySelectorAll('li[data-drop]'), function (l) { return l.getAttribute('data-id'); }), "
                    "last: document.getElementById('cards').hasAttribute('data-drop-last')})")


def expect_marks(board: pk.Board, dragged, before=None) -> None:
    """li[data-dragged], li[data-drop] before which it would land or #cards[data-drop-last]; none if `dragged` is None."""
    want = {"dragged": [dragged] if dragged else [], "drop": [before] if before else [], "last": bool(dragged) and before is None}
    sk.wait_for(lambda: marks(board) == want,
                "the marks to be {} (now {}): the handle must mark the held card, the place and the end".format(want, marks(board)))


def carry(board: pk.Board, hand: Hand, held: str, before) -> list:
    """Takes the handle of `held`, carries it to where it lands before `before` (None: last); returns the list."""
    rects = layout(board)
    hand.grab(held)
    x, y, expected = aim(board, rects, held, before)
    hand.move_to(x, y)
    return expected


def pinned_at(place: int) -> list:
    return [str(place), "Pinned at place {}. Release".format(place)]


def marks_are(board: pk.Board, want: dict, what: str) -> None:
    sk.wait_for(lambda: board.ev(PINS_JS) == want, "{} (the pin marks are {}, wanted {})".format(what, board.ev(PINS_JS), want))


def measure(board: pk.Board, root: str = "document.body") -> dict:
    return board.ev("(function () { " + pk.LUMINANCE_JS + """
      var T = window.__t, bad = [], n = 0;
      [].forEach.call(ROOT.querySelectorAll('*'), function (el) {
        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || !T.visible(el)) return;
        if (![].some.call(el.childNodes, function (c) { return c.nodeType === 3 && c.data.trim(); })) return;
        n++;
        var bg = bgOf(el), c = rgba(getComputedStyle(el).color), fg = [0, 1, 2].map(function (i) { return c[i] * c[3] + bg[i] * (1 - c[3]); });
        var l1 = lum(fg), l2 = lum(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05), op = 1;
        for (var p = el; p && p.nodeType === 1; p = p.parentElement) op *= parseFloat(getComputedStyle(p).opacity);
        if (ratio < 4.5 || op < 1) bad.push({text: (el.textContent || '').trim().slice(0, 40), ratio: Math.round(ratio * 100) / 100, opacity: op});
      });
      return {n: n, bad: bad};
    })()""".replace("ROOT", root))


# ------------------------------------------------------------------ dragging

@test("drag: a finger on the handle moves the card, and the whole list as he saw it is sent")
def _finger_moves():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        hand, rects = Hand(board), layout(board)
        expect(carry(board, hand, "a", "d") == ["b", "c", "a", "d"], "the test's own aim is wrong")
        expect_marks(board, "a", "d")
        expect([one for one in layout(board) if one["id"] != "a"] == [one for one in rects if one["id"] != "a"]
               and ids(board) == ["a", "b", "c", "d", "x"], "the list flowed during the drag: the other cards moved", ids(board))
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": ["b", "c", "a", "d"]}] and board.gate.calls("/api/pin")[0]["token"],
               "the drop sent", sent(board, "/api/pin"))
        see(board, ["b", "c", "a", "d", "x"])
        expect_marks(board, None)
        board.wait_text("#say", "alpha: place 3")


@test("drag: a finger anywhere else scrolls and sends nothing")
def _scrolls_elsewhere():
    with pk.open_board(obj_of(CROWD), size=(390, 800)) as board:
        hand, touch = Hand(board), board.ev(TOUCH_ACTIONS_JS)
        expect(touch["handle"] == "none" and all(touch[role] != "none" for role in ("name", "pin", "menu", "card")),
               "only the handle may have touch-action: none:", touch)
        for role in ("name", "pin", "menu"):
            board.ev("window.scrollTo(0, 0); true")
            x, y = middle(board, "c3", role)
            hand.down(x, y)
            hand.move_to(x, y - 250, step=4)
            hand.up()
            sk.wait_for(lambda: scroll_y(board) > 60, "a finger on the {} to scroll the page (scrollY {})".format(role, scroll_y(board)))
        nothing_sent(board, "a finger away from the handle sent something")
        expect(board.ev("window.__seen") == [], "a finger away from the handle began a drag:", board.ev("window.__seen"))


@test("drag: a new order waits until the finger lifts")
def _order_waits():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        hand = Hand(board)
        expected = carry(board, hand, "a", "d")
        board.publish(obj_of(lineup("dcba", "x") + [card("e", "echo")]))
        expect(ids(board) == ["a", "b", "c", "d", "x"] and marks(board)["dragged"] == ["a"], "a board was drawn while a finger was down:", ids(board))
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": expected}],
               "the list that was sent is not the one he saw:", sent(board, "/api/pin"))
        see(board, ["b", "c", "a", "d", "e", "x"], "the board that waited, drawn in his order with the card he did not have after it, Done last")


@test("drag: with a mouse, and let go below the last numbered card")
def _mouse_below():
    with pk.open_board(obj_of(lineup(done="xy"))) as board:
        hand = Hand(board, "mouse")
        hand.down(*middle(board, "a", "handle"), button="right")
        hand.move_to(200, 400)
        expect(sk.holds_for(lambda: marks(board)["dragged"] == [], NEGATIVE), "the right button began a drag (NEGATIVE)")
        hand.up()
        nothing_sent(board, "the right button sent something")
        expect(carry(board, hand, "a", None) == ["b", "c", "d", "a"], "the test's own aim is wrong")
        expect_marks(board, "a", None)
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": ["b", "c", "d", "a"]}], "the drop sent", sent(board, "/api/pin"))
        see(board, ["b", "c", "d", "a", "x", "y"], "the Done cards to stay below")
        board.wait_text("#say", "alpha: place 4")


@test("drag: a small movement on the handle is a tap and sends nothing")
def _tap():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        hand, (x, y) = Hand(board), middle(board, "a", "handle")
        hand.down(x, y)
        board.publish(obj_of(lineup("dcba", "x")))
        expect(ids(board) == ["a", "b", "c", "d", "x"],
               "a board was drawn while a finger was down on the handle (it must hold boards back from the pointerdown):", ids(board))
        hand.move_to(x + 5, y, step=1)
        expect(sk.holds_for(lambda: marks(board)["dragged"] == [], NEGATIVE), "5 pixels began a drag (NEGATIVE)")
        hand.up()
        nothing_sent(board, "a tap sent something")
        see(board, ["d", "c", "b", "a", "x"], "the board that waited, drawn after the tap")
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        hand, (x, y) = Hand(board, "mouse"), middle(board, "a", "handle")
        hand.down(x, y)
        hand.move_to(x + 7, y, step=1)
        expect_marks(board, "a", "b")
        hand.move_to(x, y, step=1)
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": ["a", "b", "c", "d"]}],
               "7 pixels began a drag, and a drop where it was sent", sent(board, "/api/pin"))


@test("drag: a cancelled one sends nothing and shows the newest board")
def _cancelled():
    for how, newest in (("touch cancel", "dcba"), ("Escape", "cabd"), ("hidden", "bdac")):
        with pk.open_board(obj_of(lineup(done="x"))) as board:
            hand = Hand(board, "touch" if how == "touch cancel" else "mouse")
            carry(board, hand, "a", "d")
            expect_marks(board, "a", "d")
            board.publish(obj_of(lineup(newest, "x")))
            expect(ids(board) == ["a", "b", "c", "d", "x"], how + ": a board was drawn while held:", ids(board))
            if how == "touch cancel":
                board.tab.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
                hand.at.clear()
            elif how == "Escape":
                press(board, "Escape")
            else:
                board.hide()
            expect_marks(board, None)
            see(board, list(newest) + ["x"], how + ": the board that waited, not his list")
            board.hide(False)
            if hand.at:
                hand.up()
            nothing_sent(board, how + ": a cancelled drag sent something")


@test("drag: a second finger changes nothing")
def _second_finger():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        hand, rects, other = Hand(board), layout(board), middle(board, "b", "handle")
        x, y = hand.grab("a")
        hand.move_to(x - 10, y, step=4)
        hand.down(*other, finger=2)
        hand.move_to(other[0], other[1] + 40, finger=2)
        hand.up(finger=2)
        expect(sk.holds_for(lambda: marks(board)["dragged"] == ["a"], NEGATIVE),
               "a second finger took the drag away from the first (NEGATIVE):", marks(board))
        x2, y2, expected = aim(board, rects, "a", "d")
        hand.move_to(x2, y2)
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": expected}],
               "the first finger's drop is not what was sent:", sent(board, "/api/pin"))
        nothing_sent(board, "the second finger sent something")


@test("drag: with the page scrolled")
def _scrolled():
    for size in ((390, 800), (1280, 700)):
        with pk.open_board(obj_of(CROWD), size=size) as board:
            hand = Hand(board)
            board.ev("window.scrollTo(0, 250); true")
            base, near = scroll_y(board), calm(board)
            expect(base > 100 and len(near) >= 4, size,
                   "the page is too short to scroll, or too few cards are on the screen away from the edges:", base, near)
            expected = carry(board, hand, near[0], near[-1])
            expect_marks(board, near[0], after(expected, near[0]))
            hand.up()
            expect(wait_sent(board, "/api/pin", 1) == [{"id": near[0], "order": expected}], size,
                   "a drop on a scrolled page sent", sent(board, "/api/pin"), "wanted", expected)
            expect(scroll_y(board) == base, size, "the page scrolled by itself in the middle of the screen:", scroll_y(board))
            see(board, expected)


@test("drag: held near an edge the page scrolls by itself, and stops when he moves away")
def _edge_scroll():
    with pk.open_board(obj_of(CROWD), size=(390, 800)) as board:
        hand = Hand(board)
        inner, top = board.ev("innerHeight"), board.ev("document.getElementById('top').getBoundingClientRect().bottom")
        high, low, end = top + 30, inner - 30, "document.documentElement.scrollHeight - innerHeight"

        def hold(held: str, x: float, y: float) -> None:
            bx, by = hand.grab(held)
            hand.move_to(bx + 12, by, step=4)
            hand.move_to(x, y, step=40)
        for count, (to_top, zone) in enumerate(((True, high), (False, low)), 1):  # from the last row to place 1, and back, in one go each
            board.ev("window.scrollTo(0, {}); true".format("1e6" if to_top else "0"))
            rects = layout(board)
            held = rects[-1 if to_top else 0]["id"]
            hold(held, 14, zone)
            far = scroll_y(board)
            board.forward(1000)
            expect(450 <= abs(far - scroll_y(board)) <= 750, "the page scrolled", scroll_y(board) - far,
                   "pixels in a second at the edge, about 600 are asked for")
            hand.move_to(200, top + 100 if to_top else inner - 100, step=40)  # 70 pixels further from the edge: outside the zone
            still = scroll_y(board)
            board.forward(1000)
            expect(scroll_y(board) == still, "the page went on scrolling after he moved away from the edge:", still, scroll_y(board))
            hand.move_to(14, zone, step=40)

            def arrived() -> bool:
                return scroll_y(board) == (0 if to_top else board.ev(end))
            for _ in range(60):
                if arrived():
                    break
                board.forward(250)
            expect(arrived(), "the page did not scroll to the end of the list within 15 seconds at the edge")
            expected = landing(rects, held, 14, zone + scroll_y(board))
            expect_marks(board, held, after(expected, held))
            hand.up()
            expect(wait_sent(board, "/api/pin", count)[-1] == {"id": held, "order": expected},
                   "the whole list was not sent:", sent(board, "/api/pin")[-1]["order"][:3], expected[:3])
            see(board, expected)
        board.ev("window.scrollTo(0, 0); true")  # letting go stops it at once
        hold(layout(board)[0]["id"], 14, low)
        board.forward(500)
        expect(scroll_y(board) > 100, "the page did not scroll at the lower edge:", scroll_y(board))
        hand.up()
        wait_sent(board, "/api/pin", 3)
        gone = board.ev("document.body.offsetHeight && scrollY")  # the redraw of his list may move the page by itself (scroll anchoring)
        board.forward(1000)
        expect(scroll_y(board) == gone, "the page went on scrolling after he let go:", gone, scroll_y(board))
        # a card held at the lower edge: the scrolling must not begin before the drag has
        board.ev("var h = document.querySelector('#cards li[data-id=\"c10\"] [data-role=\"handle\"]').getBoundingClientRect();"
                 "window.scrollTo(0, h.top + h.height / 2 + scrollY - " + str(low) + "); true")
        mouse = Hand(board, "mouse")
        x, y = mouse.grab("c10")
        mouse.move_to(x + 3, y, step=1)
        base = scroll_y(board)
        board.forward(1000)
        expect(y > inner - EDGE and scroll_y(board) == base and marks(board)["dragged"] == [],
               "the page scrolled before the drag had begun:", base, scroll_y(board))
        mouse.move_to(x + 12, y, step=3)
        board.forward(500)
        expect(scroll_y(board) > base + 100, "the page did not scroll with a held card at the lower edge:", base, scroll_y(board))
        mouse.up()


@test("drop: his list stays until the next board")
def _list_stays():
    with pk.open_board(obj_of(lineup(done="x")), constants={"BEAT": 0.15}) as board:
        hand = Hand(board, "mouse")
        carry(board, hand, "a", "d")
        hand.up()
        wait_sent(board, "/api/pin", 1)
        see(board, ["b", "c", "a", "d", "x"])
        board.wait("__net.beats() > 1", "a heartbeat")
        board.forward(3000)
        expect(sk.holds_for(lambda: ids(board) == ["b", "c", "a", "d", "x"], NEGATIVE),
               "a tick or a heartbeat took his list away (NEGATIVE):", ids(board))
        board.publish(obj_of(lineup(done="x")))
        see(board, ["a", "b", "c", "d", "x"], "the next board to end his order, even if it is the old one")
        board.publish(obj_of(lineup("cbda", "x")))
        see(board, ["c", "b", "d", "a", "x"], "the next board's order")


@test("drag: Escape ends it and leaves the note he is typing alone")
def _escape_keeps_note():
    with pk.open_board(obj_of(lineup(done="x"), focus="Start")) as board:
        board.tab.type_into("#focus", "his text")
        hand = Hand(board, "mouse")
        carry(board, hand, "a", "d")
        expect_marks(board, "a", "d")
        expect(board.ev("document.activeElement.id") == "focus", "the test's own premise: a press on the handle leaves the focus in the field")
        press(board, "Escape")
        expect_marks(board, None)
        expect(board.ev(LEFT_JS) == [] and ids(board) == ["a", "b", "c", "d", "x"], "the card did not go back:", board.ev(LEFT_JS), ids(board))
        hand.up()
        nothing_sent(board, "Escape during a drag sent something")
        expect(sk.holds_for(lambda: board.ev("document.getElementById('focus').value") == "his text", NEGATIVE),
               "Escape took the note he is typing away (NEGATIVE):", board.ev("document.getElementById('focus').value"))
        board.ev("document.getElementById('focus').focus(); true")
        press(board, "Enter")
        expect(wait_sent(board, "/api/focus", 1) == [{"text": "his text"}], "Enter in the field sent", sent(board, "/api/focus"))


@test("drag: held at the very edge of the window the page stops at the end of the list")
def _very_edge():
    for gap in (5, 1):
        with pk.open_board(obj_of(CROWD), size=(390, 800)) as board:
            hand, inner = Hand(board), board.ev("innerHeight")
            board.ev("window.scrollTo(0, 0); true")
            end, rects = board.ev("document.documentElement.scrollHeight - innerHeight"), layout(board)
            held = rects[0]["id"]
            bx, by = hand.grab(held)
            hand.move_to(bx + 12, by, step=4)
            hand.move_to(14, inner - gap, step=40)
            for _ in range(80):  # 20 seconds
                board.forward(250)
            expect(scroll_y(board) <= end, gap, "pixels from the lower edge: the page scrolled to", scroll_y(board), "past the end", end,
                   "that it had before the drag")
            expected = landing(rects, held, 14, inner - gap + scroll_y(board))
            hand.up()
            expect(wait_sent(board, "/api/pin", 1)[-1] == {"id": held, "order": expected} and expected[-1] == held, gap,
                   "pixels from the lower edge: the drop is not the last place:", sent(board, "/api/pin")[-1]["order"][-3:])


@test("drop: the pin marks show the places of his list until the next board")
def _pin_marks_follow_his_list():
    old, new = {"a": NO_PIN, "b": NO_PIN, "c": pinned_at(3), "d": NO_PIN}, {"a": pinned_at(3), "b": NO_PIN, "c": pinned_at(2), "d": NO_PIN}
    with pk.open_board(obj_of(lineup(done="x", c={"pin": 3})), constants={"BEAT": 0.15}) as board:
        marks_are(board, old, "the marks of the board")
        hand = Hand(board, "mouse")
        carry(board, hand, "a", "d")
        hand.up()
        wait_sent(board, "/api/pin", 1)
        see(board, ["b", "c", "a", "d", "x"])
        marks_are(board, new, "the dropped card and the pinned card to show their places in his list")
        board.wait("__net.beats() > 1", "a heartbeat")
        board.forward(3000)
        expect(sk.holds_for(lambda: board.ev(PINS_JS) == new, NEGATIVE), "a tick or a heartbeat changed the marks (NEGATIVE):", board.ev(PINS_JS))
        click(board, *middle(board, "c", "pin"))
        wait_sent(board, "/api/pin", 2)
        board.idle()
        expect(sk.holds_for(lambda: board.ev(PINS_JS) == new, NEGATIVE), "Release changed a mark before a board came (NEGATIVE):", board.ev(PINS_JS))
        board.publish(obj_of(lineup("bcad", "x", c={"pin": 3})))
        marks_are(board, {"a": NO_PIN, "b": NO_PIN, "c": pinned_at(3), "d": NO_PIN}, "the next board to bring its own numbers")
    with pk.open_board(obj_of(lineup(done="x", c={"pin": 3})), allow=(STATUS_404,)) as board:
        go, calls = threading.Event(), []

        def slow(id_, order) -> None:  # the reply waits until the test lets it go, and is an error
            calls.append(id_)
            go.wait(30)
            raise sk.Refused(404, "card_gone", GONE)
        board.engine.drop = slow
        try:
            hand = Hand(board, "mouse")
            carry(board, hand, "a", "d")
            hand.up()
            sk.wait_for(lambda: calls, "the drop to reach the board")
            marks_are(board, new, "the marks to show his list while the reply is awaited")
        finally:
            go.set()
        board.wait_text("#trouble", GONE)
        marks_are(board, old, "the old numbers to come back after the error")


@test("drag: an error in the middle leaves no card shifted, and the next board is drawn")
def _error_midway():
    with pk.open_board(obj_of(lineup(done="x")), allow=(BOOM,)) as board:
        hand, rects = Hand(board, "mouse"), layout(board)
        x, y = hand.grab("a")
        hand.move_to(x + 20, y + 4)
        expect_marks(board, "a", "b")
        board.publish(obj_of(lineup("dcba", "x")))
        x2, y2, expected = aim(board, rects, "a", "d")
        board.ev(THROW_ONCE_JS)
        hand.at[1] = (x2, y2)
        hand._send("mouseMoved", x2, y2)  # not `move_to`: it waits for a card that is meant to be let go of
        board.wait("window.__threw === 1", "the page to set data-drop, which throws once in this test")
        sk.wait_for(lambda: len([one for one in board.tab.console if BOOM in one[1]]) == 1,
                    "the console to hold the one exception the test made (" + str(board.tab.console[:3]) + ")")
        sk.wait_for(lambda: board.ev(LEFT_JS) == [], "nothing of the drag to be left on the cards or the list after the error (left: {})"
                    .format(board.ev(LEFT_JS)))
        see(board, list("dcba") + ["x"], "the board that waited, drawn after the error")
        hand.up()
        nothing_sent(board, "letting go after the error sent something")
        expected = carry(board, hand, "a", "d")
        expect(expected == ["a", "d", "c", "b"], "the test's own aim is wrong:", expected)
        expect_marks(board, "a", "d")
        hand.up()
        expect(wait_sent(board, "/api/pin", 1) == [{"id": "a", "order": expected}],
               "a new drag of the same card after the error sent", sent(board, "/api/pin"))
        expect(board.ev(LEFT_JS) == [], "marks left after the new drop:", board.ev(LEFT_JS))


@test("drag: the mark for the last place stands behind the last numbered card")
def _last_place_mark():
    for size in ((390, 800), (1280, 700)):
        for held in ("a", "d"):  # the last numbered card, held or not
            with pk.open_board(obj_of(lineup(done="xy")), size=size) as board:
                hand, before = Hand(board, "mouse"), board.ev(LOOKS_JS)
                near = [one["id"] for one in layout(board) if one["id"] != held][-1]
                expected = carry(board, hand, held, None)
                expect_marks(board, held, None)
                sk.wait_for(lambda: board.ev(LOOKS_JS)[near]["all"] != before[near]["all"], "the last numbered card that is not held ("
                            + near + ") to look different while the card would land last, on " + str(size) + ", held " + held)
                during = board.ev(LOOKS_JS)
                for id_ in ("cards", "x", "y"):
                    expect(during[id_]["box"] == before[id_]["box"], size, held, "the outline, shadow or border of", id_,
                           "changed while the card would land last:", before[id_]["box"], "->", during[id_]["box"])
                hand.up()
                expect(wait_sent(board, "/api/pin", 1) == [{"id": held, "order": expected}], "the drop sent", sent(board, "/api/pin"))
                see(board, expected + ["x", "y"])
                expect_marks(board, None)
                after = board.ev(LOOKS_JS)
                expect(after == before, size, held, "after letting go something does not look as before:",
                       [id_ for id_ in before if after.get(id_) != before[id_]])


# ------------------------------------------------------------------ names that are text, and what can be read and hit

@test("moves: names with HTML in them are text in the menu, in the links and in #say")
def _html_is_text():
    with pk.open_board(obj_of([card("h0", HTML_NAME), card("h1", "</script><b id=pwn>x</b>"), card("h2", "a &amp; b <i>c</i>")])) as board:
        board.engine.offer = [HTML_LINK, "plain"]
        open_menu(board, "h0")
        expect(board.ev("document.getElementById('menu').getAttribute('aria-label')") == HTML_NAME, "the menu's label is not the name as text")
        pick(board, "Down")
        board.wait_text("#say", HTML_NAME + ": place 2")
        choose(board, "h2", "Link to a card", HTML_LINK)
        expect(wait_sent(board, "/api/link", 1) == [{"id": "h2", "card": HTML_LINK}],
               "the link name was not sent as it is:", sent(board, "/api/link"))
        board.wait_text("#say", "a &amp; b <i>c</i>: linked to " + HTML_LINK)
        expect(board.ev("window.__pwned === undefined && document.querySelectorAll('img, b#pwn, i').length === 0 "
                        "&& document.querySelectorAll('script').length === 1"), "a handler of the text ran, or the text became an element")
        expect(not [one for one in board.tab.requests if one["url"].rstrip("/").endswith(("/x", "/y"))], "the text made a request")


@test("moves: the handle is no stop for the keyboard")
def _handle_is_no_stop():
    with pk.open_board(obj_of(lineup(done="x"))) as board:
        got = board.ev(HANDLES_JS)
        expect(len(got) == 4 and all(one == ["-1", "true"] for one in got), "every handle needs tabindex -1 and aria-hidden true:", got)
        board.publish(obj_of(lineup("dcbea", "x")))
        see(board, ["d", "c", "b", "e", "a", "x"])
        got = board.ev(HANDLES_JS)
        expect(len(got) == 5 and all(one == ["-1", "true"] for one in got), "after a new board, the handles hold", got)


@test("moves: the menu, the marks and the handle can be read and hit")
def _readable():
    names = ["feature {:02d}".format(i) for i in range(60)] + ["z" * 70]
    with pk.open_board(obj_of(lineup(done="x", a={"line": "needs_approval", "check_link": True}, c={"pin": 3})), size=(390, 800)) as board:
        board.engine.offer = names
        for id_, role, width, height, hit in board.ev(TOOLS_JS):
            expect(width >= 44 and height >= 44 and hit, "the", role, "of", id_, "is", width, "x", height, "or covered:", hit)
        hand = Hand(board, "mouse")
        carry(board, hand, "a", "d")
        expect_marks(board, "a", "d")
        for scheme in ("light", "dark"):
            board.scheme(scheme)
            found = measure(board)
            expect(found["n"] > 30 and not found["bad"], scheme, "a drag in progress:", found["n"],
                   "texts, below 4.5 to 1 or faded:", found["bad"][:4])
        hand.move_to(100, 700)
        expect_marks(board, "a", None)
        shown = board.ev(LOOK_JS)
        expect(len(shown) == 2 and all(shown), "a mark has no look of its own: the held card, the place before it, or the end of the list", shown)
        press(board, "Escape")
        hand.up()
        for scheme in ("light", "dark"):
            board.scheme(scheme)
            choose(board, "a", "Link to a card")
            wait_entries(board, FIXED + names)
            found, low = measure(board, "document.getElementById('menu')"), board.ev(LOW_ENTRIES_JS)
            expect(found["n"] >= 63 and not found["bad"] and low == 0, scheme, "the menu:", found["n"], "texts, below 4.5 to 1:",
                   found["bad"][:4], "entries lower than 44 pixels:", low)
            press(board, "Escape")
    with pk.open_board(obj_of(lineup(done="x")), size=(320, 568)) as board:
        board.engine.offer = names
        choose(board, "d", "Link to a card")
        wait_entries(board, FIXED + names)
        got = board.ev(MENU_BOX_JS)
        expect(got["left"] >= 0 and got["top"] >= 0 and got["right"] <= got["w"] and got["bottom"] <= got["h"],
               "the menu does not fit on 320 by 568:", got)
        expect(got["scrolls"] and got["page"] <= got["w"], "the menu does not scroll by itself, or the page scrolls sideways:", got)


if __name__ == "__main__":
    try:
        code = kit.main("page_moves")
    finally:
        pk.close_chrome()
    sys.exit(code)
