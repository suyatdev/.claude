"""Is a request the board's own, and what does it ask? The fixed answers, the `Refusal` that carries one, each check of
Contract 6's table as a function of its own (in the table's order: host, login, path, method, token, origin, type, size,
fields), and the rules for the fields of a POST. A check takes what it reads as arguments, never a handler or a server,
and either returns or raises `Refusal`; none of them opens a socket, asks the engine or writes the log. The checks, the
error object and the headers are copied from hooks/dashboard/server.py, not imported.

Spec: docs/features/session-board.md, Contract 6, Security.
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import hmac
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl

from store import Config

HOST, MAX_BODY, MAX_NOTE = "127.0.0.1", 1024, 200
EVENTS = "/api/events"
ROUTES = {"/": "GET", "/api/links": "GET", EVENTS: "GET", "/api/pin": "POST", "/api/link": "POST", "/api/focus": "POST"}
POST_FIELDS = {"/api/pin": ("id", "order"), "/api/link": ("id", "card"), "/api/focus": ("text",)}
FORWARDED = ("tailscale-", "x-forwarded-")
JSON_TYPES = (["application/json"], ["application/json", "charset=utf-8"])

FORBIDDEN = (403, "forbidden", "This request was not sent by the board's own page.")
NOT_FOUND = (404, "not_found", "There is nothing at that address.")
NO_METHOD = (405, "method_not_allowed", "That address does not accept this kind of request.")
NOT_JSON = (415, "bad_content_type", "The request must be sent as application/json.")
TOO_LARGE = (413, "too_large", "The request needs a Content-Length of at most 1 KiB.")
BAD_FIELDS = (400, "bad_request", "That request does not hold the fields this address needs.")
BAD_REQUEST = (400, "bad_request", "That request could not be understood.")
TOO_MANY = (503, "too_many_streams", "Too many pages are open.")
INTERNAL = (500, "internal_error", "The board hit an unexpected problem.")


class Refusal(Exception):
    def __init__(self, answer: Tuple[int, str, str], why: Optional[str]) -> None:
        Exception.__init__(self, answer[1])
        self.status, self.code, self.message = answer
        self.why = why  # the word in the log line; None for an answer that is not logged here


# ------------------------------------------------------------------ the headers

def values(headers: Any, name: str) -> List[str]:
    getter = getattr(headers, "get_all", None)  # on a request cut off or refused it can be a plain dict
    return list(getter(name) or []) if getter is not None else []


def names(headers: Any) -> List[str]:
    return [str(name).lower() for name in headers.keys()]


# ------------------------------------------------------------------ the checks, in the order of the table

def check_host(headers: Any, config: Config, port: int) -> str:
    hosts = values(headers, "Host")
    if len(hosts) == 1 and hosts[0] in (config.host, "{}:{}".format(HOST, port)):
        return hosts[0]
    raise Refusal(FORBIDDEN, "host")


def check_login(headers: Any, host: str, config: Config) -> None:
    if host == config.host:
        ok = values(headers, "Tailscale-User-Login") == [config.login]
    else:
        ok = not any(name.startswith(FORWARDED) for name in names(headers))
    if not ok:
        raise Refusal(FORBIDDEN, "login")


def check_path(path: str) -> None:
    if path not in ROUTES:
        raise Refusal(NOT_FOUND, "path")


def check_method(path: str, command: str) -> None:
    if command != ROUTES[path]:
        raise Refusal(NO_METHOD, "method")


def check_token(headers: Any, path: str, query: str, token: str) -> None:
    if path == EVENTS:
        given = [value for key, value in parse_qsl(query, keep_blank_values=True) if key == "t"]
    else:
        given = values(headers, "X-Board-Token")
    if len(given) != 1 or not hmac.compare_digest(given[0].encode("utf-8"), token.encode("ascii")):
        raise Refusal(FORBIDDEN, "token")


def check_origin(headers: Any, host: str) -> None:
    if values(headers, "Origin") != ["http://" + host]:
        raise Refusal(FORBIDDEN, "origin")


def check_type(headers: Any) -> None:
    types = values(headers, "Content-Type")
    parts = [part.strip().lower() for part in types[0].split(";")] if len(types) == 1 else []
    if parts not in JSON_TYPES:
        raise Refusal(NOT_JSON, "type")


def check_size(headers: Any) -> int:
    """The number of bytes the body says it has; the reading of them is the caller's."""
    lengths = values(headers, "Content-Length")
    if values(headers, "Transfer-Encoding") or len(lengths) != 1 or re.fullmatch("[0-9]+", lengths[0]) is None:
        raise Refusal(TOO_LARGE, "size")
    digits = lengths[0].lstrip("0") or "0"
    if len(digits) > len(str(MAX_BODY)) or int(digits) > MAX_BODY:
        raise Refusal(TOO_LARGE, "size")
    return int(digits)


# ------------------------------------------------------------------ what a POST may hold

def _is_text(value: Any) -> bool:
    return type(value) is str and value != ""


def _is_order(value: Any) -> bool:
    return value is None or (type(value) is list and all(type(item) is str for item in value))


def _is_card(value: Any) -> bool:
    return value is None or type(value) is bool or _is_text(value)


def _is_note(value: Any) -> bool:
    return type(value) is str and len(value) <= MAX_NOTE and value.splitlines() in ([], [value])


FIELD_RULES = {"id": _is_text, "order": _is_order, "card": _is_card, "text": _is_note}


def _no_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError("a doubled key")
        found[key] = value
    return found


def check_fields(path: str, body: bytes) -> Dict[str, Any]:
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (ValueError, RecursionError):
        data = None
    wanted = POST_FIELDS[path]
    if type(data) is not dict or set(data) != set(wanted) or not all(FIELD_RULES[name](data[name]) for name in wanted):
        raise Refusal(BAD_FIELDS, "fields")
    return data
