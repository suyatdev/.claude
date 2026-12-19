"""Shared kit for the dashboard page suites: page.test.py (static rules + the served page + the command file) and
page_browser.test.py (the page running in headless Chrome against the real server). Not a test itself.

It builds on server_testkit.py (imported, never edited): temp trees, the real server.py as a subprocess on an
OS-picked port (never 8423), kill_group, HTTP helpers. This file adds:

  * the page and command file under test (PAGE_UNDER_TEST / COMMAND_UNDER_TEST override the default paths; a run
    against an override never writes a test marker; a missing file turns each test red, it never stops the runner)
  * `with_page(...)`: the kit's env() with the page under test copied into the tree
  * a small Chrome DevTools client over --remote-debugging-pipe (fds 3/4, NUL-terminated JSON, stdlib only, no
    remote-debugging port), with click / type / key helpers, request + console capture, and request interception

Chrome is run headless with a fresh --user-data-dir, a cwd outside the repo, and a hard watchdog that kills its
whole process group. If Chrome is absent every browser test is reported SKIPPED by name; never as a pass.

Must itself run on Python 3.9: no `match`, no `X | Y` types. Dependency-free, like its siblings.
"""

import base64
import contextlib
import fcntl
import importlib.util
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("server_testkit", os.path.join(_HERE, "server_testkit.py"))
kit = importlib.util.module_from_spec(_spec)
sys.modules["server_testkit"] = kit
_spec.loader.exec_module(kit)

Fail, Skip, expect = kit.Fail, kit.Skip, kit.expect

DEFAULT_PAGE = os.path.join(_HERE, "index.html")
DEFAULT_COMMAND = os.path.join(kit.ROOT, "commands", "hook-dashboard.md")
PAGE_PATH = os.path.abspath(os.getenv("PAGE_UNDER_TEST") or DEFAULT_PAGE)
COMMAND_PATH = os.path.abspath(os.getenv("COMMAND_UNDER_TEST") or DEFAULT_COMMAND)
OVERRIDDEN = any(os.getenv(name) for name in ("PAGE_UNDER_TEST", "COMMAND_UNDER_TEST", "SERVER_UNDER_TEST", "CHROME_UNDER_TEST"))
CHROME = os.getenv("CHROME_UNDER_TEST") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"  # override: to see the skip path
CHROME_BUDGET_SECONDS = 900  # the whole suite's hard cap on one Chrome process
CDP_TIMEOUT_SECONDS = 20
LOAD_TIMEOUT_SECONDS = 15


def page_source():
    """The page under test as text; Fail (a red test, not a crash) when it is not there."""
    try:
        with open(PAGE_PATH, "rb") as handle:
            return handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Fail("the page under test cannot be read at {}: {}".format(PAGE_PATH, exc))


def command_source():
    try:
        with open(COMMAND_PATH, "rb") as handle:
            return handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Fail("the command file under test cannot be read at {}: {}".format(COMMAND_PATH, exc))


def install_page(tree):
    """Put the page under test where the server reads it (the kit writes its own tiny page there)."""
    tree.put("hooks/dashboard/index.html", page_source())


def with_page(prepare=None, **kwargs):
    """server_testkit.env() with the page under test in the tree; `prepare(tree)` runs after it, like env()'s own."""
    def both(tree):
        install_page(tree)
        if prepare:
            prepare(tree)
    return kit.env(prepare=both, **kwargs)


def copy_real_tree(tree):
    """Real hooks/catalog.json, settings.json, switch-rules.conf and the hook scripts, copied into a test tree."""
    for rel in ("settings.json", "hooks/catalog.json", "hooks/switch-rules.conf"):
        shutil.copy2(os.path.join(kit.ROOT, rel), tree.p(rel))
    for name in sorted(os.listdir(os.path.join(kit.ROOT, "hooks"))):
        src = os.path.join(kit.ROOT, "hooks", name)
        if os.path.isfile(src) and name.endswith((".sh", ".py")) and not os.path.exists(tree.p("hooks/" + name)):
            shutil.copy2(src, tree.p("hooks/" + name))
    handoff = os.path.join(kit.ROOT, "hooks", "handoff")
    if os.path.isdir(handoff):
        shutil.copytree(handoff, tree.p("hooks/handoff"), dirs_exist_ok=True)
    for name in os.listdir(os.path.join(kit.ROOT, "hooks", "lib")):
        src = os.path.join(kit.ROOT, "hooks", "lib", name)
        if os.path.isfile(src) and not os.path.exists(tree.p("hooks/lib/" + name)):
            shutil.copy2(src, tree.p("hooks/lib/" + name))


def finish(rc, self_path, skipped_browser=False):
    """Exit rc; a fully green run of the default files writes the test marker (never under an override, and never
    when browser tests were skipped: a marker says the suite ran, and a skipped test did not)."""
    if OVERRIDDEN or os.getenv("TEST_ONLY"):
        print("(a *_UNDER_TEST override is set: no test marker written)")
        sys.exit(rc)
    if rc == 0 and (skipped_browser or kit.skipped):
        print("(some tests were skipped: no test marker written)")
        sys.exit(rc)
    kit.finish(rc, self_path)


def run_suite(label, self_path):
    only = [part for part in os.getenv("TEST_ONLY", "").split("|") if part]  # a probe aid: run tests whose name has any part
    if only:
        kit.TESTS[:] = [(name, fn) for name, fn in kit.TESTS if any(part in name for part in only)]
    try:
        rc = kit.main(label)
    finally:
        close_shared_chrome()
    if kit.skipped:
        print("SKIPPED: {} test(s) did not run (see the 'skip --' lines above); a skip is not a pass".format(kit.skipped))
    finish(rc, self_path)


# ------------------------------------------------------------------ Chrome over the debugging pipe

def chrome_available():
    return os.path.isfile(CHROME) and os.access(CHROME, os.X_OK)


class Chrome:
    """One headless Chrome, driven over --remote-debugging-pipe. Always used via `with` or close() in a finally."""

    def __init__(self):
        self.proc = None
        self.udd = self.cwd = None
        self._ids = 0
        self._lock = threading.Lock()
        self._waiters = {}
        self._listeners = []
        self._watchdog = None
        self._wfile = None
        self._rfd = None
        self.dead = False

    def start(self):
        if not chrome_available():
            raise Skip("Google Chrome is not installed at {}".format(CHROME))
        self.udd = tempfile.mkdtemp(prefix="hkd-chrome-udd-")
        self.cwd = tempfile.mkdtemp(prefix="hkd-chrome-cwd-")
        # Move our ends clear of 3 and 4 first: dup2 in the child must never land on a number it still needs.
        raw = list(os.pipe()) + list(os.pipe())
        to_chrome_r, to_chrome_w, from_chrome_r, from_chrome_w = [fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10) for fd in raw]
        for fd in raw:
            os.close(fd)

        def child_setup():
            os.dup2(to_chrome_r, 3)
            os.dup2(from_chrome_w, 4)  # dup2 makes 3 and 4 inheritable; everything else closes at exec (CLOEXEC)

        args = [CHROME, "--headless=new", "--remote-debugging-pipe", "--user-data-dir=" + self.udd,
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                "--disable-background-networking", "--disable-component-update", "--mute-audio",
                "--use-mock-keychain", "--password-store=basic", "--lang=en-US", "--window-size=1280,900",
                "about:blank"]
        env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "TZ", "TMPDIR", "USER")}
        env["LANG"] = "en_US.UTF-8"
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, cwd=self.cwd, env=env, close_fds=False,
                                         preexec_fn=child_setup, start_new_session=True)
        finally:
            os.close(to_chrome_r)
            os.close(from_chrome_w)
        self._wfile = os.fdopen(to_chrome_w, "wb", buffering=0)
        self._rfd = from_chrome_r
        threading.Thread(target=self._read_loop, daemon=True).start()
        self._watchdog = threading.Timer(CHROME_BUDGET_SECONDS, self._kill)
        self._watchdog.daemon = True
        self._watchdog.start()
        try:
            self.send("Browser.getVersion", timeout=30)
        except Fail as exc:
            self.close()
            raise Fail("Chrome did not answer over the debugging pipe within 30s ({}); if it hangs before rendering "
                       "see memory reference_headless_chrome_hangs_on_icloud_bird".format(exc))
        return self

    def _kill(self):
        self.dead = True
        if self.proc is not None:
            kit.kill_group(self.proc)

    def close(self):
        if self._watchdog is not None:
            self._watchdog.cancel()
        self._kill()
        for handle in (self._wfile,):
            try:
                if handle:
                    handle.close()
            except OSError:
                pass
        if self._rfd is not None:
            try:
                os.close(self._rfd)
            except OSError:
                pass
            self._rfd = None
        for folder in (self.udd, self.cwd):
            if folder:
                kit.rmtree_force(folder)

    def __enter__(self):
        return self.start()

    def __exit__(self, *_exc):
        self.close()

    def _read_loop(self):
        buf = b""
        fd = self._rfd
        while True:
            try:
                chunk = os.read(fd, 1 << 16)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while b"\0" in buf:
                raw, _sep, buf = buf.partition(b"\0")
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if "id" in msg:
                    with self._lock:
                        waiter = self._waiters.pop(msg["id"], None)
                    if waiter:
                        waiter[1].append(msg)
                        waiter[0].set()
                else:
                    for listener in list(self._listeners):
                        listener(msg)
        self.dead = True
        with self._lock:
            waiters, self._waiters = list(self._waiters.values()), {}
        for event, store in waiters:
            store.append({"error": {"message": "Chrome closed the debugging pipe"}})
            event.set()

    def add_listener(self, fn):
        self._listeners.append(fn)

    def remove_listener(self, fn):
        if fn in self._listeners:
            self._listeners.remove(fn)

    def send(self, method, params=None, session=None, timeout=CDP_TIMEOUT_SECONDS):
        with self._lock:
            self._ids += 1
            ident = self._ids
            event, store = threading.Event(), []
            self._waiters[ident] = (event, store)
        message = {"id": ident, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        try:
            self._wfile.write(json.dumps(message).encode("utf-8") + b"\0")
        except (OSError, ValueError) as exc:
            raise Fail("could not write {} to Chrome: {}".format(method, exc))
        if not event.wait(timeout):
            with self._lock:
                self._waiters.pop(ident, None)
            raise Fail("Chrome did not answer {} within {}s".format(method, timeout))
        reply = store[0]
        if "error" in reply:
            raise Fail("{} failed: {}".format(method, reply["error"].get("message", reply["error"])))
        return reply.get("result", {})

    def new_tab(self, width=1280, height=900):
        return Tab(self, width, height)


# ------------------------------------------------------------------ one page (a CDP target)

# Defined in every document before the page's own scripts run (CDP-injected, so the page's CSP cannot stop it).
HELPERS_JS = r"""
(function () {
  window.__csp = [];
  document.addEventListener('securitypolicyviolation', function (e) {
    window.__csp.push(e.violatedDirective + ' ' + e.blockedURI);
  });
  var T = {};
  T.visible = function (el) {
    if (!el) return false;
    for (var n = el; n && n.nodeType === 1; n = n.parentElement) {
      if (n.hasAttribute('hidden')) return false;
      var s = getComputedStyle(n);
      if (s.display === 'none' || s.visibility === 'hidden') return false;
      if (n.tagName === 'DETAILS' && !n.open && n !== el) {
        var inSummary = false;
        for (var m = el; m && m !== n; m = m.parentElement) { if (m.tagName === 'SUMMARY') inSummary = true; }
        if (!inSummary) return false;
      }
    }
    return el.getClientRects().length > 0;
  };
  T.q = function (sel, root) { return (root || document).querySelector(sel); };
  T.qa = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  T.text = function (el) { return el ? (el.textContent || '').replace(/\s+/g, ' ').trim() : null; };
  window.__t = T;
})();
"""


class Tab:
    def __init__(self, chrome, width=1280, height=900):
        self.chrome = chrome
        self.requests = []   # {"method","url","post","headers","t"} in order, from Network.requestWillBeSent
        self.console = []    # (kind, text): errors only, see _on_event
        self.dialogs = []
        self.held = []       # intercepted requests waiting for release()
        self.intercept = None
        self._work = queue.Queue()
        self._lock = threading.Lock()
        target = chrome.send("Target.createTarget", {"url": "about:blank"})["targetId"]
        self.target = target
        self.session = chrome.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        chrome.add_listener(self._on_event)
        threading.Thread(target=self._worker, daemon=True).start()
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.send(domain + ".enable")
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": HELPERS_JS})
        self.set_size(width, height)

    def send(self, method, params=None, timeout=CDP_TIMEOUT_SECONDS):
        return self.chrome.send(method, params, self.session, timeout)

    def close(self):
        self._work.put(None)
        self.chrome.remove_listener(self._on_event)
        try:
            self.chrome.send("Target.closeTarget", {"targetId": self.target}, timeout=5)
        except Fail:
            pass

    # -- events (reader thread: record and queue only; never send from here)
    def _on_event(self, msg):
        if msg.get("sessionId") != self.session:
            return
        method, params = msg.get("method"), msg.get("params", {})
        with self._lock:
            if method == "Network.requestWillBeSent":
                req = params["request"]
                self.requests.append({"method": req["method"], "url": req["url"], "post": req.get("postData"),
                                      "headers": req.get("headers", {}), "t": params.get("timestamp", 0.0),
                                      "wall": time.time()})
            elif method == "Runtime.consoleAPICalled" and params.get("type") in ("error", "assert"):
                self.console.append(("console." + params["type"], " ".join(
                    str(a.get("value", a.get("description", ""))) for a in params.get("args", []))))
            elif method == "Runtime.exceptionThrown":
                detail = params["exceptionDetails"]
                self.console.append(("exception", (detail.get("exception") or {}).get("description")
                                     or detail.get("text", "")))
            elif method == "Log.entryAdded" and params["entry"].get("level") == "error":
                entry = params["entry"]
                self.console.append(("log:" + entry.get("source", ""), entry.get("text", "") + " " + entry.get("url", "")))
        if method in ("Fetch.requestPaused", "Page.javascriptDialogOpening"):
            self._work.put((method, params))

    def _worker(self):
        while True:
            item = self._work.get()
            if item is None:
                return
            method, params = item
            try:
                if method == "Page.javascriptDialogOpening":
                    self.dialogs.append(params.get("message", ""))
                    self.send("Page.handleJavaScriptDialog", {"accept": True})
                else:
                    self._paused(params)
            except Fail:
                pass

    def _paused(self, params):
        req = params["request"]
        path = "/" + req["url"].split("/", 3)[3] if req["url"].count("/") >= 3 else req["url"]
        action = self.intercept(req["method"], path, req.get("postData")) if self.intercept else "continue"
        rid = params["requestId"]
        if action == "hold":
            self.held.append({"requestId": rid, "method": req["method"], "path": path, "post": req.get("postData")})
        else:
            self._resolve(rid, action)

    def _resolve(self, rid, action):
        if action == "continue":
            self.send("Fetch.continueRequest", {"requestId": rid})
        elif action == "fail":
            self.send("Fetch.failRequest", {"requestId": rid, "errorReason": "ConnectionRefused"})
        else:
            status, payload = action[1], action[2]
            self.send("Fetch.fulfillRequest", {
                "requestId": rid, "responseCode": status,
                "responseHeaders": [{"name": "Content-Type", "value": "application/json; charset=utf-8"}],
                "body": base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")})

    def start_intercept(self, rule):
        """rule(method, path, post_data) -> 'continue' | 'hold' | 'fail' | ('fulfill', status, json-able)."""
        self.intercept = rule
        self.send("Fetch.enable", {"patterns": [{"urlPattern": "*/api/*", "requestStage": "Request"}]})

    def release(self, action="continue"):
        """Resolve every held request with `action` (same forms as the rule)."""
        held, self.held = self.held, []
        for item in held:
            self._resolve(item["requestId"], action)
        return held

    # -- page control
    def set_size(self, width, height, mobile=False):
        self.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1,
                                                         "mobile": mobile})

    def emulate_media(self, **features):
        self.send("Emulation.setEmulatedMedia", {"features": [{"name": k.replace("_", "-"), "value": v}
                                                              for k, v in features.items()]})

    def set_timezone(self, tz):
        self.send("Emulation.setTimezoneOverride", {"timezoneId": tz})

    def goto(self, url, wait_for="document.readyState === 'complete'"):
        self.send("Page.navigate", {"url": url})
        self.wait(wait_for, LOAD_TIMEOUT_SECONDS, "the page to load")

    def ev(self, expression):
        reply = self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in reply:
            detail = reply["exceptionDetails"]
            raise Fail("script error in the browser: {} (expression: {})".format(
                (detail.get("exception") or {}).get("description") or detail.get("text"), expression[:200]))
        return reply["result"].get("value")

    def wait(self, expression, timeout=10.0, what="the page to settle", interval=0.05):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self.ev(expression)
            except Fail as exc:
                last = str(exc)
            if last is True:
                return
            time.sleep(interval)
        raise Fail("timed out after {}s waiting for {}: {!r}".format(timeout, what, expression[:160]))

    def rect(self, selector):
        return self.ev("(function(){var e=document.querySelector(%s); if(!e) return null; e.scrollIntoView({block:'center',"
                       "inline:'center'}); var r=e.getBoundingClientRect(); var x=r.left+r.width/2, y=r.top+r.height/2;"
                       "var hit=document.elementFromPoint(x,y); var lab=e.labels&&e.labels.length?e.labels[0]:null;"
                       "var ok=!!hit&&(hit===e||e.contains(hit)||hit.contains(e)||(lab&&(lab===hit||lab.contains(hit))));"
                       "return {x:x,y:y,w:r.width,h:r.height,ok:ok};})()" % json.dumps(selector))

    def click(self, selector):
        """A real mouse click at the element's centre; falls back to element.click() only when the element is not
        hit-testable (e.g. a visually hidden native checkbox), and says so in self.fallback_clicks."""
        box = self.rect(selector)
        expect(box is not None, "cannot click, nothing matches", selector)
        if box["w"] > 0 and box["h"] > 0 and box["ok"]:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                self.send("Input.dispatchMouseEvent", {"type": kind, "x": box["x"], "y": box["y"], "button": "left",
                                                       "buttons": 0 if kind == "mouseReleased" else 1, "clickCount": 1})
        else:
            self.fallback_clicks = getattr(self, "fallback_clicks", []) + [selector]
            self.ev("document.querySelector(%s).click()" % json.dumps(selector))

    def type_into(self, selector, text):
        """Focus the field, select its contents, and type `text` (an `input` event, like a keyboard)."""
        self.ev("(function(){var e=document.querySelector(%s); e.focus(); if (e.select) e.select();})()"
                % json.dumps(selector))
        if text == "":
            self.key("Backspace")
        else:
            self.send("Input.insertText", {"text": text})

    def key(self, name):
        keys = {"Enter": (13, "\r"), "Space": (32, " "), "Backspace": (8, ""), "Tab": (9, "")}
        code, text = keys[name]
        base = {"key": " " if name == "Space" else name, "code": name, "windowsVirtualKeyCode": code}
        self.send("Input.dispatchKeyEvent", dict(base, type="keyDown", **({"text": text} if text else {})))
        self.send("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def api_gets(self):
        return [r for r in self.requests if r["method"] == "GET" and r["url"].split("?")[0].endswith("/api/hooks")]

    def posts(self):
        return [r for r in self.requests if r["method"] == "POST"]


def local_clock(epoch, tz_hours=None):
    """(h:mm AM/PM string, 'YYYY-MM-DD') for an epoch, in the machine's zone or a fixed UTC offset in hours."""
    moment = time.gmtime(epoch + tz_hours * 3600) if tz_hours is not None else time.localtime(epoch)
    hour = moment.tm_hour % 12 or 12
    return "{}:{:02d} {}".format(hour, moment.tm_min, "AM" if moment.tm_hour < 12 else "PM"), time.strftime("%Y-%m-%d", moment)


def zone_for_local_hour(want_hour):
    """(IANA zone, UTC offset hours) of a fixed-offset zone where it is `want_hour` o'clock right now."""
    utc_hour = time.gmtime().tm_hour
    offset = (want_hour - utc_hour) % 24
    if offset > 14:
        offset -= 24
    if offset == 0:
        return "UTC", 0
    return ("Etc/GMT-{}".format(offset) if offset > 0 else "Etc/GMT+{}".format(-offset)), offset


_SHARED_CHROME = []


def shared_chrome():
    """One Chrome per suite run (started on first use), closed by close_shared_chrome() in the runner's finally."""
    if _SHARED_CHROME and _SHARED_CHROME[0].dead:
        _SHARED_CHROME.pop().close()
    if not _SHARED_CHROME:
        _SHARED_CHROME.append(Chrome().start())
    return _SHARED_CHROME[0]


def close_shared_chrome():
    while _SHARED_CHROME:
        _SHARED_CHROME.pop().close()


SERVER_COMMAND = "/usr/bin/python3 ~/.claude/hooks/dashboard/server.py"
REPAIR_STEPS = ("cd ~/.claude && git checkout -- hooks/run-hook.sh", "claude --settings '{\"disableAllHooks\": true}'")
EFFECT_WORDS = {"blocks": "Blocks", "asks": "Asks first", "reminds": "Reminds", "works-quietly": "Works quietly"}
OFF_STATES = ("off", "kept-off")
FRESH_MESSAGE = "MESSAGE-FROM-THE-SERVER-1234"
NO_SWITCH = "This hook has no switch."  # what the API says for a hook with no switch; its own reason is shown once, elsewhere
SWITCH_HIDDEN = "The switch for this hook is hidden until the problem above is fixed."  # a not-working hook with a live switch
ARTICLES = "#hook-list article[data-hook-id]"


# ------------------------------------------------------------------ browser-suite helpers

def plain(text):
    """What the page must show for catalog text: backticked pairs become <code> (backticks dropped), a lone one stays."""
    parts = text.split("`")
    shown = "".join(parts) if len(parts) % 2 == 1 else "".join(parts[:-1]) + "`" + parts[-1]
    return re.sub(r"\s+", " ", shown).strip()


def code_spans(text):
    return (len(text.split("`")) - 1) // 2


def wait_counts_ready(srv, want="ready"):
    deadline = time.time() + 15
    while time.time() < deadline:
        if srv.state()["counts"]["status"] == want:
            return
        time.sleep(0.1)
    raise Fail("the server's refusal count never became " + want)


@contextlib.contextmanager
def open_page(srv, articles=True, size=(1280, 900), settle=True, before=None, check_states=True):
    """A fresh tab on the page, loaded and (unless articles=False) drawn, with each article's data-state equal to the
    API's (a hard-coded page cannot pass); the tab is closed afterwards. check_states=False for notes about to expire."""
    chrome = shared_chrome()
    tab = chrome.new_tab(*size)
    try:
        if before:
            before(tab)
        if settle:
            wait_counts_ready(srv)
        want = len(srv.state()["hooks"]) if articles else 0
        tab.goto("http://127.0.0.1:{}/".format(srv.port))
        if articles:
            tab.wait("document.querySelectorAll({!r}).length >= {}".format(ARTICLES, want), 8, "the hook list to be drawn")
            expect(tab.api_gets(), "the hook list appeared but the page never asked GET /api/hooks for the state")
            if check_states:
                drawn = tab.ev("(function(){var o={};window.__t.qa(%r).forEach(function(a){o[a.getAttribute('data-hook-id')]="
                               "a.getAttribute('data-state');});return o;})()" % ARTICLES)
                api = {h["id"]: h["state"] for h in srv.state()["hooks"]}
                expect(drawn == api, "the drawn states differ from the API's:", {k: (drawn.get(k), v) for k, v in api.items() if drawn.get(k) != v})
        yield tab
    finally:
        tab.close()


SNAP_JS = r"""(function () {
  var T = window.__t, out = {};
  var ROLES = ['name', 'summary', 'effect', 'state', 'count', 'state-reason', 'logging-only', 'back-on',
               'cannot-switch', 'all-off-lock', 'if-off', 'bypass'];
  T.qa('#hook-list article[data-hook-id]').forEach(function (a) {
    var id = a.getAttribute('data-hook-id'), r = {roles: {}};
    ROLES.forEach(function (n) {
      var e = T.q('[data-role="' + n + '"]', a);
      r.roles[n] = e ? {text: T.text(e), raw: e.textContent, visible: T.visible(e), codes: e.querySelectorAll('code').length} : null;
    });
    r.attrState = a.getAttribute('data-state');
    r.hiddenAttr = a.hasAttribute('hidden');
    r.visible = T.visible(a);
    var sec = a.closest('section');
    r.category = sec ? sec.getAttribute('data-category') : null;
    var sw = T.q('[data-role="switch"]', a);
    r.sw = sw ? {tag: sw.tagName, type: sw.type, roleAttr: sw.getAttribute('role'), checked: sw.checked,
                 disabled: sw.disabled, visible: T.visible(sw)} : null;
    var kp = T.q('button[data-action="keep"]', a);
    r.keep = kp ? {text: T.text(kp), disabled: kp.disabled, visible: T.visible(kp)} : null;
    r.details = T.qa('[data-role="details"]', a).map(function (e) { return {text: T.text(e), visible: T.visible(e)}; });
    r.examples = T.qa('[data-role="example"]', a).map(function (e) { return {text: T.text(e), visible: T.visible(e)}; });
    r.codes = T.qa('code', a).length;
    out[id] = r;
  });
  return out;
})()"""


def snap(tab):
    return tab.ev(SNAP_JS)


def shown(rec, role):
    """The text of a role's element if it is on screen, else None."""
    item = rec["roles"].get(role)
    return item["text"] if item and item["visible"] else None


def top(tab, selector):
    """(exists, visible, text, hidden attr) of a top-of-page element."""
    return tab.ev("(function(){var e=document.querySelector(%s); if(!e) return null; return {visible: window.__t.visible(e),"
                  "text: window.__t.text(e), hidden: e.hasAttribute('hidden')};})()" % json.dumps(selector))


def top_text(tab, selector):
    item = top(tab, selector)
    expect(item is not None, "the page has no", selector)
    return item["text"]


def top_visible(tab, selector):
    item = top(tab, selector)
    return bool(item and item["visible"])


def article_sel(hook_id, sub=""):
    return 'article[data-hook-id="{}"] {}'.format(hook_id, sub).strip()


def wait_state(tab, hook_id, state, timeout=10):
    tab.wait("(function(){var a=document.querySelector('article[data-hook-id=\"%s\"]'); return !!a && a.getAttribute('data-state')==="
             "'%s';})()" % (hook_id, state), timeout, "{} to be {}".format(hook_id, state))


def fixture_catalog(mutate=None):
    cat = kit.make_catalog()
    if mutate:
        mutate(cat)
    return cat


def hook_of(cat, hook_id):
    return [h for h in cat["hooks"] if h["id"] == hook_id][0]


def state_variety(tree):
    """on, off (own note), kept-off, not-working (script not executable), not-connected, outside, all in one tree."""
    tree.put_note("git-guard", "until {}\n".format(kit.now_i() + 3600))
    tree.put_note("doc-guard", "keep\n")
    os.chmod(tree.p("hooks/phase-guard.sh"), 0o644)


def real_tree(tree):
    copy_real_tree(tree)


def real_catalog():
    with open(os.path.join(kit.ROOT, "hooks", "catalog.json")) as handle:
        return json.load(handle)


def no_csp_or_console_problems(tab):
    csp = tab.ev("window.__csp")
    expect(not csp, "CSP violations:", csp)
    errors = [e for e in tab.console if "favicon" not in e[1]]
    expect(not errors, "console errors:", errors[:5])


def luminance_js():
    return r"""
    var cv=document.createElement('canvas'); cv.width=cv.height=1; var cx=cv.getContext('2d',{willReadFrequently:true});
    function rgba(c){cx.clearRect(0,0,1,1); cx.fillStyle='#000'; cx.fillStyle=c; cx.fillRect(0,0,1,1); var d=cx.getImageData(0,0,1,1).data; return [d[0],d[1],d[2],d[3]/255];}
    function lum(c){var v=c.slice(0,3).map(function(x){x/=255; return x<=0.03928?x/12.92:Math.pow((x+0.055)/1.055,2.4);}); return 0.2126*v[0]+0.7152*v[1]+0.0722*v[2];}
    function bgOf(el){var layers=[]; for(var n=el;n&&n.nodeType===1;n=n.parentElement){var c=rgba(getComputedStyle(n).backgroundColor); if(c[3]>0) layers.push(c); if(c[3]>=1) break;}
      var base=[255,255,255]; layers.reverse().forEach(function(c){base=[0,1,2].map(function(i){return c[i]*c[3]+base[i]*(1-c[3]);});}); return base;}
    """


def block_fifo(tree):
    folder = os.path.join(tree.projects, "-p")
    os.makedirs(folder, exist_ok=True)
    os.mkfifo(os.path.join(folder, "blocker.jsonl"))

def write_refusals(tree):
    def line(tool, script, dated=True):
        text = "PreToolUse:Bash hook error: [/h/.claude/hooks/run-hook.sh /h/.claude/hooks/{}]: blocked: x".format(script)
        entry = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool, "is_error": True, "content": text}]}}
        if dated:
            entry["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 3600))
        return json.dumps(entry)
    rows = ["g%d" % i for i in range(5)]
    lines = [line(t, "git-guard.sh") for t in rows] + [line("d1", "doc-guard.sh"), line("d2", "doc-guard.sh")]
    lines += [line("m%d" % i, "mystery.sh") for i in range(3)] + [line("u1", "git-guard.sh", False), line("u2", "git-guard.sh", False)]
    os.makedirs(os.path.join(tree.projects, "-p"), exist_ok=True)
    with open(os.path.join(tree.projects, "-p", "s.jsonl"), "w") as handle:
        handle.write("\n".join(lines) + "\n")
