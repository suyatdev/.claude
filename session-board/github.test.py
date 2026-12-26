#!/usr/bin/env python3
"""Tests for session-board/github.py, the one request to GitHub that tells the board which pull requests are open
and which are finished.
Run: /usr/bin/python3 -I session-board/github.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 1 ("Pull request"), Contract 4 (the table of limits) and, in Tests, the
point on the merge count. Plan: docs/superpowers/plans/2026-12-24-session-board.md, Part 4D; brief: .claude/tmp/sb/4d.md.

The four tests of the plan's table carry its words; the rest say what the table has no row for. The `gh` here is
always a fake script from `fake_tool`, in a temporary folder and passed in through `Tools`; the real one is never
started, and nothing is asked of GitHub. TEST_ONLY=<part of a name> runs only those; such a run never writes a
receipt. A missing github.py turns the whole suite red (ModuleNotFoundError).

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import copy
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
# `-I` keeps this script's folder off sys.path; it is appended, never put in front. hooks/lib is collect.py's to add.
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
import stage  # noqa: E402
import github  # noqa: E402
import collect  # noqa: E402

expect = kit.expect
test = kit.test

J = os.path.join
REPO = "example/watched-repo"
OWNER, NAME = "example", "watched-repo"
SIX_FIELDS = ["closedAt", "createdAt", "headRefName", "isDraft", "mergedAt", "state"]
LIMIT = 15
SMALL_LIMIT = 0.3
QUICK = 3.0  # a call that has to give up must be back within this
FULL = 100
# fixtures/pulls.json, read as epoch seconds (checked against `date -u -j -f`)
PULL_1 = stage.Pull("feat/example-1", "open", True, 1798205273, None)
PULL_2 = stage.Pull("feat/example-2", "open", True, 1797978480, None)
MERGED_3 = stage.Pull("feat/example-3", "merged", False, 1798060398, 1798069629)
MERGED_4 = stage.Pull("feat/example-4", "merged", False, 1798048408, 1798052967)
MERGED_5 = stage.Pull("feat/example-5", "merged", False, 1798041131, 1798055837)
CLOSED_6 = stage.Pull("feat/example-6", "closed", True, 1794002915, 1794084881)
RECORDED = stage.Pulls((PULL_1, PULL_2), (MERGED_3, MERGED_4, MERGED_5, CLOSED_6), False)


# ------------------------------------------------------------------ builders

@contextlib.contextmanager
def scratch():
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-github-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def recorded():
    return kit.fixture("pulls")


def encoded(answer):
    return answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8")


def fake_gh(root, answer=b"", rc=0, nap=0):
    """A `gh` that notes each call, writes the arguments it got (each ends in a zero byte, `$0` first) beside itself,
    waits `nap` seconds, then prints `answer` and exits with `rc`."""
    path = J(root, "gh")
    with open(path + ".out", "wb") as out:
        out.write(encoded(answer))
    body = ('echo called >> "$0.calls"\n'
            'printf "%s\\0" "$0" "$@" > "$0.args"\n'
            + ("sleep {}\n".format(nap) if nap else "")
            + 'cat "$0.out"\n'
            'exit {}'.format(rc))
    return kit.fake_tool(path, body)


def tools_for(gh):
    return collect.Tools("/nonexistent/claude", gh, "/nonexistent/git")


def read_with(answer, rc=0, nap=0):
    """What github.read gives for a gh that answers like this."""
    with scratch() as root:
        return github.read(tools_for(fake_gh(root, answer, rc, nap)), REPO)


def recorded_args(gh):
    with open(gh + ".args", "rb") as handle:
        return [part.decode("utf-8") for part in handle.read().split(b"\0")[:-1]]


def lists_of(answer):
    repository = answer["data"]["repository"]
    return repository["open"]["nodes"], repository["any"]["nodes"]


def changed(edit):
    """A copy of the recorded answer, after `edit(open_nodes, any_nodes)` has changed the copy."""
    answer = recorded()
    edit(*lists_of(answer))
    return answer


def open_nodes(count):
    base = lists_of(recorded())[0][0]
    nodes = []
    for number in range(count):
        node = copy.deepcopy(base)
        node["headRefName"] = "feat/many-{}".format(number)
        nodes.append(node)
    return nodes


@contextlib.contextmanager
def patched(**values):
    before = {name: getattr(github, name) for name in values}
    for name, value in values.items():
        setattr(github, name, value)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(github, name, value)


# ------------------------------------------------------------------ the plan's table

@test("asks once, by full path, and never for a title, a text, a number, an address or an author")
def _asks_once():
    with scratch() as root:
        gh = fake_gh(root, recorded())
        github.read(tools_for(gh), REPO)
        with open(gh + ".calls") as handle:
            expect(handle.read().split() == ["called"], "gh was started more than once, or not at all")
        args = recorded_args(gh)
        expect(args[0] == gh and os.path.isabs(args[0]), "not run by its full path:", args[:1])
        expect(args[1:3] == ["api", "graphql"], "the call is `gh api graphql`:", args[1:3])
        rest = args[3:]
        expect(len(rest) == 6 and rest[0::2] == ["-f"] * 3, "three -f pairs and nothing else:", len(rest))
        pairs = dict(item.split("=", 1) for item in rest[1::2])
        expect(sorted(pairs) == ["name", "owner", "query"], "the variables are query, owner and name:", sorted(pairs))
        expect(pairs["owner"] == OWNER and pairs["name"] == NAME, "the repo is split at its slash")
        query = pairs["query"]
        expect(OWNER not in query and NAME not in query, "owner and name stand inside the query text")
        expect("$owner" in query and "$name" in query, "the query does not use its variables")
        first = re.search(r"\bopen\s*:\s*pullRequests", query)
        second = re.search(r"\bany\s*:\s*pullRequests", query)
        expect(first and second and first.start() < second.start(), "the two aliases are open, then any")
        expect(len(re.findall(r"states\s*:\s*\[?\s*OPEN\s*\]?", query)) == 1 and query.count("states") == 1,
               "only the first list is limited to open ones")
        expect(len(re.findall(r"first\s*:\s*100\b", query)) == 2, "each list asks for the newest 100")
        order = r"orderBy\s*:\s*\{\s*field\s*:\s*CREATED_AT\s*,\s*direction\s*:\s*DESC\s*\}"
        expect(len(re.findall(order, query)) == 2, "each list is ordered newest first")
        blocks = re.findall(r"nodes\s*\{([^}]*)\}", query)
        expect(len(blocks) == 2 and all(sorted(block.split()) == SIX_FIELDS for block in blocks),
               "each node asks for exactly the six fields:", blocks)
        for word in ("title", "body", "number", "url", "author", "login", "permalink", "updatedAt", "id"):
            expect(not re.search(r"\b{}\b".format(word), query), "the query asks for", word)


@test("the recorded answer becomes open and finished ones, in seconds")
def _recorded_answer():
    got = read_with(recorded())
    expect(got == RECORDED, "got", got)
    expect(all(type(pull.created) is int for pull in got.open + got.finished), "a time is a whole number")
    expect(all(type(pull.finished) is int for pull in got.finished), "a finished time is a whole number")
    expect(isinstance(got.open, tuple) and isinstance(got.finished, tuple), "the lists are tuples")

    def strip(open_list, any_list):
        for node in open_list + any_list:
            del node["updatedAt"]

    expect(read_with(changed(strip)) == RECORDED, "updatedAt is not one of the fields asked for")


@test("an open one older than the newest 100 counts, and 100 open ones are a full list")
def _older_and_full():
    def only_in_first(open_list, _any_list):
        extra = copy.deepcopy(open_list[0])
        extra["headRefName"] = "feat/only-open"
        open_list.append(extra)

    got = read_with(changed(only_in_first))
    expect([pull.branch for pull in got.open] == ["feat/example-1", "feat/example-2", "feat/only-open"],
           "the one that only the first list holds is there:", got.open)
    expect(got.finished == RECORDED.finished and not got.full, "the finished ones do not change")

    def many(count):
        return lambda open_list, any_list: (open_list.__setitem__(slice(None), open_nodes(count)),
                                           any_list.__setitem__(slice(None), []))

    full = read_with(changed(many(FULL)))
    expect(full.full is True and len(full.open) == FULL and full.finished == (), "100 nodes are a full list:", full.full)
    short = read_with(changed(many(FULL - 1)))
    expect(short.full is False and len(short.open) == FULL - 1, "99 nodes are not a full list")


@test("a failed exit, errors in the answer, a missing field or no answer in time is None")
def _failures():
    expect(read_with(recorded(), rc=1) is None, "a failed exit with a good answer")
    expect(read_with(b"", rc=1) is None, "a failed exit with no answer")
    expect(read_with({"errors": [{"message": "x"}]}) is None, "errors only")
    with_errors = recorded()
    with_errors["errors"] = [{"message": "x"}]
    expect(read_with(with_errors) is None, "errors beside a good answer")
    for number, which in ((0, "open"), (0, "any"), (1, "any")):
        for field in SIX_FIELDS:
            def drop(open_list, any_list, number=number, which=which, field=field):
                del (open_list if which == "open" else any_list)[number][field]

            expect(read_with(changed(drop)) is None, "a node of", which, number, "without", field)
    began = time.time()
    with patched(GITHUB_SECONDS=SMALL_LIMIT):
        expect(read_with(recorded(), nap=30) is None, "no answer in time")
    expect(time.time() - began < QUICK, "it gave up after", time.time() - began, "seconds")


# ------------------------------------------------------------------ what the table has no row for

@test("limit: gh gets 15 seconds")
def _limit():
    expect(github.GITHUB_SECONDS == LIMIT, github.GITHUB_SECONDS)


@test("run and Tools are the ones of collect.py")
def _shared_with_collect():
    expect(github.run is collect.run and github.Tools is collect.Tools, "github.py has its own run or Tools")


@test("a field of the wrong kind, an unknown state or a time that does not fit is None")
def _wrong_kinds():
    first_open = lambda open_list, _any: open_list[0]  # noqa: E731
    merged = lambda _open, any_list: any_list[1]  # noqa: E731
    bad = [
        (first_open, "state", "REOPENED"), (first_open, "state", "open"), (first_open, "state", None),
        (first_open, "state", 7), (merged, "state", "FOO"),
        (first_open, "isDraft", "false"), (first_open, "isDraft", 1), (first_open, "isDraft", None),
        (first_open, "headRefName", 5), (first_open, "headRefName", None), (first_open, "headRefName", ["x"]),
        (first_open, "createdAt", None), (first_open, "createdAt", 1798205273), (first_open, "createdAt", ""),
        (first_open, "createdAt", "2026-12-25T13:27:53+00:00"), (first_open, "createdAt", "2026-12-25 13:27:53Z"),
        (first_open, "createdAt", "2026-12-25T13:27:53.250Z"), (first_open, "createdAt", "2026-12-25T13:27Z"),
        (first_open, "createdAt", "2026-13-25T13:27:53Z"), (first_open, "createdAt", "2026-12-25T25:27:53Z"),
        (first_open, "createdAt", "2026-12-25T13:27:53Zjunk"), (first_open, "createdAt", " 2026-12-25T13:27:53Z"),
        (first_open, "createdAt", "\uff12\uff10\uff12\uff16-12-25T13:27:53Z"),  # full-width digits
        (merged, "mergedAt", None), (merged, "mergedAt", "yesterday"), (merged, "mergedAt", 1798069629),
        (merged, "closedAt", 5),
    ]
    for pick, field, value in bad:
        def edit(open_list, any_list, pick=pick, field=field, value=value):
            pick(open_list, any_list)[field] = value

        expect(read_with(changed(edit)) is None, "{} = {!r}".format(field, value))

    def closed_without_time(_open, any_list):
        any_list[-1]["closedAt"] = None

    expect(read_with(changed(closed_without_time)) is None, "a closed one needs closedAt")


@test("no data, no repository, no list or not JSON is None, and an empty list is not")
def _shapes():
    # the last kind is nested too deep for json, which then raises a RecursionError, not a ValueError
    answers = [b"[" * 100000, b"", b"not json", b"[]", b"null", b'"x"', b"7", {}, {"data": None}, {"data": {}},
               {"data": {"repository": None}}, {"data": {"repository": {}}}, {"data": {"repository": []}},
               {"data": {"repository": {"open": {"nodes": []}}}}, {"data": {"repository": {"any": {"nodes": []}}}}]
    for answer in answers:
        expect(read_with(answer) is None, "answer", str(answer)[:40])
    for key in ("open", "any"):
        for broken in (None, {}, {"nodes": None}, {"nodes": {}}, {"nodes": "x"}, {"nodes": [None]},
                       {"nodes": [[]]}, {"nodes": ["x"]}):
            answer = recorded()
            answer["data"]["repository"][key] = broken
            expect(read_with(answer) is None, key, broken)
    mixed = changed(lambda open_list, any_list: open_list.append(any_list[1]))
    expect(read_with(mixed) is None, "a merged one in the list of open ones")
    empty = recorded()
    empty["data"]["repository"]["open"]["nodes"] = []
    empty["data"]["repository"]["any"]["nodes"] = []
    expect(read_with(empty) == stage.Pulls((), (), False), "two empty lists are an answer")
    one_bad = changed(lambda _open, any_list: any_list.append(None))
    expect(read_with(one_bad) is None, "one bad node anywhere spoils the whole answer")


@test("a missing program, or one that cannot run, is None and never an exception")
def _cannot_run():
    expect(github.read(tools_for("/nonexistent/gh"), REPO) is None, "missing")
    with scratch() as root:
        plain = J(root, "gh")
        with open(plain, "w") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(plain, 0o644)
        expect(github.read(tools_for(plain), REPO) is None, "not executable")
        expect(github.read(tools_for(root), REPO) is None, "a folder")


@test("times are read as UTC, whatever zone the Mac is in")
def _utc():
    before = os.getenv("TZ")
    try:
        for zone, offset in (("America/New_York", 18000), ("Asia/Kolkata", -19800), ("UTC", 0)):
            os.environ["TZ"] = zone
            time.tzset()
            expect(time.timezone == offset, "the zone did not change:", zone, time.timezone)
            expect(read_with(recorded()) == RECORDED, "in zone", zone)
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


@test("nothing is printed or logged, whatever fails")
def _silent():
    records = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record)

    root_logger = logging.getLogger()
    level, handler = root_logger.level, Catch()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG)
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            read_with(recorded())
            read_with(recorded(), rc=1)
            read_with(b"not json")
            read_with({"errors": [{"message": "x"}]})
            github.read(tools_for("/nonexistent/gh"), REPO)
    finally:
        root_logger.removeHandler(handler)
        root_logger.setLevel(level)
    expect(out.getvalue() == "" and err.getvalue() == "", "printed:", out.getvalue(), err.getvalue())
    expect(records == [], "logged:", [record.getMessage() for record in records])


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("github")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
