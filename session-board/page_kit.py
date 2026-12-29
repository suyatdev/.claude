"""Kit for the session board's page suites (page.test.py, page_connection.test.py). Not a suite itself.

The page under test is `BOARD_PAGE_UNDER_TEST` (an `index.html` with its `page_*.js` parts beside it), or `index.html` beside
this file; a page or a part that is not there turns each test red by name and never stops a suite.
`hooks/dashboard/page_testkit.py` is loaded by its path (its Chrome, Tab and helpers); `hooks/dashboard` itself is never put on
sys.path, because it holds a `server.py` of its own.

What a test gets from `open_board(...)`: the real `server.py` with a `FakeEngine`, a relay (`Gate`) on another port between
page and server, a headless Chrome tab, and a clock that stands still until a test moves it.

  * Clock: `Date`, `Date.now`, `setTimeout`, `setInterval` and their `clear...` run on a time that moves only when a test says
    so: `forward(ms)` runs every timer that falls due, in order, also those that a timer starts, with the promises settled
    between two of them; `jump(ms)` is a device that slept: the time moves without a timer in between, and what is due runs
    once afterwards. `performance.now`, `AbortSignal.timeout` and `requestAnimationFrame` are not faked, and `forbidden_in()`
    lets a test refuse the first two in the page's file. The page must use `fetch` and `EventSource`: both are wrapped to
    record the page's own time of each call and to tell when the page has nothing in flight (`idle`).
  * Gate: modes `open`, `refuse` (nobody listens, the same port again afterwards), `silent` (takes the call, never answers),
    `mute` (the stream gets its 200 head and then nothing), `forbid` (403 with the error object for every /api/), and two
    that the plan's rows need and the brief does not list: `busy` (503 `too_many_streams` for the stream, the answer of a
    ninth one) and `once` (the stream gets its head and its first object, then the connection ends). `cut()` ends every open
    connection. It counts open connections and all calls by path. Its own port is changed to the server's in each request
    (both have five digits), so Host and Origin pass the server's checks.
  * Recorder: a MutationObserver from the first moment keeps each text `#connection` ever had, and whether any card had
    `data-faded`, so "never" means not for one drawing.
  * Hidden: `document.hidden` and `document.visibilityState` are answered by the kit, which then sends `visibilitychange`.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import importlib.util
import json
import os
import re
import selectors
import socket
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this folder off sys.path; both are appended, never put in front.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import server_kit as sk  # noqa: E402

_spec = importlib.util.spec_from_file_location("page_testkit", os.path.join(_ROOT, "hooks", "dashboard", "page_testkit.py"))
pt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pt)
# The dashboard kit raises its own Fail and Skip; this suite's runner knows only its own.
pt.Fail, pt.Skip, pt.expect = kit.Fail, kit.Skip, kit.expect

expect, Fail = kit.expect, kit.Fail
PAGE_PATH = os.path.abspath(os.getenv("BOARD_PAGE_UNDER_TEST") or os.path.join(_HERE, "index.html"))
NOW = sk.board_object()["now"]
ZONE, ZONE_HOURS = "Etc/GMT+5", -5  # a fixed zone: the suite does not depend on summer time
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
NEGATIVE = 0.2  # real seconds a "nothing happens" wait looks on, after the clock was moved; always marked NEGATIVE
WAIT = 4.0  # real seconds a wait for the network or the page may take
MODES = ("open", "refuse", "silent", "mute", "forbid", "busy", "once")
FORBID_BODY = b'{"error":"forbidden","message":"This request was not sent by the board\'s own page."}'
BUSY_BODY = b'{"error":"too_many_streams","message":"Too many pages are open at once."}'
ERR_REFUSED, ERR_EMPTY, ERR_RESET = "net::ERR_CONNECTION_REFUSED", "net::ERR_EMPTY_RESPONSE", "net::ERR_CONNECTION_RESET"
ERR_ABORTED, ERR_CHUNKED = "net::ERR_ABORTED", "net::ERR_INCOMPLETE_CHUNKED_ENCODING"
STATUS_403, STATUS_415, STATUS_503, STATUS_400 = ("the server responded with a status of {}".format(n) for n in (403, 415, 503, 400))
STAGE_COLORS = {  # (light, dark)
    "pr_open": ("#e0d0f7", "#4b3a6b"), "planning": ("#fdeea3", "#574710"), "building": ("#cbe0fb", "#1f416b"),
    "review": ("#bfe9e3", "#114f4a"), "merged": ("#c9ecc8", "#24502a"), "done": ("#e4e6e9", "#2c2e32"),
    "no_card": ("#ffffff", "#202124")}
INK, SOFT_INK, DONE_INK = ("#202124", "#f1f3f4"), ("#4a4e53", "#d0d4d8"), ("#5a5e63", "#a9adb2")
PAGE_BG, BORDER = ("#f1f3f4", "#17181a"), ("#75797e", "#8b9096")
LINE_WORDS = {"needs_approval": "Needs your approval", "needs_answer": "Asked you a question", "needs_other": "Waiting for you",
              "working": "Working", "idle": "Idle", "unknown": "State unknown"}
NEEDS_HIM = ("needs_approval", "needs_answer", "needs_other")
BREAKS = (ERR_REFUSED, ERR_EMPTY, ERR_RESET, ERR_ABORTED, ERR_CHUNKED, STATUS_403, STATUS_415, STATUS_503)  # what a gate makes on purpose
LIVED = 10000  # a stream that has lived this long (page time) starts the pace of the tries again when it breaks
KEYS = {"Escape": 27, "Enter": 13}
TAG_WORDS = ("Judge", "PR draft", "PR unknown", "Check link", "PR merged", "PR closed")


# ------------------------------------------------------------------ the page under test

def _joiner():
    """The module that puts the parts into the page, loaded here so that a suite without it is red by name, not unloadable."""
    try:
        import page_join
    except ImportError as err:
        raise Fail("page_join.py is missing or unreadable: {}".format(err))
    return page_join


def page_source() -> str:
    """The page's text with its parts put in; red, saying what is missing, when it cannot be put together."""
    joiner = _joiner()
    try:
        return joiner.read_page(PAGE_PATH)
    except Exception as err:  # the type is the joiner's own: OSError, ValueError
        raise Fail("the page cannot be put together at {}: {}".format(PAGE_PATH, err))


def page_files() -> list:
    """[(name, number of lines)] of the page and of each part of `PARTS`, read from the folder of the page."""
    joiner = _joiner()
    folder = os.path.dirname(PAGE_PATH)
    found = []
    for name in (os.path.basename(PAGE_PATH),) + tuple(joiner.PARTS):
        try:
            with open(os.path.join(folder, name), "rb") as handle:
                found.append((name, len(handle.read().decode("utf-8").splitlines())))
        except (OSError, UnicodeDecodeError) as err:
            raise Fail("{} is missing or unreadable in {}: {}".format(name, folder, err))
    return found


def forbidden_in(src: str) -> list:
    """What the page's script may not use: tools that write HTML from text, and clocks the kit cannot move."""
    scripts = "\n".join(re.findall(r"<script\b[^>]*>(.*?)</script>", src, re.S))
    rules = (("innerHTML", r"innerHTML"), ("insertAdjacentHTML", r"insertAdjacentHTML"), ("document.write", r"document\s*\.\s*write"),
             ("eval", r"\beval\s*\("), ("performance.now", r"performance\s*\.\s*now"), ("AbortSignal.timeout", r"AbortSignal\s*\.\s*timeout"))
    return [name for name, pattern in rules if re.search(pattern, scripts)]


# ------------------------------------------------------------------ what a page is given

def card(id_: str, name: str = "phone layout", stage: str = "building", line: str = "working", since=NOW - 720,
         since_kind: str = "exact", **more) -> dict:
    """One card of the object, every field; `more` replaces fields."""
    found = {"id": id_, "name": name, "stage": stage, "steps": None, "line": line, "still_runs": False, "judge": False,
             "pr": None, "since": since, "since_kind": since_kind, "pin": None, "link": "phone-layout", "check_link": False}
    found.update(more)
    return found


def obj_of(cards: list, health: dict = None, **top) -> dict:
    """The spec's object with these cards, `health` entries replaced one by one, and these top-level fields."""
    found = sk.board_object(cards=cards, **top)
    for name, value in (health or {}).items():
        found["health"][name] = value
    return found


def at(epoch: int, now: int = NOW) -> str:
    """How the page writes a time: `2:09 PM`, or `Dec 22, 2:09 PM` when that was on another day than `now`."""
    moment, today = time.gmtime(epoch + ZONE_HOURS * 3600), time.gmtime(now + ZONE_HOURS * 3600)
    clock = "{}:{:02d} {}".format(moment.tm_hour % 12 or 12, moment.tm_min, "AM" if moment.tm_hour < 12 else "PM")
    if moment[:3] == today[:3]:
        return clock
    return "{} {}, {}".format(MONTHS[moment.tm_mon - 1], moment.tm_mday, clock)


def rgb(css: str) -> tuple:
    found = re.match(r"rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)", css or "")
    expect(found is not None, "not a color:", css)
    return tuple(int(found.group(i)) for i in (1, 2, 3))


def hexrgb(code: str) -> tuple:
    return tuple(int(code[i:i + 2], 16) for i in (1, 3, 5))


def same_color(css: str, code: str) -> bool:
    return rgb(css) == hexrgb(code)


# ------------------------------------------------------------------ the page's side of the kit

KIT_JS = r"""function (P) {
  var RD = Date, rst = setTimeout, now = P.start, seq = 0, ids = 0, timers = [], hidden = !!P.hidden;
  var text = function (el) { return el ? (el.textContent || '').replace(/[ \t\r\n]+/g, ' ').trim() : null; };
  var rec = {texts: [], faded: false};
  function sample() {
    var c = document.getElementById('connection');
    if (c) { var t = text(c); if (rec.texts[rec.texts.length - 1] !== t) rec.texts.push(t); }
    if (document.querySelector('li[data-faded]')) rec.faded = true;
  }
  new MutationObserver(sample).observe(document, {subtree: true, childList: true, characterData: true, attributes: true});

  function FD(a, b, c, d, e, f, g) {
    if (!new.target) return new RD(now).toString();
    switch (arguments.length) {
      case 0: return new RD(now);
      case 1: return new RD(a);
      case 2: return new RD(a, b);
      case 3: return new RD(a, b, c);
      case 4: return new RD(a, b, c, d);
      case 5: return new RD(a, b, c, d, e);
      case 6: return new RD(a, b, c, d, e, f);
      default: return new RD(a, b, c, d, e, f, g);
    }
  }
  FD.prototype = RD.prototype;
  Object.setPrototypeOf(FD, RD);
  FD.now = function () { return now; };
  window.Date = FD;

  function add(fn, delay, args, every) {
    delay = Number(delay);
    if (!(delay > 0)) delay = 0;
    var t = {id: ++ids, fn: fn, args: args, due: now + delay, every: every ? Math.max(1, delay) : 0, seq: ++seq};
    timers.push(t);
    return t.id;
  }
  function drop(id) { timers = timers.filter(function (t) { return t.id !== id; }); }
  window.setTimeout = function (fn, d) { return add(fn, d, [].slice.call(arguments, 2), false); };
  window.setInterval = function (fn, d) { return add(fn, d, [].slice.call(arguments, 2), true); };
  window.clearTimeout = window.clearInterval = function (id) { drop(Number(id)); };
  function run(t) {
    if (t.every) { t.due = now + t.every; t.seq = ++seq; } else { drop(t.id); }
    try { t.fn.apply(window, t.args); } catch (e) { rst(function () { throw e; }, 0); }
    sample();
  }
  function soonest(limit) {
    var best = null;
    timers.forEach(function (t) {
      if (t.due <= limit && (!best || t.due < best.due || (t.due === best.due && t.seq < best.seq))) best = t;
    });
    return best;
  }
  function settle() { var p = Promise.resolve(); for (var i = 0; i < 20; i++) p = p.then(function () {}); return p; }
  window.__clock = {
    now: function () { return now; },
    count: function () { return timers.length; },
    forward: async function (ms) {
      var target = now + ms, guard = 0;
      for (;;) {
        await settle();
        var t = soonest(target);
        if (!t) break;
        if (++guard > 100000) throw new Error('clock: too many timers');
        if (t.due > now) now = t.due;
        run(t);
      }
      now = target;
      await settle();
      sample();
    },
    jump: async function (ms) {
      now += ms;
      await settle();
      timers.filter(function (t) { return t.due <= now; })
        .sort(function (a, b) { return a.due - b.due || a.seq - b.seq; })
        .forEach(function (t) { if (timers.indexOf(t) >= 0) run(t); });
      await settle();
      sample();
    }
  };

  Object.defineProperty(document, 'hidden', {configurable: true, get: function () { return hidden; }});
  Object.defineProperty(document, 'visibilityState', {configurable: true, get: function () { return hidden ? 'hidden' : 'visible'; }});
  window.__kit = {setHidden: function (h) { hidden = !!h; document.dispatchEvent(new Event('visibilitychange')); }};

  var net = [], inflight = 0, boards = 0, beats = 0, rf = window.fetch.bind(window), RES = window.EventSource;
  window.fetch = function (url, opts) {
    opts = opts || {};
    var e = {kind: 'fetch', at: now, path: String(url).split('?')[0], method: String(opts.method || 'GET').toUpperCase(),
             body: opts.body != null && opts.body !== ''};
    net.push(e);
    inflight++;
    return rf(url, opts).then(function (r) { inflight--; e.status = r.status; return r; },
                              function (err) { inflight--; e.failed = true; throw err; });
  };
  function ES(url, init) {
    var es = new RES(url, init);
    net.push({kind: 'es', at: now, path: String(url).split('?')[0], es: es});
    es.addEventListener('board', function () { boards++; });
    es.addEventListener('beat', function () { beats++; });
    return es;
  }
  ES.prototype = RES.prototype;
  ES.CONNECTING = 0; ES.OPEN = 1; ES.CLOSED = 2;
  window.EventSource = ES;
  window.__net = {
    list: function () {
      return net.map(function (e) {
        return {kind: e.kind, at: e.at, path: e.path, method: e.method || 'GET', body: !!e.body, state: e.es ? e.es.readyState : null,
                status: e.status === undefined ? null : e.status, failed: !!e.failed};
      });
    },
    idle: function () { return inflight === 0 && net.every(function (e) { return !e.es || e.es.readyState !== 0; }); },
    boards: function () { return boards; },
    beats: function () { return beats; }
  };
  window.__rec = rec;

  function info(li) {
    var q = function (r) { return li.querySelector('[data-role="' + r + '"]'); }, line = q('line'), lineText = null;
    if (line) {
      var copy = line.cloneNode(true);
      [].forEach.call(copy.querySelectorAll('[data-role="bell"]'), function (b) { b.remove(); });
      lineText = text(copy);
    }
    var cs = getComputedStyle(li), name = q('name'), r = li.getBoundingClientRect(), roles = {};
    ['name', 'stage', 'line', 'tags', 'pin', 'handle', 'menu', 'bell'].forEach(function (n) { roles[n] = !!q(n); });
    return {id: li.getAttribute('data-id'), stage: li.getAttribute('data-stage'), line: li.getAttribute('data-line'),
            name: text(name), stageText: text(q('stage')), lineText: lineText, tags: text(q('tags')), roles: roles,
            faded: li.hasAttribute('data-faded'), marked: li.hasAttribute('data-marked'),
            top: r.top, left: r.left, bottom: r.bottom, width: r.width, bg: cs.backgroundColor,
            ink: name ? getComputedStyle(name).color : null, border: parseFloat(cs.borderTopWidth), borderStyle: cs.borderTopStyle,
            opacity: cs.opacity};
  }
  window.__k = {
    t: function (sel) { return text(document.querySelector(sel)); },
    cards: function () { return [].map.call(document.querySelectorAll('#cards li[data-id]'), info); },
    hit: function (id) {
      var li = document.querySelector('#cards li[data-id="' + id + '"]');
      if (!li) return false;
      var r = li.getBoundingClientRect(), el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return !!el && li.contains(el);
    }
  };
}"""


def script_for(start_ms: int, hidden: bool) -> str:
    return "(" + KIT_JS + ")(" + json.dumps({"start": start_ms, "hidden": hidden}) + ");"


# ------------------------------------------------------------------ the gate

class _Conn:
    def __init__(self, sock: socket.socket) -> None:
        self.sock, self.up, self.path, self.counted, self.done = sock, None, None, False, False

    def close(self) -> None:
        self.done = True
        for end in (self.sock, self.up):
            if end is None:
                continue
            for call in (lambda: end.shutdown(socket.SHUT_RDWR), end.close):
                with contextlib.suppress(OSError):
                    call()


class Gate:
    """A TCP relay on the loopback address between the page and the server (see the header)."""

    def __init__(self, upstream: int) -> None:
        self.upstream, self.mode, self.port = upstream, "open", None
        self._lock = threading.Lock()
        self._conns = set()
        self._calls = []
        self._listen = None
        self._want, self._stop = True, False

    def start(self) -> "Gate":
        self._open_listener()
        expect(len(str(self.port)) == len(str(self.upstream)), "the gate's port and the server's differ in length:", self.port, self.upstream)
        threading.Thread(target=self._accept_loop, daemon=True).start()
        return self

    def _open_listener(self) -> None:
        end = time.monotonic() + 3
        while True:
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", self.port or 0))
            except OSError:
                sock.close()
                if time.monotonic() > end:
                    raise
                time.sleep(0.01)
                continue
            sock.listen(128)
            sock.settimeout(0.05)
            self._listen, self.port = sock, sock.getsockname()[1]
            return

    def _accept_loop(self) -> None:
        while not self._stop:
            if self._want and self._listen is None:
                self._open_listener()
            elif not self._want and self._listen is not None:
                self._listen.close()
                self._listen = None
            sock = self._listen
            if sock is None:
                time.sleep(0.005)
                continue
            try:
                conn, _addr = sock.accept()
            except OSError:  # a timeout, or a socket that closed
                continue
            rec = _Conn(conn)
            with self._lock:
                self._conns.add(rec)
            threading.Thread(target=self._serve, args=(rec,), daemon=True).start()

    def set_mode(self, mode: str) -> None:
        expect(mode in MODES, "no such gate mode:", mode)
        self.mode, self._want = mode, mode != "refuse"
        end = time.monotonic() + 3
        while (self._listen is None) == self._want:
            if time.monotonic() > end:
                raise Fail("the gate did not change its listening state")
            time.sleep(0.005)
        if mode == "refuse":  # a connection the browser opened ahead would carry the next request through, as if somebody listened
            with self._lock:
                spare = [rec for rec in self._conns if not rec.counted]
            for rec in spare:
                rec.close()

    def cut(self) -> None:
        with self._lock:
            conns = list(self._conns)
            self._conns.clear()  # at once: a connection that is cut is no longer open, whatever its thread is still doing
        for rec in conns:
            rec.close()

    def stop(self) -> None:
        self._stop = True
        self.cut()
        if self._listen is not None:
            self._listen.close()

    # -------- what it saw
    def calls(self, path: str = None) -> list:
        with self._lock:
            return [call for call in self._calls if path is None or call["path"] == path]

    def count(self, path: str) -> int:
        return len(self.calls(path))

    def open_count(self, path: str = None) -> int:
        with self._lock:
            return sum(1 for rec in self._conns if rec.counted and (path is None or rec.path == path))

    # -------- one connection
    def _serve(self, rec: _Conn) -> None:
        try:
            self._handle(rec)
        except (OSError, ValueError):
            pass
        finally:
            rec.close()
            with self._lock:
                self._conns.discard(rec)

    @staticmethod
    def _read(sock: socket.socket, buf: bytes, until: bytes) -> bytes:
        while until not in buf:
            data = sock.recv(65536)
            if not data:
                return b""
            buf += data
        return buf

    def _handle(self, rec: _Conn) -> None:
        raw = self._read(rec.sock, b"", b"\r\n\r\n")
        if not raw:
            return  # a connection that was opened ahead and never used
        cut = raw.index(b"\r\n\r\n") + 4
        head, body = raw[:cut], raw[cut:]
        method, target = head.split(b" ", 2)[:2]
        path, _mark, query = target.decode("latin-1").partition("?")
        length = re.search(rb"\r\ncontent-length:\s*(\d+)", head.lower())
        size = int(length.group(1)) if length else 0
        while len(body) < size:
            more = rec.sock.recv(65536)
            if not more:
                return
            body += more
        mode = self.mode
        with self._lock:
            self._calls.append({"method": method.decode(), "path": path, "query": query, "body": body, "has_body": size > 0,
                                "token": b"\r\nx-board-token:" in head.lower() or "t=" in query, "mode": mode})
        rec.path, rec.counted = path, True
        if mode == "forbid" and path.startswith("/api/"):
            return self._answer(rec, "403 Forbidden", FORBID_BODY)
        if mode == "busy" and path == "/api/events":
            return self._answer(rec, "503 Service Unavailable", BUSY_BODY)
        if mode == "silent":
            while not rec.done and rec.sock.recv(4096):
                pass
            return
        rec.up = socket.create_connection(("127.0.0.1", self.upstream), timeout=5)
        rec.up.settimeout(None)
        rec.up.sendall(head.replace(str(self.port).encode(), str(self.upstream).encode()) + body)
        self._pump(rec, mode if path == "/api/events" else "open")

    @staticmethod
    def _answer(rec: _Conn, status: str, body: bytes) -> None:
        rec.sock.sendall(("HTTP/1.1 {}\r\nContent-Type: application/json\r\nCache-Control: no-store\r\nContent-Length: {}\r\n"
                          "Connection: close\r\n\r\n".format(status, len(body))).encode() + body)

    @staticmethod
    def _pump(rec: _Conn, mode: str) -> None:
        sel = selectors.DefaultSelector()
        sel.register(rec.sock, selectors.EVENT_READ, "page")
        sel.register(rec.up, selectors.EVENT_READ, "server")
        buf, head_sent = b"", False
        try:
            while not rec.done:
                for key, _events in sel.select(0.1):
                    data = key.fileobj.recv(65536)
                    if not data:
                        return
                    if key.data == "page":
                        rec.up.sendall(data)
                    elif mode == "open":
                        rec.sock.sendall(data)
                    else:  # "mute" and "once": the head goes through, and then nothing or one object
                        buf += data
                        if not head_sent and b"\r\n\r\n" in buf:
                            cut = buf.index(b"\r\n\r\n") + 4
                            rec.sock.sendall(buf[:cut])
                            buf, head_sent = buf[cut:], True
                        if head_sent and mode == "mute":
                            buf = b""
                        elif head_sent and b"\n\n" in buf:
                            rec.sock.sendall(buf[:buf.index(b"\n\n") + 2])
                            return
        finally:
            sel.close()


# ------------------------------------------------------------------ a page in a tab

class Board:
    """One tab on the page, with its gate, its server and its clock."""

    def __init__(self, run, gate: Gate, tab, engine, obj: dict) -> None:
        self.run, self.gate, self.tab, self.engine, self.obj = run, gate, tab, engine, obj
        self.motion = None

    # -------- reading the page
    def ev(self, js: str):
        return self.tab.ev(js)

    def text(self, sel: str):
        return self.ev("__k.t({})".format(json.dumps(sel)))

    def cards(self) -> list:
        return self.ev("__k.cards()")

    def card(self, id_: str) -> dict:
        found = [one for one in self.cards() if one["id"] == id_]
        expect(len(found) == 1, "the page shows", len(found), "cards with id", id_)
        return found[0]

    def wait(self, js: str, what: str, limit: float = WAIT) -> None:
        self.tab.wait(js, limit, what)

    def wait_text(self, sel: str, want, limit: float = WAIT) -> str:
        """Until the text of `sel` is `want` (or satisfies it, if it is a function); red, with the last text, if it never is."""
        end, last = time.monotonic() + limit, None
        while True:
            last = self.text(sel)
            if (want(last) if callable(want) else last == want):
                return last
            if time.monotonic() > end:
                raise Fail("{} says {!r}, not {!r}".format(sel, last, want if not callable(want) else "what was asked"))
            time.sleep(0.02)

    def wait_cards(self, count: int = None, limit: float = WAIT) -> None:
        want = len(self.obj["cards"]) if count is None else count
        self.wait("document.querySelectorAll('#cards li[data-id]').length === {}".format(want), "{} cards on the page".format(want), limit)

    def connection(self) -> str:
        return self.text("#connection") or ""

    def texts(self) -> list:
        return [one for one in self.ev("__rec.texts") if one]

    def faded(self) -> bool:
        return bool(self.ev("__rec.faded"))

    # -------- the clock
    def forward(self, ms: int) -> None:
        self.ev("__clock.forward({})".format(int(ms)))

    def jump(self, ms: int) -> None:
        self.ev("__clock.jump({})".format(int(ms)))

    def now(self) -> int:
        return self.ev("__clock.now()")

    def timers(self) -> int:
        return self.ev("__clock.count()")

    def idle(self, limit: float = WAIT) -> None:
        self.wait("__net.idle()", "the page to have nothing in flight", limit)

    def step(self, ms: int, settle: bool = True) -> None:
        """Waits until the page has nothing in flight (its next timer is set by then), then moves the clock."""
        if settle:
            self.idle()
        self.forward(ms)

    def advance(self, ms: int, step: int = 500, settle: bool = True) -> None:
        for _ in range(ms // step):
            self.step(step, settle)

    def net(self) -> list:
        return self.ev("__net.list()")

    def probes(self) -> list:
        return [e for e in self.net() if e["kind"] == "fetch" and e["method"] == "POST" and e["path"] == "/api/focus" and not e["body"]]

    def streams(self) -> list:
        return [e for e in self.net() if e["kind"] == "es"]

    def wait_net(self, count: int, what: str, limit: float = WAIT) -> None:
        self.wait("__net.list().length >= {}".format(count), what, limit)

    def boards(self) -> int:
        return self.ev("__net.boards()")

    def publish(self, obj: dict, wait: bool = True) -> None:
        """A new object to every open page; waits until this page has been given it."""
        before = self.boards()
        self.engine.publish(obj)
        if wait:
            self.wait("__net.boards() > {}".format(before), "the page to get a board")

    def scheme(self, name: str) -> None:
        """Light or dark, with the same motion setting the tab was opened with (an emulation call replaces them all)."""
        features = {"prefers_color_scheme": name}
        if self.motion:
            features["prefers_reduced_motion"] = self.motion
        self.tab.emulate_media(**features)

    def hide(self, hidden: bool = True) -> None:
        self.ev("__kit.setHidden({})".format("true" if hidden else "false"))

    def age(self) -> None:
        """The stream has lived long enough that its break is a first break (the first try begins at once)."""
        self.forward(LIVED)

    def settle(self, limit: float = WAIT) -> None:
        """Nothing in flight, and every stream the page opened has ended or been closed by the page."""
        self.wait("__net.idle() && __net.list().every(function (e) { return e.kind !== 'es' || e.state === 2; })",
                  "the page to have no stream and nothing in flight", limit)

    def key(self, name: str) -> None:
        if name == "Enter":
            return self.tab.key("Enter")
        base = {"key": name, "code": name, "windowsVirtualKeyCode": KEYS[name]}
        self.tab.send("Input.dispatchKeyEvent", dict(base, type="keyDown"))
        self.tab.send("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def reset_rec(self) -> None:
        self.ev("__rec.texts.length = 0; __rec.faded = false; __rec.texts.push(__k.t('#connection'))")

    def posts(self) -> list:
        """The bodies of the focus notes that reached the gate."""
        return [json.loads(call["body"]) for call in self.gate.calls("/api/focus") if call["has_body"]]

    def asks(self) -> list:
        """The questions of the tries that reached the gate: POST /api/focus without a body."""
        return [call for call in self.gate.calls("/api/focus") if not call["has_body"]]

    def break_connection(self) -> None:
        """The stream ends; waits until the page has begun its first try (it begins at the break)."""
        before = len(self.net())
        self.gate.cut()
        self.wait_net(before + 1, "the page to begin a try after the break")

    # -------- the end of a test
    def finish(self, allow: tuple = ()) -> None:
        """No CSP violation, no console problem but the network errors this test's gate made on purpose (named by the test),
        nothing on the server's standard output or error, no asked-for icon file."""
        csp = self.ev("window.__csp")
        expect(not csp, "CSP violations:", csp)
        bad = [one for one in self.tab.console if "favicon" not in one[1] and not any(word in one[1] for word in allow)]
        expect(not bad, "console problems:", bad[:5])
        expect(not self.run.noise, "the server wrote to standard output or error:", self.run.noise[:200])
        expect(not self.engine.listener_errors, "a listener failed:", self.engine.listener_errors[:2])
        icons = [path for path in ("/favicon.ico", "/apple-touch-icon.png") if self.gate.count(path)]
        expect(not icons, "the page lets the browser ask for", icons, "(it needs an icon of its own as data:)")


@contextlib.contextmanager
def open_board(obj: dict = None, offset: int = 0, size: tuple = (390, 800), hidden: bool = False, mode: str = "open",
               scheme: str = "light", motion: str = "reduce", wait: bool = True, allow: tuple = (), constants: dict = None,
               engine=None):
    """A server, its gate, a tab on the page and a clock that starts at the server's time plus `offset` seconds. `wait`: until
    the first board is drawn. `allow`: console errors (words in them) that this test's gate makes on purpose."""
    page = page_source()
    obj = obj if obj is not None else obj_of([card("a1"), card("b2", "search filters", "planning")])
    engine = engine if engine is not None else sk.FakeEngine(obj)
    with sk.board(engine=engine, page=page, **(constants or {})) as run:
        gate, tab = Gate(run.port).start(), None
        try:
            tab = pt.shared_chrome().new_tab(*size)
            tab.set_timezone(ZONE)
            features = {}
            if scheme:
                features["prefers_color_scheme"] = scheme
            if motion:
                features["prefers_reduced_motion"] = motion
            if features:
                tab.emulate_media(**features)
            tab.send("Page.addScriptToEvaluateOnNewDocument", {"source": script_for((obj["now"] + offset) * 1000, hidden)})
            gate.set_mode(mode)
            tab.goto("http://127.0.0.1:{}/".format(gate.port))
            board = Board(run, gate, tab, engine, obj)
            board.motion = motion
            if wait:
                board.wait("__net.boards() >= 1", "the first board")
                board.wait_cards()
            yield board
            board.finish(allow)
        finally:
            if tab is not None:
                tab.close()
            gate.stop()


def close_chrome() -> None:
    pt.close_shared_chrome()


LUMINANCE_JS = pt.luminance_js()
