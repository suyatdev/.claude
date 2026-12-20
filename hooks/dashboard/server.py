"""The hook dashboard server: shows every hook and switches the switchable ones on and off.

    /usr/bin/python3 hooks/dashboard/server.py [--port N] [--no-open]

It listens on 127.0.0.1 only, serves one page and a small JSON API, and writes the switch notes under
<hooks dir>/state/switches/ and one log line per flip. The only other thing it changes is the old skip files
under <hooks dir>/state/skips/, which it deletes once, when it starts, before it answers anything; reading
the skip record never writes. Every path comes from this file's own location, never
from the current directory or the environment; when the hooks folder is not ~/.claude/hooks the API says
`live: false` and the switches act on that copy alone. It stops by itself after 30 minutes with no request.
What state a hook is in is hook_state.py's answer, whether one is switched off is hook_switches.py's, and
how often each was skipped is skip_log.py's; this file has none of those rules, it reads, checks the
request and writes the notes.

Spec: docs/features/hook-dashboard.md, "Contract 4 -- the server", and docs/features/hook-switch-visibility.md,
"Contract 2". Fail direction: a request that cannot be checked is refused and writes nothing; a failed log
write never undoes a flip; a skip record or a clean-up that fails is reported in the body, never as an error,
and never stops the server from starting.

Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import argparse
import errno
import hmac
import http.client
import json
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, NamedTuple, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
ROOT_TREE = os.path.dirname(HOOKS)
for _folder in (os.path.join(HOOKS, "lib"), HERE):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import block_counts  # noqa: E402  (needs the path set above)
import catalog as catalog_module  # noqa: E402
import hook_state  # noqa: E402
import hook_switches  # noqa: E402
import skip_log  # noqa: E402

DEFAULT_PORT = 8423
IDLE_SECONDS = 1800
HOST = "127.0.0.1"
OFF_SECONDS = 8 * 3600
MAX_BODY_BYTES = 1024
REQUEST_TIMEOUT_SECONDS = 15
PROBE_REQUEST_TIMEOUT_SECONDS = 3
ACTIONS_ALL = ("on", "off")
ACTIONS_ONE = ("on", "off", "keep")
STATUS_READY = "ready"
STATUS_FAILED = "failed"
CLEANUP_OK = "ok"
CLEANUP_FAILED = "failed"
ALL_NOTE = hook_switches.ALL_NOTE_NAME
SETTINGS_PATH = os.path.join(ROOT_TREE, "settings.json")
CATALOG_PATH = os.path.join(HOOKS, "catalog.json")
PAGE_PATH = os.path.join(HERE, "index.html")
STATE_DIR = os.path.join(HOOKS, "state")
SWITCHES_DIR = os.path.join(HOOKS, *hook_switches.SWITCHES_SUBDIR)
LOG_PATH = os.path.join(STATE_DIR, "switches.log")
DIR_MODE = 0o700
FILE_MODE = 0o600
TOKEN_PLACEHOLDER = "__HOOKS_TOKEN__"
NONCE_PLACEHOLDER = "__CSP_NONCE__"
API_CSP = "default-src 'none'; frame-ancestors 'none'"
PAGE_CSP = ("default-src 'none'; script-src 'nonce-{n}'; style-src 'nonce-{n}'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HTML_TYPE = "text/html; charset=utf-8"
JSON_TYPE = "application/json; charset=utf-8"
ROUTES = {"/": ("GET",), "/api/hooks": ("GET",), "/api/switch": ("POST",), "/api/switch-all": ("POST",)}
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD")
# What the stdlib's own error pages (a bad request line, an unknown method) become here.
STDLIB_ERRORS = {405: ("method_not_allowed", "That address does not accept this kind of request."),
                 501: ("method_not_allowed", "That address does not accept this kind of request."),
                 413: ("too_large", "That request is too large."), 414: ("too_large", "That request is too large."),
                 431: ("too_large", "That request is too large.")}
BAD_REQUEST_ERROR = ("bad_request", "That request could not be understood.")


def is_live() -> bool:
    """True when this copy is the one Claude Code runs: the hooks folder is ~/.claude/hooks (symlinks resolved)."""
    return os.path.realpath(HOOKS) == os.path.realpath(os.path.expanduser("~/.claude/hooks"))


class HttpError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class Inputs(NamedTuple):
    settings: Dict[str, Any]
    catalog: Dict[str, Any]
    rules: Dict[str, str]


def read_failed(what: str) -> HttpError:
    return HttpError(500, "read_failed", "The dashboard could not read {}.".format(what))


def read_inputs() -> Inputs:
    """settings.json, the catalog and the rules file, read afresh; any one unreadable is read_failed."""
    try:
        with open(SETTINGS_PATH, "rb") as handle:
            settings = json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise read_failed("settings.json") from None
    if not isinstance(settings, dict):
        raise read_failed("settings.json")
    try:
        catalog = catalog_module.load(CATALOG_PATH)
    except catalog_module.CatalogError:
        raise read_failed("hooks/catalog.json") from None
    try:
        rules = hook_switches.load_rules(HOOKS)
    except hook_switches.RulesUnreadable:
        raise read_failed("hooks/switch-rules.conf") from None
    return Inputs(settings, catalog, rules)


class View(NamedTuple):
    """Everything one reply needs, as it stands at one moment."""
    inputs: Inputs
    hooks: List[Dict[str, Any]]
    by_id: Dict[str, Dict[str, Any]]
    unlisted: List[str]
    now: int
    all_off_until: Optional[int]


def make_view(inputs: Inputs, probe: Any) -> View:
    now = int(time.time())
    hooks, unlisted = hook_state.build(inputs.settings, inputs.catalog, inputs.rules, HOOKS, ROOT_TREE, now, probe)
    return View(inputs, hooks, {hook["id"]: hook for hook in hooks}, unlisted, now,
                hook_switches.all_off_until(HOOKS, now))


class Counts:
    """The refusal count: one background pass per server start, read by every reply."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = self._pending("counting")

    @staticmethod
    def _pending(status: str) -> Dict[str, Any]:
        return {"status": status, "days": block_counts.DAYS, "total": None, "by_id": {}, "undated": None,
                "unattributed": None}

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._value, by_id=dict(self._value["by_id"]))

    def start(self, projects_dir: str) -> None:
        threading.Thread(target=self._run, args=(projects_dir,), daemon=True).start()

    def _run(self, projects_dir: str) -> None:
        try:  # any failure is "failed": the page then says it could not count, with no detail to leak
            ids = [hook["id"] for hook in catalog_module.load(CATALOG_PATH)["hooks"]]
            value = dict(block_counts.count_refusals(projects_dir, time.time(), ids), status="ready")
        except Exception:
            value = self._pending("failed")
        with self._lock:
            self._value = value


def ensure_dir(path: str) -> None:
    """Make the folder 0700 whatever the umask (mkdir's mode is masked, so chmod after); an existing one is left."""
    try:
        os.mkdir(path, DIR_MODE)
    except FileExistsError:
        if not os.path.isdir(path):
            raise
        return
    os.chmod(path, DIR_MODE)


def write_note(name: str, text: str) -> None:
    """Temp file in the same folder, then rename: a reader sees the old note or the new one, never half of one."""
    ensure_dir(STATE_DIR)
    ensure_dir(SWITCHES_DIR)
    temp = os.path.join(SWITCHES_DIR, ".{}.tmp{}".format(name, secrets.token_hex(4)))
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, FILE_MODE)
    try:
        try:
            os.fchmod(fd, FILE_MODE)
            os.write(fd, text.encode("ascii"))
        finally:
            os.close(fd)
        os.replace(temp, os.path.join(SWITCHES_DIR, name))
    except OSError:
        try:
            os.unlink(temp)
        except OSError:
            pass  # the original error is the one to report
        raise


def remove_note(name: str) -> None:
    try:
        os.remove(os.path.join(SWITCHES_DIR, name))
    except FileNotFoundError:
        pass  # already on


def append_log(target: str, action: str) -> bool:
    """One line per flip; True when it was written."""
    line = "{} {} {}\n".format(int(time.time()), target, action).encode("ascii")
    try:
        ensure_dir(STATE_DIR)
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, FILE_MODE)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        return False
    return True


def log_flip(target: str, action: str) -> Dict[str, Any]:
    """The reply's starting point: empty, or log_failed when the flip stands but its log line was not written."""
    return {} if append_log(target, action) else {"log_failed": True}


def note_text(action: str) -> str:
    return "keep\n" if action == "keep" else "until {}\n".format(int(time.time()) + OFF_SECONDS)


def apply_switch(hook_id: str, action: str) -> None:
    if action == "on":
        remove_note(hook_id)
    else:
        write_note(hook_id, note_text(action))


def apply_switch_all(action: str, inputs: Inputs) -> None:
    if action == "off":
        write_note(ALL_NOTE, note_text("off"))
        return
    # The all-off note first, then each hook's own; a failure part-way leaves the hooks already freed on.
    remove_note(ALL_NOTE)
    for entry in inputs.catalog["hooks"]:
        remove_note(entry["id"])


def _no_duplicates(pairs: List[tuple]) -> Dict[str, Any]:
    result = {}  # type: Dict[str, Any]
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def parse_body(body: bytes, fields: frozenset) -> Dict[str, str]:
    """The JSON object with exactly these fields, every value a string; anything else is bad_request."""
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or set(data) != fields or not all(isinstance(v, str) for v in data.values()):
        raise HttpError(400, "bad_request", "The request must be a JSON object with exactly the fields {}, as text.".format(
            ", ".join(sorted(fields))))
    return data


class Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_TIMEOUT_SECONDS
    server_version = "HookDashboard"
    sys_version = ""

    def log_message(self, *args: Any) -> None:
        pass  # no per-request logging: a request line can carry things nobody wants in a log

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        error, text = STDLIB_ERRORS.get(code, BAD_REQUEST_ERROR)
        self._send_json(code, {"error": error, "message": text})

    def _send(self, status: int, body: bytes, content_type: str, csp: str = API_CSP) -> None:
        self.send_response(status)
        for name, value in (("Content-Type", content_type), ("Content-Length", str(len(body))),
                            ("X-Hook-Dashboard", self.server.kind), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                            ("Content-Security-Policy", csp)):
            self.send_header(name, value)
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), JSON_TYPE)

    def _handle(self, method: str) -> None:
        self.server.touch()
        try:
            self._route(method)
        except HttpError as err:
            self._send_json(err.status, {"error": err.code, "message": err.message})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # a bug here must still answer in the API's shape, not drop the connection
            self._send_json(500, {"error": "internal_error", "message": "The dashboard hit an unexpected problem."})

    def _route(self, method: str) -> None:
        if self.headers.get_all("Host") != ["{}:{}".format(HOST, self.server.port)]:
            raise HttpError(403, "forbidden", "This request was not sent by the dashboard page.")
        if method == "POST":
            self._check_origin_and_token()
        path = self.path.split("?", 1)[0]
        if path not in ROUTES:
            raise HttpError(404, "not_found", "There is nothing at that address.")
        if method not in ROUTES[path]:
            raise HttpError(405, "method_not_allowed", "That address does not accept this kind of request.")
        if path == "/":
            self._send_page()
        elif path == "/api/hooks":
            self._send_json(200, self.server.state_body(make_view(read_inputs(), hook_state.LauncherProbe(HOOKS))))
        else:
            self._post(path)

    def _check_origin_and_token(self) -> None:
        origins = self.headers.get_all("Origin") or []
        tokens = self.headers.get_all("X-Hooks-Token") or []
        origin_ok = origins == ["http://{}:{}".format(HOST, self.server.port)]
        token = tokens[0] if len(tokens) == 1 else ""
        token_ok = hmac.compare_digest(token.encode("utf-8", "replace"), self.server.token.encode("ascii"))
        if not (origin_ok and token_ok):
            raise HttpError(403, "forbidden", "This request was not sent by the dashboard page.")

    def _send_page(self) -> None:
        try:
            with open(PAGE_PATH, "rb") as handle:
                page = handle.read().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            raise read_failed("the dashboard page") from None
        nonce = secrets.token_urlsafe(16)
        page = page.replace(TOKEN_PLACEHOLDER, self.server.token).replace(NONCE_PLACEHOLDER, nonce)
        self._send(200, page.encode("utf-8"), HTML_TYPE, PAGE_CSP.format(n=nonce))

    def _read_body(self) -> bytes:
        too_large = HttpError(413, "too_large", "The request needs a Content-Length of at most {} bytes.".format(
            MAX_BODY_BYTES))
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") is not None or len(lengths) != 1:
            raise too_large
        if re.fullmatch(r"[0-9]+", lengths[0]) is None or int(lengths[0]) > MAX_BODY_BYTES:
            raise too_large
        body = self.rfile.read(int(lengths[0]))
        if len(body) != int(lengths[0]):
            raise HttpError(400, "bad_request", "The request body was cut short.")
        return body

    def _post(self, path: str) -> None:
        media_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise HttpError(415, "bad_content_type", "The request must be sent as application/json.")
        body = self._read_body()
        with self.server.write_lock:  # decide, write and re-read as one step, so two flips cannot interleave
            inputs = read_inputs()
            probe = hook_state.LauncherProbe(HOOKS)
            if path == "/api/switch":
                reply = self._switch_one(parse_body(body, frozenset(("id", "action"))), inputs, probe)
            else:
                reply = self._switch_all(parse_body(body, frozenset(("action",))), inputs, probe)
        self._send_json(200, reply)

    def _switch_one(self, fields: Dict[str, str], inputs: Inputs, probe: Any) -> Dict[str, Any]:
        hook_id, action = fields["id"], fields["action"]
        known = [entry["id"] for entry in inputs.catalog["hooks"]]
        if action not in ACTIONS_ONE or hook_id not in known:  # the id is never a path until it is found here
            raise HttpError(400, "bad_request", "Unknown hook or action.")
        view = make_view(inputs, probe)
        hook = view.by_id[hook_id]
        if hook["kind"] != hook_state.KIND_SWITCHABLE:
            raise HttpError(409, "not_switchable", hook["cannot_switch_reason"])
        if action != "on" and not hook["can_switch"]:
            raise HttpError(409, "not_switchable", hook["cannot_switch_reason"])
        if action == "keep" and not hook["can_keep_off"]:
            raise HttpError(409, "keep_not_allowed", "This hook can only be switched off for up to 8 hours, not kept off.")
        if view.all_off_until is not None:
            raise HttpError(409, "all_off_active", "Everything is switched off. Switch everything back on first.")
        try:
            apply_switch(hook_id, action)
        except OSError:
            raise HttpError(500, "write_failed", "The switch could not be written, so nothing was changed.") from None
        reply = log_flip(hook_id, action)
        reply["hook"] = make_view(read_inputs(), probe).by_id[hook_id]
        return reply

    def _switch_all(self, fields: Dict[str, str], inputs: Inputs, probe: Any) -> Dict[str, Any]:
        action = fields["action"]
        if action not in ACTIONS_ALL:
            raise HttpError(400, "bad_request", "The action must be on or off.")
        try:
            apply_switch_all(action, inputs)
        except OSError:
            raise HttpError(500, "write_failed", "The switches could not all be written; any already "
                            "turned back on stay on.") from None
        reply = log_flip(ALL_NOTE, action)
        reply.update(self.server.state_body(make_view(read_inputs(), probe)))
        return reply


def _method_handler(method: str) -> Any:
    return lambda self: self._handle(method)


for _method in METHODS:
    setattr(Handler, "do_" + _method, _method_handler(_method))


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, port: int, idle_seconds: float) -> None:
        super().__init__((HOST, port), Handler)
        self.port = self.server_address[1]
        self.token = secrets.token_urlsafe(32)
        self.live = is_live()
        self.kind = "live" if self.live else "test"
        self.write_lock = threading.Lock()
        self.counts = Counts()
        self.cleanup = CLEANUP_FAILED  # until make_server has run the clean-up
        self.idle_seconds = idle_seconds
        self._last_request = time.monotonic()

    def touch(self) -> None:
        self._last_request = time.monotonic()

    def skips_body(self, now: int) -> Dict[str, Any]:
        """How often each hook was skipped, read afresh; a record that cannot be read is "failed", never an error."""
        try:
            body = dict(skip_log.count_skips(HOOKS, now), status=STATUS_READY)
        except Exception:  # whatever the cause, the reply still goes out and says the record failed
            body = {"status": STATUS_FAILED}
        body["cleanup"] = self.cleanup
        return body

    def state_body(self, view: View) -> Dict[str, Any]:
        return {"now": view.now, "live": self.live, "all_off_until": view.all_off_until,
                "categories": view.inputs.catalog["categories"], "hooks": view.hooks,
                "counts": self.counts.snapshot(), "unlisted": view.unlisted, "skips": self.skips_body(view.now)}

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        stopped = threading.Event()
        self.touch()
        threading.Thread(target=self._stop_when_idle, args=(stopped,), daemon=True).start()
        try:
            super().serve_forever(poll_interval)
        finally:
            stopped.set()

    def _stop_when_idle(self, stopped: threading.Event) -> None:
        step = min(1.0, self.idle_seconds / 4)
        while not stopped.wait(step):
            if time.monotonic() - self._last_request >= self.idle_seconds:
                self.shutdown()
                return


def clean_up_skips() -> str:
    """Delete the old skip files. "ok" or "failed"; whatever goes wrong here, the server still starts."""
    try:
        return CLEANUP_OK if skip_log.delete_old(HOOKS, int(time.time())) else CLEANUP_FAILED
    except Exception:  # delete_old does not raise; this keeps it that way if it ever does
        return CLEANUP_FAILED


def make_server(port: int, idle_seconds: float = IDLE_SECONDS, open_browser: bool = False) -> DashboardServer:
    """Bind the port (OSError if taken), delete old skip files, start the refusal count and, if asked, open the page.

    The clean-up runs once, only once the port is ours, and before serve_forever, so before any answer.
    """
    server = DashboardServer(port, idle_seconds)
    server.cleanup = clean_up_skips()
    server.counts.start(os.path.expanduser("~/.claude/projects"))
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url_for(server.port),), daemon=True).start()
    return server


def url_for(port: int) -> str:
    return "http://{}:{}/".format(HOST, port)


def holder_kind(port: int) -> Optional[str]:
    """What a program already on the port says it is (its X-Hook-Dashboard value), or None if it says nothing."""
    connection = http.client.HTTPConnection(HOST, port, timeout=PROBE_REQUEST_TIMEOUT_SECONDS)
    try:
        connection.request("GET", "/", headers={"Host": "{}:{}".format(HOST, port)})
        return connection.getresponse().getheader("X-Hook-Dashboard")
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def port_in_use(port: int, open_page: bool) -> int:
    ours = "live" if is_live() else "test"
    found = holder_kind(port)
    if found == ours:
        print("Hook dashboard: {}".format(url_for(port)), flush=True)
        if open_page:
            webbrowser.open(url_for(port))
        return 0
    if found is None:
        what = "something that is not the hook dashboard"
    else:
        shown = "".join(c if c.isascii() and c.isprintable() else "?" for c in found[:40])
        what = 'a hook dashboard marked "{}" (this copy is "{}")'.format(shown, ours)
    print("Port {} is already in use by {}. Start this one with --port <another number>.".format(port, what),
          file=sys.stderr)
    return 1


def port_number(text: str) -> int:
    if re.fullmatch(r"[0-9]{1,5}", text) is None or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError("{!r} is not a port from 1 to 65535".format(text))
    return int(text)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="server.py", allow_abbrev=False, description="Hook dashboard server.")
    parser.add_argument("--port", type=port_number, default=DEFAULT_PORT, help="port to listen on (default 8423)")
    parser.add_argument("--no-open", action="store_true", help="do not open the page in a browser")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.port, open_browser=not args.no_open)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            return port_in_use(args.port, not args.no_open)
        print("The dashboard could not start: {}".format(exc.strerror or "unknown error"), file=sys.stderr)
        return 1
    print("Hook dashboard: {}".format(url_for(server.port)), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
