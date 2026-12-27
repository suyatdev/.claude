#!/usr/bin/env python3
"""Tests for session-board/server.py, the checks: each row of Contract 6's table of checks, in its order, the error object,
the headers, and what the server asks of the engine. The engine is a `FakeEngine` (server_kit.py) that keeps every call, so
"the engine was not called" is a plain look at its record. The rows that need the real engine (a state file, a real card),
the streams, the page of the whole board and the start are in server_live.test.py.
Run: /usr/bin/python3 -I session-board/server.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 6 (the checks, the headers), Security, Observability.
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 5; brief: .claude/tmp/sb/5-tests.md.

Each test is named as in the plan's table; the extras say what the table has no row for. TEST_ONLY=<part of a name> runs
only those; such a run never writes a receipt. A missing server.py turns the whole suite red (ModuleNotFoundError).
The page is a small one of the kit's own, put in `server.PAGE`; `index.html` does not exist before Task 6.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import hmac
import json
import os
import re
import secrets
import socket
import struct
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)  # `-I` keeps this script's folder off sys.path

import testkit as kit  # noqa: E402
import server_kit as kk  # noqa: E402
import server  # noqa: E402
from model import Refused  # noqa: E402
from server_kit import board, plus, with_header, without  # noqa: E402

expect = kit.expect
test = kit.test

MARKER = "ZqMarkerInTheCause"
PIN = {"id": "k7Qm2x", "order": None}
WRITE_FAILED = "The board could not save that. Nothing was changed."
POSTS = (("/api/pin", PIN), ("/api/link", {"id": "k7Qm2x", "card": "phone-layout"}), ("/api/focus", {"text": "Friday"}))
NO_BREAK = "a\tb"
LINE_BREAKS = ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")


def padded(obj, size):
    body = json.dumps(obj).encode("utf-8")
    return body + b" " * (size - len(body))


def refused_with(b, method, path, headers, status, code, why, body=b"", message=None):
    b.refusal(b.send(method, path, headers, body), status, code, why, message)


# ------------------------------------------------------------------ the table, in its order

@test("host: only the loopback address with its port and the configured name")
def _():
    with board() as b:
        loop, tail = b.good("loop"), b.good("tail")
        expect([b.get("/api/links").status, b.get("/api/links", via="tail").status] == [200, 200], "the two good ones")
        bad = [("another name", with_header(loop, "Host", kk.EVIL)),
               ("localhost with the port", with_header(loop, "Host", "localhost:{}".format(b.port))),
               ("the address without a port", with_header(loop, "Host", "127.0.0.1")),
               ("another port", with_header(loop, "Host", "127.0.0.1:1")),
               ("the name with a port", with_header(tail, "Host", kk.NAME + ":80")),
               ("two lines, both good", plus(loop, "Host", b.host("loop"))),
               ("two lines, the name and the address", plus(tail, "Host", b.host("loop"))),
               ("none", without(loop, "Host"))]
        for label, headers in bad:
            reply = b.send("GET", "/api/links", headers)
            try:
                b.refusal(reply, 403, "forbidden", "host", kk.FORBIDDEN)
            except kit.Fail as err:
                raise kit.Fail("{}: {}".format(label, err))
        b.mark()
        expect(b.send("GET", "/", with_header(loop, "Host", kk.EVIL)).status == 403, "the page is refused for another name too")


@test("login: the configured name needs his login; the loopback address refuses any Tailscale- or X-Forwarded- header")
def _():
    with board() as b:
        tail, loop = b.good("tail"), b.good("loop")
        for label, headers in (("missing", without(tail, "Tailscale-User-Login")),
                               ("another person", with_header(tail, "Tailscale-User-Login", kk.OTHER_LOGIN)),
                               ("empty", with_header(tail, "Tailscale-User-Login", "")),
                               ("his, twice", plus(tail, "Tailscale-User-Login", kk.LOGIN)),
                               ("his and another", plus(tail, "Tailscale-User-Login", kk.OTHER_LOGIN))):
            for path in ("/api/links", "/"):
                try:
                    b.refusal(b.send("GET", path, headers), 403, "forbidden", "login", kk.FORBIDDEN)
                except kit.Fail as err:
                    raise kit.Fail("{} on {}: {}".format(label, path, err))
        for name in ("Tailscale-User-Login", "X-Forwarded-For", "Tailscale-Headers-Info", "x-forwarded-host", "X-Forwarded-Proto",
                     "tailscale-user-name"):
            try:
                b.refusal(b.send("GET", "/api/links", plus(loop, name, "x")), 403, "forbidden", "login", kk.FORBIDDEN)
            except kit.Fail as err:
                raise kit.Fail("the loopback address with {}: {}".format(name, err))
        expect(b.send("GET", "/", tail).status == 200 and b.send("GET", "/", loop).status == 200, "the good page loads")


def not_his(b, headers):
    """The examples of "A request that is not his" that every request has: (label, header lines, the word in the log)."""
    return (("another Host", with_header(headers, "Host", kk.EVIL), "host"),
            ("his address with no login header", without(headers, "Tailscale-User-Login"), "login"),
            ("another person's login", with_header(headers, "Tailscale-User-Login", kk.OTHER_LOGIN), "login"),
            ("no token", without(headers, "X-Board-Token"), "token"),
            ("the loopback Host with a forwarded header", with_header(headers, "Host", b.host("loop")), "login"))


@test("scenario: A request that is not his")
def _():
    forms = kit.fixture("request-headers")
    expect(set(forms) == {"iphone-safari", "android-chrome"}, "the recorded phones:", sorted(forms))
    with board() as b:
        body = kk.json_bytes(PIN)
        for phone, pair in forms.items():
            load = plus(list(pair["page load"].items()), "X-Board-Token", b.token)
            post = with_header(list(pair["post"].items()), "Content-Length", str(len(body)))
            post = plus(plus(post, "Content-Type", "application/json"), "X-Board-Token", b.token)
            expect(b.send("GET", "/api/links", load).status == 200, phone, "the recorded page load is refused")
            expect(b.send("POST", "/api/pin", post, body).status == 200, phone, "the recorded post is refused")
            expect(b.engine.count("drop") == 1, "the good post did not reach the engine")
            posts = not_his(b, post) + (("a POST from another website", with_header(post, "Origin", "http://" + kk.EVIL), "origin"),
                                        ("a POST with no Origin", without(post, "Origin"), "origin"))
            for method, path, data, cases in (("GET", "/api/links", b"", not_his(b, load)), ("POST", "/api/pin", body, posts)):
                for label, headers, why in cases:
                    try:
                        b.refusal(b.send(method, path, headers, data), 403, "forbidden", why, kk.FORBIDDEN)
                    except kit.Fail as err:
                        raise kit.Fail("{} {} {}: {}".format(phone, method, label, err))
            b.engine.calls.clear()


@test("address and method: 404, then 405, also for HEAD, PUT and an unknown word")
def _():
    with board() as b:
        loop = b.good("loop")
        for path in ("/x", "/api/pin/", "/api/links/", "/index.html", "/api", "/api/events/"):
            try:
                refused_with(b, "GET", path, loop, 404, "not_found", "path")
            except kit.Fail as err:
                raise kit.Fail("GET {}: {}".format(path, err))
        post = b.good("loop", post=True, body=b"{}")
        for method, path in (("POST", "/"), ("GET", "/api/pin"), ("PUT", "/api/pin"), ("BREW", "/"), ("DELETE", "/api/links"),
                             ("POST", "/api/events"), ("POST", "/api/links"), ("GET", "/api/link"), ("GET", "/api/focus"),
                             ("PATCH", "/"), ("OPTIONS", "/api/pin")):
            try:
                refused_with(b, method, path, post, 405, "method_not_allowed", "method", b"{}")
            except kit.Fail as err:
                raise kit.Fail("{} {}: {}".format(method, path, err))
        for path, status, why in (("/", 405, "method"), ("/api/links", 405, "method"), ("/x", 404, "path")):
            reply = b.send("HEAD", path, loop)
            expect(reply.status == status and reply.body == b"", "HEAD", path, "gave", reply.status, reply.body[:40])
            expect((reply.h("content-type") or "").startswith("application/json"), "HEAD", path, reply.h("content-type"))
            expect(b.new_lines() == [("refused", {"code": str(status), "why": why})], "HEAD", path, "log:", b.new_lines())
            expect(not b.engine.calls[b.calls_before:], "HEAD asked the engine")
        expect(b.get("/?x=1").status == 200 and b.get("/api/links?x=1").status == 200, "a query does not change the path")


@test("token: missing, wrong or in the wrong place is 403")
def _():
    with board() as b:
        tok, loop = b.token, b.good("loop", token=False)
        cases = (("no header", loop), ("wrong", plus(loop, "X-Board-Token", tok[:-1] + ("a" if tok[-1] != "a" else "b"))),
                 ("a prefix", plus(loop, "X-Board-Token", tok[:10])), ("too long", plus(loop, "X-Board-Token", tok + "x")),
                 ("empty", plus(loop, "X-Board-Token", "")), ("two lines, both right", plus(plus(loop, "X-Board-Token", tok), "X-Board-Token", tok)),
                 ("another header", plus(loop, "X-Hooks-Token", tok)), ("as a bearer", plus(loop, "Authorization", "Bearer " + tok)))
        for label, headers in cases:
            try:
                b.refusal(b.send("GET", "/api/links", headers), 403, "forbidden", "token", kk.FORBIDDEN)
            except kit.Fail as err:
                raise kit.Fail("{}: {}".format(label, err))
        try:
            b.refusal(b.send("GET", "/api/links?t=" + tok, loop), 403, "forbidden", "token", kk.FORBIDDEN)
            body = kk.json_bytes(PIN)
            post = b.good("loop", post=True, body=body, token=False)
            b.refusal(b.send("POST", "/api/pin?t=" + tok, post, body), 403, "forbidden", "token", kk.FORBIDDEN)
        except kit.Fail as err:
            raise kit.Fail("the token in t on a route that is not the stream: {}".format(err))
        stream_cases = (("the header only", "/api/events", plus(loop, "X-Board-Token", tok)), ("no t", "/api/events", loop),
                        ("a wrong t", "/api/events?t=" + tok + "x", loop), ("an empty t", "/api/events?t=", loop),
                        ("t twice, both right", "/api/events?t={0}&t={0}".format(tok), loop),
                        ("T in capitals", "/api/events?T=" + tok, loop), ("t twice, one wrong", "/api/events?t=x&t=" + tok, loop))
        for label, path, headers in stream_cases:
            try:
                b.refusal(b.send("GET", path, headers), 403, "forbidden", "token", kk.FORBIDDEN)
            except kit.Fail as err:
                raise kit.Fail("the stream, {}: {}".format(label, err))
        expect(b.send("GET", "/api/links", plus(loop, "x-board-token", tok)).status == 200, "a lower case header name is the same header")
        expect(b.stream(path="/api/events?x=1&t=" + tok).reply.status == 200, "another field beside t is left alone")


@test("token: tokens are compared with hmac.compare_digest")
def _():
    seen = []
    real = hmac.compare_digest

    def spy(left, right):
        seen.append((left, right))
        return real(left, right)
    with contextlib.ExitStack() as stack:
        for module in (hmac, secrets, server):
            if hasattr(module, "compare_digest"):
                stack.enter_context(kk.patched(module, compare_digest=spy))
        with board() as b:
            wrong = with_header(b.good("loop"), "X-Board-Token", "x" * len(b.token))
            expect(b.send("GET", "/api/links", wrong).status == 403, "a wrong token is refused")
            expect(b.get("/api/links").status == 200, "a right token passes")
            expect(b.stream().reply.status == 200, "the stream passes")
            ours = [pair for pair in seen if any(b.token.encode() == (part if isinstance(part, bytes) else str(part).encode())
                                                 for part in pair)]
            expect(len(ours) >= 2, "the token was compared with compare_digest {} time(s) for three requests".format(len(ours)))


@test("origin: a POST needs exactly one, and it is the address of its own Host")
def _():
    with board() as b:
        body = kk.json_bytes(PIN)
        for via, other in (("loop", "tail"), ("tail", "loop")):
            good = b.good(via, post=True, body=body)
            own, wrong = b.origin(via), b.origin(other)
            bad = (("none", without(good, "Origin")), ("two, both right", plus(good, "Origin", own)),
                   ("two, one wrong", plus(good, "Origin", kk.EVIL)), ("null", with_header(good, "Origin", "null")),
                   ("the other of the two addresses", with_header(good, "Origin", wrong)),
                   ("a trailing slash", with_header(good, "Origin", own + "/")),
                   ("https", with_header(good, "Origin", own.replace("http://", "https://"))),
                   ("another website", with_header(good, "Origin", "http://" + kk.EVIL)), ("empty", with_header(good, "Origin", "")))
            for label, headers in bad:
                try:
                    b.refusal(b.send("POST", "/api/pin", headers, body), 403, "forbidden", "origin", kk.FORBIDDEN)
                except kit.Fail as err:
                    raise kit.Fail("{}, {}: {}".format(via, label, err))
            b.mark()
            expect(b.send("POST", "/api/pin", good, body).status == 200, via, "the own address passes")
        expect(b.engine.count("drop") == 2, "the two good POSTs reached the engine", b.engine.calls)


@test("order: a request that is wrong twice gets the first answer in the table")
def _():
    with board() as b:
        body = kk.json_bytes(PIN)
        post = b.good("tail", post=True, body=body)
        loop_post = b.good("loop", post=True, body=body)
        junk = b"x" * 1025
        pairs = (("host and login", "POST", "/api/pin", with_header(without(post, "Tailscale-User-Login"), "Host", kk.EVIL), body, 403, "forbidden", "host"),
                 ("login and path", "GET", "/x", without(b.good("tail"), "Tailscale-User-Login"), b"", 403, "forbidden", "login"),
                 ("path and method", "PUT", "/x", b.good("loop"), b"", 404, "not_found", "path"),
                 ("method and token", "GET", "/api/pin", b.good("loop", token=False), b"", 405, "method_not_allowed", "method"),
                 ("token and origin", "POST", "/api/pin", without(without(loop_post, "X-Board-Token"), "Origin"), body, 403, "forbidden", "token"),
                 ("origin and type", "POST", "/api/pin", with_header(without(loop_post, "Origin"), "Content-Type", "text/plain"), body, 403, "forbidden", "origin"),
                 ("type and size", "POST", "/api/pin", with_header(without(loop_post, "Content-Length"), "Content-Type", "text/plain"), body, 415, "bad_content_type", "type"),
                 ("size and fields", "POST", "/api/pin", with_header(loop_post, "Content-Length", "1025"), junk, 413, "too_large", "size"))
        for label, method, path, headers, data, status, code, why in pairs:
            try:
                b.refusal(b.send(method, path, headers, data), status, code, why)
            except kit.Fail as err:
                raise kit.Fail("{}: {}".format(label, err))


@test("body: 415 for another type; 413 without a length, chunked, or over 1 KiB; 1,024 bytes pass")
def _():
    with board() as b:
        body = kk.json_bytes(PIN)
        good = b.good("loop", post=True, body=body)
        for label, value in (("text/plain", "text/plain"), ("none", None), ("a lookalike", "application/jsonx"), ("text/json", "text/json"),
                             ("another charset", "application/json; charset=latin-1"), ("a second parameter", "application/json; charset=utf-8; x=y")):
            try:
                b.refusal(b.send("POST", "/api/pin", with_header(good, "Content-Type", value), body), 415, "bad_content_type", "type")
            except kit.Fail as err:
                raise kit.Fail("type {}: {}".format(label, err))
        for label, ctype in (("plain", "application/json"), ("charset", "application/json; charset=utf-8"),
                             ("capitals", "APPLICATION/JSON;CHARSET=UTF-8"), ("mixed", "Application/Json")):
            b.mark()
            expect(b.send("POST", "/api/pin", with_header(good, "Content-Type", ctype), body).status == 200, "type", label, "is refused")
        big = padded(PIN, 1025)
        chunked = b"5\r\nhello\r\n0\r\n\r\n"
        sizes = (("no length", without(good, "Content-Length"), body), ("two lengths", plus(good, "Content-Length", str(len(body))), body),
                 ("1,025 bytes", with_header(good, "Content-Length", "1025"), big),
                 ("chunked with no length", plus(without(good, "Content-Length"), "Transfer-Encoding", "chunked"), chunked),
                 ("chunked with a length", plus(good, "Transfer-Encoding", "chunked"), body),
                 ("identity coding", plus(good, "Transfer-Encoding", "identity"), body),
                 ("a huge number", with_header(good, "Content-Length", "9" * 25), body))
        for text in ("+5", "-1", "5.0", "0x10", "1_0", "1e2", "\u00b2", "", " "):
            sizes += (("the length {!r}".format(text), with_header(good, "Content-Length", text), body),)
        for label, headers, data in sizes:
            try:
                b.refusal(b.send("POST", "/api/pin", headers, data), 413, "too_large", "size")
            except kit.Fail as err:
                raise kit.Fail("size {}: {}".format(label, err))
        full = padded(PIN, 1024)
        b.mark()
        reply = b.send("POST", "/api/pin", with_header(good, "Content-Length", "1024"), full)
        expect(reply.status == 200 and b.engine.named("drop")[-1] == ("k7Qm2x", None), "1,024 bytes are refused:", reply.status, reply.body[:80])


FIELD_BODIES = (b"", b"{", b"[]", b"null", b'"x"', b"5", b"true", b"\xff\xfe", b'{"id": "a", "id": "b", "order": null}',
                b'{"id": "a", "order": NaN}', b'{"id": "a", "order": [Infinity]}', b'{"id": "a", "order": -Infinity}',
                b"[" * 510 + b"]" * 510, b'{"id": "a", "order": null} x')


@test("fields: exactly the route's fields and types")
def _():
    with board() as b:
        bad = {"/api/pin": [{"id": "a", "order": None, "more": 1}, {"order": None}, {"id": "a"}, {"id": "", "order": None},
                            {"id": 5, "order": None}, {"id": None, "order": None}, {"id": ["a"], "order": None},
                            {"id": True, "order": None}, {"id": "a", "order": "a"}, {"id": "a", "order": [1]},
                            {"id": "a", "order": [None]}, {"id": "a", "order": ["a", 1]}, {"id": "a", "order": {"0": "a"}},
                            {"id": "a", "order": True}, {}],
               "/api/link": [{"id": "a", "card": "x", "more": 1}, {"id": "a"}, {"card": True}, {"id": "", "card": True},
                             {"id": 1, "card": True}, {"id": "a", "card": ""}, {"id": "a", "card": []}],
               "/api/focus": [{"text": "x" * 201}, {"text": "\u00e9" * 201}, {"text": 5}, {"text": None}, {"text": ["a"]}, {},
                              {"text": "a", "more": 1}] + [{"text": "a" + mark + "b"} for mark in LINE_BREAKS] + [{"text": "a\n"}]}
        for path, payloads in bad.items():
            for payload in payloads + list(FIELD_BODIES):
                try:
                    b.refusal(b.post(path, payload), 400, "bad_request", "fields")
                except kit.Fail as err:
                    raise kit.Fail("{} {!r}: {}".format(path, payload, err))
        good = (("/api/pin", {"id": "k7Qm2x", "order": ["k7Qm2x", "a1"]}), ("/api/pin", {"id": "k7Qm2x", "order": None}),
                ("/api/pin", {"id": "k", "order": []}), ("/api/link", {"id": "k7Qm2x", "card": "phone-layout"}),
                ("/api/focus", {"text": ""}), ("/api/focus", {"text": "Phone layout before Friday"}), ("/api/focus", {"text": "\u00e9" * 200}),
                ("/api/focus", {"text": "\U0001F600" * 200}), ("/api/focus", {"text": NO_BREAK}))
        for path, payload in good:
            b.mark()
            reply = b.post(path, payload)
            expect(reply.status == 200 and reply.json() == {"ok": True}, path, payload, "is refused:", reply.status, reply.body[:100])
        expect(b.engine.named("drop") == [("k7Qm2x", ["k7Qm2x", "a1"]), ("k7Qm2x", None), ("k", [])], "drops:", b.engine.named("drop"))
        expect([note[0] for note in b.engine.named("note")] == ["", "Phone layout before Friday", "\u00e9" * 200, "\U0001F600" * 200, NO_BREAK],
               "notes:", b.engine.named("note"))


@test("fields: nesting that is too deep is 400, not a crash")
def _():
    with board() as b:
        deep = b"[" * 300 + b"]" * 300
        old = sys.getrecursionlimit()
        sys.setrecursionlimit(160)
        try:
            for path in ("/api/pin", "/api/link", "/api/focus"):
                reply = b.post(path, deep)
                expect(reply.status == 400 and reply.json()["error"] == "bad_request", path, "deep nesting:", reply.status, reply.body[:80])
        finally:
            sys.setrecursionlimit(old)
        expect(b.engine.calls == [] and b.noise == "", "the engine or the output was touched:", b.engine.calls, b.noise[:100])
        expect([line for line in b.log_lines() if line[0] == "error"] == [], "an error line:", b.log_lines())


@test("link: a name, true, false and null pass, a feature card called \"No card\" is a name")
def _():
    with board(kk.FakeEngine(offered=kk.OFFERED + ("No card",))) as b:
        for card in ("phone-layout", True, False, None, "No card"):
            b.mark()
            b.ok(b.post("/api/link", {"id": "k7Qm2x", "card": card}))
        got = [call[1] for call in b.engine.named("choose")]
        expect(got == ["phone-layout", True, False, None, "No card"], "the engine got", got)
        expect([type(card) for card in got] == [str, bool, bool, type(None), str], "the types", [type(card) for card in got])


@test("link: 1, 0, 1.0 and 0.0 are not true and false")
def _():
    with board() as b:
        for card in (1, 0, 1.0, 0.0, "", [], ["phone-layout"], {}, [True]):
            try:
                b.refusal(b.post("/api/link", {"id": "k7Qm2x", "card": card}), 400, "bad_request", "fields")
            except kit.Fail as err:
                raise kit.Fail("card {!r}: {}".format(card, err))
        for raw in (b'{"id": "k7Qm2x", "card": 1e0}', b'{"id": "k7Qm2x", "card": -0}', b'{"id": "k7Qm2x"}'):
            try:
                b.refusal(b.post("/api/link", raw), 400, "bad_request", "fields")
            except kit.Fail as err:
                raise kit.Fail("{!r}: {}".format(raw, err))
        b.mark()
        reply = b.post("/api/link", {"id": "k7Qm2x", "card": "not-offered"})
        expect(reply.status == 400 and reply.json() == {"error": "bad_request", "message": kk.NOT_OFFERED[2]}, "a name that is not offered:", reply.body)
        expect(b.engine.named("choose") == [("k7Qm2x", "not-offered")], "the engine decides what is offered:", b.engine.calls)
        expect(b.new_lines() == [("refused", {"code": "400", "why": "fields"})], "log:", b.new_lines())


@test("write: a state file that cannot be written is 500 write_failed; anything unexpected is 500 internal_error without its cause")
def _():
    engine = kk.FakeEngine()
    with board(engine) as b:
        for method, path, payload in (("drop", "/api/pin", PIN), ("choose", "/api/link", {"id": "k7Qm2x", "card": True}),
                                      ("note", "/api/focus", {"text": "x"})):
            engine.raises[method] = lambda: Refused(500, "write_failed", WRITE_FAILED)
            reply = b.post(path, payload)
            expect(reply.status == 500 and reply.json() == {"error": "write_failed", "message": WRITE_FAILED}, path, reply.status, reply.body)
            expect(b.new_lines(1, 0.3) == [], "the server logged what the engine already logged:", b.new_lines(1, 0.1))
            del engine.raises[method]
        expect(b.noise == "", "something reached standard output or error:", b.noise)
        for method, path, payload, via in (("drop", "/api/pin", PIN, None), ("choose", "/api/link", {"id": "k7Qm2x", "card": True}, None),
                                           ("note", "/api/focus", {"text": "x"}, None), ("offered", "/api/links", None, "GET")):
            engine.raises[method] = lambda: RuntimeError(MARKER)
            want = kk.place_of(lambda: getattr(engine, method)(*{"drop": ("a", None), "choose": ("a", True), "note": ("a",),
                                                                  "offered": ()}[method]))
            reply = b.get(path) if via == "GET" else b.post(path, payload)
            body = reply.json()
            expect(reply.status == 500 and set(body) == {"error", "message"} and body["error"] == "internal_error", path, reply.status, body)
            expect(kk.is_sentence(body["message"]) and MARKER not in reply.text, "the cause is in the answer:", body)
            lines = b.new_lines()
            expect(lines == [("error", {"type": want[0], "file": want[1], "line": str(want[2])})], "the log says", lines, "not", want)
            del engine.raises[method]
        expect(b.noise == "" and MARKER not in json.dumps(b.log_lines()), "the cause reached the log or the output:", b.noise)
        b.mark()
        b.ok(b.post("/api/focus", {"text": "after"}))


@test("write: an error of the operating system that is not the page's own is a 500 and a line, not a page that has gone")
def _():
    engine = kk.FakeEngine()
    with board(engine) as b:
        for cause in (OSError(24, MARKER), ConnectionResetError(54, MARKER), socket.timeout(MARKER)):
            engine.raises["offered"] = lambda: cause
            reply = b.get("/api/links")
            expect(reply.status == 500 and reply.json()["error"] == "internal_error", type(cause).__name__, reply.status, reply.body[:80])
            lines = b.new_lines()
            expect(len(lines) == 1 and lines[0][0] == "error" and lines[0][1]["type"] == type(cause).__name__, "the log says", lines)
        expect(b.noise == "" and MARKER not in json.dumps(b.log_lines()), "the cause reached the log or the output:", b.noise)


@test("cut: a request that stops in the middle, or a connection that sends nothing, gets no answer and no line")
def _():
    with board() as b:
        host = "Host: {}\r\nX-Board-Token: {}\r\n".format(b.host("loop"), b.token)
        for label, raw in (("nothing", ""), ("half a request line", "GET /api/li"), ("half a version", "GET /api/links HTT"),
                           ("a line without its end", "GET /api/links HTTP/1.1"),
                           ("half a header", "GET /api/links HTTP/1.1\r\n" + host[:12]),
                           ("all headers without the empty line", "GET /api/links HTTP/1.1\r\n" + host)):
            reply = kk.exchange(b.port, raw.encode("latin-1"), half_close=True, allow_empty=True)
            expect(reply is None, label, "was answered with", reply and reply.status)
        time.sleep(0.05)
        expect(b.log_lines() == [] and b.noise == "" and b.engine.calls == [], "the log, output or engine:", b.log_lines(), b.noise, b.engine.calls)


@test("repeat: the same POST twice asks the engine the same and gets the same answer")
def _():
    with board(kk.FakeEngine(offered=kk.OFFERED + ("No card",))) as b:
        for path, payload in (("/api/pin", {"id": "k7Qm2x", "order": ["a", "k7Qm2x"]}), ("/api/link", {"id": "k7Qm2x", "card": "phone-layout"}),
                              ("/api/link", {"id": "k7Qm2x", "card": False}), ("/api/focus", {"text": "Friday"})):
            first, second = b.post(path, payload), b.post(path, payload)
            expect(first.status == second.status == 200 and first.body == second.body, path, "answered differently", first.body, second.body)
        for name in ("drop", "choose", "note"):
            calls = b.engine.named(name)
            expect(len(calls) >= 2 and len(calls) % 2 == 0 and all(calls[i] == calls[i + 1] for i in range(0, len(calls), 2)), name, calls)


@test("names: /api/links gives exactly {\"cards\": [...]}")
def _():
    engine = kk.FakeEngine(offered=("phone-layout", "search-filters"))
    with board(engine) as b:
        reply = b.get("/api/links")
        expect(reply.status == 200 and reply.json() == {"cards": ["phone-layout", "search-filters"]}, "the names:", reply.body)
        expect((reply.h("content-type") or "").startswith("application/json"), reply.h("content-type"))
        engine.offer = ["search-filters", "phone-layout", "caf\u00e9-\u2603 card"]
        expect(b.get("/api/links").json() == {"cards": ["search-filters", "phone-layout", "caf\u00e9-\u2603 card"]}, "the order or a name changed")
        engine.offer = []
        expect(b.get("/api/links").json() == {"cards": []}, "an empty list")
        expect(b.get("/api/links", via="tail").json() == {"cards": []}, "the address of the phones")


@test("headers: a fresh nonce for the one script and the one style, no-store, nosniff, no framing")
def _():
    def policy(reply):
        found = {}
        for part in (reply.h("content-security-policy") or "").split(";"):
            words = part.split()
            if words:
                found[words[0]] = words[1:]
        return found

    def common(reply, what):
        expect(reply.h("cache-control") == "no-store", what, "cache-control", reply.h("cache-control"))
        expect(reply.h("x-content-type-options") == "nosniff", what, "nosniff", reply.h("x-content-type-options"))
        expect(reply.h("x-frame-options") == "DENY", what, "framing", reply.h("x-frame-options"))
        expect(policy(reply).get("frame-ancestors") == ["'none'"] and policy(reply).get("default-src") == ["'none'"], what, "csp", reply.h("content-security-policy"))
    with board() as b:
        nonces = []
        for via in ("loop", "tail"):
            reply = b.get("/", via=via)
            expect(reply.status == 200 and reply.h("content-type") == "text/html; charset=utf-8", via, reply.status, reply.h("content-type"))
            common(reply, "the page")
            rules = policy(reply)
            nonce = re.fullmatch(r"'nonce-([A-Za-z0-9_-]{16,})'", rules.get("script-src", [""])[0])
            expect(nonce is not None and rules["script-src"] == rules["style-src"] and len(rules["script-src"]) == 1, "script-src and style-src:", rules)
            expect(rules.get("connect-src") == ["'self'"], "connect-src", rules.get("connect-src"))
            expect("unsafe-inline" not in reply.h("content-security-policy") and "unsafe-eval" not in reply.h("content-security-policy"), "unsafe in the policy")
            text = reply.text
            expect(len(re.findall(r"<script nonce=\"{}\"".format(nonce.group(1)), text)) == 1 and text.count("<script") == 1, "the one script")
            expect(len(re.findall(r"<style nonce=\"{}\"".format(nonce.group(1)), text)) == 1 and text.count("<style") == 1, "the one style")
            expect("__CSP_NONCE__" not in text and "__BOARD_TOKEN__" not in text, "a place is left in the page")
            expect(text.count(b.token) == 1 and reply.h("content-length") == str(len(reply.body)), "the token is in the page once; the length is right")
            nonces.append(nonce.group(1))
        expect(len(set(nonces + [re.search(r"nonce-([^']+)'", b.get("/").h("content-security-policy")).group(1)])) == 3, "the nonce is not new each time:", nonces)
        for label, reply in (("an error", b.send("GET", "/x", b.good("loop"))), ("the names", b.get("/api/links")),
                             ("a refusal of the host", b.send("GET", "/", with_header(b.good("loop"), "Host", kk.EVIL))),
                             ("a HEAD", b.send("HEAD", "/", b.good("loop"))), ("a POST", b.post("/api/pin", PIN))):
            common(reply, label)
        expect(b.get("/api/links").h("content-type").startswith("application/json"), "the names are JSON")
        expect(len(b.token) >= 43, "the token holds fewer than 32 random bytes:", len(b.token))


@test("page: the token is the server's own and each server has a new one")
def _():
    with board() as one, board() as two:
        expect(one.token != two.token, "two servers share a token")
        expect(re.search(r'BOARD_TOKEN="([^"]+)"', one.get("/").text).group(1) == one.token, "the page holds another token")
        expect(re.search(r'BOARD_TOKEN="([^"]+)"', one.get("/", via="tail").text).group(1) == one.token, "the page of the phones holds another token")
        expect(one.get("/").h("content-type") == "text/html; charset=utf-8" and one.engine.calls == [], "the page asked the engine")


@test("refused: a Refused from the engine is answered with its own status and sentence, and logged as fields or card")
def _():
    engine = kk.FakeEngine()
    with board(engine) as b:
        cases = ((400, "bad_request", "That order does not fit the board.", "fields"), (404, "card_gone", "That card is no longer on the board.", "card"),
                 (400, "bad_request", "That card is done, so it has no place number.", "fields"))
        for status, code, message, why in cases:
            engine.raises["drop"] = lambda: Refused(status, code, message)
            reply = b.post("/api/pin", PIN)
            expect(reply.status == status and reply.json() == {"error": code, "message": message}, "answer:", reply.status, reply.body)
            expect(b.new_lines() == [("refused", {"code": str(status), "why": why})], "log:", b.new_lines())
        expect(b.noise == "", b.noise)


@test("words: Python's own answers become the error object, and nothing reaches standard output or error")
def _():
    with board() as b:
        host = "Host: {}\r\n".format(b.host("loop"))
        long_header = "X-Long: {}\r\n".format("a" * 70000)
        many = "".join("X-{}: 1\r\n".format(i) for i in range(150))
        cases = (("an unknown method", "BREW / HTTP/1.1\r\n" + host + "\r\n", 405, "method_not_allowed"),
                 ("a bad request line", "GARBAGE\r\n\r\n", 400, "bad_request"),
                 ("a request line without a version", "GET /\r\n\r\n", 403, "forbidden"),
                 ("a line with four words", "GET / HTTP/1.1 extra\r\n" + host + "\r\n", 400, "bad_request"),
                 ("a version that is not served", "GET / HTTP/2.0\r\n" + host + "\r\n", 400, "bad_request"),
                 ("a header that is too long", "GET / HTTP/1.1\r\n" + host + long_header + "\r\n", 400, "bad_request"),
                 ("a request line that is too long", "GET /{} HTTP/1.1\r\n".format("a" * 70000) + host + "\r\n", 400, "bad_request"),
                 ("too many headers", "GET / HTTP/1.1\r\n" + host + many + "\r\n", 400, "bad_request"))
        for label, raw, status, code in cases:
            b.mark()
            reply = kk.exchange(b.port, raw.encode("latin-1"))
            body = reply.json()
            if status == 400:  # Python could not parse it: the one word `request`
                expect(b.new_lines() == [("refused", {"code": "400", "why": "request"})], label, "- the log says", b.new_lines())
            expect(reply.status == status and set(body) == {"error", "message"} and body["error"] == code, label, reply.status, reply.body[:100])
            expect(kk.is_sentence(body["message"]) and "<" not in reply.text, label, "is not a plain error object:", reply.text[:100])
            expect((reply.h("content-type") or "").startswith("application/json") and reply.h("cache-control") == "no-store", label, "headers")
        expect(b.engine.calls == [] and b.noise == "", "the engine or the output was touched:", b.engine.calls, b.noise)


WRONG_VALUE = {"Tailscale-User-Login": kk.OTHER_LOGIN, "X-Board-Token": "x" * 43, "Origin": "http://" + kk.EVIL, "Host": kk.EVIL}


def raw_request(method, path, headers, target, how, body=b""):
    """The request with the header line named `target` spoiled the way `how` says, each of them a line that a more
    forgiving parser would still read as that header: its value folded onto a second line (`fold`; `wrong` does the same
    with a value that is not his), a space before the colon, or preceded by a line that is no header at all."""
    lines = []
    for name, value in headers:
        line = "{}: {}".format(name, value)
        if name == target:
            line = {"fold": "{}:\r\n {}".format(name, value), "wrong": "{}:\r\n {}".format(name, WRONG_VALUE[name]),
                    "space": "{} : {}".format(name, value), "junk": "this line is no header\r\n" + line}[how]
        lines.append(line)
    return (kk.CRLF.join(["{} {} HTTP/1.1".format(method, path)] + lines) + kk.CRLF + kk.CRLF).encode("latin-1") + body


@test("headers: a folded line, a space before the colon and a line that is no header do not let a request in")
def _():
    with board() as b:
        body = kk.json_bytes(PIN)
        cases = (("the login", "Tailscale-User-Login", "login", "GET", "/api/links", b.good("tail"), b""),
                 ("the token", "X-Board-Token", "token", "GET", "/api/links", b.good("loop"), b""),
                 ("Origin", "Origin", "origin", "POST", "/api/pin", b.good("loop", post=True, body=body), body),
                 ("Host", "Host", "host", "GET", "/api/links", b.good("loop"), b""))
        for label, target, why, method, path, headers, data in cases:
            b.mark()
            good = kk.exchange(b.port, kk.build_request(method, path, headers, data), method=method)
            expect(good.status == 200, label, "- the request without a fault is refused:", good.status, good.body[:100])
            for how in ("fold", "wrong", "space", "junk"):
                b.mark()
                reply = kk.exchange(b.port, raw_request(method, path, headers, target, how, data), method=method)
                if how == "fold" and reply.status == good.status:
                    continue  # Python 3.14 unfolds a value that is his own; 3.9 refuses it. Neither lets in what a single line would not.
                try:
                    b.refusal(reply, 403, "forbidden", why, kk.FORBIDDEN)
                except kit.Fail as err:
                    raise kit.Fail("{} with a {} fault: {}".format(label, how, err))
        expect(b.noise == "", "something reached standard output or error:", b.noise[:200])


def whole_answers(port, data, limit=3.0):
    """Sends `data`, then reads until the server closes the connection: (the bytes, whether it closed in time)."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=limit)
    deadline, got = time.monotonic() + limit, b""
    try:
        sock.sendall(data)
        while time.monotonic() < deadline:
            sock.settimeout(max(0.01, deadline - time.monotonic()))
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            except ConnectionResetError:
                return got, True
            if not chunk:
                return got, True
            got += chunk
        return got, False
    finally:
        sock.close()


@test("connection: one connection is one request")
def _():
    with board() as b:
        one = kk.build_request("GET", "/api/links", b.good("loop"))
        got, closed = whole_answers(b.port, one + one)
        expect(closed, "the connection stayed open after the first answer")
        expect(got.count(b"HTTP/1.") == 1, "the connection gave", got.count(b"HTTP/1."), "answers, not one:", got[:300])
        time.sleep(0.1)
        expect(b.engine.count("offered") == 1, "the engine was asked", b.engine.count("offered"), "times for two requests in one send")


def was_dropped(sock):
    """Has the other end dropped this connection? One that still waits for its answer has nothing to read."""
    sock.setblocking(False)
    try:
        sock.recv(1)
    except BlockingIOError:
        return False
    except OSError:
        pass
    return True


@test("connection: 100 that come at once, before the server takes the first, all get in")
def _():
    with board() as b:
        idle = server.make_server(b.engine, b.config, b.log_obj, 0)  # listens, and never takes anyone in
        callers = []
        try:
            for number in range(100):
                sock = socket.socket()
                callers.append(sock)
                sock.settimeout(2.0)
                try:
                    sock.connect(("127.0.0.1", idle.port))
                except OSError as err:
                    raise kit.Fail("caller {} was turned away: {!r}".format(number + 1, err))
            time.sleep(0.1)
            dropped = [number + 1 for number, sock in enumerate(callers) if was_dropped(sock)]
            expect(dropped == [], "let in and then dropped:", dropped)
        finally:
            for sock in callers:
                sock.close()
            idle.server_close()


@test("body: what a body has beyond its length is not read")
def _():
    with board() as b:
        body = kk.json_bytes(PIN)
        extra = kk.build_request("GET", "/api/links", b.good("loop"))
        got, closed = whole_answers(b.port, kk.build_request("POST", "/api/pin", b.good("loop", post=True, body=body), body) + extra)
        head, _sep, answer = got.partition(b"\r\n\r\n")
        expect(head.startswith(b"HTTP/1.") and b" 200 " in head.split(b"\r\n")[0], "the first answer is not a 200:", head[:100])
        expect(json.loads(answer.decode("utf-8")) == {"ok": True}, "the answer:", answer[:100])
        expect(closed and got.count(b"HTTP/1.") == 1, "more than one answer, or the connection stayed open:", got[:300])
        time.sleep(0.1)
        expect(b.engine.named("drop") == [("k7Qm2x", None)] and b.engine.count("offered") == 0,
               "the engine was called:", b.engine.calls)


@test("gone: a page that goes away in the middle of an answer leaves no output and no error line")
def _():
    with board(page=kk.PAGE_TEXT + "x" * 700000) as b:
        for path in ("/", "/api/links", "/"):
            for _ in range(15):
                sock = socket.create_connection(("127.0.0.1", b.port))
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                sock.sendall(kk.build_request("GET", path, b.good("loop")))
                sock.close()
        time.sleep(0.3)
        expect(b.get("/api/links").status == 200, "the server stopped answering")
        expect(b.noise == "", "something reached standard output or error:", b.noise[:300])
        expect([line for line in b.log_lines() if line[0] == "error"] == [], "an error line:", b.log_lines())


@test("body: a body shorter than it says, or a request that never ends, ends the connection with no call and no output")
def _():
    def silent_until_closed(sock, limit):
        """True if the server closes the connection within `limit` seconds without sending a byte."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            sock.settimeout(max(0.01, end - time.monotonic()))
            try:
                chunk = sock.recv(100)
            except socket.timeout:
                continue
            except ConnectionResetError:
                return True
            return not chunk
        return False
    with board(READ_LIMIT=0.5) as b:
        body = kk.json_bytes(PIN)
        head = b.good("loop", post=True, body=body)
        short = kk.build_request("POST", "/api/pin", with_header(head, "Content-Length", str(len(body) + 40)), body)
        sock = socket.create_connection(("127.0.0.1", b.port))
        sock.sendall(short)
        expect(silent_until_closed(sock, 3.0), "a short body: the connection was not ended within READ_LIMIT + 2.5 s (or an answer came)")
        sock.close()
        sock = socket.create_connection(("127.0.0.1", b.port))
        sock.sendall(short)
        sock.shutdown(socket.SHUT_WR)
        expect(silent_until_closed(sock, 3.0), "a short body that cannot grow: the connection was not ended")
        sock.close()
        sock = socket.create_connection(("127.0.0.1", b.port))
        sock.sendall(b"GET / HTTP/1.1\r\nHost: ")
        expect(silent_until_closed(sock, 3.0), "headers that never end: the connection was not ended")
        sock.close()
        sock = socket.create_connection(("127.0.0.1", b.port))
        started, ended = time.monotonic(), None
        for byte in b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Slow: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa":
            try:
                sock.sendall(bytes([byte]))
            except OSError:
                ended = time.monotonic()
                break
            time.sleep(0.1)
            if time.monotonic() - started > 4.0:
                break
        if ended is None:
            sock.settimeout(1.0)
            try:
                ended = time.monotonic() if sock.recv(100) in (b"",) else None
            except OSError:
                ended = time.monotonic()
        sock.close()
        expect(ended is not None and ended - started < 3.5, "a request that comes in a byte at a time was not ended after READ_LIMIT (it took",
               None if ended is None else round(ended - started, 2), "s)")
        expect(b.engine.calls == [], "the engine was called:", b.engine.calls)
        expect(b.noise == "", "something reached standard output or error:", b.noise[:200])
        time.sleep(0.2)
        expect([line for line in b.log_lines() if line[0] == "error"] == [], "an incomplete request left an error line:", b.log_lines())
        expect(b.get("/api/links").status == 200, "the server stopped answering")


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("server")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
