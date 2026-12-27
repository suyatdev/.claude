"""Builders for the server's suites (server.test.py, server_live.test.py, and Task 6's page suite): `FakeEngine` (the
methods of `Engine` that the server calls, with a record of every call and `publish(obj)`), `board_object`, a server on
a free port with a page of its own and its log in a private folder (`board()`), an HTTP client that sends exactly the
header lines it is given, and a stream reader with a time limit. Not a suite itself.

The reader and the client never use `select.select`: a socket number of 1024 or more makes it raise, and a suite may
hold that many files open. A wait is a socket timeout or a poll with a limit.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import copy
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from urllib.parse import quote

_HERE = os.path.dirname(os.path.abspath(__file__))
# `-I` keeps this script's folder off sys.path; both are appended, never put in front (hooks/dashboard has its own server.py).
sys.path.append(_HERE)
sys.path.append(os.path.join(os.path.dirname(_HERE), "hooks", "lib"))

import testkit as kit  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402
from model import Refused  # noqa: E402

expect = kit.expect
Fail = kit.Fail

NAME = "desk.example.ts.net"
LOGIN = "you@example.com"
OTHER_LOGIN = "someone@example.com"
EVIL = "evil.example"
REPO = "example/watched-repo"
OFFERED = ("phone-layout", "search-filters")
PAGE_TEXT = ('<!DOCTYPE html><html><head><style nonce="__CSP_NONCE__">body{margin:0}</style></head><body>'
             '<script nonce="__CSP_NONCE__">var BOARD_TOKEN="__BOARD_TOKEN__";</script></body></html>')
NOT_OFFERED = (400, "bad_request", "That feature card is not there any more.")
FORBIDDEN = "This request was not sent by the board's own page."
LIMIT = 5.0
ENGINE_LINES = ("health", "read", "github", "watch")  # what a real engine may write to the log at any moment
POLL = 0.05  # how often a server under test looks whether it was told to end
CRLF = "\r\n"


# ------------------------------------------------------------------ small helpers

def wait_for(found, what, limit=3.0, step=0.01):
    """The first truthy answer of `found()`, polled until `limit` seconds are over; red, naming `what`, if there is none."""
    end = time.monotonic() + limit
    while True:
        got = found()
        if got:
            return got
        if time.monotonic() >= end:
            raise Fail("waited {} s for: {}".format(limit, what))
        time.sleep(step)


def holds_for(cond, seconds, step=0.02):
    """True if `cond()` stays true for `seconds`; for "nothing happens" waits, which are marked NEGATIVE in the test."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not cond():
            return False
        time.sleep(step)
    return cond()


def within(fn, limit, what):
    """Runs `fn` in a thread of its own and returns its result; red if it has not returned after `limit` seconds."""
    box = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as err:  # handed to the caller, not lost in a thread
            box["error"] = err
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(limit)
    if thread.is_alive():
        raise Fail("{} did not return within {} s".format(what, limit))
    if "error" in box:
        raise box["error"]
    return box.get("value")


def place_of(fn):
    """(type, file, line) of the innermost frame of the error `fn` raises: what `error type= file= line=` should say."""
    try:
        fn()
    except Exception as err:
        trace = err.__traceback__
        while trace.tb_next is not None:
            trace = trace.tb_next
        return type(err).__name__, os.path.basename(trace.tb_frame.f_code.co_filename), trace.tb_lineno
    raise Fail("the function did not raise")


def is_sentence(text):
    """A plain sentence a person can read: no placeholder, no code, no cause of an error."""
    return (type(text) is str and 10 <= len(text) <= 120 and text[0].isupper() and text.endswith(".")
            and not any(mark in text for mark in "{}<>\n") and "Traceback" not in text and "Error" not in text)


def fds():
    return len(os.listdir("/dev/fd"))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.contextmanager
def patched(module, **values):
    """Other values for the module's constants, for the length of a block."""
    before = {name: getattr(module, name) for name in values}
    for name, value in values.items():
        setattr(module, name, value)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(module, name, value)


def board_object(**changes):
    """The spec's example object, a new copy each time, with these top-level fields replaced."""
    obj = kit.spec_object()
    obj.update(changes)
    return obj


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------ the fake engine

class FakeEngine:
    """The methods of `Engine` the server calls. Every call is kept in `calls` as (name, *arguments). `raises` maps a
    method name to a function that returns the exception that method raises after it has been recorded. `choose` refuses a
    name that is not offered, as the real one does. `publish` tells the listeners the way `Desk` does: one that raises is kept, never passed on. `gate` is a
    lock `snapshot` waits for, so that a test can hold the server's reads while objects are made."""

    def __init__(self, obj=None, offered=OFFERED):
        self._lock = threading.Lock()
        self.calls = []
        self.current = obj if obj is not None else board_object()
        self.offer = list(offered)
        self.raises = {}
        self.listeners = []
        self.listener_errors = []
        self.gate = threading.Lock()

    def _note(self, name, *args):
        with self._lock:
            self.calls.append((name,) + args)
        make = self.raises.get(name)
        if make is not None:
            raise make()

    def named(self, name):
        with self._lock:
            return [call[1:] for call in self.calls if call[0] == name]

    def count(self, name):
        return len(self.named(name))

    def snapshot(self):
        self._note("snapshot")
        with self.gate:
            with self._lock:
                return copy.deepcopy(self.current)

    def listen(self, fn):
        self._note("listen")
        with self._lock:
            self.listeners = self.listeners + [fn]

        def stop():
            with self._lock:
                self.listeners = [one for one in self.listeners if one is not fn]
            with self._lock:
                self.calls.append(("unlisten",))
        return stop

    def offered(self):
        self._note("offered")
        return list(self.offer)

    def drop(self, id, order):
        self._note("drop", id, None if order is None else list(order))

    def note(self, text):
        self._note("note", text)

    def choose(self, id, card):
        self._note("choose", id, card)
        if isinstance(card, str) and card not in self.offer:
            raise Refused(*NOT_OFFERED)

    def page_opened(self):
        self._note("page_opened")

    def page_closed(self):
        self._note("page_closed")

    def start(self):
        self._note("start")

    def stop(self):
        self._note("stop")

    def publish(self, obj):
        with self._lock:
            self.current = copy.deepcopy(obj)
            heard = list(self.listeners)
        for fn in heard:
            try:
                fn()
            except Exception as err:
                self.listener_errors.append(err)


# ------------------------------------------------------------------ requests and answers

def build_request(method, path, headers, body=b"", version="HTTP/1.1"):
    """Exactly these header lines, in this order, and no others: nothing is added, not even `Host`."""
    lines = ["{} {} {}".format(method, path, version)] + ["{}: {}".format(name, value) for name, value in headers]
    return (CRLF.join(lines) + CRLF + CRLF).encode("latin-1") + body


def header_names(headers):
    return [name.lower() for name, _value in headers]


def without(headers, *names):
    gone = [name.lower() for name in names]
    return [(name, value) for name, value in headers if name.lower() not in gone]


def with_header(headers, name, value):
    """`value` replaces every line of that name (None removes them), in the place of the first one, or goes last."""
    out, placed = [], False
    for old_name, old_value in headers:
        if old_name.lower() != name.lower():
            out.append((old_name, old_value))
        elif not placed and value is not None:
            out.append((name, value))
            placed = True
    if not placed and value is not None:
        out.append((name, value))
    return out


def plus(headers, name, value):
    return list(headers) + [(name, value)]


class Reply:
    def __init__(self, status, headers, body=b""):
        self.status, self.headers, self.body = status, headers, body

    def values(self, name):
        return [value for key, value in self.headers if key == name.lower()]

    def h(self, name):
        got = self.values(name)
        return got[0] if got else None

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.text)
        except ValueError:
            raise Fail("the body is not JSON (status {}): {!r}".format(self.status, self.body[:200]))


def parse_head(raw):
    lines = raw.decode("latin-1").split(CRLF)
    match = re.match(r"HTTP/\d\.\d (\d{3})", lines[0])
    expect(match is not None, "no HTTP answer, got", raw[:80])
    headers = []
    for line in lines[1:]:
        key, _colon, value = line.partition(":")
        headers.append((key.strip().lower(), value.strip()))
    return Reply(int(match.group(1)), headers)


def _complete(head, body, method):
    if method == "HEAD":
        return True
    for key, value in head.headers:
        if key == "content-length" and value.isdigit():
            return len(body) >= int(value)
    return False


def exchange(port, data, limit=LIMIT, half_close=False, method=None, allow_empty=False):
    """Sends raw bytes and reads the answer until it is whole or the connection ends. Never `select`."""
    deadline = time.monotonic() + limit
    sock = socket.create_connection(("127.0.0.1", port), timeout=limit)
    buf = b""
    try:
        sock.sendall(data)
        if half_close:
            sock.shutdown(socket.SHUT_WR)
        while True:
            raw_head, sep, body = buf.partition(b"\r\n\r\n")
            if sep and _complete(parse_head(raw_head), body, method):
                break
            left = deadline - time.monotonic()
            if left <= 0:
                raise Fail("no whole answer within {} s, got {!r}".format(limit, buf[:120]))
            sock.settimeout(left)
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            except ConnectionResetError:
                break
            if not chunk:
                break
            buf += chunk
    finally:
        sock.close()
    if not buf:
        if allow_empty:
            return None
        raise Fail("the connection ended without an answer")
    raw_head, _sep, body = buf.partition(b"\r\n\r\n")
    reply = parse_head(raw_head)
    reply.body = body
    return reply


class Stream:
    """A GET whose answer does not end. `events` are read with a time limit; a closed connection is `eof`."""

    def __init__(self, port, path, headers, limit=LIMIT, rcvbuf=None):
        self.sock = socket.socket()
        if rcvbuf:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.sock.settimeout(limit)
        self.sock.connect(("127.0.0.1", port))
        self.sock.sendall(build_request("GET", path, headers))
        self.buf, self.eof = b"", False
        deadline = time.monotonic() + limit
        while b"\r\n\r\n" not in self.buf:
            if not self._recv(deadline) and (self.eof or time.monotonic() >= deadline):
                raise Fail("no answer head within {} s, got {!r}".format(limit, self.buf[:120]))
        raw_head, _sep, self.buf = self.buf.partition(b"\r\n\r\n")
        self.reply = parse_head(raw_head)
        self.seen = []
        if self.reply.status != 200:
            self.reply.body = self.read_to_end(limit)

    def _recv(self, deadline):
        """True if bytes came; False on a timeout or when the connection has ended (`eof`)."""
        left = deadline - time.monotonic()
        if left <= 0 or self.eof:
            return False
        self.sock.settimeout(left)
        try:
            chunk = self.sock.recv(65536)
        except socket.timeout:
            return False
        except OSError:
            self.eof = True
            return False
        if not chunk:
            self.eof = True
            return False
        self.buf += chunk
        return True

    def read_to_end(self, limit):
        deadline = time.monotonic() + limit
        while self._recv(deadline):
            pass
        body, self.buf = self.buf, b""
        return body

    def _take(self):
        text = self.buf.decode("utf-8", "replace").replace("\r\n", "\n")
        block, sep, rest = text.partition("\n\n")
        if not sep:
            return None
        self.buf = rest.encode("utf-8")
        event, data = None, []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip(" "))
        found = {"event": event, "data": data, "raw": block}
        self.seen.append(found)
        return found

    def next(self, limit):
        """The next event, or None after `limit` seconds or at the end of the connection."""
        deadline = time.monotonic() + limit
        while True:
            found = self._take()
            if found is not None:
                return found
            if not self._recv(deadline):
                return None

    def wait(self, pred, limit, what):
        """Reads events until `pred(event)` holds; red, naming `what` and the last events, if the time or the stream ends."""
        deadline = time.monotonic() + limit
        while True:
            found = self.next(max(0.0, deadline - time.monotonic()))
            if found is None:
                raise Fail("waited {} s for {}; the stream {}; last events: {}".format(
                    limit, what, "ended" if self.eof else "is still open", [(e["event"], e["data"][:1]) for e in self.seen[-3:]]))
            if pred(found):
                return found

    def board(self, limit=LIMIT, what="a board event"):
        return self.wait(lambda event: event["event"] == "board", limit, what)

    def quiet(self, seconds):
        """The events that come within `seconds`: for "nothing happens" waits (NEGATIVE)."""
        got, deadline = [], time.monotonic() + seconds
        while True:
            found = self.next(max(0.0, deadline - time.monotonic()))
            if found is None:
                return got
            got.append(found)

    def ends_within(self, limit):
        """True if the server closes this connection within `limit` seconds, whatever it still sends."""
        deadline = time.monotonic() + limit
        while not self.eof and time.monotonic() < deadline:
            self._recv(deadline)
        return self.eof

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.close()


def parse_event_object(event):
    expect(len(event["data"]) == 1, "the object must be on one data: line, got", len(event["data"]))
    return json.loads(event["data"][0])


# ------------------------------------------------------------------ a running server

class Noise(io.StringIO):
    def __init__(self):
        io.StringIO.__init__(self)
        self._guard = threading.Lock()

    def write(self, text):
        with self._guard:
            return io.StringIO.write(self, text)


class Running:
    def __init__(self, srv, engine, config, log, folder, out, err):
        self.srv, self.engine, self.config, self.log_obj, self.folder = srv, engine, config, log, folder
        self.out, self.err = out, err
        self.streams = []
        self.calls_before = 0
        self.log_before = 0

    @property
    def port(self):
        return self.srv.port

    @property
    def token(self):
        return self.srv.token

    @property
    def noise(self):
        return self.out.getvalue() + self.err.getvalue()

    def host(self, via):
        return NAME if via == "tail" else "127.0.0.1:{}".format(self.port)

    def origin(self, via):
        return "http://" + self.host(via)

    def good(self, via="loop", post=False, body=b"", token=True, ctype="application/json"):
        """The header lines of a request that passes every check: the way the page sends them."""
        found = [("Host", self.host(via))]
        if via == "tail":
            found.append(("Tailscale-User-Login", LOGIN))
        if token:
            found.append(("X-Board-Token", self.token))
        if post:
            found += [("Origin", self.origin(via)), ("Content-Type", ctype), ("Content-Length", str(len(body)))]
        return found

    def mark(self):
        self.calls_before = len(getattr(self.engine, "calls", ()))
        self.log_before = len(self.log_lines())

    def send(self, method, path, headers, body=b"", **kw):
        self.mark()
        return exchange(self.port, build_request(method, path, headers, body), method=method, **kw)

    def get(self, path, via="loop", mutate=None, token=True):
        headers = self.good(via, token=token)
        return self.send("GET", path, headers if mutate is None else mutate(headers))

    def post(self, path, payload, via="loop", mutate=None, ctype="application/json"):
        body = payload if isinstance(payload, bytes) else json_bytes(payload)
        headers = self.good(via, post=True, body=body, ctype=ctype)
        return self.send("POST", path, headers if mutate is None else mutate(headers), body)

    def stream(self, via="loop", path=None, mutate=None, **kw):
        """Opens a stream (a token in `t`, the way a page does). `mutate` changes the header lines."""
        self.mark()
        headers = self.good(via, token=False)
        found = Stream(self.port, path or "/api/events?t=" + quote(self.token), headers if mutate is None else mutate(headers), **kw)
        self.streams.append(found)
        return found

    # -------- the log
    def log_lines(self):
        """[(event, {field: word})] of board.log."""
        try:
            with open(os.path.join(self.folder, store.LOG_FILE), encoding="utf-8") as handle:
                rows = [line.split() for line in handle.read().splitlines()]
        except FileNotFoundError:
            return []
        return [(row[1], dict(pair.split("=", 1) for pair in row[2:])) for row in rows if len(row) > 1]

    def new_lines(self, wanted=1, limit=1.0):
        """The server's lines since the last request was sent, without those a real engine writes meanwhile: waits for
        `wanted` of them, then looks once more."""
        def ours():
            return [line for line in self.log_lines()[self.log_before:] if line[0] not in ENGINE_LINES]

        def found():
            return len(ours()) >= wanted
        try:
            wait_for(found, "{} new log line(s)".format(wanted), limit)
        except Fail:
            pass
        time.sleep(0.02)
        return ours()

    def refusal(self, reply, status, code, why, message=None):
        """The answer is the error object, nothing was asked of the engine, and one line `refused code= why=` was logged."""
        expect(reply.status == status, "status", reply.status, "not", status, reply.body[:160])
        body = reply.json()
        expect(set(body) == {"error", "message"}, "the error object has the keys", sorted(body))
        expect(body["error"] == code, "error", body["error"], "not", code)
        expect(is_sentence(body["message"]), "not a plain sentence:", body["message"])
        if message is not None:
            expect(body["message"] == message, "message", body["message"])
        expect((reply.h("content-type") or "").startswith("application/json"), "content type", reply.h("content-type"))
        new_calls = list(getattr(self.engine, "calls", ()))[self.calls_before:]
        expect(not new_calls, "the engine was called:", new_calls)
        lines = self.new_lines()
        expect(lines == [("refused", {"code": str(status), "why": why})], "the log says", lines, "not code", status, "why", why)

    def ok(self, reply):
        expect(reply.status == 200 and reply.json() == {"ok": True}, "not an ok answer:", reply.status, reply.body[:120])


@contextlib.contextmanager
def board(engine=None, config=None, page=PAGE_TEXT, make=None, state_dir=None, log=None, **constants):
    """A server on a free port, its page in a folder of its own, its log and state in another, standard output and error
    caught. `constants` replace module constants of server.py for the length of the block (`BEAT=0.2`). `make` is called
    instead of `server.make_server` with the same arguments. `state_dir` and `log` are the private folder and the log of a
    real engine, which the server must share with it."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="board-server-"))
    out, err = Noise(), Noise()
    real_out, real_err = sys.stdout, sys.stderr
    running, thread = None, None
    try:
        state = state_dir or os.path.join(folder, "state")
        os.makedirs(state, exist_ok=True)
        page_path = os.path.join(folder, "index.html")
        with open(page_path, "w", encoding="utf-8") as handle:
            handle.write(page)
        config = config or store.Config(NAME, LOGIN, REPO, (folder,), False)
        engine = engine if engine is not None else FakeEngine()
        log = log or store.Log(state)
        with patched(server, PAGE=page_path, **constants):
            sys.stdout, sys.stderr = out, err
            srv = (make or server.make_server)(engine, config, log, 0)
            running = Running(srv, engine, config, log, state, out, err)
            thread = threading.Thread(target=srv.serve_forever, args=(POLL,), name="board-serve", daemon=True)
            thread.start()
            try:
                yield running
            finally:
                for opened in running.streams:
                    opened.close()
                srv.shutdown()
                srv.server_close()
                thread.join(LIMIT)
                if thread.is_alive():
                    raise Fail("serve_forever did not return after shutdown")
    finally:
        sys.stdout, sys.stderr = real_out, real_err
        shutil.rmtree(folder, ignore_errors=True)
