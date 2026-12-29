"""Puts the page's script files into the page when the server starts.

index.html holds the one line `__PAGE_SCRIPT__` where its script goes; the files of `PARTS`, which lie beside the page,
stand there in that order, so the browser still gets one page with one script. A page without the line is returned as it is.

Fail direction: any doubt raises, with a message that names the file, so the server does not start and the log says so
(Contract 9): a part that is missing or not UTF-8, a part that would end the script or holds a place of the server, and a
place that is there twice or not on a line of its own.

Spec: docs/features/session-board.md, "Parts and versions", Contract 9.
Runs on Python 3.9 (the system python3) and later: standard library only.
"""

import os
from typing import List

PLACE = "__PAGE_SCRIPT__"
PARTS = ("page_words.js", "page_draw.js", "page_note.js", "page_moves.js", "page_menu.js", "page_live.js")
PLACES = ("__CSP_NONCE__", "__BOARD_TOKEN__", PLACE)  # the server's own, and this file's
ENDS_SCRIPT = ("</script", "<!--")  # in any case of letters


def _read(path: str) -> str:
    with open(path, "rb") as handle:  # an OSError names the file by itself
        raw = handle.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("{}: is not UTF-8 text".format(os.path.basename(path))) from None


def _check_part(name: str, text: str) -> None:
    lower = text.lower()
    for word in ENDS_SCRIPT:
        if word in lower:
            raise ValueError("{}: holds {}, which a part of the script may not".format(name, word))
    for word in PLACES:
        if word in text:
            raise ValueError("{}: holds {}, which a part of the script may not".format(name, word))


def _line_end(page: str, at: int) -> int:
    """Where the line that ends at `at` is over: after its line end, or at `at` when there is none."""
    for end in ("\r\n", "\n"):
        if page.startswith(end, at):
            return at + len(end)
    return at


def read_page(path: str) -> str:
    page = _read(path)
    if PLACE not in page:
        return page
    name = os.path.basename(path)
    if page.count(PLACE) != 1:
        raise ValueError("{}: {} is there more than once".format(name, PLACE))
    at = page.index(PLACE)
    after = at + len(PLACE)
    next_line = _line_end(page, after)
    starts_line = at == 0 or page[at - 1] == "\n"
    ends_line = next_line > after or after == len(page)
    if not (starts_line and ends_line):
        raise ValueError("{}: {} is not on a line of its own".format(name, PLACE))
    folder = os.path.dirname(os.path.abspath(path))
    texts: List[str] = []
    for part in PARTS:
        text = _read(os.path.join(folder, part))
        _check_part(part, text)
        texts.append(text if text.endswith("\n") else text + "\n")
    return page[:at] + "".join(texts) + page[next_line:]
