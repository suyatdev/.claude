#!/usr/bin/env python3
"""Tests for session-board/page_join.py, which puts the page's script files into the page when the server starts.
Run: /usr/bin/python3 -I session-board/page_join.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, "Parts and versions", Contract 9 (first lines) and "Security".
Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 6, "Part 6A2: the page in several files".

What is pinned here:
  * `read_page(path)` puts the files of `PARTS` that lie beside `path` in the place of the line `__PAGE_SCRIPT__`, in the
    order of `PARTS`, once, each on lines of its own and unchanged; a page without the place is returned byte for byte;
  * a page or a part that cannot be joined safely raises, and its message names the file at fault: a missing or unreadable
    part, a part with `</script` or `<!--` or one of the server's three places, a place twice or not on a line of its own;
  * `server.main` reads the page through it before a port is taken, so a missing part is one `error` line and exit 1;
  * the page that ships (`BOARD_PAGE_UNDER_TEST`, or `index.html` beside this suite) holds the place and no other code, and
    every `page_*.js` of its folder is in `PARTS`.

Each test works on small files of its own in a folder from `tempfile.mkdtemp`, but for the real page, which is only read.
No Chrome. A missing page_join.py turns each test red by name and never stops the suite.

This file must itself run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
Standard library only. Run with -I, so Python does not add this folder to sys.path: the suite adds it itself, at the END of
the path.
"""

import contextlib
import glob
import json
import os
import re
import resource
import shutil
import signal
import socket
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
import server_kit as sk  # noqa: E402
import page_kit as pk  # noqa: E402
import collect  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402
from testkit import expect, test  # noqa: E402

Fail = kit.Fail
J = os.path.join
PLACE = "__PAGE_SCRIPT__"
SERVER_PLACES = ("__CSP_NONCE__", "__BOARD_TOKEN__")
PAGE = "<!DOCTYPE html>\n<script nonce=\"__CSP_NONCE__\">\n'use strict';\n" + PLACE + "\nstart();\n</script>\n"
BEFORE, AFTER = PAGE.split(PLACE + "\n")
PAGE_NAME = "the_board.html"
KNOWN_ORDER = ("page_words.js", "page_draw.js", "page_note.js", "page_live.js")  # the plan's order; later parts stand between
SMALL_LIMIT = 512  # open files `main` may start with; it raises the limit and the suite puts the old one back
MAIN_LIMIT = 15.0  # seconds `server.main` may take to return when it must not serve
CALLS_BODY = 'echo x >> "$0.calls"\n'
START_CONFIG = {"v": 1, "host": sk.NAME, "login": sk.LOGIN, "repo": sk.REPO, "ranking": False}


# ------------------------------------------------------------------ small helpers

def joiner():
    """The module under test, loaded when a test needs it: red, saying so, when page_join.py is not there."""
    try:
        import page_join
    except ImportError as err:
        raise Fail("page_join.py is missing: {}".format(err))
    return page_join


@contextlib.contextmanager
def folder_of_files(page=PAGE, parts=None, page_name=PAGE_NAME):
    """A new folder with the page in it as `page_name` and each of `parts` ({name: text or bytes}) beside it; gone afterwards.
    Yields (folder, path of the page)."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="page-join-"))
    try:
        put(folder, page_name, page)
        for name, text in (parts or {}).items():
            put(folder, name, text)
        yield folder, J(folder, page_name)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def put(folder, name, text):
    with open(J(folder, name), "wb") as handle:
        handle.write(text if isinstance(text, bytes) else text.encode("utf-8"))


def part_text(name, extra=""):
    return "// {}\nvar {} = 1;\n{}".format(name, name.replace(".js", "").replace("page_", "v_"), extra)


def failure(fn):
    """The text of the error `fn` raises; red when it returns."""
    try:
        fn()
    except Exception as err:  # the type is free: OSError, ValueError
        return str(err)
    raise Fail("it returned a page; it must raise")


def lines_of_parts(texts):
    return [line for text in texts for line in text.split("\n") if line != ""]


def check_stands_between(joined, texts):
    """The text before and after the place is as it was, the parts' lines stand in it in order, once, each on a line
    of its own and unchanged, and nothing else does."""
    expect(joined.startswith(BEFORE), "the text before the place changed:", joined[:80])
    expect(joined.endswith("\n" + AFTER), "the text after the place changed, or `start();` is not on a line of its own:", joined[-60:])
    expect(PLACE not in joined, "the place is still in the page")
    body = joined[len(BEFORE):len(joined) - len(AFTER)]
    found = [line for line in body.split("\n") if line != ""]
    expect(found == lines_of_parts(texts), "between the two the lines are not those of the parts, in order:", found)


# ------------------------------------------------------------------ the join

ZETA = "// zeta\nvar zeta = '\u2261 \\1 \\g<0> $&';\n// zeta ends with a comment and no line end"
ALPHA = "// alpha\nvar alpha = 1;\n"
MID = "// mid\nvar mid = 2;\n// mid ends with a comment and no line end"
OTHER = "// other\nvar other = 3;\n"
ORDERED = ("page_zeta.js", "page_alpha.js", "page_mid.js")  # not their order by name


@test("join: the parts stand in the page in their order, once")
def _order():
    pj = joiner()
    parts = {"page_zeta.js": ZETA, "page_alpha.js": ALPHA, "page_mid.js": MID, "page_other.js": OTHER}
    with folder_of_files(parts=parts) as (_folder, path):
        with sk.patched(pj, PARTS=ORDERED):
            joined = pj.read_page(path)
    check_stands_between(joined, [ZETA, ALPHA, MID])
    expect("var other" not in joined, "a page_*.js that is not in PARTS is in the page")
    expect("\u2261 \\1 \\g<0> $&" in joined, "a part's own characters changed:", joined)


@test("join: a page without the place is returned as it is")
def _no_place():
    pj = joiner()
    raw = ("<!DOCTYPE html>\r\n<p>caf\u00e9 \u2261</p>\r\n<script>\r\n'use strict';\r\nstart();\r\n</script>\r\n").encode("utf-8")
    with folder_of_files(page=raw) as (_folder, path):
        got = pj.read_page(path)
    expect(type(got) is str, "read_page returned", type(got))
    expect(got.encode("utf-8") == raw, "the page changed:", got.encode("utf-8")[:100], "from", raw[:100])


# ------------------------------------------------------------------ a part that is not there

@contextlib.contextmanager
def keeping_process_state():
    """`main` sets the umask, the limit of open files and two signal handlers: the suite puts the old values back."""
    umask = os.umask(0o022)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    handlers = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(SMALL_LIMIT, soft), hard))
    try:
        yield
    finally:
        os.umask(umask)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        for number, handler in handlers.items():
            signal.signal(number, handler)


class Recorder:
    """Stands in for `BoardServer`: notes that it was called, and ends the start instead of serving."""
    calls = []

    def __init__(self, *args):
        Recorder.calls.append(args)
        raise RuntimeError("recorded")


def start_with(home, page_path, port):
    """`server.main` with a good config, this page and port, and a `BoardServer` that only records. Returns
    (exit code, lines of the log, standard output and error, the calls of the two fake tools, the BoardServer calls)."""
    state = store.state_dir()
    os.makedirs(state, 0o700, exist_ok=True)
    with open(J(state, store.CONFIG_FILE), "w", encoding="utf-8") as handle:
        json.dump(dict(START_CONFIG, folders=[J(home, "main")]), handle)
    claude = kit.fake_tool(J(home, "bin", "claude"), CALLS_BODY)
    gh = kit.fake_tool(J(home, "bin", "gh"), CALLS_BODY)
    tools = collect.Tools(claude, gh, kit.GIT)
    out, err = sk.Noise(), sk.Noise()
    real = sys.stdout, sys.stderr
    Recorder.calls = []
    sys.stdout, sys.stderr = out, err
    try:
        with keeping_process_state(), sk.patched(server, PAGE=page_path, PORT=port, BoardServer=Recorder):
            code = sk.within(lambda: server.main(tools), MAIN_LIMIT, "main")
    finally:
        sys.stdout, sys.stderr = real
    try:
        with open(J(state, store.LOG_FILE), encoding="utf-8") as handle:
            said = [line.split()[1:] for line in handle.read().splitlines()]
    except FileNotFoundError:
        said = []
    asked = [path for path in (claude, gh) if os.path.exists(path + ".calls")]
    return code, said, out.getvalue() + err.getvalue(), asked, list(Recorder.calls)


@test("join: a part that is missing raises, and the server does not start")
def _missing():
    pj = joiner()
    names = ("page_one.js", "page_gone.js")
    with folder_of_files(parts={"page_one.js": part_text("page_one.js")}) as (_folder, path):
        with sk.patched(pj, PARTS=names):
            message = failure(lambda: pj.read_page(path))
            expect("page_gone.js" in message, "the message does not name the part:", message)
            expect("page_one.js" not in message, "the message names a part that is there:", message)
    with folder_of_files(parts={"page_one.js": part_text("page_one.js"), "page_gone.js": b"\xff\xfe// not utf-8\n"}) as (_f, path):
        with sk.patched(pj, PARTS=names):
            message = failure(lambda: pj.read_page(path))
            expect("page_gone.js" in message, "a part that is not UTF-8: the message does not name it:", message)
    with kit.home() as home, folder_of_files(parts={"page_one.js": part_text("page_one.js"), "page_gone.js": part_text("page_gone.js")}) as (_f, path):
        with sk.patched(pj, PARTS=names):
            code, said, noise, asked, calls = start_with(home, path, sk.free_port())
        expect(len(calls) == 1, "control: with every part there, the program must get as far as the server; it called it", len(calls), "times")
        expect(code == 1 and noise == "" and len(said) == 1 and said[0][0] == "error", "control: the stop is one error line", code, said, noise)
    with kit.home() as home, folder_of_files(parts={"page_one.js": part_text("page_one.js")}) as (_f, path):
        port = sk.free_port()
        with sk.patched(pj, PARTS=names):
            code, said, noise, asked, calls = start_with(home, path, port)
        expect(code == 1, "a part that is missing: the program returned", code)
        expect(len(said) == 1 and said[0][0] == "error", "a failure to start must be exactly one error line in the log:", said)
        expect(noise == "", "something was printed:", noise)
        expect(calls == [], "a BoardServer was made, so a port was taken, before the page was read:", len(calls))
        expect(asked == [], "the engine read something before the page was read:", asked)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))


# ------------------------------------------------------------------ a part or a page that would break the page

BAD_TEXT = ("</script", "</SCRIPT", "</Script", "<!--", "__CSP_NONCE__", "__BOARD_TOKEN__", PLACE)
THREE = ("page_a.js", "page_b.js", "page_c.js")
NOT_ON_ITS_OWN = ("'use strict'; " + PLACE, PLACE + " start();", "var place = \"" + PLACE + "\";", "// " + PLACE)


@test("join: a part that would end the script, or holds a place of the server, raises")
def _unsafe():
    pj = joiner()
    parts = {name: part_text(name) for name in THREE}
    with folder_of_files(parts=parts) as (_folder, path):
        with sk.patched(pj, PARTS=THREE):
            expect(isinstance(pj.read_page(path), str), "control: three clean parts must join")
    for bad in BAD_TEXT:
        for at in (0, len(THREE) - 1):
            name = THREE[at]
            broken = dict(parts, **{name: part_text(name, "var s = '{}';\n".format(bad))})
            with folder_of_files(parts=broken) as (_folder, path):
                with sk.patched(pj, PARTS=THREE):
                    message = failure(lambda: pj.read_page(path))
            expect(name in message, repr(bad), "in", name, ": the message does not name the part:", message)
            others = [other for other in THREE if other != name and other in message]
            expect(not others, repr(bad), "in", name, ": the message names parts that are clean:", others)
    twice = PAGE.replace(PLACE + "\n", PLACE + "\n" + PLACE + "\n")
    cases = [("the place twice", twice)]
    cases += [("the place in a line with other text: " + line, PAGE.replace(PLACE, line)) for line in NOT_ON_ITS_OWN]
    for what, page in cases:
        with folder_of_files(page=page, parts=parts) as (_folder, path):
            with sk.patched(pj, PARTS=THREE):
                message = failure(lambda: pj.read_page(path))
        expect(PAGE_NAME in message, what, ": the message does not name the page:", message)


# ------------------------------------------------------------------ the page that ships

@test("join: the real page has one script, and every page_*.js of the folder is in it")
def _real_page():
    pj = joiner()
    path = pk.PAGE_PATH
    folder = os.path.dirname(path)
    expect(os.path.isfile(path), "the page is missing at", path)
    with open(path, "rb") as handle:
        raw = handle.read().decode("utf-8")
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", raw, re.S | re.I)
    expect(len(scripts) == 1 and len(re.findall(r"</script", raw, re.I)) == 1, "index.html must hold one script, not", len(scripts))
    own = [line.strip() for line in scripts[0].splitlines() if line.strip()]
    expect(own == ["'use strict';", PLACE, "start();"], "the script of index.html must hold only 'use strict';, the place and start();, not", own)
    expect(raw.count(PLACE) == 1, "the place must be in index.html once, not", raw.count(PLACE))
    on_disk = sorted(os.path.basename(found) for found in glob.glob(J(folder, "page_*.js")))
    expect(on_disk == sorted(pj.PARTS) and len(set(pj.PARTS)) == len(pj.PARTS),
           "PARTS and the page_*.js of the folder must be the same set: PARTS", list(pj.PARTS), "folder", on_disk)
    known = [name for name in KNOWN_ORDER if name in pj.PARTS]
    expect(known == list(KNOWN_ORDER) and [pj.PARTS.index(name) for name in known] == sorted(pj.PARTS.index(name) for name in known),
           "PARTS must hold", list(KNOWN_ORDER), "in this order (parts that are added stand between them), not", list(pj.PARTS))
    joined = pj.read_page(path)
    expect(PLACE not in joined, "the place is still in the page")
    expect(len(re.findall(r"<script\b", joined, re.I)) == 1 and len(re.findall(r"</script", joined, re.I)) == 1,
           "the joined page must hold one <script and one </script")
    at = -1
    for name in pj.PARTS:
        with open(J(folder, name), "rb") as handle:
            text = handle.read().decode("utf-8").strip()
        expect(joined.count(text) == 1, name, "must stand in the joined page once, not", joined.count(text))
        expect(joined.index(text) > at, name, "does not stand after the part before it")
        at = joined.index(text)
    expect(pk.page_source() == joined, "page_kit.page_source() is not what read_page returns")
    files = pk.page_files()
    expect([name for name, _lines in files] == [os.path.basename(path)] + list(pj.PARTS), "page_files lists", files)
    for name, count in files:
        with open(J(folder, name), "rb") as handle:
            expect(count == len(handle.read().decode("utf-8").splitlines()), name, "has", count, "lines in page_files; they differ")


# ------------------------------------------------------------------ the server serves it

SERVED = {"page_x.js": "// part x\nvar x = 1;\n", "page_y.js": "// part y\nvar y = 2;\n"}
SERVED_PAGE = ("<!DOCTYPE html><html><head><style nonce=\"__CSP_NONCE__\">body{margin:0}</style></head><body>\n"
               "<script nonce=\"__CSP_NONCE__\">\n'use strict';\nvar BOARD_TOKEN = \"__BOARD_TOKEN__\";\n" + PLACE + "\nstart();\n</script></body></html>\n")


@test("join: the server serves the joined page")
def _served():
    pj = joiner()
    seen = {}

    def make(engine, config, log, port):
        seen["page_there"] = os.path.exists(server.PAGE)
        for name, text in SERVED.items():
            put(os.path.dirname(server.PAGE), name, text)
        return server.make_server(engine, config, log, port)
    with sk.patched(pj, PARTS=tuple(SERVED)):
        with sk.board(page=SERVED_PAGE, make=make) as running:
            reply = running.get("/")
    expect(seen.get("page_there") is True, "the page's file was not there when the server was made")
    expect(reply.status == 200, "GET / answered", reply.status)
    text = reply.text
    expect(PLACE not in text, "the place is still in the page that is served")
    for name, body in SERVED.items():
        expect(text.count(body.strip()) == 1, name, "must stand in the served page once, not", text.count(body.strip()))
    expect(text.index("var x = 1;") < text.index("var y = 2;"), "the parts are not in order")
    expect(running.token in text and "__BOARD_TOKEN__" not in text, "the token is not put in, or its place is left")
    found = re.search(r"'nonce-([^']+)'", reply.h("content-security-policy") or "")
    expect(found is not None, "no nonce in the policy:", reply.h("content-security-policy"))
    expect("__CSP_NONCE__" not in text and text.count('nonce="{}"'.format(found.group(1))) == 2,
           "the nonce of the policy must be on the script and on the style")


if __name__ == "__main__":
    rc = kit.main("page_join")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
