"""How bytes come from and go to one page of the session board, and when that page has gone. Nothing here knows a header,
a route, the engine or the log.

`Reader` and `Writer` are what the request handler reads from and writes to. An error of the page's own socket (a reset,
a closed connection, a timeout, a deadline that has passed) is one `Gone`; an error of any other kind is not turned into
anything, so the caller can tell a page that has gone from a fault of the board's own. The limits come in as arguments:
the module that owns them reads them when it makes a reader or a writer.

Spec: docs/features/session-board.md, Contract 6, Observability.
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import select
import socket
import time


class Gone(Exception):
    """The request ends here with no answer and no line: the page has gone, was cut off, or was not whole in time."""


def limit(sock: socket.socket, seconds: float) -> None:
    """The page's socket takes at most `seconds` for its next call."""
    try:
        sock.settimeout(seconds)
    except OSError:
        raise Gone() from None


class Reader:
    """What the request handler reads from. One deadline for the whole request; `cut` says that the peer ended
    before a line or the body was whole, which the header parser alone cannot tell from a request that ended."""

    def __init__(self, sock: socket.socket, deadline: float) -> None:
        self._sock = sock
        self._deadline = deadline
        self._buffer = b""
        self.cut = False

    def _more(self) -> bool:
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise Gone()
        limit(self._sock, left)
        try:
            chunk = self._sock.recv(65536)
        except OSError:
            raise Gone() from None
        if not chunk:
            self.cut = True
            return False
        self._buffer += chunk
        return True

    def _take(self, count: int) -> bytes:
        taken, self._buffer = self._buffer[:count], self._buffer[count:]
        return taken

    def readline(self, size: int = -1) -> bytes:
        while True:
            end = self._buffer.find(b"\n", 0, None if size < 0 else size)
            if end >= 0:
                return self._take(end + 1)
            if 0 <= size <= len(self._buffer):
                return self._take(size)
            if not self._more():
                return self._take(len(self._buffer))

    def read(self, count: int) -> bytes:
        while len(self._buffer) < count and self._more():
            pass
        return self._take(count)


class Writer:
    def __init__(self, sock: socket.socket, seconds: float) -> None:
        self._sock = sock
        self._seconds = seconds  # how long one write may take

    def write(self, data: bytes) -> int:
        limit(self._sock, self._seconds)
        try:
            self._sock.sendall(data)
        except OSError:
            raise Gone() from None
        return len(data)

    def flush(self) -> None:
        pass


def has_gone(sock: socket.socket, events: int) -> bool:
    """For a page's socket that `select.poll` reported with `events`: has the page closed it?"""
    if events & (select.POLLHUP | select.POLLERR | select.POLLNVAL):
        return True
    try:
        return not sock.recv(4096)  # a readable connection that gives no bytes was closed
    except OSError:
        raise Gone() from None
