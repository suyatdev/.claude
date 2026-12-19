#!/usr/bin/env python3
"""Tests for hooks/dashboard/server.py: the page, the security headers, every error row of Contract 4's check
order, the CLI and port-in-use cases, idle stop, and the refusal-count lifecycle.
Run: /usr/bin/python3 -I hooks/dashboard/server.test.py        (and again with Homebrew python3)

Shared kit (temp trees, the subprocess server, HTTP helpers): server_testkit.py. Sibling suites:
server_writes.test.py (what is written and where) and hook_state.test.py (the state matrix).
SERVER_UNDER_TEST=<path to a server.py> loads a different server (to falsify the suite against a stub); a run
against an override never writes a test marker. A missing server.py turns every test red.
"""

import contextlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

_KIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server_testkit.py")
_spec = importlib.util.spec_from_file_location("server_testkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
sys.modules["server_testkit"] = kit
_spec.loader.exec_module(kit)
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})


# ------------------------------------------------------------------ page, token, nonce, headers

@test("page: GET / answers 200 text/html with the token and one nonce in every placeholder")
def _():
    s = shared()
    r = s.get("/")
    expect(r.status == 200, "status", r.status)
    expect(r.headers.get("content-type") == "text/html; charset=utf-8", r.headers.get("content-type"))
    html = r.text
    expect("__HOOKS_TOKEN__" not in html and "__CSP_NONCE__" not in html, "a placeholder was left in the page")
    tokens = re.findall(r'(?:name="hooks-token" content|data-token-copy)="([^"]+)"', html)
    expect(len(tokens) == 2 and tokens[0] == tokens[1] and tokens[0] == s.token, "both token spots must carry one token", tokens)
    nonces = re.findall(r'<(?:script|style) nonce="([^"]+)"', html)
    expect(len(nonces) == 2 and nonces[0] == nonces[1], "script and style must carry the same nonce", nonces)
    check_headers(r, "live", nonces[0])


@test("page: token is one per server start, urlsafe and long; nonce is fresh on every request")
def _():
    s = shared()
    nonces = []
    for _i in range(5):
        r = s.get("/")
        nonce = re.search(r'<script nonce="([^"]+)"', r.text).group(1)
        expect(re.fullmatch(r"[A-Za-z0-9_-]{16,}", nonce), "nonce shape", nonce)
        expect(PAGE_CSP.format(n=nonce) == r.headers.get("content-security-policy"), "CSP does not carry this request's nonce")
        expect(re.search(r'name="hooks-token" content="([^"]+)"', r.text).group(1) == s.token, "token changed between requests")
        nonces.append(nonce)
    expect(len(set(nonces)) == 5, "nonces repeat across requests", nonces)
    expect(re.fullmatch(r"[A-Za-z0-9_-]{32,}", s.token), "token must be a long urlsafe string:", s.token)


@test("page: a second server start has a different token, and the first one's token is refused there")
def _():
    with env() as a, env() as b:
        expect(a.token and b.token and a.token != b.token, "tokens must differ per start")
        expect_err(b.post("/api/switch", {"id": "git-guard", "action": "on"}, {"X-Hooks-Token": a.token}), 403, "forbidden")


@test("page: index.html is read fresh on every request")
def _():
    with env() as s:
        s.tree.put("hooks/dashboard/index.html", PAGE_HTML.replace("var x=1;", "var changed_marker=2;"))
        expect("changed_marker" in s.get("/").text, "page was cached")


@test("page: a missing index.html is 500 read_failed for GET / only")
def _():
    with env() as s:
        os.remove(s.tree.p("hooks/dashboard/index.html"))
        expect_err(s.get("/"), 500, "read_failed")
        expect(s.get("/api/hooks").status == 200, "the API must still answer")


@test("security: the session token never appears in an API body, a switch reply or an error")
def _():
    with env() as s:
        replies = [s.get("/api/hooks"), s.switch("doc-guard", "off"), s.post("/api/switch-all", {"action": "off"}),
                   s.post("/api/switch", {"id": "nope", "action": "on"}), s.get("/nope"),
                   s.post("/api/switch", {"id": "git-guard", "action": "on"}, {"X-Hooks-Token": "wrong"})]
        for r in replies:
            expect(s.token and s.token not in r.text, "token leaked in a", r.status, "reply")


@test("headers: every successful reply carries the four security headers and the API CSP; API is JSON")
def _():
    with env() as s:
        for r in (s.get("/api/hooks"), s.switch("git-guard", "off"), s.post("/api/switch-all", {"action": "off"})):
            expect(r.status == 200, r.status, r.body[:100])
            check_headers(r)
            expect(r.headers.get("content-type") == JSON_TYPE, r.headers.get("content-type"))


# ------------------------------------------------------------------ 403 / 404 / 405 / 415 / 413 rows

@test("403: a wrong Host is refused on every method and path, with the JSON error body")
def _():
    s = shared()
    p = s.port
    hosts = ["localhost:{}".format(p), "127.0.0.1", "127.0.0.1:{}".format(other_port(p)), "127.0.0.1:0{}".format(p),
             "evil.example", "127.0.0.1.evil.example:{}".format(p), "[::1]:{}".format(p),
             "127.0.0.1:{}.evil.example".format(p), "0.0.0.0:{}".format(p), ""]
    with no_writes(s):
        for host in hosts:
            for method, path in (("GET", "/"), ("GET", "/api/hooks"), ("POST", "/api/switch"), ("POST", "/api/switch-all"),
                                 ("PUT", "/api/switch"), ("GET", "/nope")):
                body = {"id": "git-guard", "action": "on"} if method == "POST" else None
                r = s.req(method, path, body, {"Host": host})
                expect_err(r, 403, "forbidden")
    with no_writes(s):
        expect_err(raw_exchange(p, b"GET /api/hooks HTTP/1.0\r\n\r\n"), 403, "forbidden")


@test("403: POST needs the exact Origin; every other Origin is refused and nothing is written")
def _():
    s = shared()
    p = s.port
    origins = ["http://localhost:{}".format(p), "http://127.0.0.1:{}/".format(p), "https://127.0.0.1:{}".format(p),
               "http://127.0.0.1", "null", "http://127.0.0.1:{}".format(other_port(p)), "http://evil.example",
               "http://127.0.0.1:{}.evil.example".format(p), "HTTP://127.0.0.1:{}".format(p), "", None]
    with no_writes(s):
        for origin in origins:
            for path, body in (("/api/switch", {"id": "git-guard", "action": "off"}), ("/api/switch-all", {"action": "off"})):
                expect_err(s.post(path, body, {"Origin": origin}), 403, "forbidden")


@test("403: POST needs the session token; missing, empty, wrong, truncated, extended, case-swapped and reversed are refused")
def _():
    s = shared()
    tokens = [None, "", "x" * len(s.token), s.token[:-1], s.token + "x", s.token.swapcase(), s.token[::-1]]
    with no_writes(s):
        for token in tokens:
            for path, body in (("/api/switch", {"id": "git-guard", "action": "off"}), ("/api/switch-all", {"action": "off"})):
                expect_err(s.post(path, body, {"X-Hooks-Token": token}), 403, "forbidden")


@test("403: a GET needs neither Origin nor token, and a foreign Origin on a GET is not an error")
def _():
    s = shared()
    for path in ("/", "/api/hooks"):
        r = s.get(path, {"Origin": "http://evil.example"})
        expect(r.status == 200, path, r.status)
        check_headers(r, "live", re.search(r'nonce="([^"]+)"', r.text).group(1) if path == "/" else None)


@test("order: Host, then Origin/token, beat every later error (404, 405, 415, 413, bad body)")
def _():
    s = shared()
    bad = {"X-Hooks-Token": "wrong"}
    with no_writes(s):
        expect_err(s.post("/nope", {"a": 1}, bad), 403, "forbidden")                       # token before route
        expect_err(s.req("PUT", "/api/hooks", None, {"Host": "evil.example"}), 403, "forbidden")
        expect_err(s.post("/api/hooks", {"a": 1}, bad), 403, "forbidden")                  # token before method
        expect_err(s.post("/api/switch", b"x" * 2000, dict(bad, **{"Content-Type": "text/plain"})), 403, "forbidden")
        expect_err(s.post("/api/switch", b"\xff", {"Origin": "http://evil.example", "Content-Type": "text/plain"}), 403, "forbidden")
        expect_err(s.get("/nope", {"Host": "evil.example"}), 403, "forbidden")             # host before route


@test("404: an unknown path is not_found for GET and for an authorised POST, even with a bad type or size")
def _():
    s = shared()
    paths = ["/nope", "/api", "/api/", "/api/hooks/", "/api/switch/", "/index.html", "/api/hooks/x", "/../etc/passwd", "/api/Switch"]
    with no_writes(s):
        for path in paths:
            expect_err(s.get(path), 404, "not_found")
            expect_err(s.post(path, {"id": "git-guard", "action": "on"}), 404, "not_found")
            expect_err(s.post(path, b"x" * 2000, {"Content-Type": "text/plain"}), 404, "not_found")
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
            expect_err(s.req(method, "/nope"), 404, "not_found")


@test("405: a known path with the wrong method is method_not_allowed, never the stdlib 501")
def _():
    s = shared()
    with no_writes(s):
        for path, methods in (("/", ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD")),
                              ("/api/hooks", ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD")),
                              ("/api/switch", ("GET", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD")),
                              ("/api/switch-all", ("GET", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"))):
            for method in methods:
                r = s.req(method, path, {"action": "on"} if method == "POST" else None)
                expect_err(r, 405, "method_not_allowed")


@test("415: a Content-Type that is not application/json is bad_content_type on both POST routes")
def _():
    s = shared()
    bad = ["text/plain", "application/x-www-form-urlencoded", "application/jsonx", "application/json5",
           "multipart/form-data; boundary=x", "", None]
    with no_writes(s):
        for ctype in bad:
            for path, body in (("/api/switch", {"id": "git-guard", "action": "on"}), ("/api/switch-all", {"action": "on"})):
                expect_err(s.post(path, body, {"Content-Type": ctype}), 415, "bad_content_type")


@test("415: application/json is accepted with any case, a parameter, or a space before the semicolon")
def _():
    with env() as s:
        for ctype in ("application/json", "Application/JSON", "application/json; charset=utf-8", "APPLICATION/JSON;charset=UTF-8",
                      "application/json ; charset=utf-8"):
            r = s.post("/api/switch", {"id": "git-guard", "action": "on"}, {"Content-Type": ctype})
            expect(r.status == 200, ctype, "->", r.status, r.body[:100])


@test("413: a missing, non-numeric, signed or oversized Content-Length, or any Transfer-Encoding, is too_large")
def _():
    s = shared()
    good = b'{"id":"git-guard","action":"on"}'
    with no_writes(s):
        cases = [(["Content-Length: abc"], good), (["Content-Length: -1"], good), (["Content-Length: +5"], good),
                 (["Content-Length: "], good), (["Content-Length: 5, 5"], good), (["Content-Length: 1025"], b"x" * 1025),
                 (["Transfer-Encoding: chunked"], b"0\r\n\r\n"),
                 (["Content-Length: 5", "Transfer-Encoding: chunked"], b"0\r\n\r\n"), ([], b"")]
        for lines, body in cases:
            expect_err(s.raw_post("/api/switch", lines, body), 413, "too_large")
        expect_err(s.post("/api/switch", b"x" * 1025), 413, "too_large")
        expect_err(s.post("/api/switch-all", b" " * 5000), 413, "too_large")


@test("413: exactly 1024 bytes is still read; a zero-length body is bad_request, not too_large")
def _():
    with env() as s:
        body = b'{"id":"git-guard","action":"on"}'
        r = s.post("/api/switch", body + b" " * (1024 - len(body)))
        expect(r.status == 200, "1024 bytes gave", r.status, r.body[:100])
        expect_err(s.post("/api/switch", b""), 400, "bad_request")


# ------------------------------------------------------------------ 500 read_failed and the order around it

def _break(tree, rel, how):
    """Break a file in place; returns the function that restores it."""
    path = tree.p(rel)
    with open(path, "rb") as handle:
        original, mode = handle.read(), tree.mode(path)

    def restore():
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.chmod(path, 0o600)
            os.remove(path)
        with open(path, "wb") as handle:
            handle.write(original)
        os.chmod(path, mode)

    os.remove(path)
    if how == "garbage":
        with open(path, "w") as handle:
            handle.write("{ not json")
    elif how == "dir":
        os.mkdir(path)
    elif how == "empty-object":
        with open(path, "w") as handle:
            handle.write("{}")
    elif how == "unreadable":
        with open(path, "wb") as handle:
            handle.write(original)
        os.chmod(path, 0)
    return restore


@test("500: an unreadable settings.json, catalog or rules file is read_failed on GET /api/hooks and on both POSTs")
def _():
    if os.geteuid() == 0:
        raise Skip("running as root: chmod 000 does not stop a read")
    with env() as s:
        for rel, hows in (("settings.json", ("missing", "garbage", "dir", "unreadable")),
                          ("hooks/catalog.json", ("missing", "garbage", "empty-object", "dir")),
                          ("hooks/switch-rules.conf", ("missing", "dir", "unreadable"))):
            for how in hows:
                restore = _break(s.tree, rel, how)
                try:
                    with no_writes(s):
                        expect_err(s.get("/api/hooks"), 500, "read_failed")
                        expect_err(s.switch("git-guard", "on"), 500, "read_failed")
                        expect_err(s.post("/api/switch-all", {"action": "off"}), 500, "read_failed")
                        expect(s.get("/").status == 200, "GET / reads only the page")
                finally:
                    restore()
                expect(s.get("/api/hooks").status == 200, rel, how, "was not recovered after restoring the file")


@test("order: 404/405/415/413 come before read_failed; read_failed comes before bad_request and not_switchable")
def _():
    with env() as s:
        restore = _break(s.tree, "settings.json", "garbage")
        try:
            with no_writes(s):
                expect_err(s.post("/nope", {"a": 1}), 404, "not_found")
                expect_err(s.get("/api/switch"), 405, "method_not_allowed")
                expect_err(s.post("/api/switch", {"id": "git-guard", "action": "on"}, {"Content-Type": "text/plain"}), 415, "bad_content_type")
                expect_err(s.post("/api/switch", b"x" * 2000), 413, "too_large")
                expect_err(s.post("/api/switch", {"id": "git-guard", "action": "on"}, {"X-Hooks-Token": "no"}), 403, "forbidden")
                expect_err(s.post("/api/switch", b"not json"), 500, "read_failed")
                expect_err(s.post("/api/switch", {"id": "nope", "action": "on"}), 500, "read_failed")
                expect_err(s.post("/api/switch", {"id": "create-worktree", "action": "off"}), 500, "read_failed")
        finally:
            restore()


@test("order: 415 before 413; 413 before bad_request; bad_request before not_switchable, keep_not_allowed, all_off_active")
def _():
    with env() as s:
        s.tree.put_note("all", "until {}\n".format(now_i() + 3600))
        with no_writes(s):
            expect_err(s.post("/api/switch", b"x" * 2000, {"Content-Type": "text/plain"}), 415, "bad_content_type")
            expect_err(s.post("/api/switch", b"x" * 2000), 413, "too_large")
            expect_err(s.post("/api/switch", {"id": "create-worktree", "action": "toggle"}), 400, "bad_request")
            expect_err(s.post("/api/switch", {"id": "nope", "action": "on"}), 400, "bad_request")
            expect_err(s.post("/api/switch", {"id": "git-guard", "action": "keep", "x": 1}), 400, "bad_request")
            expect_err(s.switch("create-worktree", "off"), 409, "not_switchable")       # not_switchable before all_off_active
            expect_err(s.switch("merge-guard", "keep"), 409, "not_switchable")          # 8 before 9: can_switch is false
            expect_err(s.switch("git-guard", "keep"), 409, "keep_not_allowed")          # 9 before 10
            expect_err(s.switch("doc-guard", "keep"), 409, "all_off_active")
            expect_err(s.switch("git-guard", "on"), 409, "all_off_active")


# ------------------------------------------------------------------ 400 bad_request

SWITCH_BODIES = [
    b"", b"nope", b"\xff\xfe", b"[]", b'"x"', b"null", b"7", b"true", b"{}",
    b'{"id":"git-guard"}', b'{"action":"on"}', b'{"id":"git-guard","action":"on","extra":1}',
    b'{"id":"git-guard","id":"doc-guard","action":"on"}', b'{"id":"git-guard","action":"on","action":"off"}',
    b'{"id":5,"action":"on"}', b'{"id":["git-guard"],"action":"on"}', b'{"id":"git-guard","action":null}',
    b'{"id":"git-guard","action":true}', b'{"id":null,"action":"on"}',
    b'{"id":"git-guard","action":"toggle"}', b'{"id":"git-guard","action":"ON"}', b'{"id":"git-guard","action":""}',
    b'{"id":"git-guard","action":"off "}', b'{"id":"nope","action":"on"}', b'{"id":"../../settings","action":"on"}',
    b'{"id":"","action":"on"}', b'{"id":"all","action":"off"}', b'{"id":"git-guard ","action":"on"}',
    b'{"id":"GIT-GUARD","action":"on"}', b'{"id":"git-guard\\n","action":"on"}', b'{"id":"git-guard\\u0000","action":"on"}',
    b'{"id":"state/switches/git-guard","action":"on"}', b'{"id":"\\ud800","action":"on"}']
ALL_BODIES = [
    b"", b"nope", b"\xff\xfe", b"[]", b'"x"', b"null", b"{}", b'{"action":null}', b'{"action":5}', b'{"action":["on"]}',
    b'{"action":"keep"}', b'{"action":"toggle"}', b'{"action":"OFF"}', b'{"action":""}', b'{"action":"on","extra":1}',
    b'{"action":"on","action":"off"}', b'{"id":"git-guard","action":"off"}', b'{"id":"git-guard"}']


@test("400: /api/switch refuses every malformed body, bad field or unknown id and writes nothing")
def _():
    s = shared()
    with no_writes(s):
        for body in SWITCH_BODIES:
            r = s.post("/api/switch", body)
            expect(r.status == 400, repr(body), "->", r.status, r.body[:120])
            expect_err(r, 400, "bad_request")


@test("400: /api/switch-all refuses every malformed body, bad field or unknown action and writes nothing")
def _():
    s = shared()
    with no_writes(s):
        for body in ALL_BODIES:
            r = s.post("/api/switch-all", body)
            expect(r.status == 400, repr(body), "->", r.status, r.body[:120])
            expect_err(r, 400, "bad_request")


# ------------------------------------------------------------------ 409

@test("409 not_switchable: always-on, outside, not-connected kinds are refused for off, keep and on")
def _():
    s = shared()
    with no_writes(s):
        for hook_id in ("create-worktree", "verify-hook-wiring", "gamma-app", "delta-idle"):
            for action in ("on", "off", "keep"):
                expect_err(s.switch(hook_id, action), 409, "not_switchable")


@test("409 not_switchable: off/keep on a switchable hook with can_switch false (unrouted, unregistered, no rule)")
def _():
    s = shared()
    with no_writes(s):
        for hook_id in ("merge-guard", "scan-secrets", "no-rule-guard"):
            for action in ("off", "keep"):
                expect_err(s.switch(hook_id, action), 409, "not_switchable")


@test("409 keep_not_allowed: keep on a timer hook is refused and no file is written")
def _():
    s = shared()
    with no_writes(s):
        for hook_id in ("git-guard", "worktree-guard"):
            expect_err(s.switch(hook_id, "keep"), 409, "keep_not_allowed")


@test("409 all_off_active: while the all-off note is valid, /api/switch refuses on, off and keep and writes nothing")
def _():
    with env() as s:
        until = now_i() + 3600
        s.tree.put_note("all", "until {}\n".format(until))
        with no_writes(s):
            for hook_id in ("doc-guard", "phase-guard", "live-handoff"):
                for action in ("on", "off", "keep"):
                    expect_err(s.switch(hook_id, action), 409, "all_off_active")
            for action in ("on", "off"):
                expect_err(s.switch("git-guard", action), 409, "all_off_active")


@test("409 all_off_active: an expired, over-long or 'keep' all-note does not block a switch")
def _():
    with env() as s:
        for text in ("until {}\n".format(now_i() - 10), "until {}\n".format(now_i() + 99999), "keep\n", "until soon\n"):
            s.tree.put_note("all", text)
            r = s.switch("doc-guard", "off")
            expect(r.status == 200, repr(text), "->", r.status, r.body[:120])
            expect(s.state()["all_off_until"] is None, "all_off_until must be null for", repr(text))


@test("409 all_off_active: switch-all is never blocked by it, and switch-all on lifts it")
def _():
    with env() as s:
        s.tree.put_note("all", "until {}\n".format(now_i() + 3600))
        expect(s.post("/api/switch-all", {"action": "off"}).status == 200, "switch-all off while all-off")
        r = s.post("/api/switch-all", {"action": "on"})
        expect(r.status == 200 and r.json()["all_off_until"] is None, r.status, r.body[:120])
        expect(s.switch("doc-guard", "off").status == 200, "a switch must work again after everything is back on")


# ------------------------------------------------------------------ live / test, symlinked home, cwd

@test("live: a tree at ~/.claude/hooks is live (X-Hook-Dashboard live, live true); the flag is in the body")
def _():
    s = shared()
    expect(s.state()["live"] is True, "live must be true")
    check_headers(s.get("/api/hooks"), "live")


@test("live: a tree anywhere else is a test copy (header test, live false) and its switches act on its own folder")
def _():
    with env(live=False) as s:
        expect(s.state()["live"] is False, "live must be false")
        check_headers(s.get("/api/hooks"), "test")
        check_headers(s.get("/nope"), "test")
        expect(s.switch("git-guard", "off").status == 200, "off in a test copy")
        expect(s.tree.note("git-guard") is not None, "the copy's own folder")
        expect(not os.path.exists(os.path.join(s.tree.home, ".claude", "hooks", "state")), "wrote into ~/.claude")


@test("live: ~/.claude being a symlink to the real tree still counts as live (realpath compare)")
def _():
    base = os.path.realpath(tempfile.mkdtemp(prefix="hkd-"))
    try:
        tree = Tree(base, False)
        tree.build()
        link_home = os.path.join(base, "linkhome")
        os.makedirs(link_home)
        os.symlink(tree.root, os.path.join(link_home, ".claude"))
        tree.home = link_home
        srv = Server(tree)
        try:
            srv.start()
            expect(srv.state()["live"] is True and srv.get("/").headers["x-hook-dashboard"] == "live", "not live")
        finally:
            srv.stop()
    finally:
        rmtree_force(base)


@test("paths: the server reads its own tree, never the current directory (a decoy sits in the cwd)")
def _():
    s = shared()
    hooks = s.hooks()
    expect(list(hooks) == IDS, "hook ids", list(hooks))
    expect(s.tree.decoy != s.tree.root, "decoy must differ")


# ------------------------------------------------------------------ CLI

@test("cli: a bad --port or flag prints usage on stderr and exits 2, starting nothing")
def _():
    with env(start=False) as s:
        for args in (["--port", "abc"], ["--port", "0"], ["--port", "65536"], ["--port", "-1"], ["--port", ""],
                     ["--port", "1.5"], ["--port", "8423x"], ["--port"], ["--bogus"], ["stray"]):
            rc, out, err = run_cli(s.tree, ["--no-open"] + args, timeout=5)
            expect(rc == 2, args, "exit", rc)
            expect("usage" in err.lower(), args, "stderr has no usage line:", err[:120])
            expect("Hook dashboard:" not in out, args, "claimed to start")


@test("cli: it prints 'Hook dashboard: http://127.0.0.1:<port>/' on start, and --no-open does not open a browser")
def _():
    with env() as s:
        deadline = time.time() + 5
        while time.time() < deadline and "Hook dashboard:" not in slurp(s.proc.outp):
            time.sleep(0.1)
        expect("Hook dashboard: http://127.0.0.1:{}/".format(s.port) in slurp(s.proc.outp), slurp(s.proc.outp))
        expect(s.get("/").status == 200, "not serving")


def _browser_probe(tree):
    """A BROWSER command that records its argument, so webbrowser.open can be seen from outside."""
    script, record = os.path.join(tree.base, "browser.sh"), os.path.join(tree.base, "browser.txt")
    with open(script, "w") as handle:
        handle.write('#!/bin/sh\necho "$1" >> "{}"\n'.format(record))
    os.chmod(script, 0o755)
    return {"BROWSER": script}, record


def _opened(record, wait):
    deadline = time.time() + wait
    while time.time() < deadline:
        if os.path.exists(record):
            return slurp(record).strip()
        time.sleep(0.1)
    return None


@test("cli: without --no-open the page is opened with webbrowser.open (BROWSER is recorded); with it, never")
def _():
    with env(start=False) as s:
        browser, record = _browser_probe(s.tree)
        port = free_port()
        proc = spawn(s.tree, ["--port", str(port)], extra_env=browser)
        try:
            opened = _opened(record, 8)
            expect(opened == "http://127.0.0.1:{}/".format(port), "opened:", opened, slurp(proc.errp)[-200:])
        finally:
            kill_group(proc)
    with env(start=False) as s:
        browser, record = _browser_probe(s.tree)
        s.extra_env = browser
        s.start()
        expect(s.get("/").status == 200, "serving")
        expect(_opened(record, 1.5) is None, "--no-open opened a browser")


@test("port in use: a dashboard of the same kind (live vs live) is reused: URL printed, exit 0, browser opened unless --no-open")
def _():
    with env() as first, env(start=False) as second:
        browser, record = _browser_probe(second.tree)
        rc, out, err = run_cli(second.tree, ["--port", str(first.port)], extra_env=browser)
        expect(rc == 0 and "Hook dashboard: http://127.0.0.1:{}/".format(first.port) in out, rc, out, err[-200:])
        expect(_opened(record, 5) == "http://127.0.0.1:{}/".format(first.port), "the existing page was not opened")
        os.remove(record)
        rc, out, err = run_cli(second.tree, ["--no-open", "--port", str(first.port)], extra_env=browser)
        expect(rc == 0 and "http://127.0.0.1:{}/".format(first.port) in out, rc, out, err[-200:])
        expect(_opened(record, 1.5) is None, "--no-open still opened a browser")
        expect(first.get("/api/hooks").status == 200, "the first server must be undisturbed")


@test("port in use: a dashboard of the other kind (live vs test copy, both ways) is exit 1 naming the holder and --port")
def _():
    with env() as live, env(live=False, start=False) as copy:
        rc, out, err = run_cli(copy.tree, ["--no-open", "--port", str(live.port)])
        expect(rc == 1 and "live" in err and "--port" in err and "Hook dashboard:" not in out, rc, out, err)
    with env(live=False) as copy, env(start=False) as live:
        rc, out, err = run_cli(live.tree, ["--no-open", "--port", str(copy.port)])
        expect(rc == 1 and "test" in err and "--port" in err and "Hook dashboard:" not in out, rc, out, err)


@test("port in use: another HTTP program, one with a foreign header, and a dead socket are exit 1 naming --port")
def _():
    with env(start=False) as s:
        with Listener(header=None) as other:
            rc, out, err = run_cli(s.tree, ["--no-open", "--port", str(other.port)])
            expect(rc == 1 and "--port" in err and re.search(r"not the hook dashboard", err, re.I), rc, err)
            expect(other.hosts and other.hosts[0] == "127.0.0.1:{}".format(other.port), "probe Host header:", other.hosts)
        with Listener(header="bogus-value") as other:
            rc, out, err = run_cli(s.tree, ["--no-open", "--port", str(other.port)])
            expect(rc == 1 and "--port" in err and "bogus-value" in err, rc, err)
        with Listener(http_ok=False) as dead:
            rc, out, err = run_cli(s.tree, ["--no-open", "--port", str(dead.port)])
            expect(rc == 1 and "--port" in err and re.search(r"not the hook dashboard", err, re.I), rc, err)
            expect("Hook dashboard:" not in out, "it must not claim to run")


# ------------------------------------------------------------------ in-process: make_server, idle stop

@contextlib.contextmanager
def inprocess(tree):
    """Load the tree's server.py inside this process with HOME pointed at the fake home; undo everything after."""
    saved_path, saved_home, before = list(sys.path), os.environ.get("HOME"), set(sys.modules)
    sys.path[:0] = [tree.dash, os.path.join(tree.hooks, "lib")]
    os.environ["HOME"] = tree.home
    try:
        spec = importlib.util.spec_from_file_location("server_under_test_inproc", os.path.join(tree.dash, "server.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path[:] = saved_path
        if saved_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = saved_home
        for name in set(sys.modules) - before:
            sys.modules.pop(name, None)


def _close(srv):
    getattr(srv, "server_close", lambda: None)()


def _page(port):
    return http_call(port, "GET", "/", {"Host": "127.0.0.1:{}".format(port)}, timeout=5)


@test("in-process: IDLE_SECONDS is 1800; make_server serves and shutdown() ends serve_forever")
def _():
    with env(start=False) as s, inprocess(s.tree) as mod:
        expect(mod.IDLE_SECONDS == 1800, "IDLE_SECONDS", getattr(mod, "IDLE_SECONDS", None))
        port = free_port()
        srv = mod.make_server(port, open_browser=False)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            expect(_page(port).status == 200, "not serving")
        finally:
            srv.shutdown()
            th.join(5)
            _close(srv)
        expect(not th.is_alive(), "shutdown() did not end serve_forever")


@test("in-process: with no request for idle_seconds the server stops by itself, not before")
def _():
    with env(start=False) as s, inprocess(s.tree) as mod:
        port = free_port()
        srv = mod.make_server(port, idle_seconds=1, open_browser=False)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        started = time.time()
        th.start()
        try:
            th.join(9)
            expect(not th.is_alive(), "still running 9s after a 1s idle limit")
            expect(time.time() - started >= 0.8, "stopped before the idle time")
        finally:
            if th.is_alive():
                srv.shutdown()
            _close(srv)


@test("in-process: every request resets the idle timer (requests every second keep a 2s server alive)")
def _():
    with env(start=False) as s, inprocess(s.tree) as mod:
        port = free_port()
        srv = mod.make_server(port, idle_seconds=2, open_browser=False)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            for _i in range(5):
                time.sleep(1.0)
                expect(_page(port).status == 200 and th.is_alive(), "stopped despite requests")
            th.join(9)
            expect(not th.is_alive(), "it never stopped once the requests ended")
        finally:
            if th.is_alive():
                srv.shutdown()
            _close(srv)


# ------------------------------------------------------------------ counts

def refusal_line(tool_id, script, age_seconds=3600, rest="blocked: SECRETTEXT-9f3", dated=True):
    text = "PreToolUse:Bash hook error: [/h/.claude/hooks/run-hook.sh /h/.claude/hooks/{}]: {}".format(script, rest)
    line = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": text}]}}
    if dated:
        line["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - age_seconds))
    return json.dumps(line)


def _projects(tree):
    folder = os.path.join(tree.projects, "-secret-project-name")
    os.makedirs(folder, exist_ok=True)
    lines = [refusal_line("t1", "git-guard.sh"), refusal_line("t2", "git-guard.sh"), refusal_line("t1", "git-guard.sh"),
             refusal_line("t3", "doc-guard.sh"), refusal_line("t4", "mystery-script.sh"),
             refusal_line("t5", "git-guard.sh", age_seconds=60 * 86400), refusal_line("t6", "git-guard.sh", dated=False),
             json.dumps({"type": "user", "timestamp": "2026-12-18T00:00:00.000Z", "message": {"content": "hello"}})]
    with open(os.path.join(folder, "sess-private.jsonl"), "w") as handle:
        handle.write("\n".join(lines) + "\n")
    return os.path.join(folder, "sess-private.jsonl")


def _wait_counts(srv, status="ready", wait=15):
    deadline = time.time() + wait
    while time.time() < deadline:
        counts = srv.state()["counts"]
        if counts["status"] == status:
            return counts
        time.sleep(0.1)
    raise Fail("counts never reached {}: {}".format(status, counts))


@test("counts: the background count becomes ready with deduped, dated, in-window numbers and nothing else")
def _():
    with env(prepare=_projects) as s:
        counts = _wait_counts(s)
        expect(counts == {"status": "ready", "days": 30, "total": 4, "by_id": {"git-guard": 2, "doc-guard": 1},
                          "undated": 1, "unattributed": 1}, counts)
        body = s.get("/api/hooks").text
        for leak in ("SECRETTEXT-9f3", "sess-private", "secret-project-name", "mystery-script"):
            expect(leak not in body, "log text or a file name leaked:", leak)


@test("counts: with no projects folder the count is ready with zeros")
def _():
    with env(prepare=lambda t: shutil.rmtree(t.projects)) as s:
        counts = _wait_counts(s)
        expect(counts == {"status": "ready", "days": 30, "total": 0, "by_id": {}, "undated": 0, "unattributed": 0}, counts)


@test("counts: counting runs once per server start; a refusal logged afterwards is not counted")
def _():
    holder = []
    with env(prepare=lambda t: holder.append(_projects(t))) as s:
        first = _wait_counts(s)
        expect(first["total"] == 4, "the first count must see the 4 refusals:", first)
        with open(holder[0], "a") as handle:
            handle.write(refusal_line("t9", "git-guard.sh") + "\n")
        time.sleep(0.5)
        expect(s.state()["counts"] == first, "the count changed after it was ready")


@test("counts: while counting, status is 'counting' with null totals and {} by_id; it then turns ready")
def _():
    def fifo(tree):
        _projects(tree)
        os.mkfifo(os.path.join(tree.projects, "-secret-project-name", "blocker.jsonl"))
    with env(prepare=fifo) as s:
        counts = s.state()["counts"]
        if counts["status"] != "counting":
            raise Skip("the counter did not block on a FIFO (it skips non-regular files); lifecycle shape not observable")
        expect(counts == {"status": "counting", "days": 30, "total": None, "by_id": {}, "undated": None, "unattributed": None}, counts)
        fifo_path = os.path.join(s.tree.projects, "-secret-project-name", "blocker.jsonl")
        deadline, fd = time.time() + 5, None
        while fd is None and time.time() < deadline:
            try:
                fd = os.open(fifo_path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                time.sleep(0.05)
        expect(fd is not None, "no reader opened the FIFO")
        os.close(fd)
        expect(_wait_counts(s)["total"] == 4, "counting did not finish after the FIFO closed")


@test("counts: 'failed' (a counter that raises) cannot be forced without touching the implementation")
def _():
    raise Skip("no way to make block_counts raise from outside; covered by reading hook_state/server only")

if __name__ == "__main__":
    _rc = kit.main("server")
    if _rc == 0 and kit.SERVER_PATH == kit.DEFAULT_SERVER:
        # A green run against the real server records the receipt; an override run never does.
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", os.path.abspath(__file__)],
                       cwd=kit.MARKER_ROOT, check=True)
    sys.exit(_rc)
