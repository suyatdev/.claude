"""Shared kit for the dashboard server suites: server.test.py, server_writes.test.py, hook_state.test.py.
Not a test itself (no tests are registered here, and nothing runs on import).

Spec: docs/features/hook-dashboard.md, "Contract 1 -- the switch" and "Contract 4 -- the server".

Every test builds a temp tree (`<tmp>/home/.claude/...` with HOME=<tmp>/home when live, a copy elsewhere when
not), copies in the launcher, hook_switches.py and the four modules under test, and runs the REAL server.py as
a subprocess on an OS-picked port (never 8423), talking to it with http.client. Servers are always killed in
finally blocks.

SERVER_UNDER_TEST=<path to a server.py> loads a different server (to falsify the suite against a stub); its
sibling modules (hook_state.py, block_counts.py, catalog.py) come from that file's folder. A run against an
override never writes a test marker. A missing server.py turns every test red, it does not stop the suite.

Must itself run on Python 3.9: no `match`, no `X | Y` types. Dependency-free, like its siblings.
"""

import contextlib
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

MARKER_SELF = os.path.abspath(__file__)
_HERE = os.path.dirname(MARKER_SELF)
MARKER_ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=_HERE,
                             capture_output=True, text=True, check=True).stdout.strip()
ROOT = MARKER_ROOT
DEFAULT_SERVER = os.path.join(_HERE, "server.py")
SERVER_PATH = os.path.abspath(os.getenv("SERVER_UNDER_TEST") or DEFAULT_SERVER)
MODULE_DIR = os.path.dirname(SERVER_PATH)
PY = "/usr/bin/python3"
FORBIDDEN_PORT = 8423
OFF_SECONDS = 28800
API_CSP = "default-src 'none'; frame-ancestors 'none'"
PAGE_CSP = ("default-src 'none'; script-src 'nonce-{n}'; style-src 'nonce-{n}'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
JSON_TYPE = "application/json; charset=utf-8"
PAGE_HTML = ('<!doctype html><html><head><meta charset="utf-8">\n'
             '<meta name="hooks-token" content="__HOOKS_TOKEN__">\n'
             '<style nonce="__CSP_NONCE__">body{margin:0}</style></head>\n'
             '<body data-token-copy="__HOOKS_TOKEN__"><script nonce="__CSP_NONCE__">var x=1;</script></body></html>\n')

passed = failed = skipped = 0
TESTS = []  # (name, fn)


class Fail(Exception):
    pass


class Skip(Exception):
    pass


def expect(cond, *detail):
    if not cond:
        raise Fail(" ".join(str(d) for d in detail) or "expectation failed")


def test(name):
    def deco(fn):
        TESTS.append((name, fn))
        return fn
    return deco


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok   -- {}".format(name))
    else:
        failed += 1
        print("FAIL -- {}\n    {}".format(name, detail))


def run_one(name, fn):
    global skipped
    try:
        fn()
    except Skip as exc:
        skipped += 1
        print("skip -- {} ({})".format(name, exc))
    except BaseException as exc:  # a crashing case is red, never a silent skip
        check(name, False, "{}: {}".format(type(exc).__name__, str(exc)[:600]))
    else:
        check(name, True)


# ------------------------------------------------------------------ fixture: a small catalog and settings

def now_i():
    return int(time.time())


# (id, script, kind, rule, events). Order is the catalog order.
FIXTURE_HOOKS = [
    ("git-guard", "git-guard.sh", "switchable", "timer", ["PreToolUse", "PostToolUse"]),
    ("doc-guard", "doc-guard.sh", "switchable", "keep", ["PreToolUse"]),
    ("worktree-guard", "worktree-guard.sh", "switchable", "timer", ["PreToolUse"]),
    ("merge-guard", "merge-guard.sh", "switchable", "timer", ["PreToolUse", "PostToolUse"]),
    ("phase-guard", "phase-guard.sh", "switchable", "keep", ["PreToolUse"]),
    ("judge-guard", "judge-guard.sh", "switchable", "keep", ["PreToolUse"]),
    ("no-rule-guard", "no-rule-guard.sh", "switchable", None, ["PreToolUse"]),
    ("live-handoff", "handoff/live-handoff.sh", "switchable", "keep", ["UserPromptSubmit"]),
    ("scan-secrets", "scan-secrets.sh", "switchable", "timer", ["PreToolUse"]),
    ("create-worktree", "create-worktree.sh", "always-on", None, ["WorktreeCreate"]),
    ("verify-hook-wiring", "verify-hook-wiring.sh", "always-on", None, ["SessionStart"]),
    ("gamma-app", "Installed by the Gamma app, outside this folder", "outside", None, []),
    ("delta-idle", "delta-idle.sh", "not-connected", None, []),
]
IDS = [h[0] for h in FIXTURE_HOOKS]
SWITCHABLE = [h[0] for h in FIXTURE_HOOKS if h[2] == "switchable"]


def make_catalog():
    hooks = []
    for hid, script, kind, _rule, events in FIXTURE_HOOKS:
        hooks.append({
            "id": hid, "script": script, "name": hid.replace("-", " ").title(),
            "category": "other" if kind in ("outside", "not-connected") else "safety", "kind": kind,
            "kind_reason": "" if kind == "switchable" else "It has no switch.", "events": events,
            "when": "When it runs.", "summary": "Does {}.".format(hid), "details": ["One paragraph."],
            "effect": "blocks", "bypass": "", "if_off": "Nothing is checked.",
            "examples": [{"title": "t", "you_or_claude": "You run it.", "hook": "It says no.", "result": "Stopped."}]})
    return {"categories": [{"id": "safety", "title": "Safety", "blurb": "Keeps things safe."},
                           {"id": "other", "title": "Other", "blurb": "Everything else."}], "hooks": hooks}


def make_rules():
    lines = ["# fixture rules", ""] + ["{} {}".format(h[0], h[3]) for h in FIXTURE_HOOKS if h[3]]
    return "\n".join(lines + ["ghost-hook timer", ""])


def routed(script, home="$HOME", pre="", post=""):
    return "{pre}{h}/.claude/hooks/run-hook.sh {h}/.claude/hooks/{s}{post}".format(pre=pre, h=home, s=script, post=post)


def direct(script, home="$HOME", pre=""):
    return "{}{}/.claude/hooks/{}".format(pre, home, script)


def cmd(command):
    return {"type": "command", "command": command}


def default_settings(env=None):
    """Seven routed PreToolUse hooks in mixed spellings, git-guard routed twice, merge-guard routed AND direct."""
    settings = {"hooks": {
        "PreToolUse": [{"matcher": "Bash", "hooks": [
            cmd(routed("git-guard.sh")), cmd(routed("doc-guard.sh", "${HOME}")),
            cmd(routed("worktree-guard.sh", "~")), cmd(routed("merge-guard.sh")),
            cmd(routed("phase-guard.sh", pre="bash ")), cmd(routed("judge-guard.sh", post=" --strict")),
            cmd(routed("no-rule-guard.sh"))]}],
        "PostToolUse": [{"hooks": [cmd(routed("git-guard.sh")), cmd(direct("merge-guard.sh"))]}],
        "UserPromptSubmit": [{"hooks": [cmd(routed("handoff/live-handoff.sh"))]}],
        "WorktreeCreate": [{"hooks": [cmd(direct("create-worktree.sh"))]}]}}
    if env is not None:
        settings["env"] = env
    return settings


# ------------------------------------------------------------------ the temp tree

def rmtree_force(path):
    for d, _dirs, files in os.walk(path):
        for name in [d] + [os.path.join(d, f) for f in files]:
            try:
                if not os.path.islink(name):
                    os.chmod(name, 0o700)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)


class Tree:
    def __init__(self, base, live):
        self.base, self.live = base, live
        self.home = os.path.join(base, "home")
        self.root = os.path.join(self.home, ".claude") if live else os.path.join(base, "copy")
        self.hooks = os.path.join(self.root, "hooks")
        self.dash = os.path.join(self.hooks, "dashboard")
        self.projects = os.path.join(self.home, ".claude", "projects")
        self.sw = os.path.join(self.hooks, "state", "switches")
        self.logfile = os.path.join(self.hooks, "state", "switches.log")
        self.logs = os.path.join(base, "logs")  # server stdout/stderr, kept out of the tree under test
        self.decoy = os.path.join(base, "decoy")  # the server's cwd: it must never read from there
        for d in (self.dash, os.path.join(self.hooks, "lib"), self.logs, self.decoy, self.projects,
                  os.path.join(self.home, ".claude", "hooks")):
            os.makedirs(d, exist_ok=True)

    def p(self, rel):
        return os.path.join(self.root, rel)

    def put(self, rel, text, mode=0o644):
        path = self.p(rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, mode)
        return path

    def build(self, settings=None, catalog=None, rules=None, page=PAGE_HTML):
        for rel in ("hooks/run-hook.sh", "hooks/lib/launcher-check.sh", "hooks/lib/hook_switches.py"):
            shutil.copy2(os.path.join(ROOT, rel), self.p(rel))
        skip_log = os.path.join(ROOT, "hooks", "lib", "skip_log.py")
        if os.path.isfile(skip_log):  # a SERVER_UNDER_TEST that never reads skips does not need it
            shutil.copy2(skip_log, self.p("hooks/lib/skip_log.py"))
        for name in ("server.py", "hook_state.py", "block_counts.py", "catalog.py"):
            src = os.path.join(MODULE_DIR, name)
            if not os.path.isfile(src) and name == "catalog.py":
                src = os.path.join(ROOT, "hooks", "dashboard", "catalog.py")
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(self.dash, name))
        for _hid, script, kind, _rule, _events in FIXTURE_HOOKS:
            if kind in ("switchable", "always-on", "not-connected"):
                self.put("hooks/" + script, "#!/bin/bash\nexit 0\n", 0o755)
        self.put("settings.json", json.dumps(settings if settings is not None else default_settings()))
        self.put("hooks/catalog.json", json.dumps(catalog if catalog is not None else make_catalog()))
        self.put("hooks/switch-rules.conf", rules if rules is not None else make_rules())
        self.put("hooks/dashboard/index.html", page)
        os.makedirs(os.path.join(self.decoy, "hooks"), exist_ok=True)
        for rel, text in (("settings.json", "{}"), ("hooks/catalog.json", "not json")):
            with open(os.path.join(self.decoy, rel), "w") as handle:
                handle.write(text)

    def write_settings(self, settings):
        self.put("settings.json", json.dumps(settings))

    def settings(self):
        with open(self.p("settings.json")) as handle:
            return json.load(handle)

    def put_note(self, name, text, mode=0o600):
        os.makedirs(self.sw, mode=0o700, exist_ok=True)
        path = os.path.join(self.sw, name)
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, mode)
        return path

    def note(self, name):
        try:
            with open(os.path.join(self.sw, name)) as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def notes(self):
        return sorted(os.listdir(self.sw)) if os.path.isdir(self.sw) else None

    def log_lines(self):
        try:
            with open(self.logfile) as handle:
                return handle.read().splitlines()
        except FileNotFoundError:
            return []

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def snapshot(self):
        """Every entry under the tree (and the projects folder when it lies outside): kind, mode, content hash."""
        out = {}
        for top in {self.root, self.projects}:
            for d, dirs, files in os.walk(top):
                dirs[:] = [x for x in dirs if x != "__pycache__"]
                for name in dirs + files:
                    path = os.path.join(d, name)
                    st = os.lstat(path)
                    key = os.path.relpath(path, self.base)
                    if stat.S_ISLNK(st.st_mode):
                        out[key] = ("link", os.readlink(path))
                    elif stat.S_ISDIR(st.st_mode):
                        out[key] = ("dir", stat.S_IMODE(st.st_mode))
                    elif stat.S_ISREG(st.st_mode):
                        try:
                            with open(path, "rb") as handle:
                                digest = hashlib.sha256(handle.read()).hexdigest()
                        except OSError:  # a file this test made unreadable on purpose
                            digest = "unreadable"
                        out[key] = ("file", stat.S_IMODE(st.st_mode), digest)
                    else:
                        out[key] = ("other",)
        return out


@contextlib.contextmanager
def no_writes(srv):
    before = srv.tree.snapshot()
    yield
    after = srv.tree.snapshot()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    expect(not changed, "the request wrote or changed:", changed[:6])


# ------------------------------------------------------------------ HTTP

class Resp:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.text)
        except ValueError:
            raise Fail("body is not JSON (status {}): {!r}".format(self.status, self.body[:200]))


def http_call(port, method, path, headers, body=None, timeout=15):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        return Resp(resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read())
    finally:
        conn.close()


def raw_exchange(port, data, timeout=6):
    """Send raw bytes and parse the reply: for requests http.client will not build (no Content-Length ...)."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    buf = b""
    try:
        sock.sendall(data)
        while True:
            try:
                chunk = sock.recv(65536)
            except (socket.timeout, ConnectionResetError):
                break
            if not chunk:
                break
            buf += chunk
    finally:
        sock.close()
    head, _sep, body = buf.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    match = re.match(r"HTTP/\d\.\d (\d{3})", lines[0])
    expect(match is not None, "no HTTP response to a raw request, got", buf[:80])
    headers = {}
    for line in lines[1:]:
        key, _colon, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    return Resp(int(match.group(1)), headers, body)


def free_port():
    while True:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        if port != FORBIDDEN_PORT:
            return port


_SPAWNS = [0]


def spawn(tree, args, umask=None, extra_env=None):
    _SPAWNS[0] += 1
    out = open(os.path.join(tree.logs, "out{}".format(_SPAWNS[0])), "wb")
    err = open(os.path.join(tree.logs, "err{}".format(_SPAWNS[0])), "wb")
    env = {"HOME": tree.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1"}
    env.update(extra_env or {})
    argv = [PY, os.path.join(tree.dash, "server.py")] + list(args)
    if umask is not None:
        argv = ["/bin/sh", "-c", 'umask "$0"; exec "$@"', "{:03o}".format(umask)] + argv
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, cwd=tree.decoy, env=env,
                            start_new_session=True)
    proc.outp, proc.errp = out.name, err.name
    out.close()
    err.close()
    return proc


def slurp(path):
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8", "replace")


def kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def run_cli(tree, args, timeout=8, extra_env=None):
    """Run server.py to completion; (returncode, stdout, stderr). A server that keeps running is a Fail."""
    proc = spawn(tree, args, extra_env=extra_env)
    try:
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Fail("server.py {} did not exit within {}s".format(args, timeout))
        return proc.returncode, slurp(proc.outp), slurp(proc.errp)
    finally:
        kill_group(proc)


class Server:
    def __init__(self, tree, umask=None, extra_env=None):
        self.tree, self.umask, self.extra_env = tree, umask, extra_env
        self.proc = self.port = None
        self.token = ""

    @property
    def kind(self):
        return "live" if self.tree.live else "test"

    def start(self):
        err = ""
        for _attempt in range(3):
            self.port = free_port()
            self.proc = spawn(self.tree, ["--no-open", "--port", str(self.port)], self.umask, self.extra_env)
            deadline = time.time() + 10
            while time.time() < deadline:
                if self.proc.poll() is not None:
                    break
                try:
                    r = http_call(self.port, "GET", "/", {"Host": "127.0.0.1:{}".format(self.port)}, timeout=3)
                except (OSError, http.client.HTTPException):
                    time.sleep(0.05)
                    continue
                m = re.search(r'name="hooks-token" content="([^"]*)"', r.text)
                self.token = m.group(1) if m else ""
                return self
            else:
                kill_group(self.proc)
                raise Fail("server did not answer within 10s")
            err = slurp(self.proc.errp)
            kill_group(self.proc)
            if "use" not in err.lower():  # anything but a lost port race is a real failure
                break
        raise Fail("server exited at start: rc={} stderr={!r}".format(self.proc.returncode, err[-300:]))

    def stop(self):
        if self.proc is not None:
            kill_group(self.proc)

    def req(self, method, path, body=None, headers=None):
        h = {"Host": "127.0.0.1:{}".format(self.port)}
        if method == "POST":
            h.update({"Origin": "http://127.0.0.1:{}".format(self.port), "X-Hooks-Token": self.token,
                      "Content-Type": "application/json"})
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        return http_call(self.port, method, path, h, body)

    def get(self, path, headers=None):
        return self.req("GET", path, None, headers)

    def post(self, path, obj, headers=None):
        return self.req("POST", path, obj, headers)

    def raw_post(self, path, extra_lines, body=b"", ctype="application/json"):
        lines = ["POST {} HTTP/1.1".format(path), "Host: 127.0.0.1:{}".format(self.port),
                 "Origin: http://127.0.0.1:{}".format(self.port), "X-Hooks-Token: {}".format(self.token),
                 "Content-Type: {}".format(ctype)] + list(extra_lines) + ["Connection: close", "", ""]
        return raw_exchange(self.port, "\r\n".join(lines).encode("latin-1") + body)

    def state(self):
        r = self.get("/api/hooks")
        expect(r.status == 200, "GET /api/hooks gave", r.status, r.body[:200])
        return r.json()

    def hooks(self):
        return {h["id"]: h for h in self.state()["hooks"]}

    def switch(self, hook_id, action):
        return self.post("/api/switch", {"id": hook_id, "action": action})


@contextlib.contextmanager
def env(live=True, umask=None, settings=None, catalog=None, rules=None, extra_env=None, prepare=None, start=True):
    base = os.path.realpath(tempfile.mkdtemp(prefix="hkd-"))
    srv = None
    try:
        tree = Tree(base, live)
        tree.build(settings, catalog, rules)
        if prepare:
            prepare(tree)
        srv = Server(tree, umask, extra_env)
        if start:
            srv.start()
        yield srv
    finally:
        if srv:
            srv.stop()
        rmtree_force(base)


_STACK = contextlib.ExitStack()
_SHARED = []


def shared():
    """One read-only baseline server for tests that only look (a test that writes uses env())."""
    if not _SHARED:
        _SHARED.append(_STACK.enter_context(env()))
    return _SHARED[0]


# ------------------------------------------------------------------ assertions on replies

def check_headers(r, kind="live", nonce=None):
    h = r.headers
    expect(h.get("x-hook-dashboard") == kind, "X-Hook-Dashboard is", h.get("x-hook-dashboard"), "want", kind)
    expect(h.get("cache-control") == "no-store", "Cache-Control is", h.get("cache-control"))
    expect(h.get("x-content-type-options") == "nosniff", "X-Content-Type-Options is", h.get("x-content-type-options"))
    expect(h.get("x-frame-options") == "DENY", "X-Frame-Options is", h.get("x-frame-options"))
    want = API_CSP if nonce is None else PAGE_CSP.format(n=nonce)
    expect(h.get("content-security-policy") == want, "CSP is", h.get("content-security-policy"), "want", want)


def expect_err(r, status, code, kind="live"):
    expect(r.status == status, "status", r.status, "want", status, r.body[:160])
    check_headers(r, kind)
    if r.body:
        body = r.json()
        expect(isinstance(body, dict) and set(body) == {"error", "message"}, "error body must be exactly {error, message}:", body)
        expect(body["error"] == code, "error code", body["error"], "want", code)
        expect(isinstance(body["message"], str) and body["message"].strip(), "message must be a sentence:", body)
        expect(r.headers.get("content-type") == JSON_TYPE, "error Content-Type is", r.headers.get("content-type"))
    else:
        expect(r.status in (404, 405), "only a HEAD reply may have no body, and HEAD is 404 or 405")


def now_window(note_text, before, after):
    m = re.fullmatch(r"until (\d+)\n", note_text or "")
    expect(m is not None, "note text is not 'until <n>\\n':", note_text)
    expect(before + OFF_SECONDS <= int(m.group(1)) <= after + OFF_SECONDS + 1, "expiry", m.group(1), "is not now+28800")
    return int(m.group(1))


def other_port(port):
    return port + 1 if port < 65535 else port - 1


# ------------------------------------------------------------------ listeners for the port-in-use cases

class Listener:
    """Something else holding a port: a tiny HTTP server (optionally sending X-Hook-Dashboard) or a dead socket."""

    def __init__(self, header=None, http_ok=True):
        self.header, self.http_ok, self.hosts = header, http_ok, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hosts.append(self.headers.get("Host"))
                self.send_response(200)
                if outer.header is not None:
                    self.send_header("X-Hook-Dashboard", outer.header)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"hi")

            def log_message(self, *_args):
                pass

        if http_ok:
            self.srv = HTTPServer(("127.0.0.1", 0), Handler)
            self.port = self.srv.server_address[1]
            self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        else:
            self.srv = socket.socket()
            self.srv.bind(("127.0.0.1", 0))
            self.srv.listen(5)
            self.port = self.srv.getsockname()[1]
            self.thread = threading.Thread(target=self._drop, daemon=True)

    def _drop(self):
        while True:
            try:
                conn, _addr = self.srv.accept()
            except OSError:
                return
            conn.close()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        if self.http_ok:
            self.srv.shutdown()
            self.srv.server_close()
        else:
            self.srv.close()


# ------------------------------------------------------------------ run

def main(label):
    if not os.path.isfile(SERVER_PATH):
        for name, _fn in TESTS:
            check(name, False, "server.py not found at {}".format(SERVER_PATH))
    else:
        try:
            for name, fn in TESTS:
                run_one(name, fn)
        finally:
            _STACK.close()
    print("\n{}: {} passed, {} failed{}".format(label, passed, failed, ", {} skipped".format(skipped) if skipped else ""))
    return 1 if failed else 0


def finish(rc, self_path):
    """Exit with rc; a green run against the real server.py also writes the test marker for self_path."""
    if rc == 0 and SERVER_PATH == DEFAULT_SERVER:
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", self_path], cwd=MARKER_ROOT, check=True)
    sys.exit(rc)
