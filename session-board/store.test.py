#!/usr/bin/env python3
"""Tests for session-board/store.py: config.json, state.json, the judges folder and board.log, all private files.
Run: /usr/bin/python3 -I session-board/store.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 5 up to "The judge hook", and "Observability". Plan:
docs/superpowers/plans/2026-12-24-session-board.md, Part 4A.

Each test is named as in the plan's table; the ones with no row there carry the same style of name. TEST_ONLY=<part
of a name> runs only those; such a run never writes a receipt. A missing store.py turns the whole suite red
(ModuleNotFoundError). Checks that need a folder to refuse writes are left out as root, who is never refused.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import contextlib
import copy
import json
import os
import pathlib
import re
import shutil
import stat
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
# `-I` keeps this script's folder off sys.path; it is appended, never put in front.
sys.path.append(_HERE)

import testkit as kit  # noqa: E402
import store  # noqa: E402

expect = kit.expect
test = kit.test

NOW = 1798052400
IS_ROOT = os.geteuid() == 0
MISSING = object()
LIMIT_DEFAULT = 1000000
UMASKS = (0, 0o077, 0o777)
ID_RE = re.compile(r"[A-Za-z0-9]{6}\Z")
CARD = ("cards", "k7Qm2x")
RANK = ("ranking",)
J = os.path.join


# ------------------------------------------------------------------ builders
def clock():
    return NOW + 0.4


def _rm(path):
    if os.path.isdir(path) and not os.path.islink(path):
        os.chmod(path, 0o700)
        for name in os.listdir(path):
            _rm(J(path, name))
        os.rmdir(path)
    else:
        os.unlink(path)


@contextlib.contextmanager
def scratch():
    """A new empty folder from tempfile.mkdtemp(), removed afterwards even when a test left it unreadable."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="board-store-"))
    try:
        yield root
    finally:
        try:
            _rm(root)
        except OSError:
            shutil.rmtree(root, ignore_errors=True)


@contextlib.contextmanager
def umask(value):
    before = os.umask(value)
    try:
        yield
    finally:
        os.umask(before)


@contextlib.contextmanager
def patched(owner, name, value):
    before = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, before)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def names(folder):
    return sorted(os.listdir(folder))


def read_bytes(path):
    return pathlib.Path(path).read_bytes()


def put(path, data, perm=0o600):
    with open(path, "wb") as handle:
        handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    os.chmod(path, perm)


def lines(folder, name="board.log"):
    return read_bytes(J(folder, name)).decode("utf-8").splitlines()


def parse(line):
    parts = line.split(" ")
    return int(parts[0]), parts[1], dict(item.split("=", 1) for item in parts[2:])


def fails(call, kind=OSError):
    try:
        call()
    except kind:
        return True
    return False


def touch(kind, folder):
    if kind == "save":
        store.save_state(folder, store.fresh())
    else:
        store.Log(folder, clock).line("read", n=1)


def example_state():
    return {
        "v": 1, "reset_at": None, "focus": "Phone layout before Friday",
        "cards": {
            "k7Qm2x": {"name": "phone layout", "job": None, "pid": 4321, "started": 1797966000000,
                       "sessions": ["0b1f0c9e-1111-4222-8333-444455556666"], "folder_said": "old-notes",
                       "link": {"card": "phone-layout", "over": None}, "named": "phone layout", "pin": 2, "gone": None},
            "p3Zw9d": {"name": "search filters", "job": "a1b2c3", "pid": None, "started": 1797966100000,
                       "sessions": [], "folder_said": None, "link": {"card": False, "over": "phone-layout"},
                       "named": None, "pin": None, "gone": 1798000000},
        },
        "ranking": {"order": ["k7Qm2x"], "given": {"focus": "1d07", "k7Qm2x": "9f2c"}, "open": [], "last": "ok",
                    "at": 1798050900, "day": "2026-12-23", "calls": 4, "tokens": 8808},
    }


def with_value(state, path, value):
    out = copy.deepcopy(state)
    cursor = out
    for key in path[:-1]:
        cursor = cursor[key]
    if value is MISSING:
        del cursor[path[-1]]
    else:
        cursor[path[-1]] = value
    return out


INT_OR_NULL_BAD, TEXT_LIST_BAD = (MISSING, "1", True, 1.5), (MISSING, "a", [1], None, [None])
INT_BAD = INT_OR_NULL_BAD + (None,)
WRONG = {  # path -> values that each make the example state invalid
    ("v",): (MISSING, 2, 0, True, 1.0, "1", None), ("reset_at",): (MISSING, "x", True, 1.5),
    ("focus",): (MISSING, 5, None), ("cards",): (MISSING, [], None), ("ranking",): (MISSING, [], None, "x"),
    CARD: ("x", [], None), CARD + ("name",): (MISSING, 5, None), CARD + ("job",): (MISSING, 5, True),
    CARD + ("pid",): INT_OR_NULL_BAD, CARD + ("started",): INT_BAD,
    CARD + ("sessions",): (MISSING, "a", [1], [None], None, [["a"]]),
    CARD + ("folder_said",): (MISSING, 5, True), CARD + ("named",): (MISSING, 5),
    CARD + ("link",): (MISSING, "x", [], {"card": "a"}, {"over": None}, {"card": True, "over": None},
                       {"card": 0, "over": None}, {"card": 1, "over": None}, {"card": None, "over": None},
                       {"card": "a", "over": 5}, {"card": False, "over": False}),
    CARD + ("pin",): (MISSING, 0, -1, True, 1.0, "1"), CARD + ("gone",): INT_OR_NULL_BAD, RANK + ("at",): INT_OR_NULL_BAD,
    RANK + ("last",): (MISSING, "bogus", 5, False), RANK + ("day",): (MISSING, 5, True),
    RANK + ("given",): (MISSING, [], None, {"a": 5}, {"a": None}), RANK + ("order",): TEXT_LIST_BAD,
    RANK + ("open",): TEXT_LIST_BAD, RANK + ("calls",): INT_BAD, RANK + ("tokens",): INT_BAD,
}
RIGHT = {  # path -> values that each leave it valid; the "extra" paths are keys the board does not know
    ("reset_at",): (None, 1798000000), ("focus",): ("",), ("cards",): ({},), CARD + ("job",): (None, "a1b2c3"),
    CARD + ("pid",): (None, 7), CARD + ("sessions",): ([], ["a", "b"]), CARD + ("folder_said",): (None, "x"),
    CARD + ("link",): (None, {"card": False, "over": "x"}, {"card": "a", "over": None}), CARD + ("named",): (None,),
    CARD + ("pin",): (None, 1, 9), CARD + ("gone",): (None, 1798000000),
    RANK + ("last",): (None, "ok", "failed", "unused"), RANK + ("at",): (None, 5), RANK + ("day",): (None,),
    RANK + ("given",): ({},), RANK + ("order",): ([],), RANK + ("open",): (["a"],), RANK + ("calls",): (0,),
    RANK + ("tokens",): (0,), ("extra",): ("x", {"a": [1]}), CARD + ("extra",): ("x",), RANK + ("extra",): (5,),
}


def valid_config(**changes):
    out = {"v": 1, "host": "desk.example.ts.net", "login": "you@example.com", "repo": "example/watched-repo",
           "folders": ["~/code/watched-repo", "~/.worktrees/watched-repo"], "ranking": True}
    out.update(changes)
    return {key: value for key, value in out.items() if value is not MISSING}


def stopped(folder):
    try:
        store.load_config(folder)
    except store.Stop as stop:
        return stop
    raise kit.Fail("load_config did not stop")


def settle(raw, label):
    """A state.json holding `raw` is set aside: .bad has the old bytes at 0600, the fresh state is returned and kept."""
    with scratch() as root:
        folder = J(root, "state")
        os.mkdir(folder, 0o700)
        put(J(folder, "state.json"), raw, 0o644)
        expect(store.load_state(folder, NOW) == store.fresh(NOW), label, "must return a fresh state")
        bad = J(folder, "state.json.bad")
        expect(read_bytes(bad) == raw, label, ".bad does not hold the old bytes")
        expect(mode(bad) == 0o600 and mode(J(folder, "state.json")) == 0o600, label, "modes", oct(mode(bad)))
        expect(store.load_state(folder, NOW + 500) == store.fresh(NOW) and read_bytes(bad) == raw, label, "second load")


def write_record(folder, name, mtime):
    os.makedirs(J(folder, "judges"), exist_ok=True)
    put(J(folder, "judges", name), b"")
    os.utime(J(folder, "judges", name), (mtime, mtime))


# ------------------------------------------------------------------ config
@test("config: the spec's example loads, and ~ becomes the home folder")
def _():
    with kit.home() as home, scratch() as folder:
        put(J(folder, "config.json"), json.dumps(valid_config()))
        got = store.load_config(folder)
        want = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo",
                            (home + "/code/watched-repo", home + "/.worktrees/watched-repo"), True)
        expect(got == want, got)
        expect(store.Config._fields == ("host", "login", "repo", "folders", "ranking"), store.Config._fields)
        expect(type(got.folders) is tuple and got.ranking is True, "types", got)
        put(J(folder, "config.json"), json.dumps(valid_config(ranking=False)))
        expect(store.load_config(folder).ranking is False, "ranking false")
        # normalised, no trailing slash; "~" alone is the home folder; fields the board does not know are ignored
        put(J(folder, "config.json"), json.dumps(valid_config(folders=["~/code//x/../y/", "~", "/opt//x/", "/"], later="x")))
        expect(store.load_config(folder).folders == (home + "/code/y", home, "/opt/x", "/"), store.load_config(folder))
        expect(store.state_dir() == home + "/.local/state/session-board", "state_dir", store.state_dir())
        with scratch() as other:
            os.environ["HOME"] = other
            expect(store.state_dir() == other + "/.local/state/session-board", "state_dir looks the home up at each call")


@test("config: missing, not JSON, a list, another v and each wrong or missing field stop with their word")
def _():
    texts = (MISSING, "", 5, None, True, ["a"], {"a": 1})
    folders = (MISSING, [], "x", None, 5, ["~/a", 5], [""], ["relative/path"], [None], ["/ok", "rel"], {"a": "/x"},
               [["/x"]], ["~/a", True])
    cases = [(json.dumps(valid_config(v=value)), "config_version", "v") for value in (MISSING, 2, 0, True, 1.0, "1", None, [1])]
    cases += [(text, "config_type", "config.json") for text in ("[]", "5", "null", '"x"', "true", "[1, 2]")]
    cases += [(raw, "config_unreadable", "config.json") for raw in (
        "", "{", "nope", b"\xff\xfe", b'{"v": 1, "host": "\xff"}', json.dumps(valid_config())[:-1])]
    for field, values in (("host", texts), ("login", texts), ("repo", texts), ("folders", folders),
                          ("ranking", (MISSING, 1, 0, "true", None, [], {}, 1.0))):
        cases += [(json.dumps(valid_config(**{field: value})), "config_type", field) for value in values]
    with kit.home(), scratch() as folder:
        path = J(folder, "config.json")
        for raw, why, field in cases:
            put(path, raw)
            stop = stopped(folder)
            expect(isinstance(stop, Exception) and (stop.why, stop.field) == (why, field), raw, "gave", stop.why, stop.field)
        os.unlink(path)
        expect((stopped(folder).why, stopped(folder).field) == ("config_unreadable", "config.json"), "missing file")
        expect(stopped(J(folder, "nowhere")).why == "config_unreadable", "missing folder")
        if not IS_ROOT:
            put(path, json.dumps(valid_config()), 0)
            expect((stopped(folder).why, stopped(folder).field) == ("config_unreadable", "config.json"), "no permission")
            os.unlink(path)
        # the version first, then the fields in the order host, login, repo, folders, ranking
        put(path, json.dumps(valid_config(v=2, host=5)))
        expect(stopped(folder).field == "v", "v first")
        wrong = (("host", 5), ("login", 5), ("repo", 5), ("folders", []), ("ranking", 1))
        for index, (first, _value) in enumerate(wrong):
            put(path, json.dumps(valid_config(**dict(wrong[index:]))))
            expect(stopped(folder).field == first, "the first wrong field is", first, stopped(folder).field)


@test("config: str(Stop) shows only the two fixed words, never a value from the file")
def _():
    secret = "SECRET-VALUE-4711"
    files = [("{\"v\": 1, \"host\": \"" + secret + "\"\xff}").encode("latin-1"), ("{" + secret).encode("utf-8"),
             json.dumps([secret]), json.dumps(valid_config(v=secret, host=secret)), json.dumps(valid_config(host=[secret])),
             json.dumps(valid_config(folders=["relative/" + secret])), json.dumps(valid_config(ranking=secret))]
    with kit.home(), scratch() as folder:
        for raw in files:
            put(J(folder, "config.json"), raw)
            stop = stopped(folder)
            expect(stop.why in str(stop) and stop.field in str(stop), "str(Stop) must name why and field:", str(stop))
            expect(secret not in str(stop) and secret not in repr(stop), "a value from the file is in the message", raw[:20])


# ------------------------------------------------------------------ state
@test("state: a missing file is a fresh state without a notice")
def _():
    with scratch() as root:
        folder = J(root, "state")
        expect(store.load_state(folder, NOW) == store.fresh(None), "a missing folder")
        os.mkdir(folder, 0o700)
        got = store.load_state(folder, NOW)
        expect(got == store.fresh(None) and got["reset_at"] is None, "reset_at must be None", got)
        expect(not os.path.exists(J(folder, "state.json.bad")), "nothing is set aside")


@test("state: fresh has every key of the spec's object, and new objects at each call")
def _():
    want = {"v": 1, "reset_at": None, "focus": "", "cards": {},
            "ranking": {"order": [], "given": {}, "open": [], "last": None, "at": None, "day": None, "calls": 0, "tokens": 0}}
    expect(store.fresh() == want, store.fresh())
    expect(store.fresh(5) == dict(want, reset_at=5), "reset_at is the argument")
    first = store.fresh()
    first["cards"]["x"] = first["ranking"]["given"]["a"] = 1
    first["ranking"]["order"].append("a")
    first["ranking"]["open"].append("a")
    expect(store.fresh() == want, "a change to one fresh state shows in the next", store.fresh())


@test("state: the spec's example comes back as it was saved")
def _():
    with scratch() as root:
        folder = J(root, "state")
        saved = example_state()
        store.save_state(folder, saved)
        expect(saved == example_state(), "save_state changed its argument")
        got = store.load_state(folder, NOW)
        expect(got == example_state(), got)
        expect(got["cards"]["p3Zw9d"]["link"]["card"] is False, "card false must stay false")
        for link in (None, {"card": False, "over": None}):
            changed = with_value(example_state(), CARD + ("link",), link)
            store.save_state(folder, changed)
            expect(store.load_state(folder, NOW) == changed, link)
        expect(names(folder) == ["state.json"], names(folder))


@test("state: not JSON, another v or any wrong type is set aside, and the notice survives a restart")
def _():
    deep = (b"[" * 100000 + b"]" * 100000, b'{"a":' * 100000 + b"1" + b"}" * 100000)  # RecursionError, not an answer
    for raw in (b"", b"{", b"not json", b"\xff\xfe\x00", b"[]", b"5", b"null", b'"x"', b"true") + deep:
        settle(raw, repr(raw[:12]))
    for path, values in WRONG.items():
        for value in values:
            settle(json.dumps(with_value(example_state(), path, value)).encode("utf-8"),
                   "wrong {}: {}".format("/".join(path), "missing" if value is MISSING else repr(value)))


@test("state: every valid shape loads as it is, and an extra key stays")
def _():
    with scratch() as root:
        for path, values in RIGHT.items():
            for value in values:
                folder = tempfile.mkdtemp(dir=root)
                state = with_value(example_state(), path, value)
                put(J(folder, "state.json"), json.dumps(state))
                expect(store.load_state(folder, NOW) == state, "at", path, repr(value))
                expect(names(folder) == ["state.json"], "nothing is set aside for", path, repr(value), names(folder))


@test("state: a state that cannot be read at all is set aside, whatever the reason")
def _():
    with scratch() as root:
        folder = J(root, "state")
        path = J(folder, "state.json")
        os.makedirs(J(path, "sub"))
        expect(store.load_state(folder, NOW) == store.fresh(NOW), "state.json as a folder")
        expect(os.path.isdir(J(folder, "state.json.bad")), "the folder is set aside")
        expect(json.loads(read_bytes(path)) == store.fresh(NOW), "a fresh file stands there")
        os.unlink(path)
        _rm(J(folder, "state.json.bad"))
        put(J(folder, "state.json.bad"), b"older bad")  # an older state.json.bad is replaced
        put(path, b"second bad")
        expect(store.load_state(folder, NOW + 7) == store.fresh(NOW + 7), "second set-aside")
        expect(read_bytes(J(folder, "state.json.bad")) == b"second bad", "the older .bad was replaced")
        if not IS_ROOT:
            good = json.dumps(example_state()).encode("utf-8")
            os.unlink(path)
            put(path, good, 0)
            expect(store.load_state(folder, NOW + 9) == store.fresh(NOW + 9), "no permission to read")
            expect(read_bytes(J(folder, "state.json.bad")) == good, "its bytes are in .bad")


@test("state: a rename that fails writes nothing over the old file and still returns a fresh state")
def _():
    with scratch() as root:
        folder = J(root, "state")
        os.makedirs(J(folder, "state.json.bad", "inside"))
        put(J(folder, "state.json"), b"garbage")
        expect(store.load_state(folder, NOW) == store.fresh(NOW), "the fresh state is still returned")
        expect(read_bytes(J(folder, "state.json")) == b"garbage", "the old file must stay when it cannot be set aside")
        expect(os.listdir(J(folder, "state.json.bad")) == ["inside"], ".bad is untouched")
        if not IS_ROOT:
            locked = J(root, "locked")
            os.mkdir(locked, 0o700)
            put(J(locked, "state.json"), b"garbage")
            os.chmod(locked, 0o500)
            expect(store.load_state(locked, NOW) == store.fresh(NOW), "a folder that cannot be written")
            expect(read_bytes(J(locked, "state.json")) == b"garbage", "the old file stays")
        put(J(root, "a-file"), b"x")
        expect(set(store.load_state(J(root, "a-file"), NOW)) == set(store.fresh()), "a folder that is a file: no raise")


# ------------------------------------------------------------------ files
@test("files: the folder is 0700 and every file 0600 under any umask, and no temporary file stays")
def _():
    for mask in UMASKS:
        with scratch() as root:
            folder = J(root, "state")
            with umask(mask):
                store.save_state(folder, example_state())
                store.Log(folder, clock).line("read", n=1)
            expect(names(folder) == ["board.log", "state.json"] and mode(folder) == 0o700, oct(mask), names(folder))
            expect(all(mode(J(folder, name)) == 0o600 for name in names(folder)), oct(mask), "file modes")
            os.chmod(J(folder, "state.json"), 0o644)  # a file from before, with wider rights, is replaced by a private one
            with umask(mask):
                store.save_state(folder, example_state())
            expect(mode(J(folder, "state.json")) == 0o600 and names(folder) == ["board.log", "state.json"], oct(mask), "second")


@test("files: missing folders are made 0700 with every parent, existing ones lose only group and others")
def _():
    for mask in UMASKS:
        for kind in ("save", "log"):
            with scratch() as root:
                parent = J(root, "p")
                os.mkdir(parent)
                os.chmod(parent, 0o755)
                folder = J(parent, "x", "y", "state")
                with umask(mask):
                    touch(kind, folder)
                for where in (J(parent, "x"), J(parent, "x", "y"), folder):
                    expect(mode(where) == 0o700, oct(mask), kind, where[len(root):], oct(mode(where)))
                expect(mode(parent) == 0o755, oct(mask), kind, "an existing parent is left alone")
    for before, after in ((0o755, 0o700), (0o750, 0o700), (0o705, 0o700), (0o777, 0o700), (0o500, 0o500), (0o555, 0o500)):
        for kind in ("save", "log"):
            with scratch() as root:
                folder = J(root, "state")
                os.mkdir(folder)
                os.chmod(folder, before)
                failed = fails(lambda: touch(kind, folder))
                expect(not failed or (not IS_ROOT and after == 0o500), kind, oct(before), "must take the write")
                expect(mode(folder) == after, kind, oct(before), "must become", oct(after), "not", oct(mode(folder)))
    real_mkdir = os.mkdir  # another thread makes the same folder a moment earlier
    with scratch() as root, patched(os, "mkdir", lambda *args: (real_mkdir(*args), real_mkdir(*args))):
        touch("save", J(root, "x", "state"))
        expect(names(J(root, "x", "state")) == ["state.json"], "a folder that is there by now is no error")


@test("files: a write that fails raises and leaves the old file")
def _():
    with scratch() as root:
        folder = J(root, "state")
        store.save_state(folder, example_state())
        old_bytes = read_bytes(J(folder, "state.json"))
        if not IS_ROOT:
            os.chmod(folder, 0o500)
            expect(fails(lambda: store.save_state(folder, store.fresh())), "a write into a folder at 0500 must raise OSError")
            expect(read_bytes(J(folder, "state.json")) == old_bytes and names(folder) == ["state.json"], "old file only")
    with scratch() as root:
        os.makedirs(J(root, "state.json"))
        put(J(root, "state.json", "inside"), b"keep")
        expect(fails(lambda: store.save_state(root, example_state())), "a failed rename must raise OSError")
        expect(names(root) == ["state.json"], "no temporary file stays", names(root))
        expect(read_bytes(J(root, "state.json", "inside")) == b"keep", "what stood in the way is untouched")
    real_write = os.write  # a disk that is almost full takes a part and reports no error
    with scratch() as root, patched(os, "write", lambda fd, data: real_write(fd, data[:7])):
        store.save_state(root, example_state())
        expect(store.load_state(root, NOW) == example_state(), "a part of the state was saved as if it were all of it")


@test("files: the temporary file is private, random, in the folder and renamed over the real one")
def _():
    seen = []
    real_replace = os.replace

    def spy(src, dst, *args, **kwargs):
        seen.append((os.path.dirname(src), os.path.basename(src), dst, mode(src)))
        return real_replace(src, dst, *args, **kwargs)

    for mask in (0, 0o777):
        with scratch() as root:
            folder = J(root, "state")
            del seen[:]
            with umask(mask), patched(os, "replace", spy):
                store.save_state(folder, store.fresh())
                store.save_state(folder, store.fresh())
            real = [item for item in seen if item[2] == J(folder, "state.json")]
            expect(len(real) == 2, oct(mask), "each save is one os.replace onto state.json", seen)
            for where, name, _dst, perm in real:
                expect(where == folder and name != "state.json", "a temporary file in the same folder", where, name)
                expect(perm == 0o600, oct(mask), "0600 before the rename, not after", oct(perm))
            expect(real[0][1] != real[1][1], "the temporary name is random", real[0][1])


@test("files: a state that is no JSON raises and leaves the old file alone")
def _():
    with scratch() as folder:
        store.save_state(folder, example_state())
        expect(fails(lambda: store.save_state(folder, dict(example_state(), later=object())), Exception), "no JSON, no write")
        expect(names(folder) == ["state.json"] and store.load_state(folder, NOW) == example_state(), "the old file only")


# ------------------------------------------------------------------ ids
@test("ids: six letters or digits, never one that is taken")
def _():
    for taken in ({"AAAAAA"}, frozenset({"AAAAAA"}), ["AAAAAA"], {"AAAAAA": 1}, ("AAAAAA", "x")):
        draws = iter(["AAAAAA", "AAAAAA", "BBBBBB", "CCCCCC"])
        with patched(store, "_draw_id", lambda: next(draws)):
            expect(store.new_id(taken) == "BBBBBB", "a taken first draw gives the second one", taken)
    draws = iter(["xY12ab", "ZZZZZZ"])
    with patched(store, "_draw_id", lambda: next(draws)):
        expect(store.new_id({"nope"}) == "xY12ab", "a free first draw is used")
    got = [store.new_id(set()) for _ in range(300)]
    expect(all(ID_RE.match(one) for one in got), "six letters or digits", [one for one in got if not ID_RE.match(one)])
    expect(len(set(got)) > 280, "the real source varies", len(set(got)))
    expect(all(ID_RE.match(store._draw_id()) for _ in range(50)), "_draw_id gives six letters or digits")


# ------------------------------------------------------------------ judges
NOT_RECORDS = ["x", "compliance-judge.s9", "compliance-judge.s9.a1.a2", "compliance-judge.s9.a1.bak",
               "compliance-judge.{}.a1".format("a" * 65), "compliance-judge.s9.{}".format("a" * 65),
               "compliance-judge..a1", "compliance-judge.s9.", "other-judge.s9.a1", "Compliance-Judge.s9.a1",
               "compliance-judge.s 9.a1", "compliance-judge.s9.a1\n", "compliance-judge.s9\n.a1",
               "compliance-judge.s\u00e99.a1", "compliance-judge.\u0663.a1", "compliance-judge.s9.a\u0663"]


@test("judges: only names of the right form count, the newest start per session, from the file's own time")
def _():
    long64 = "a" * 64
    with scratch() as folder:
        for name, mtime in (("compliance-judge.s1.a1", 1000), ("observability-judge.s1.a2", 2000),
                            ("compliance-judge.s1.a3", 1500), ("compliance-judge.s2.a1", 1500),
                            ("observability-judge.S_3-x.A-1_b", 3000), ("compliance-judge.s4.a1", 5000.25),
                            ("observability-judge.{}.{}".format(long64, long64), 4000)):
            write_record(folder, name, mtime)
        for name in NOT_RECORDS:
            write_record(folder, name, 9000)
        os.makedirs(J(folder, "judges", "sub"))
        put(J(folder, "judges", "sub", "compliance-judge.s9.a1"), b"")
        got = store.judge_times(folder)
        expect(got == {"s1": 2000, "s2": 1500, "S_3-x": 3000, long64: 4000, "s4": 5000}, got)
        expect(all(type(value) is int for value in got.values()), "whole seconds", got)


@test("judges: a vanished file is skipped, and a missing folder is empty")
def _():
    with scratch() as root:
        expect(store.judge_times(root) == {} and store.judge_times(J(root, "nowhere")) == {}, "no judges folder")
        write_record(root, "compliance-judge.s1.a1", 1000)
        os.symlink(J(root, "nowhere"), J(root, "judges", "observability-judge.ghost.a1"))  # listed, then not there
        expect(store.judge_times(root) == {"s1": 1000}, "the vanished file is skipped", store.judge_times(root))


@test("judges: records go only for sessions that are not living any more")
def _():
    with scratch() as folder:
        for name in ("compliance-judge.s1.a1", "observability-judge.s1.a2", "compliance-judge.s2.a1",
                     "observability-judge.s2.a2"):
            write_record(folder, name, 1000)
        for name in NOT_RECORDS:
            write_record(folder, name, 1000)
        os.makedirs(J(folder, "judges", "sub"))
        put(J(folder, "judges", "sub", "compliance-judge.s2.a1"), b"")
        keep = sorted(NOT_RECORDS + ["sub"])
        store.forget_judges(folder, frozenset({"s1"}))
        expect(names(J(folder, "judges")) == sorted(["compliance-judge.s1.a1", "observability-judge.s1.a2"] + keep),
               names(J(folder, "judges")))
        expect(os.listdir(J(folder, "judges", "sub")) == ["compliance-judge.s2.a1"], "a folder is not entered")
        store.forget_judges(folder, set())
        expect(names(J(folder, "judges")) == keep, "none living: every record goes", names(J(folder, "judges")))
        expect(store.judge_times(folder) == {}, "nothing left to count")


@test("judges: forgetting never raises")
def _():
    with scratch() as root:
        store.forget_judges(J(root, "nowhere"), set())
        store.forget_judges(root, set())
        write_record(root, "compliance-judge.s1.a1", 1000)
        os.symlink(J(root, "nowhere"), J(root, "judges", "observability-judge.ghost.a1"))
        os.makedirs(J(root, "judges", "compliance-judge.s5.a1", "inside"))  # a record that cannot be removed
        store.forget_judges(root, set())
        expect("compliance-judge.s1.a1" not in os.listdir(J(root, "judges")), "the real record went")


# ------------------------------------------------------------------ log
@test("log: one line of numbers and fixed words, everything else is bad")
def _():
    with scratch() as root:
        folder = J(root, "state")
        log = store.Log(folder, clock)
        log.line("read", why="bell", ms=61, cards=11, changed=1)
        log.line("e", z=1, a=2, m=3)
        log.line("e", ok=True, no=False, neg=-5, zero=0, big=10 ** 12)
        log.line("e", a="a.b_C9", b="x" * 64, c="1.5", d="A")
        log.line("e", a="has space", b="/tmp/x", c="a\nb", d="x\n", e="", f="x" * 65, g="\u00e9", h="ab-c",
                 i=1.5, j=None, k=[1], l=b"x", m="\u0663", n="private name")
        log.line("bad event", a=1)
        log.line("", a=1)
        log.line("e", **{"a b": 1, "": 2, "\u00e9": 3, "k\n": 4, "ok": 5})
        want = ["1798052400 read why=bell ms=61 cards=11 changed=1", "1798052400 e z=1 a=2 m=3",
                "1798052400 e ok=1 no=0 neg=-5 zero=0 big=1000000000000",
                "1798052400 e a=a.b_C9 b=" + "x" * 64 + " c=1.5 d=A",
                "1798052400 e " + " ".join("{}=bad".format(key) for key in "abcdefghijklmn"),
                "1798052400 bad a=1", "1798052400 bad a=1", "1798052400 e bad=1 bad=2 bad=3 bad=4 ok=5"]
        expect(lines(folder) == want, "\n".join(lines(folder)))
        expect(read_bytes(J(folder, "board.log")) == ("\n".join(want) + "\n").encode("utf-8"), "one physical line per call")
        store.Log(J(root, "other")).line("read", n=1)  # the clock is the wall clock by default, in whole seconds
        stamp = lines(J(root, "other"))[0].split(" ")[0]
        expect(stamp.isdigit() and abs(int(stamp) - time.time()) < 10, "default clock", stamp)


@test("log: a line from another thread waits while the file is being renamed")
def _():
    for call, last in ((lambda log: log.line("other", a=1), ["other", "a=1"]),
                       (lambda log: log.health(a=True), ["health", "a=1"])):
        with scratch() as root, patched(store, "LOG_LIMIT", 90):
            folder = J(root, "state")
            log = store.Log(folder, clock)
            log.line("ev", n=1, text="w" * 30)
            others = []
            real_replace = os.replace

            def slow(src, dst):
                if not others:
                    others.append(threading.Thread(target=call, args=(log,)))
                    others[0].start()
                    others[0].join(0.3)  # without a lock the other line is in the old file by then
                real_replace(src, dst)

            with patched(os, "replace", slow):
                log.line("ev", n=2, text="w" * 30)
                others[0].join(5)
            expect([line.split(" ")[1:3] for line in lines(folder)] == [["ev", "n=2"], last], lines(folder))
            expect([line.split(" ")[1:3] for line in lines(folder, "board.log.1")] == [["ev", "n=1"]], "the older file")


@test("log: after 1 MB there is one older file, and the new one begins with the health line")
def _():
    expect(store.LOG_LIMIT == LIMIT_DEFAULT, "LOG_LIMIT", store.LOG_LIMIT)
    marks = ("health", {"sessions": "1", "bell": "0"})
    with scratch() as root, patched(store, "LOG_LIMIT", 300):
        folder = J(root, "state")
        log = store.Log(folder, clock)
        log.health(sessions=True, bell=False)
        count = 0
        while not os.path.exists(J(folder, "board.log.1")):
            count += 1
            expect(count < 100, "the log never rotated")
            log.line("read", n=count)
        old, new = lines(folder, "board.log.1"), lines(folder)
        expect(parse(old[0])[1:] == marks, old[0])
        expect(old[-1] == "{} read n={}".format(NOW, count - 1), "the old file ends before the line that rotated", old[-1])
        expect(len(new) == 2 and parse(new[0])[1:] == marks, "the new file begins with the health line", new)
        expect(new[1] == "{} read n={}".format(NOW, count), new[1])
        for index in range(count + 1, count + 80):
            log.line("read", n=index)
        expect(names(folder) == ["board.log", "board.log.1"], "one older file, never a third", names(folder))
        for name in names(folder):
            expect(mode(J(folder, name)) == 0o600 and os.path.getsize(J(folder, name)) <= 300, name, "mode or size")
            expect(parse(lines(folder, name)[0])[1] == "health", name, "begins with the health line")
        expect(len(lines(folder)) < 80, "board.log is small again", len(lines(folder)))
        expect(int(lines(folder)[1].rsplit("n=", 1)[1]) == int(lines(folder, "board.log.1")[-1].rsplit("n=", 1)[1]) + 1,
               "the older file is the one just before")


@test("log: a line that fits exactly does not rotate, and with no marks known the new file has no health line")
def _():
    with scratch() as root:
        folder = J(root, "state")
        log = store.Log(folder, clock)
        log.line("ev", n=1)
        size = os.path.getsize(J(folder, "board.log"))
        with patched(store, "LOG_LIMIT", 3 * size):
            log.line("ev", n=2)
            log.line("ev", n=3)
            expect(names(folder) == ["board.log"], "a file that is exactly the limit is not more", names(folder))
            log.line("ev", n=4)
        expect(names(folder) == ["board.log", "board.log.1"], names(folder))
        expect(lines(folder) == ["{} ev n=4".format(NOW)], "no marks known: no health line", lines(folder))


@test("log: a rename over an older file replaces it, and the size comes from the file, also for a new Log")
def _():
    with scratch() as root:
        folder = J(root, "state")
        os.mkdir(folder, 0o700)
        put(J(folder, "board.log"), b"x" * (LIMIT_DEFAULT - 30))
        put(J(folder, "board.log.1"), b"OLD\n", 0o644)
        log = store.Log(folder, clock)
        log.line("ev", n=1)
        expect(read_bytes(J(folder, "board.log.1")) == b"OLD\n", "a short line still fits under the real limit")
        log.line("ev", n=2)
        older = read_bytes(J(folder, "board.log.1"))
        expect(lines(folder) == ["{} ev n=2".format(NOW)] and older.startswith(b"xxxx") and b"OLD" not in older, "replaced")
        expect(mode(J(folder, "board.log.1")) == 0o600, "the older file is private")


@test("log: health writes the whole set only when a mark changed or nothing was written yet")
def _():
    with scratch() as root:
        folder = J(root, "state")
        log = store.Log(folder, clock)
        log.health(sessions=True)
        expect(lines(folder) == ["{} health sessions=1".format(NOW)], lines(folder))
        log.health(sessions=1)
        log.health()
        expect(len(lines(folder)) == 1, "True and 1 are the same mark, and no mark is no change", lines(folder))
        log.health(bell=False)
        expect(parse(lines(folder)[-1]) == (NOW, "health", {"sessions": "1", "bell": "0"}), "merged", lines(folder))
        log.health(sessions=True, bell=0)
        expect(len(lines(folder)) == 2, "False and 0 are the same mark", lines(folder))
        log.health(bell=True)
        expect(parse(lines(folder)[-1])[2] == {"sessions": "1", "bell": "1"}, "a change writes the whole set", lines(folder))
        log.line("read", n=1)
        log.health(bell=True)
        expect(len(lines(folder)) == 4, "a line in between changes nothing", lines(folder))
        log.health(github=1.5)
        expect(parse(lines(folder)[-1])[2] == {"sessions": "1", "bell": "1", "github": "bad"}, "same rule", lines(folder))
        store.Log(folder, clock).health(sessions=True)  # a new Log, as after a restart, has written nothing yet
        expect(len(lines(folder)) == 6, "nothing written yet by this Log", lines(folder))


@test("log: a health line that could not be written is tried again on the next call")
def _():
    with scratch() as root:
        folder = J(root, "state")
        os.makedirs(J(folder, "board.log"), 0o700)
        log = store.Log(folder, clock)
        log.health(a=True)
        os.rmdir(J(folder, "board.log"))
        log.health(a=True)
        expect(lines(folder) == ["{} health a=1".format(NOW)], "the same marks are written once the file can be", lines(folder))
        os.unlink(J(folder, "board.log"))
        os.mkdir(J(folder, "board.log"))
        log.health(b=False)
        os.rmdir(J(folder, "board.log"))
        log.health(b=False)
        expect(parse(lines(folder)[-1])[2] == {"a": "1", "b": "0"}, "a mark of a failed call is kept", lines(folder))
        with patched(os, "write", lambda fd, data, real=os.write: real(fd, data[:7])):
            log.health(c=True)
        log.health(c=True)
        expect(lines(folder)[-1].endswith("health a=1 b=0 c=1"), "a line cut short is not written", lines(folder))


@test("log: after a rename the new file begins with the known marks, and a health line that causes it stands once")
def _():
    with scratch() as root:
        folder = J(root, "state")
        log = store.Log(folder, clock)
        log.health(a=True)
        with patched(store, "LOG_LIMIT", os.path.getsize(J(folder, "board.log")) + 5):
            log.health(b=True)
        expect([parse(line) for line in lines(folder)] == [(NOW, "health", {"a": "1", "b": "1"})],
               "one health line, with the new mark", lines(folder))
        expect(lines(folder, "board.log.1") == ["{} health a=1".format(NOW)], lines(folder, "board.log.1"))
        with patched(store, "LOG_LIMIT", os.path.getsize(J(folder, "board.log"))):
            log.line("read", n=1)
        expect([line.split(" ")[1] for line in lines(folder)] == ["health", "read"], lines(folder))
        expect(parse(lines(folder)[0])[2] == {"a": "1", "b": "1"}, "the known marks, merged", lines(folder))


@test("log: line and health never raise, also when the folder cannot be written")
def _():
    with scratch() as root:
        put(J(root, "a-file"), b"x")
        for folder in (J(root, "a-file"), J(root, "a-file", "sub")):
            log = store.Log(folder, clock)
            log.line("read", n=1)
            log.line("e", a=object(), b=None)
            log.health(a=True)
            log.health(a=False, b=1.5)
        expect(read_bytes(J(root, "a-file")) == b"x", "the file in the way is untouched")
        folder = J(root, "state")
        os.makedirs(J(folder, "board.log.1", "inside"))  # the rename cannot go over this
        put(J(folder, "board.log"), b"x" * 400)
        log = store.Log(folder, clock)
        with patched(store, "LOG_LIMIT", 100):
            log.line("read", n=2)
            log.health(a=False)
        expect(os.path.getsize(J(folder, "board.log")) == 400, "a file that cannot be renamed at the limit must not grow")
        if not IS_ROOT:
            os.mkdir(J(root, "locked"), 0o700)
            os.chmod(J(root, "locked"), 0o500)
            other = store.Log(J(root, "locked"), clock)
            other.line("read", n=1)
            other.health(a=True)
            expect(os.listdir(J(root, "locked")) == [], "nothing was written", os.listdir(J(root, "locked")))


# ------------------------------------------------------------------ run
if __name__ == "__main__":
    rc = kit.main("store")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
