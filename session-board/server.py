"""The session board's web server: the page, the names of the feature cards, one stream of the board, three writes.

    /usr/bin/python3 session-board/server.py

It listens on 127.0.0.1 only. Every request goes through the same checks, in the order of Contract 6's table (host, login,
path, method, token, origin, type, size, fields); the first that fails answers `{"error", "message"}` and writes one
`refused code= why=` line to the log, and nothing is asked of the engine. The checks, the error object and the headers are
copied from hooks/dashboard/server.py, not imported; they are in checks.py, and the reading of a page's bytes is in
wire.py. Python's own request handling is replaced where it would answer with HTML or print private text: the request is
read against one deadline, and no error reaches standard error.

Fail direction: a request that is cut off or not whole in time gets no answer and no log line; a page that has gone
(`wire.Gone`: an error of the page's own socket) is no error; any other error, an `OSError` of the board's own too,
is logged as its type, file and line and answered as 500, or, once an answer has begun, only ends it. A bad config or a
taken port is logged and ends with 0 (a restart cannot fix it), any other failure to start with 1. SIGTERM and SIGINT
end it with 0 as soon as the port is taken, also while the engine is still starting.

Spec: docs/features/session-board.md, Contract 6, Security, Observability, "Running it".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import contextlib
import errno
import json
import math
import os
import secrets
import select
import signal
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Set

import store
import watch
from checks import (BAD_REQUEST, EVENTS, HOST, INTERNAL, TOO_MANY, Refusal, check_fields, check_host, check_login,
                    check_method, check_origin, check_path, check_size, check_token, check_type)
from collect import TOOLS, Tools
from desk import error_place
from engine import Engine
from model import Refused
from reads import reads_for
from store import Config, Log
from wire import Gone, Reader, Writer, has_gone, limit

PORT, BEAT, MAX_STREAMS = 8424, 25, 8
TOKEN_PLACE, NONCE_PLACE = "__BOARD_TOKEN__", "__CSP_NONCE__"
READ_LIMIT = 10  # seconds for a whole request: line, headers and body
SEND_LIMIT = 10  # seconds a page may take nothing before it has gone
MAX_LINE = 65536
DIR_MODE = 0o700
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
REFUSED_WHY = {400: "fields", 404: "card"}  # what a `Refused` from the engine is logged as; its 500 is logged by the engine
HTML_TYPE, JSON_TYPE = "text/html; charset=utf-8", "application/json; charset=utf-8"
STREAM_TYPE = "text/event-stream; charset=utf-8"
API_CSP = "default-src 'none'; frame-ancestors 'none'"
PAGE_CSP = ("default-src 'none'; script-src 'nonce-{n}'; style-src 'nonce-{n}'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


# ------------------------------------------------------------------ the request handler

def _empty(end: socket.socket) -> None:
    while True:
        try:
            if not end.recv(4096):
                return
        except BlockingIOError:
            return


def _poke(end: socket.socket) -> None:
    """The listener: one byte without waiting. A full pair already says "look"; a closed one means the page is gone."""
    with contextlib.suppress(OSError):
        end.send(b"x")


class Handler(BaseHTTPRequestHandler):
    server_version = "Board"
    sys_version = ""
    server: "BoardServer"

    def setup(self) -> None:
        self.connection = self.request
        self.rfile = Reader(self.connection, time.monotonic() + READ_LIMIT)
        self.wfile = Writer(self.connection, SEND_LIMIT)
        self.requestline, self.command, self.headers = "", "", {}  # what Python's own error answers read before a parse
        self._answered = False  # an answer has begun: an error can no longer turn it into a 500

    def finish(self) -> None:
        pass  # the stock one flushes and closes files this handler never made, and can raise when the page has gone

    def log_message(self, *args: Any) -> None:
        pass  # a request line can carry things nobody wants in a log

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        self._refuse(Refusal(BAD_REQUEST, "request"))

    def handle(self) -> None:
        self.close_connection = True
        try:
            self._serve()
        except Gone:
            pass  # cut off, too slow, or the page has gone: nobody is left to answer
        except Exception as exc:
            self.server.oops(exc)
            if not self._answered:
                with contextlib.suppress(Gone):
                    self._send_json(INTERNAL[0], {"error": INTERNAL[1], "message": INTERNAL[2]})

    def _serve(self) -> None:
        line = self.rfile.readline(MAX_LINE + 1)
        if not line or self.rfile.cut:
            raise Gone()
        if len(line) > MAX_LINE:
            self.send_error(400)
            return
        self.raw_requestline = line
        if not self.parse_request():
            return
        if self.rfile.cut:
            raise Gone()
        try:
            self._route()
        except Refusal as refusal:
            self._refuse(refusal)

    # -------- answers
    def _head(self, status: int, content_type: str, csp: str, length: Optional[int]) -> None:
        self._answered = True
        self.request_version = self.protocol_version  # parse_request leaves HTTP/0.9, and then no head is written at all
        self.send_response(status)
        headers = [("Content-Type", content_type), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                   ("X-Frame-Options", "DENY"), ("Content-Security-Policy", csp)]
        for name, value in headers + ([] if length is None else [("Content-Length", str(length))]):
            self.send_header(name, value)
        self.end_headers()

    def _send(self, status: int, body: bytes, content_type: str, csp: str = API_CSP) -> None:
        self._head(status, content_type, csp, len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), JSON_TYPE)

    def _refuse(self, refusal: Refusal) -> None:
        if refusal.why is not None:
            self.server.log.line("refused", code=refusal.status, why=refusal.why)
        self._send_json(refusal.status, {"error": refusal.code, "message": refusal.message})

    # -------- the checks, in the order of the table
    def _read_body(self) -> bytes:
        count = check_size(self.headers)
        body = self.rfile.read(count)
        if len(body) < count:
            raise Gone()
        return body

    def _route(self) -> None:
        config, token = self.server.config, self.server.token
        host = check_host(self.headers, config, self.server.port)
        check_login(self.headers, host, config)
        path, _mark, query = self.path.partition("?")
        check_path(path)
        check_method(path, self.command)
        if path.startswith("/api/"):
            check_token(self.headers, path, query, token)
        if self.command == "POST":
            check_origin(self.headers, host)
            check_type(self.headers)
            self._write(path, check_fields(path, self._read_body()))
        elif path == "/":
            self._page()
        elif path == EVENTS:
            self._events()
        else:
            self._send_json(200, {"cards": list(self.server.engine.offered())})

    # -------- what the routes do
    def _page(self) -> None:
        nonce = secrets.token_urlsafe(16)
        page = self.server.page.replace(TOKEN_PLACE, self.server.token).replace(NONCE_PLACE, nonce)
        self._send(200, page.encode("utf-8"), HTML_TYPE, PAGE_CSP.format(n=nonce))

    def _write(self, path: str, fields: Dict[str, Any]) -> None:
        engine = self.server.engine
        try:
            if path == "/api/pin":
                engine.drop(fields["id"], fields["order"])
            elif path == "/api/link":
                engine.choose(fields["id"], fields["card"])
            else:
                engine.note(fields["text"])
        except Refused as refused:
            raise Refusal((refused.status, refused.code, refused.message), REFUSED_WHY.get(refused.status)) from None
        self._send_json(200, {"ok": True})

    def _events(self) -> None:
        server, engine = self.server, self.server.engine
        if not server.take_place():
            raise Refusal(TOO_MANY, "streams")
        with contextlib.ExitStack() as undo:
            undo.callback(server.give_place)
            wake, poke = socket.socketpair()
            undo.callback(wake.close)
            undo.callback(poke.close)
            wake.setblocking(False)
            poke.setblocking(False)
            if not server.join_stream(poke):
                raise Gone()
            undo.callback(server.leave_stream, poke)
            undo.callback(engine.listen(lambda: _poke(poke)))  # before the snapshot, or a change in between is lost
            engine.page_opened()
            undo.callback(engine.page_closed)  # only after page_opened returned: else it would close another page's count
            first = json.dumps(engine.snapshot())
            self._head(200, STREAM_TYPE, API_CSP, None)
            self._event("board", first)
            self._follow(wake)

    def _event(self, name: str, data: str) -> None:
        self.wfile.write("event: {}\ndata: {}\n\n".format(name, data).encode("ascii"))

    def _follow(self, wake: socket.socket) -> None:
        """Until the page or the server ends: the newest object after each poke, and a beat every BEAT seconds after the
        last beat (or the start), however many objects were sent in between.
        `select.poll`, not `select.select`, which raises for a socket number of 1,024 or more."""
        server, page = self.server, self.connection
        limit(page, SEND_LIMIT)
        poller = select.poll()
        poller.register(page.fileno(), select.POLLIN)
        poller.register(wake.fileno(), select.POLLIN)
        due = time.monotonic() + BEAT
        while not server.ending:
            ready = dict(poller.poll(math.ceil(max(0.0, due - time.monotonic()) * 1000)))
            if page.fileno() in ready and has_gone(page, ready[page.fileno()]):
                return
            if wake.fileno() in ready:
                _empty(wake)
                if not server.ending:
                    self._event("board", json.dumps(server.engine.snapshot()))
            if time.monotonic() >= due:
                self._event("beat", "ok")
                due = time.monotonic() + BEAT


# ------------------------------------------------------------------ the server

class BoardServer(ThreadingHTTPServer):
    request_queue_size = 128  # Python's 5 turns callers away when many come at once or the Mac is busy

    def __init__(self, engine: Engine, config: Config, log: Log, port: int, page: str) -> None:
        self.engine, self.config, self.log, self.page = engine, config, log, page
        self.token = secrets.token_urlsafe(32)
        self.ending = False
        self._lock = threading.Lock()
        self._places = 0
        self._streams: Set[socket.socket] = set()
        ThreadingHTTPServer.__init__(self, (HOST, port), Handler)
        self.port = self.server_address[1]

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)  # not HTTPServer's, which asks the network for this machine's name

    def take_place(self) -> bool:
        with self._lock:
            if self._places >= MAX_STREAMS:
                return False
            self._places += 1
            return True

    def give_place(self) -> None:
        with self._lock:
            self._places -= 1

    def join_stream(self, poke: socket.socket) -> bool:
        """False when the server is ending: the stream must not begin."""
        with self._lock:
            if self.ending:
                return False
            self._streams.add(poke)
            return True

    def leave_stream(self, poke: socket.socket) -> None:
        with self._lock:
            self._streams.discard(poke)

    def end_streams(self) -> None:
        with self._lock:
            self.ending = True
            streams = list(self._streams)
        for poke in streams:
            _poke(poke)

    def shutdown(self) -> None:
        self.end_streams()
        ThreadingHTTPServer.shutdown(self)

    def server_close(self) -> None:
        self.end_streams()
        ThreadingHTTPServer.server_close(self)

    def oops(self, exc: BaseException) -> None:
        kind, name, line = error_place(exc)
        self.log.line("error", type=kind, file=name, line=line)

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]  # the stock one prints a traceback, with private text, to standard error
        if exc is not None:
            self.oops(exc)


def make_server(engine: Engine, config: Config, log: Log, port: int = PORT) -> BoardServer:
    """The page is read first: a page that cannot be read is a failure to start, and no port is taken for it."""
    with open(PAGE, "rb") as handle:
        page = handle.read().decode("utf-8")
    return BoardServer(engine, config, log, port, page)


# ------------------------------------------------------------------ the program

def _private_dir(path: str) -> None:
    os.makedirs(path, mode=DIR_MODE, exist_ok=True)
    os.chmod(path, DIR_MODE)


def _stop_on_signals(server: BoardServer) -> None:
    def stop(_number: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()  # shutdown in the serving thread would wait for itself
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, stop)


def _serve(engine: Engine, config: Config, log: Log) -> int:
    try:
        server = make_server(engine, config, log, PORT)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        log.line("stopped", why="port_taken")
        return 0
    try:
        _stop_on_signals(server)
        engine.start()
        server.serve_forever()
    finally:
        server.server_close()
    return 0


def _run(config: Config, tools: Tools, folder: str, log: Log) -> int:
    _private_dir(folder)
    _private_dir(os.path.join(folder, store.JUDGES_DIR))  # else it is watched only from the next read on
    engine = Engine(config, folder, reads_for(config, tools), log)
    try:
        return _serve(engine, config, log)
    finally:
        engine.stop()


def main(tools: Tools = TOOLS) -> int:
    os.umask(0o077)
    watch.raise_file_limit()
    folder = store.state_dir()
    log = Log(folder)
    try:
        config = store.load_config(folder)
    except store.Stop as stop:
        log.line("stopped", why=stop.why, field=stop.field)
        return 0
    try:
        return _run(config, tools, folder, log)
    except Exception as exc:
        kind, name, line = error_place(exc)
        log.line("error", type=kind, file=name, line=line)
        return 1


if __name__ == "__main__":
    sys.exit(main())
