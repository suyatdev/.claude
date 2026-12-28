#!/usr/bin/env python3
"""Tests for session-board/index.html, part 6A: what the page shows, in headless Chrome against the real server.py with a
FakeEngine. The page's connection (the clock, the 3 and 60 seconds, the tries, hidden) is in page_connection.test.py.
Run: /usr/bin/python3 -I session-board/page.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 9, the words in Contracts 1, 4, 5, 7 and 8, Contract 6 (the object), and the
"Page" line under Tests. Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 6, Part 6A; brief:
.claude/tmp/sb/6a-tests.md. The kit (clock, gate, recorder) is in page_kit.py; the page under test is
`BOARD_PAGE_UNDER_TEST` (an `index.html` with its `page_*.js` parts beside it), or `index.html` beside this file, and a missing
one turns each test red, by name.

A timing suite with no partner file, so it writes no receipt. A wait on the page is a poll with a limit that ends as soon as
the condition holds; the only fixed waits are the ones that show that nothing happens (marked NEGATIVE). Without Chrome each
test is reported as skipped, by name. TEST_ONLY=<part of a name> runs only those tests.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import os
import re
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this folder off sys.path; appended, never put in front

import page_kit as pk  # noqa: E402

kit, expect, test = pk.kit, pk.expect, pk.kit.test
card, obj_of, at, NOW = pk.card, pk.obj_of, pk.at, pk.NOW
MAX_LINES = 800  # index.html
PART_LINES_BELOW = 400  # each page_*.js
HTML_NAME = "<img src=x onerror=window.__pwned=1>"
HTML_NOTE = "<img src=y onerror=window.__pwned=2> </script><b id=pwn>x</b>"
HTML_ERROR = "That <img src=z onerror=window.__pwned=3> failed &amp; </script>."
SAVES_JS = ("__net.list().filter(function (e) { return e.kind === 'fetch' && e.method === 'POST' && e.body; })"
            ".map(function (e) { return e.status; })")  # the page's own view of each focus note's answer, in the order of the saves
FIELD_JS = "document.getElementById('focus').value"
BANNERS_JS = ("[].map.call(document.getElementById('banners').children, function (e) "
              "{ return (e.textContent || '').replace(/[ \\t\\r\\n]+/g, ' ').trim(); })")


def numbered(count: int, needs=(), **more) -> list:
    return [card("c{}".format(i), "card {}".format(i), line="needs_approval" if i in needs else "working", **more) for i in range(count)]


def rich() -> dict:
    """One card of every stage and many lines and tags, and every part of the top and bottom in use."""
    cards = [card("p1", "pr open", "pr_open", pr="open"),
             card("p2", "planning one", "planning", line="needs_approval", judge=True, pr="draft", check_link=True),
             card("p3", "building", "building", line="needs_answer", pr="merged"),
             card("p4", "review", "review", line="judge", judge=True, since=NOW - 7500),
             card("p5", "merged left", "merged", pr="merged", steps="left", line="idle", still_runs=True),
             card("p6", "closed unknown", "merged", pr="closed", steps="unknown", line="needs_other"),
             card("p7", "no card", "no_card", link=None, line="unknown", since=None, since_kind="none"),
             card("p8", "unknown stage", "no_card", pr="unknown", line="working", since_kind="at_least"),
             card("p9", "finished", "done", line="idle", check_link=True)]
    health = {"bell": {"ok": False, "at": NOW - 5}, "judges": {"ok": False, "at": NOW - 5}, "ping": {"ok": True, "at": NOW - 9},
              "github": {"ok": False, "at": NOW - 4000}}
    return obj_of(cards, health, reset_at=NOW - 300, merge={"count": 97, "no_card": 3, "at_least": True}, hidden=2, missed_pings=3,
                  ranking={"state": "capped", "at": NOW - 120, "calls_today": 24, "tokens_today": 1234567})


class Held:
    """The engine's `note`, with each call held until the test lets it go (`let`), with an error sentence or without."""

    def __init__(self, engine) -> None:
        self.calls, self.original = [], engine.note
        engine.note = self.note

    def note(self, text: str) -> None:
        entry = {"go": threading.Event(), "fault": None}
        self.calls.append(entry)
        entry["go"].wait(30)
        if entry["fault"]:
            raise pk.sk.Refused(400, "bad_request", entry["fault"])
        self.original(text)

    def let(self, index: int, fault: str = None) -> None:
        self.calls[index]["fault"] = fault
        self.calls[index]["go"].set()

    def __enter__(self) -> "Held":
        return self

    def __exit__(self, *_exc) -> None:
        for entry in self.calls:  # a handler that is still held would keep the server from ending
            entry["go"].set()


def saves(board, count: int, text: str = "") -> None:
    """Until the focus notes that reached the board are `count`."""
    pk.sk.wait_for(lambda: len(board.posts()) == count, "{} focus notes to reach the board {}".format(count, text))


def breaking(board, ms: int = 3500) -> None:
    """The connection is lost for good and the page has said so (a long-lived stream, so the first try begins at the break)."""
    board.age()
    board.gate.set_mode("refuse")
    board.break_connection()
    board.advance(ms)
    board.wait_text("#connection", lambda text: (text or "").startswith("Disconnected"))


# ------------------------------------------------------------------ the file

@test("file: one script, one style, both with the nonce, no handler attribute, no outside address")
def _file():
    src = pk.page_source()
    scripts, styles = re.findall(r"<script\b[^>]*>", src), re.findall(r"<style\b[^>]*>", src)
    expect(len(scripts) == 1 and len(styles) == 1, "the page must have one script and one style, not", len(scripts), "and", len(styles))
    expect('nonce="__CSP_NONCE__"' in scripts[0] and 'nonce="__CSP_NONCE__"' in styles[0], "both need nonce=\"__CSP_NONCE__\":", scripts, styles)
    expect("__BOARD_TOKEN__" in src, "the page has no place for the board's token")
    markup = re.sub(r"<(script|style)\b.*?</\1>", "", src, flags=re.S | re.I)
    handlers = re.findall(r"<[^>]*\son[a-z]+\s*=", markup, re.I)
    expect(not handlers, "an event handler attribute:", handlers[:3])
    expect(not re.search(r"\sstyle\s*=", markup, re.I), "an inline style attribute: the policy blocks it")
    outside = re.findall(r"(?:https?:)?//(?!www\.w3\.org/)[A-Za-z0-9][A-Za-z0-9.-]*\.[a-z]{2,}", src)
    expect(not outside, "an address outside the board:", outside[:3])
    links = re.findall(r"\s(?:src|href|action)\s*=\s*[\"']?([^\"'\s>]*)", markup, re.I)
    expect(all(link.startswith(("data:", "#")) for link in links), "a src, href or action that is not data: or #:", links)
    expect(re.search(r"<link\b[^>]*\brel=[\"']?(?:shortcut )?icon[^>]*\bhref=[\"']?data:", markup, re.I),
           "the page needs an icon of its own as data:")
    expect(pk.forbidden_in(src) == [], "the script uses what it may not:", pk.forbidden_in(src))
    files = pk.page_files()
    expect(files[0][1] <= MAX_LINES, files[0][0], "is longer than", MAX_LINES, "lines:", files[0][1])
    folder = os.path.dirname(pk.PAGE_PATH)
    for name, count in files[1:]:
        expect(count < PART_LINES_BELOW, name, "must be under", PART_LINES_BELOW, "lines, not", count)
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            first = handle.readline()
        expect(first.startswith("// "), name, "must begin with a comment line, not", first[:40])


# ------------------------------------------------------------------ the top

@test("top: the merge count in each of its forms")
def _merge_forms():
    read, other_day = NOW - 240, NOW - 2 * 86400

    def merge(count, no_card=0, at_least=False):
        return {"count": count, "no_card": no_card, "at_least": at_least}

    def github(ok, when):
        return {"github": {"ok": ok, "at": when}}
    forms = [
        (merge(2, 1), github(True, read), "2 to merge, 1 without a card, GitHub last read at " + at(read)),
        (merge(2), github(True, read), "2 to merge, GitHub last read at " + at(read)),
        (merge(1), github(True, read), "1 to merge, GitHub last read at " + at(read)),
        (merge(0), github(True, read), "Nothing to merge, GitHub last read at " + at(read)),
        (merge(97, 3, True), github(True, read), "at least 97 to merge, 3 without a card, GitHub last read at " + at(read)),
        (merge(2, 1), github(True, other_day), "2 to merge, 1 without a card, GitHub last read at " + at(other_day)),
        (None, github(True, read), "GitHub has not answered yet"),
        (None, github(False, None), "GitHub has not answered yet"),
        (merge(2, 1), github(False, read), "2 to merge, 1 without a card, GitHub not answering, last read at " + at(read)),
        (merge(0), github(False, read), "Nothing to merge, GitHub not answering, last read at " + at(read)),
    ]
    expect(at(other_day).split(",")[0].count(" ") == 1, "the other day must be written with its date:", at(other_day))
    with pk.open_board(obj_of([card("a1")])) as board:
        for count, health, want in forms:
            board.publish(obj_of([card("a1")], health, merge=count))
            board.wait_text("#merge", want)


@test("top: 0 is plain text, 1 and 3 are a button")
def _needs_forms():
    with pk.open_board(obj_of(numbered(5))) as board:
        for count, words, is_button in ((0, "Nothing needs you", False), (1, "1 needs you", True), (3, "3 need you", True)):
            cards = numbered(5, needs=range(count)) + [card("d1", "finished", "done", line="idle")]
            board.publish(obj_of(cards))
            board.wait_text("#needs", words)
            button = board.ev("(function () { var b = document.querySelector('#needs button'); return b ? __k.t('#needs button') : null; })()")
            expect((button == words) if is_button else (button is None), "#needs for", count, ": button text", button)


@test("needs: each tap goes to the next card that needs him, marks it and reads it out, and starts again after the last")
def _needs_taps():
    tap = ("(function () { document.querySelector('#needs button').click(); var m = document.querySelectorAll('li[data-marked]');"
           "return {n: m.length, id: m.length ? m[0].getAttribute('data-id') : null, hit: m.length ? __k.hit(m[0].getAttribute('data-id')) : false,"
           "y: window.scrollY}; })()")

    def pressed(board, want_id):
        got = board.ev(tap)
        expect(got["n"] == 1 and got["id"] == want_id, "the mark is on", got, "not on", want_id)
        expect(got["hit"], "the card", want_id, "is not on the screen right after the tap (scrolled without animation)")
        said = board.text("#say") or ""
        expect("card " + want_id[1:] in said, "#say does not name the card:", said)
        expect("Needs your approval" in said, "#say does not hold the words of its line:", said)
        return got

    with pk.open_board(obj_of(numbered(16, needs=(3, 14))), size=(390, 500)) as board:
        order = [one["id"] for one in board.cards()]
        expect(board.ev("document.querySelectorAll('li[data-marked]').length") == 0, "a card is marked before any tap")
        pressed(board, "c3")
        expect(pressed(board, "c14")["y"] > 0, "the page did not scroll to a card below the screen")
        pressed(board, "c3")
        expect([one["id"] for one in board.cards()] == order, "a tap changed the list")
        board.publish(obj_of(numbered(16, needs=(3, 14)), focus="another note"))
        expect(board.ev("document.querySelector('li[data-marked]').getAttribute('data-id')") == "c3", "a new board moved the mark")
        board.publish(obj_of(numbered(16, needs=(3, 6, 14))))
        pressed(board, "c6")
        board.publish(obj_of(numbered(16, needs=(3, 14))))  # the marked card no longer needs him: the next tap goes on from its place
        pressed(board, "c14")


@test("needs: Enter does the same, and the focus stays on the button")
def _needs_enter():
    with pk.open_board(obj_of(numbered(6, needs=(1, 4)))) as board:
        board.ev("window.__btn = document.querySelector('#needs button'); window.__btn.focus(); true")
        for want in ("c1", "c4", "c1"):
            board.key("Enter")
            board.wait("(function () {{ var m = document.querySelector('li[data-marked]'); return !!m && m.getAttribute('data-id') === {!r}; }})()".format(want),
                       "Enter to mark " + want)
            expect(board.ev("document.activeElement === window.__btn"), "the focus left the button after Enter on", want)


# ------------------------------------------------------------------ the cards

def stage_cards() -> list:
    forms = [("pr_open", "PR open, needs merging", {}), ("planning", "Planning", {}), ("building", "Building", {}),
             ("review", "Review", {}), ("done", "Done", {"line": "idle"}), ("no_card", "No card linked", {"link": None}),
             ("no_card", "Stage unknown", {"link": "phone-layout"})]
    for pr, word in (("merged", "Merged"), ("closed", "PR closed")):
        for steps, tail in (("left", "steps left"), ("unknown", "steps unknown"), (None, "wrapping up")):
            forms.append(("merged", "{}, {}".format(word, tail), {"pr": pr, "steps": steps}))
    return [(card("s{}".format(i), "stage {}".format(i), stage, **more), words) for i, (stage, words, more) in enumerate(forms)]


@test("cards: every stage has its words and its color, every form of S5 its own")
def _stages():
    pairs = stage_cards()
    with pk.open_board(obj_of([one for one, _ in pairs]), size=(390, 900)) as board:
        for scheme, index in (("light", 0), ("dark", 1)):
            board.scheme(scheme)
            shown = {one["id"]: one for one in board.cards()}
            for one, words in pairs:
                got = shown[one["id"]]
                expect(got["stageText"] == words, "stage", one["stage"], "says", got["stageText"], "not", words)
                expect(got["stage"] == one["stage"] and got["line"] == one["line"], "data-stage and data-line:", got["stage"], got["line"])
                expect(pk.same_color(got["bg"], pk.STAGE_COLORS[one["stage"]][index]), scheme, one["stage"], "background", got["bg"],
                       "not", pk.STAGE_COLORS[one["stage"]][index])
                ink = (pk.DONE_INK if one["stage"] == "done" else pk.INK)[index]
                expect(pk.same_color(got["ink"], ink), scheme, one["stage"], "name color", got["ink"], "not", ink)
                expect((got["borderStyle"] == "dashed") == (one["stage"] == "no_card"), one["stage"], "border style", got["borderStyle"])
            backgrounds = board.ev("[getComputedStyle(document.body).backgroundColor, getComputedStyle(document.documentElement).backgroundColor]")
            expect(any(css != "rgba(0, 0, 0, 0)" and pk.same_color(css, pk.PAGE_BG[index]) for css in backgrounds),
                   scheme, "page background", backgrounds, "not", pk.PAGE_BG[index])


@test("cards: every line, both forms of Idle, at least, no time, a judge after 2 hours")
def _lines():
    def case(line, since, kind="exact", **more):
        return card("l{}".format(len(cases)), "line {}".format(len(cases)), line=line, since=NOW - since if since is not None else None,
                    since_kind=kind, **more)
    cases = []
    expected = []

    def add(want, *args, **more):
        cases.append(case(*args, **more))
        expected.append(want)
    add("Needs your approval, 12 min", "needs_approval", 720)
    add("Asked you a question, 2 h 5 min", "needs_answer", 7500)
    add("Waiting for you, 59 min", "needs_other", 3599)
    add("Working, at least 12 min", "working", 720, "at_least")
    add("Working", "working", 30, "at_least")
    add("Working, under 1 min", "working", 30)
    add("Working", "working", None, "none")
    add("Working", "working", 720, "none")
    add("Working, under 1 min", "working", -500)
    add("Working, 1 min", "working", 60)
    add("Working, 59 min", "working", 3599)
    add("Working, 1 h", "working", 3600)
    add("Working, 23 h 59 min", "working", 86399)
    add("Working, 1 d", "working", 86400)
    add("Working, 3 d 4 h", "working", 3 * 86400 + 4 * 3600 + 59)
    add("Idle, 12 min", "idle", 720)
    add("Idle, a command still runs, 12 min", "idle", 720, still_runs=True)
    add("State unknown", "unknown", 720)
    add("Judge started 12 min ago", "judge", 720, judge=True)
    add("Judge started under 1 min ago", "judge", 30, judge=True)
    add("Judge started 1 h 59 min ago", "judge", 7199, judge=True)
    add("Judge started 2 h ago, no end seen", "judge", 7200, judge=True)
    add("Judge started 2 h 5 min ago, no end seen", "judge", 7500, judge=True)
    add("Judge started", "judge", None, "none", judge=True)
    with pk.open_board(obj_of(cases), size=(390, 900)) as board:
        shown = {one["id"]: one for one in board.cards()}
        for one, want in zip(cases, expected):
            got = shown[one["id"]]
            expect(got["lineText"] == want, "line", one["line"], "since", one["since"], one["since_kind"], "says", repr(got["lineText"]), "not", repr(want))
            expect(got["line"] == one["line"], "data-line", got["line"])


@test("cards: every tag, and only when its rule fits")
def _tags():
    table = [({"line": "needs_other", "judge": True}, ["Judge"]), ({"line": "judge", "judge": True}, []),
             ({"line": "working", "judge": True}, []), ({"line": "needs_approval", "judge": False}, []),
             ({"pr": "draft"}, ["PR draft"]), ({"pr": "unknown"}, ["PR unknown"]), ({"check_link": True}, ["Check link"]),
             ({"pr": "open"}, []), ({"pr": None}, []),
             ({"stage": "planning", "pr": "merged"}, ["PR merged"]), ({"stage": "building", "pr": "closed"}, ["PR closed"]),
             ({"stage": "review", "pr": "merged"}, []), ({"stage": "merged", "pr": "merged"}, []), ({"stage": "pr_open", "pr": "closed"}, []),
             ({"line": "needs_answer", "judge": True, "pr": "draft", "check_link": True}, ["Judge", "PR draft", "Check link"]),
             ({"stage": "done", "line": "idle", "check_link": True}, ["Check link"])]
    cards = [card("t{}".format(i), "tag {}".format(i), **more) for i, (more, _) in enumerate(table)]
    with pk.open_board(obj_of(cards), size=(390, 900)) as board:
        shown = {one["id"]: one for one in board.cards()}
        for one, (more, want) in zip(cards, table):
            text = shown[one["id"]]["tags"] or ""
            found = [word for word in pk.TAG_WORDS if re.search(r"(?<![A-Za-z]){}(?![A-Za-z])".format(re.escape(word)), text)]
            rest = text
            for word in found:
                rest = rest.replace(word, "")
            expect(sorted(found) == sorted(want) and not re.search(r"[A-Za-z0-9]", rest), more, "shows the tags", repr(text), "not", want)
        done = shown[cards[-1]["id"]]
        expect(pk.same_color(done["bg"], pk.STAGE_COLORS["done"][0]), "a gray card that gets Check link must stay gray:", done["bg"])


@test("cards: one that needs him has bell, thick border and words, and keeps its stage color")
def _needs_look():
    cards = [card("n{}".format(i), "needs {}".format(i), "planning", line=line) for i, line in enumerate(pk.NEEDS_HIM)]
    cards.append(card("w1", "working", "planning"))
    with pk.open_board(obj_of(cards), size=(390, 900)) as board:
        shown = {one["id"]: one for one in board.cards()}
        quiet = shown["w1"]
        expect(not quiet["roles"]["bell"] and quiet["border"] < 3, "a card that does not need him has a bell or a thick border:", quiet)
        for one in cards[:3]:
            got = shown[one["id"]]
            expect(got["roles"]["bell"], one["line"], "has no element with data-role=\"bell\"")
            expect(got["border"] >= 3 and got["borderStyle"] != "none", one["line"], "border", got["border"], got["borderStyle"])
            expect(got["lineText"].startswith(pk.LINE_WORDS[one["line"]]), one["line"], "words:", got["lineText"])
            expect(pk.same_color(got["bg"], pk.STAGE_COLORS["planning"][0]), one["line"], "lost its stage color:", got["bg"])
            expect(got["stageText"] == "Planning", "the stage word went:", got["stageText"])


@test("cards: a Done card is last, gray and faded, with a menu but no number and no handle")
def _done_card():
    cards = numbered(4, pin=1) + [card("d1", "finished one", "done", line="idle"), card("d2", "finished two", "done", line="idle")]
    with pk.open_board(obj_of(cards), size=(390, 900)) as board:
        shown = board.cards()
        expect([one["id"] for one in shown] == [one["id"] for one in cards], "the cards are not in the order of the list")
        for one in shown[:4]:
            expect(all(one["roles"][role] for role in ("pin", "handle", "menu")), one["id"], "needs a pin mark, a handle and a menu:", one["roles"])
        for one in shown[4:]:
            expect(one["roles"]["menu"] and not one["roles"]["handle"] and not one["roles"]["pin"], one["id"], "Done card roles:", one["roles"])
            expect(pk.same_color(one["bg"], pk.STAGE_COLORS["done"][0]) and pk.same_color(one["ink"], pk.DONE_INK[0]), "Done colors:", one["bg"], one["ink"])
            expect(one["opacity"] == "1", "a Done card is faded with opacity, which costs its contrast:", one["opacity"])
            expect(one["top"] >= max(other["top"] for other in shown[:4]), "a Done card is above a numbered one")
        expect(board.ev("[].every.call(document.querySelectorAll('#cards li[data-stage=done] *'), function (e) { return getComputedStyle(e).opacity === '1'; })"),
               "something inside a Done card has an opacity below 1")


@test("cards: a name with HTML in it is text")
def _html_is_text():
    names = [HTML_NAME, "</script><b id=pwn>x</b>", "a &amp; b <i>c</i>"]
    cards = [card("h{}".format(i), name, line="needs_answer" if i == 0 else "working") for i, name in enumerate(names)]
    with pk.open_board(obj_of(cards, focus=HTML_NOTE), allow=(pk.STATUS_400,), size=(390, 900)) as board:
        board.engine.raises["note"] = lambda: pk.sk.Refused(400, "bad_request", HTML_ERROR)
        shown = {one["id"]: one for one in board.cards()}
        for one, name in zip(cards, names):
            expect(shown[one["id"]]["name"] == name, "the name is not shown as the text it is:", shown[one["id"]]["name"], "not", name)
        expect(board.ev("document.getElementById('focus').value") == HTML_NOTE, "the focus note is not text")
        board.tab.type_into("#focus", "a note")
        board.key("Enter")
        board.wait_text("#trouble", HTML_ERROR)
        expect(board.ev("document.getElementById('trouble').childElementCount") == 0, "the error's sentence made an element")
        expect(board.ev("window.__pwned === undefined"), "a handler of the text ran")
        expect(board.ev("document.querySelectorAll('img, b#pwn, i').length === 0 && document.querySelectorAll('script').length === 1"),
               "the text became an element")
        urls = [one["url"] for one in board.tab.requests if one["url"].rstrip("/").endswith(("/x", "/y", "/z"))]
        expect(not urls, "the text made a request:", urls)


@test("cards: an object that comes twice changes nothing, and a card keeps its element")
def _twice():
    cards = numbered(12, needs=(2,))
    with pk.open_board(obj_of(cards), size=(390, 400)) as board:
        board.ev("document.querySelectorAll('#cards li').forEach(function (li) { li.__same = 'k' + li.getAttribute('data-id'); });"
                 "window.__muts = 0; new MutationObserver(function (r) { window.__muts += r.length; })"
                 ".observe(document.getElementById('cards'), {subtree: true, childList: true, characterData: true, attributes: true});"
                 "document.querySelector('li[data-id=\"c5\"] [data-role=\"menu\"]').focus(); window.scrollTo(0, 70); true")
        html = board.ev("document.body.innerHTML")
        board.publish(obj_of(cards))
        expect(board.ev("window.__muts") == 0, "the same object changed the cards:", board.ev("window.__muts"), "mutations")
        expect(board.ev("document.body.innerHTML") == html, "the same object changed the document")
        expect(board.ev("document.activeElement.closest('li[data-id]').getAttribute('data-id') === 'c5' && window.scrollY === 70"),
               "the focus or the scroll place moved")
        shuffled = list(reversed(cards))
        shuffled[0] = dict(shuffled[0], name="renamed", stage="review")
        board.publish(obj_of(shuffled))
        same = board.ev("[].map.call(document.querySelectorAll('#cards > li'), function (li) { return [li.getAttribute('data-id'), li.__same]; })")
        expect(same == [[one["id"], "k" + one["id"]] for one in shuffled], "a card did not keep its element:", same)
        expect(board.card("c11")["name"] == "renamed" and board.card("c11")["stage"] == "review", "the changed word is not shown")
        board.publish(obj_of(shuffled[1:] + [card("new1", "newcomer")]))
        same = board.ev("[].map.call(document.querySelectorAll('#cards > li'), function (li) { return [li.getAttribute('data-id'), li.__same || null]; })")
        expect(same[-1] == ["new1", None] and all(pair[1] == "k" + pair[0] for pair in same[:-1]) and len(same) == 12,
               "the cards after an id came and one went:", same)


@test("cards: a stage and a line nobody has seen are said to be unknown, and an object that cannot be read changes nothing")
def _unknown_and_unreadable():
    cards = numbered(6, needs=(1, 4)) + [card("u1", "from the future", "stage of tomorrow", line="line of tomorrow", since=NOW - 720)]
    with pk.open_board(obj_of(cards, focus="Start"), size=(390, 900)) as board:
        got = board.card("u1")
        expect(got["stageText"] == "Stage unknown" and got["lineText"] == "State unknown", "an unseen stage and line say:", got["stageText"], got["lineText"])
        board.ev("document.querySelector('#needs button').click(); true")
        look = lambda: [board.cards(), board.text("#say"), board.connection(), board.ev(FIELD_JS), board.ev("document.querySelectorAll('li[data-marked]').length")]
        before = look()
        expect(before[4] == 1 and before[3] == "Start", "the starting point:", before[3:])
        nothing = obj_of(cards, focus="Changed", now=NOW + 500, health={"sessions": {"ok": True, "at": NOW + 400}})
        del nothing["cards"]
        twice = obj_of(cards + [dict(cards[1], name="the same id again")], focus="Changed", now=NOW + 500, health={"sessions": {"ok": True, "at": NOW + 400}})
        for name, bad in (("without cards", nothing), ("with two cards of one id", twice)):
            board.publish(bad)
            changed = [part for part, a, b in zip(("cards", "reading", "connection", "field", "marks"), look(), before) if a != b]
            expect(not changed, "an object", name, "changed the page, in:", changed)
        board.publish(obj_of(cards, focus="After"))
        board.wait("{} === 'After'".format(FIELD_JS), "a readable object to be taken after the others")


# ------------------------------------------------------------------ banners, bottom

@test("banners: each one alone, all together, and none")
def _banners():
    when = NOW - 600
    live, judge = "Live updates are not working", "Judges are not being tracked: their hook is off or not working"
    sessions, reset = "The session list cannot be read. This one is from " + at(when) + ".", "Pins, links and the focus note were reset at " + at(when)
    bad = {"ok": False, "at": when}
    cases = [({"bell": bad}, None, [live]), ({"judges": bad}, None, [judge]), ({"sessions": bad}, None, [sessions]),
             ({}, when, [reset]), ({"bell": bad, "judges": bad, "sessions": bad}, when, [live, judge, sessions, reset]),
             ({"sessions": {"ok": False, "at": None}, "judges": {"ok": False, "at": None}}, None, []),
             ({"sessions": {"ok": False, "at": None}, "bell": bad}, None, [live]), ({}, None, [])]
    with pk.open_board(obj_of([card("a1")])) as board:
        for health, reset_at, want in cases:
            board.publish(obj_of([card("a1")], health, reset_at=reset_at))
            end = time.monotonic() + pk.WAIT
            while sorted(board.ev(BANNERS_JS)) != sorted(want) and time.monotonic() < end:
                time.sleep(0.02)
            expect(sorted(board.ev(BANNERS_JS)) == sorted(want), "banners", board.ev(BANNERS_JS), "not", want, "for", health, reset_at)
        expect(board.text("#banners") == "" and board.ev("document.getElementById('banners').childElementCount") == 0, "banners are not empty with none")


@test("bottom: each ranking state, hidden jobs, missed pings, pings off, and nothing of pings while they are null")
def _bottom():
    when = NOW - 480
    ok = {"state": "ok", "at": when, "calls_today": 4, "tokens_today": 8808}
    rank = "Ranked by Claude at " + at(when) + ", 4 of 24 today, 8,808 tokens"
    rankings = [({"state": "off", "at": None, "calls_today": 0, "tokens_today": 0}, "Ranking is off", ["Ranked", "Not ranked", "failed"]),
                (dict(ok, state="failed"), "Ranking failed at " + at(when), ["Ranked", "Not ranked"]),
                (dict(ok, state="failed", at=None), "Ranking failed", ["Ranked", "Not ranked", " at "]),
                (dict(ok, state="unused"), "Ranking at " + at(when) + " not used", ["Ranked", "Not ranked"]),
                (dict(ok, state="unused", at=None), "Ranking not used", ["Ranked", "Not ranked", " at "]),
                (dict(ok, state="capped", calls_today=24, tokens_today=1234567),
                 "Ranked by Claude at " + at(when) + ", 24 of 24 today, 1,234,567 tokens, no more today", ["Not ranked"]),
                (dict(ok, state="capped", at=None), "Not ranked yet, no more today", ["Ranked by"]),
                (ok, rank, ["no more today", "Not ranked"]), (dict(ok, at=None), "Not ranked yet", ["Ranked by", "no more today"])]
    with pk.open_board(obj_of([card("a1")])) as board:
        def shows(obj, want, absent=()):
            board.publish(obj)
            board.wait_text("#bottom", lambda text: want in text)
            text = board.text("#bottom")
            expect(not [word for word in absent if word in text], "the bottom says", repr(text), "but not", absent, "was wanted")
        for ranking, want, absent in rankings:
            shows(obj_of([card("a1")], ranking=ranking), want, absent)
        for hidden, want in ((1, "1 background job without a running process is not shown"),
                             (2, "2 background jobs without a running process are not shown")):
            shows(obj_of([card("a1")], ranking=ok, hidden=hidden), want)
        shows(obj_of([card("a1")], ranking=ok, hidden=0), rank, ("background job",))
        ping = {"ok": True, "at": when}
        for health, missed, want, absent in (
                ({"ping": None}, None, rank, ("ping", "Ping")), ({"ping": ping}, 0, rank, ("ping", "Ping")), ({"ping": ping}, None, rank, ("came without", "Pings are off")),
                ({"ping": ping}, 1, "1 change came without a ping today", ("changes", "Pings are off")),
                ({"ping": ping}, 3, "3 changes came without a ping today", ("Pings are off",)),
                ({"ping": {"ok": False, "at": when}}, None, "Pings are off", ("came without",))):
            shows(obj_of([card("a1")], health, ranking=ok, missed_pings=missed), want, absent)


# ------------------------------------------------------------------ layout, contrast, motion

@test("layout: two across at 390 pixels, nothing to scroll sideways at 320")
def _layout():
    with pk.open_board(obj_of(numbered(6)), size=(390, 800)) as board:
        shown = board.cards()
        expect(abs(shown[0]["top"] - shown[1]["top"]) < 1 and shown[1]["left"] - shown[0]["left"] > 50, "the first two cards are not side by side:", shown[0]["top"], shown[1]["top"])
        expect(shown[2]["top"] > shown[0]["top"] + 20, "the third card is not below the first")
    cards = numbered(6, needs=(0,)) + [card("w1", "W" * 60, "pr_open", line="needs_other")]
    with pk.open_board(obj_of(cards, focus="x" * 120, merge={"count": 97, "no_card": 3, "at_least": True}), size=(320, 700)) as board:
        got = board.ev("[document.documentElement.scrollWidth, window.innerWidth]")
        expect(got[0] <= got[1], "the page scrolls sideways at 320:", got)


def measure(board) -> dict:
    return board.ev("(function () { " + pk.LUMINANCE_JS + """
      var T = window.__t, bad = [], n = 0;
      [].forEach.call(document.body.querySelectorAll('*'), function (el) {
        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') return;
        var own = [].some.call(el.childNodes, function (c) { return c.nodeType === 3 && c.data.trim(); }) || (el.tagName === 'INPUT' && el.value.trim());
        if (!own || !T.visible(el)) return;
        n++;
        var bg = bgOf(el), c = rgba(getComputedStyle(el).color);
        var fg = [0, 1, 2].map(function (i) { return c[i] * c[3] + bg[i] * (1 - c[3]); });
        var l1 = lum(fg), l2 = lum(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05), op = 1;
        for (var p = el; p && p.nodeType === 1; p = p.parentElement) op *= parseFloat(getComputedStyle(p).opacity);
        if (ratio < 4.5 || op < 1) bad.push({text: (el.textContent || el.value).trim().slice(0, 40), ratio: Math.round(ratio * 100) / 100, opacity: op});
      });
      return {n: n, bad: bad};
    })()""")


@test("contrast: every text has 4.5 to 1, light and dark")
def _contrast():
    with pk.open_board(rich(), size=(390, 900), allow=pk.BREAKS) as board:
        board.tab.type_into("#focus", "a note he is typing")
        seen = {}
        for scheme in ("light", "dark"):
            board.scheme(scheme)
            seen[scheme, "connected"] = measure(board)
        breaking(board)
        for scheme in ("dark", "light"):
            board.scheme(scheme)
            seen[scheme, "faded"] = measure(board)
        for state, found in seen.items():
            expect(found["n"] > 40, state, "measured only", found["n"], "texts")
            expect(not found["bad"], state, "texts below 4.5 to 1, or in an element with an opacity:", found["bad"][:6])


@test("contrast: the words in the empty field have 4.5 to 1 too, light and dark")
def _contrast_placeholder():
    with pk.open_board(obj_of([card("a1")], focus=""), size=(390, 900)) as board:
        for scheme in ("light", "dark"):
            board.scheme(scheme)
            found = board.ev("(function () { " + pk.LUMINANCE_JS + """
              var f = document.getElementById('focus'), p = getComputedStyle(f, '::placeholder'), bg = bgOf(f), c = rgba(p.color);
              var a = c[3] * parseFloat(p.opacity), fg = [0, 1, 2].map(function (i) { return c[i] * a + bg[i] * (1 - a); });
              var l1 = lum(fg), l2 = lum(bg);
              return {shown: f.matches(':placeholder-shown'), words: f.placeholder, own: p.color !== getComputedStyle(f).color,
                      color: p.color, opacity: p.opacity, bg: getComputedStyle(f).backgroundColor,
                      ratio: Math.round((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05) * 100) / 100};
            })()""")
            expect(found["shown"] and found["words"], scheme, "the empty field shows no words:", found)
            expect(found["ratio"] >= 4.5, scheme, "the words in the empty field have", found["ratio"], "to 1:", found)


@test("motion: with reduced motion nothing moves")
def _motion():
    with pk.open_board(rich(), motion="reduce", size=(390, 900)) as board:
        found = board.ev("""(function () {
          var bad = [], n = 0, zero = function (v) { return String(v).split(',').every(function (x) { return parseFloat(x) === 0; }); };
          [].forEach.call(document.querySelectorAll('*'), function (el) {
            ['', '::before', '::after'].forEach(function (pseudo) {
              var s = getComputedStyle(el, pseudo || null);
              n++;
              if (!zero(s.transitionDuration) || !zero(s.animationDuration)) bad.push([el.tagName, el.id, pseudo, s.transitionDuration, s.animationDuration]);
            });
          });
          return {n: n, bad: bad.slice(0, 5), smooth: getComputedStyle(document.documentElement).scrollBehavior === 'smooth'};
        })()""")
        expect(found["n"] > 100, "looked at only", found["n"], "elements")
        expect(not found["bad"], "something still moves with reduced motion:", found["bad"])
        expect(not found["smooth"], "the page scrolls smoothly with reduced motion")


# ------------------------------------------------------------------ the focus note

@test("focus note: Enter saves it once, a board that arrives while he types changes nothing, 200 characters fit")
def _focus_note():
    with pk.open_board(obj_of([card("a1")], focus="Phone layout before Friday")) as board:
        field = board.ev("(function () { var f = document.getElementById('focus'); return {tag: f.tagName, type: f.type, value: f.value, "
                         "label: f.labels.length ? f.labels[0].textContent.trim() : null}; })()")
        expect(field == {"tag": "INPUT", "type": "text", "value": "Phone layout before Friday", "label": "What matters most now"}, "the field:", field)
        board.tab.type_into("#focus", "Ship the page")
        board.key("Enter")
        pk.sk.wait_for(lambda: board.posts(), "the note to reach the board")
        expect(board.posts() == [{"text": "Ship the page"}], "the posts:", board.posts())
        expect(board.asks() == [], "a save was a question without a body")
        expect(board.gate.calls("/api/focus")[0]["token"], "the save carries no token")
        expect(pk.sk.holds_for(lambda: len(board.posts()) == 1, pk.NEGATIVE), "Enter and leaving the field made two posts (NEGATIVE)")
        expect(board.ev("document.getElementById('focus').value") == "Ship the page", "his text did not stay after the save")
        expect(board.ev("document.activeElement === document.getElementById('focus')") is False, "Enter did not leave the field")
        # a board that arrives while he types
        board.ev("var f = document.getElementById('focus'); f.focus(); f.select();")
        board.tab.send("Input.insertText", {"text": "abc"})
        board.ev("document.getElementById('focus').setSelectionRange(1, 1)")
        board.publish(obj_of([card("a1")], focus="Written elsewhere"))
        got = board.ev("(function () { var f = document.getElementById('focus'); return [f.value, f.selectionStart, document.activeElement === f]; })()")
        expect(got == ["abc", 1, True], "a board changed what he was typing:", got)
        board.key("Escape")
        expect(board.ev("document.getElementById('focus').value") == "Written elsewhere", "Escape did not put the board's text back")
        # 200 characters as Python counts them
        for unit, name in (("a", "letters"), ("\U0001F600", "emoji")):
            board.tab.type_into("#focus", unit * 200)
            board.tab.send("Input.insertText", {"text": unit})
            got = board.ev("document.getElementById('focus').value")
            expect(got == unit * 200, "200", name, "should fit and the 201st not:", len(got))
        board.tab.type_into("#focus", "b" * 230)
        expect(board.ev("document.getElementById('focus').value") == "b" * 200, "a longer text was not cut at 200")
        before = len(board.posts())
        board.tab.type_into("#focus", "\U0001F600" * 200)
        board.key("Enter")
        pk.sk.wait_for(lambda: len(board.posts()) > before, "the 200 emoji to be saved")
        expect(board.posts()[-1] == {"text": "\U0001F600" * 200}, "the saved note is not the 200 emoji")


@test("focus note: leaving the field saves a changed text, Escape saves nothing, a line break becomes a space")
def _focus_leave():
    with pk.open_board(obj_of([card("a1")], focus="Start")) as board:
        board.tab.type_into("#focus", "left alone")
        board.ev("document.getElementById('focus').blur()")
        pk.sk.wait_for(lambda: board.posts(), "the note to be saved when he left the field")
        expect(board.posts() == [{"text": "left alone"}], board.posts())
        board.ev("var f = document.getElementById('focus'); f.focus(); f.blur();")
        expect(pk.sk.holds_for(lambda: len(board.posts()) == 1, pk.NEGATIVE), "leaving the field with the same text saved it again (NEGATIVE)")
        board.tab.type_into("#focus", "discard me")
        board.key("Escape")
        expect(board.ev("document.getElementById('focus').value") == "Start", "Escape did not put the board's text back")
        expect(pk.sk.holds_for(lambda: len(board.posts()) == 1, pk.NEGATIVE), "Escape saved something (NEGATIVE)")
        board.tab.type_into("#focus", "a\u2028b\x85c\x0bd\x0ce\x1cf\x1dg\x1eh\u2029i")
        board.key("Enter")
        pk.sk.wait_for(lambda: len(board.posts()) == 2, "the pasted note to be saved")
        expect(board.posts()[1] == {"text": "a b c d e f g h i"}, "line breaks of any kind should be spaces:", board.posts()[1])


@test("focus note: an error answer and a lost one are said in #trouble, and the next save that works empties it")
def _focus_trouble():
    sentence = "That note cannot be saved just now."
    with pk.open_board(obj_of([card("a1")], focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: pk.sk.Refused(400, "bad_request", sentence)
        board.tab.type_into("#focus", "first try")
        board.key("Enter")
        board.wait_text("#trouble", sentence)
        expect(board.ev("document.getElementById('focus').value") == "first try", "an error answer took his text away")
        board.publish(obj_of([card("a1", "renamed")], focus="Start"))
        expect(board.ev("document.getElementById('focus').value") == "first try", "the next board took a text away that was never saved")
        tried = len(board.posts())
        board.ev("document.getElementById('focus').focus(); true")
        board.key("Enter")
        pk.sk.wait_for(lambda: len(board.posts()) == tried + 1, "the same text to be sent again after a save that failed")
        del board.engine.raises["note"]
        board.tab.type_into("#focus", "second try")
        board.key("Enter")
        board.wait_text("#trouble", "")
        board.gate.set_mode("silent")
        board.tab.type_into("#focus", "third try")
        board.key("Enter")
        pk.sk.wait_for(lambda: board.gate.open_count("/api/focus") == 1, "the save to reach the gate, which does not answer")
        board.forward(2500)
        expect(pk.sk.holds_for(lambda: board.text("#trouble") == "", pk.NEGATIVE), "it said that the note was lost after 2.5 seconds (NEGATIVE)")
        board.forward(1000)
        board.wait_text("#trouble", "That did not reach the board. Try again.")
        expect(board.ev("document.getElementById('focus').value") == "third try", "a lost reply took his text away")
        board.gate.set_mode("open")
        board.tab.type_into("#focus", "fourth try")
        board.key("Enter")
        board.wait_text("#trouble", "")


@test("focus note: a field that he only entered saves nothing and shows the newest text")
def _focus_entered():
    with pk.open_board(obj_of([card("a1")], focus="Start")) as board:
        for leave in ("left", "hidden"):
            newest = "Written elsewhere" if leave == "left" else "Written elsewhere, once more"
            board.ev("document.getElementById('focus').focus(); true")  # in the field, nothing typed
            board.publish(obj_of([card("a1")], focus=newest))
            board.wait("{} === {!r} && document.activeElement === document.getElementById('focus')".format(FIELD_JS, newest),
                       "the field to show the newest text while it has the focus")
            if leave == "left":
                board.ev("document.getElementById('focus').blur(); true")
            else:
                board.hide()
                pk.sk.wait_for(lambda: board.gate.open_count("/api/events") == 0, "the stream to end")
                board.engine.publish(obj_of([card("a1")], focus="Newest of all"))
                board.hide(False)
                board.wait("{} === 'Newest of all'".format(FIELD_JS), "the newest text after the return")
            expect(pk.sk.holds_for(lambda: board.posts() == [], pk.NEGATIVE), "a field that was only entered saved something when it was", leave, "(NEGATIVE):", board.posts())


@test("focus note: the board's own text typed again while another is on its way is sent too")
def _focus_typed_again():
    with pk.open_board(obj_of([card("a1")], focus="Start")) as board, Held(board.engine) as held:
        for text in ("other", "Start"):
            board.tab.type_into("#focus", text)
            board.key("Enter")
            saves(board, 1 if text == "other" else 2, "(" + text + ")")
        expect(board.posts() == [{"text": "other"}, {"text": "Start"}], "the posts:", board.posts())
        pk.sk.wait_for(lambda: len(held.calls) == 2, "both saves to be waiting for their answer")
        held.let(0)
        held.let(1)
        board.wait("(" + SAVES_JS + ").join() === '200,200'", "both answers to reach the page")
        board.publish(obj_of([card("a1")], focus="Start"))
        board.wait("{} === 'Start'".format(FIELD_JS), "the field to say what the board says")


@test("focus note: a late error to an older text does not take the place of the answer to the newer one")
def _focus_late_error():
    with pk.open_board(obj_of([card("a1")], focus="Start"), allow=(pk.STATUS_400,)) as board, Held(board.engine) as held:
        for count, text in ((1, "first"), (2, "second")):
            board.tab.type_into("#focus", text)
            board.key("Enter")
            pk.sk.wait_for(lambda: len(held.calls) == count, "the save of " + text + " to reach the board")
        held.let(1)
        board.wait("(" + SAVES_JS + ")[1] === 200", "the answer to the second save to reach the page")
        held.let(0, "The older note cannot be saved.")
        board.wait("(" + SAVES_JS + ")[0] === 400", "the error answer to the first save to reach the page")
        expect(pk.sk.holds_for(lambda: board.text("#trouble") == "", pk.NEGATIVE), "an old error took the place of the newer answer (NEGATIVE):", board.text("#trouble"))
        expect(board.ev(FIELD_JS) == "second", "the field says", board.ev(FIELD_JS))


@test("focus note: the board's text put back by hand ends the error")
def _focus_put_back():
    sentence = "That note cannot be saved just now."
    with pk.open_board(obj_of([card("a1")], focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.engine.raises["note"] = lambda: pk.sk.Refused(400, "bad_request", sentence)
        board.tab.type_into("#focus", "bad try")
        board.key("Enter")
        board.wait_text("#trouble", sentence)
        board.tab.type_into("#focus", "Start")
        board.key("Enter")
        board.wait_text("#trouble", "")
        expect(pk.sk.holds_for(lambda: len(board.posts()) == 1, pk.NEGATIVE), "putting the board's text back sent it (NEGATIVE):", board.posts())
        board.publish(obj_of([card("a1")], focus="Changed elsewhere"))
        board.wait("{} === 'Changed elsewhere'".format(FIELD_JS), "the next board to change the field")


@test("focus note: hiding the page saves what he typed, once")
def _focus_hiding():
    sentence = "That note cannot be saved just now."
    with pk.open_board(obj_of([card("a1")], focus="Start"), allow=(pk.STATUS_400,)) as board:
        board.tab.type_into("#focus", "typed, not left")
        board.hide()
        saves(board, 1, "when the page was hidden")
        board.hide(False)
        board.ev("document.getElementById('focus').blur(); true")
        expect(pk.sk.holds_for(lambda: board.posts() == [{"text": "typed, not left"}], pk.NEGATIVE), "coming back and leaving saved it again (NEGATIVE):", board.posts())
        board.wait("__net.boards() >= 2", "the list again")
        board.engine.raises["note"] = lambda: pk.sk.Refused(400, "bad_request", sentence)  # a save that fails while hidden
        board.tab.type_into("#focus", "lost while hidden")
        board.hide()
        saves(board, 2, "when the page was hidden again")
        board.wait("(" + SAVES_JS + ")[1] === 400", "the error answer to reach the hidden page")
        seen = board.boards()
        board.hide(False)
        board.wait("__net.boards() > {}".format(seen), "the list after the return")
        board.wait_text("#trouble", sentence)
        expect(board.ev(FIELD_JS) == "lost while hidden", "the return took his text away:", board.ev(FIELD_JS))
        del board.engine.raises["note"]
        board.ev("document.getElementById('focus').focus(); true")
        board.key("Enter")
        saves(board, 3, "(sent again)")
        expect(board.posts()[2] == {"text": "lost while hidden"}, "the text sent again:", board.posts()[2])
        board.wait_text("#trouble", "")


@test("focus note: what he types while a save is on its way stays his, whatever the answer")
def _focus_typing_on():
    for fault in (None, "That note cannot be saved just now."):
        with pk.open_board(obj_of([card("a1")], focus="Start"), allow=(pk.STATUS_400,)) as board, Held(board.engine) as held:
            board.tab.type_into("#focus", "first")
            board.key("Enter")
            pk.sk.wait_for(lambda: len(held.calls) == 1, "the first save to reach the board")
            board.tab.type_into("#focus", "second")
            held.let(0, fault)
            board.wait("(" + SAVES_JS + ").join() === '{}'".format(400 if fault else 200), "the answer to the first save to reach the page")
            seen = board.boards()
            board.publish(obj_of([card("a1", "renamed")], focus="first"))
            board.wait("__net.boards() > {}".format(seen), "the next list")
            expect(pk.sk.holds_for(lambda: board.ev(FIELD_JS) == "second", pk.NEGATIVE), "what he was typing was taken away (NEGATIVE):", fault, board.ev(FIELD_JS))
            board.key("Enter")
            pk.sk.wait_for(lambda: len(held.calls) == 2, "the second text to be sent")
            held.let(1)
            expect(board.posts()[1] == {"text": "second"}, "the second save:", board.posts()[1])
            board.wait_text("#trouble", "")


if __name__ == "__main__":
    try:
        code = kit.main("page")
    finally:
        pk.close_chrome()
    sys.exit(code)
