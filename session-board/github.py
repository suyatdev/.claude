"""The one request the board makes to GitHub: which pull requests of the watched repo are open, and which have
finished. One `gh api graphql` call with two lists of the newest 100 pull requests, six fields each; an answer in
which anything does not fit is no answer at all, so a half-read list never reaches the board.

Spec: docs/features/session-board.md, Contract 1 ("Pull request") and Contract 4 (the limits). Standard library
only, Python 3.9.
"""

import calendar
import json
import re
import time
from typing import Any, Optional, Tuple

from collect import Tools, run
from stage import Pull, Pulls

GITHUB_SECONDS = 15
FULL = 100  # GitHub's list of open ones was cut here
FIELDS = "state isDraft headRefName createdAt closedAt mergedAt"
NEWEST = "first: %d, orderBy: {field: CREATED_AT, direction: DESC}" % FULL
QUERY = ("query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { "
         "open: pullRequests(" + NEWEST + ", states: OPEN) { nodes { " + FIELDS + " } } "
         "any: pullRequests(" + NEWEST + ") { nodes { " + FIELDS + " } } } }")
STATES = {"OPEN": "open", "MERGED": "merged", "CLOSED": "closed"}
TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class _Odd(Exception):
    """A node of the answer that does not fit."""


def _seconds(value: Any) -> int:
    if not isinstance(value, str) or not TIME_RE.fullmatch(value):
        raise _Odd()
    return calendar.timegm(time.strptime(value, TIME_FORMAT))  # timegm reads the time as UTC, in any zone


def _maybe_seconds(value: Any) -> Optional[int]:
    return None if value is None else _seconds(value)


def _pull(node: Any) -> Pull:
    if not isinstance(node, dict):
        raise _Odd()
    word, draft, branch = node["state"], node["isDraft"], node["headRefName"]
    if not isinstance(word, str) or word not in STATES or type(draft) is not bool or not isinstance(branch, str):
        raise _Odd()
    state = STATES[word]
    created = _seconds(node["createdAt"])
    merged, closed = _maybe_seconds(node["mergedAt"]), _maybe_seconds(node["closedAt"])
    finished = merged if state == "merged" else closed if state == "closed" else None
    if state != "open" and finished is None:
        raise _Odd()
    return Pull(branch, state, draft, created, finished)


def _nodes(repository: Any, key: str) -> Tuple[Pull, ...]:
    nodes = repository[key]["nodes"]
    if not isinstance(nodes, list):
        raise _Odd()
    return tuple(_pull(node) for node in nodes)


def _parse(raw: bytes) -> Optional[Pulls]:
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or "errors" in data:
            return None
        repository = data["data"]["repository"]
        if not isinstance(repository, dict):
            return None
        opened, anything = _nodes(repository, "open"), _nodes(repository, "any")
    except (ValueError, RecursionError, KeyError, TypeError, _Odd):
        return None
    if any(pull.state != "open" for pull in opened):
        return None
    finished = tuple(pull for pull in anything if pull.state != "open")
    return Pulls(opened, finished, len(opened) >= FULL)


def read(tools: Tools, repo: str) -> Optional[Pulls]:
    """`repo` is `owner/name`; both parts travel as variables, never inside the query text."""
    owner, _, name = repo.partition("/")
    out = run([tools.gh, "api", "graphql", "-f", "query=" + QUERY, "-f", "owner=" + owner, "-f", "name=" + name],
              GITHUB_SECONDS)
    return None if out is None else _parse(out)
