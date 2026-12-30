#!/usr/bin/env python3
"""Tests for `collect.judge_hook`, the check that tells the page whether the judge hook works, and for the two places
that ask it: `collect.py judge-hook` on the command line and `reads_for(...).judge_hook`. Both check `~/.claude` of the
home folder, whichever checkout `collect.py` lies in.
Run: /usr/bin/python3 -I session-board/judge_hook.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 5 ("The judge hook", "If that hook would not run"), the row "The state of
the judge hook" in Contract 4 and the Tests line "Judge hook check". Plan: docs/superpowers/plans/2026-12-24-session-board.md,
Task 7, Step 6a. Each test is named as in the plan's table; the three tests after the table are extra rows in the same style.

Every case runs on a temporary copy of this checkout's `hooks/` and `settings.json`. The copy is made to hold the judge
hook (script, rules line, catalog entry, two settings groups) by adding only what the checkout lacks, so the suite means the
same before and after the entries are written there. Each case starts from that working tree, proves that it works, and
changes one thing, so a false is never a false for some other reason. `hook_state.build` is asked beside the check as an
oracle for the sentence a state other than `on` must give. HOME is a temporary folder, so the home folder of whoever runs
the suite is never read. One test reads this checkout's own `settings.json`, for the two groups the spec asks for.

TEST_ONLY=<part of a name> runs only those tests. A missing `collect.judge_hook` turns every test red with that message.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import atexit
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

sys.dont_write_bytecode = True  # a test never leaves a __pycache__ in the checkout it imports from

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path. All are appended, never put in front: hooks/dashboard holds a server.py
# of its own, and hooks/lib must not shadow the stdlib.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))
sys.path.append(os.path.join(_ROOT, "hooks", "dashboard"))

_HOME = os.path.realpath(tempfile.mkdtemp(prefix="judge-hook-home-"))
os.environ["HOME"] = _HOME
atexit.register(shutil.rmtree, _HOME, True)

import testkit as kit  # noqa: E402
import catalog  # noqa: E402
import collect  # noqa: E402
import hook_state  # noqa: E402
import hook_switches  # noqa: E402
import reads  # noqa: E402
import store  # noqa: E402
from engine_kit import J, START, run_to, world  # noqa: E402

expect = kit.expect
test = kit.test

NOW = START
HOOK_ID = "board-judge"
SCRIPT = "board-judge.sh"
EVENTS = ("SubagentStart", "SubagentStop")
JUDGES = ("compliance-judge", "observability-judge")
MATCHER = "|".join(JUDGES)
COMMAND = "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/board-judge.sh"
OTHER_COMMAND = "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/judge-guard.sh"
HOUR = 3600
HANG_LIMIT_SECONDS = 4
CLI_LIMIT_SECONDS = 30
LAUNCHER_FAILS = "#!/bin/bash\nexit 1\n"
LAUNCHER_BLOCKS = "#!/bin/bash\nexit 2\n"
LAUNCHER_HANGS = "#!/bin/bash\nsleep 30\n"
MISSING = object()  # a matcher that is not there at all


# ------------------------------------------------------------------ a temporary tree that works

class Tree:
    def __init__(self, root: str) -> None:
        self.root = root

    def path(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    def read(self, *parts: str) -> bytes:
        with open(self.path(*parts), "rb") as handle:
            return handle.read()

    def write(self, parts: Tuple[str, ...], data: Any, mode: Optional[int] = None) -> None:
        raw = data if isinstance(data, bytes) else data.encode("utf-8")
        with open(self.path(*parts), "wb") as handle:
            handle.write(raw)
        if mode is not None:
            os.chmod(self.path(*parts), mode)

    def json(self, *parts: str) -> Any:
        return json.loads(self.read(*parts).decode("utf-8"))

    def put_json(self, parts: Tuple[str, ...], data: Any) -> None:
        self.write(parts, json.dumps(data, indent=2) + "\n")

    def edit_settings(self, change: Callable[[Dict[str, Any]], None]) -> None:
        settings = self.json("settings.json")
        change(settings)
        self.put_json(("settings.json",), settings)

    def edit_catalog(self, change: Callable[[Dict[str, Any]], None]) -> None:
        data = self.json("hooks", "catalog.json")
        change(data)
        self.put_json(("hooks", "catalog.json"), data)

    def note(self, name: str, text: str) -> None:
        os.makedirs(self.path("hooks", "state", "switches"), exist_ok=True)
        self.write(("hooks", "state", "switches", name), text)


def _judge_group(matcher: Any = MATCHER, command: str = COMMAND) -> Dict[str, Any]:
    return {"matcher": matcher, "hooks": [{"type": "command", "command": command, "async": True}]}


def _holds(group: Any) -> bool:
    entries = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(entries, list) and any(isinstance(e, dict) and SCRIPT in str(e.get("command", "")) for e in entries)


def _catalog_entry() -> Dict[str, Any]:
    return {
        "id": HOOK_ID, "script": SCRIPT, "name": "Judge marks for the session board", "category": "workflow",
        "kind": "switchable", "kind_reason": "", "events": list(EVENTS),
        "when": "When one of the two judges starts or stops inside a session.",
        "summary": "Tells the session board that a judge is running, by making one small empty file and removing it again.",
        "details": ["It makes one empty file named after the judge, the session and the agent, in the board's judges folder.",
                    "It misses a judge in a terminal pane of its own, and one that is interrupted."],
        "effect": "works-quietly",
        "examples": [{"title": "A judge runs", "you_or_claude": "Claude starts the compliance judge.",
                      "hook": "It makes the file and prints nothing.", "result": "The board shows the judge."},
                     {"title": "The board is off", "you_or_claude": "A judge starts while the board is off.",
                      "hook": "It finds no folder and does nothing.", "result": "Nothing is made."}],
        "if_off": "The session board shows no judges, and a banner on its page says so.", "bypass": ""}


def _ensure_judge_hook(root: str) -> None:
    """Adds what the checkout does not hold yet (the plan's Step 5) and leaves what it holds as it is."""
    tree = Tree(root)
    script = tree.path("hooks", SCRIPT)
    if not os.path.exists(script):
        tree.write(("hooks", SCRIPT), "#!/bin/bash\nexit 0\n", 0o755)
    rules = tree.read("hooks", "switch-rules.conf").decode("utf-8")
    if not any(line.split()[:1] == [HOOK_ID] for line in rules.splitlines()):
        tree.write(("hooks", "switch-rules.conf"), rules.rstrip("\n") + "\n" + HOOK_ID + " keep\n")

    def add_entry(data: Dict[str, Any]) -> None:
        hooks = data["hooks"]
        if any(h["id"] == HOOK_ID for h in hooks):
            return
        last = max(i for i, h in enumerate(hooks) if h["category"] == "workflow")
        hooks.insert(last + 1, _catalog_entry())
    tree.edit_catalog(add_entry)

    def add_groups(settings: Dict[str, Any]) -> None:
        for event in EVENTS:
            groups = settings["hooks"][event]
            if not any(_holds(g) for g in groups):
                groups.append(_judge_group())
    tree.edit_settings(add_groups)


_MASTER: List[str] = []


def _master() -> str:
    if not _MASTER:
        root = os.path.realpath(tempfile.mkdtemp(prefix="judge-hook-master-"))
        atexit.register(shutil.rmtree, root, True)
        shutil.copytree(J(_ROOT, "hooks"), J(root, "hooks"), symlinks=True,
                        ignore=shutil.ignore_patterns("state", "__pycache__"))
        shutil.copy2(J(_ROOT, "settings.json"), J(root, "settings.json"))
        _ensure_judge_hook(root)
        _MASTER.append(root)
    return _MASTER[0]


@contextlib.contextmanager
def tree() -> Iterator[Tree]:
    root = os.path.realpath(tempfile.mkdtemp(prefix="judge-hook-case-"))
    try:
        shutil.copytree(_master(), J(root, "t"), symlinks=True)
        yield Tree(J(root, "t"))
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ asking the check, and the oracle

def check_fn() -> Callable[..., Tuple[bool, str]]:
    fn = getattr(collect, "judge_hook", None)
    expect(fn is not None, "collect.judge_hook is not there")
    return fn


def verdict(t: Tree, now: int = NOW) -> Tuple[bool, str]:
    got = check_fn()(now, t.root)
    expect(type(got) is tuple and len(got) == 2 and type(got[0]) is bool and isinstance(got[1], str),
           "the answer is not (bool, str):", repr(got))
    return got


def oracle(t: Tree, now: int = NOW) -> Optional[Tuple[str, str]]:
    """(state, sentence) of the hook as hook_state.build says it, or None when an input cannot be read."""
    hooks_dir = t.path("hooks")
    try:
        settings = t.json("settings.json")
        data = catalog.load(t.path("hooks", "catalog.json"))
        rules = hook_switches.load_rules(hooks_dir)
        built, _ = hook_state.build(settings, data, rules, hooks_dir, t.root, now, hook_state.LauncherProbe(hooks_dir))
    except Exception:
        return None
    found = [h for h in built if h["id"] == HOOK_ID]
    return (found[0]["state"], found[0]["state_reason"]) if found else None


def works(t: Tree, label: str = "") -> None:
    got = verdict(t)
    expect(got == (True, ""), label or "the tree should work:", got)


def fails(t: Tree, label: str, *words: str, same_sentence: bool = True) -> str:
    """The tree must not work, with a sentence in plain words; where hook_state has its own, that sentence."""
    ok, why = verdict(t)
    expect(ok is False and len(why.split()) >= 3, label, "should not work, with a sentence:", (ok, why))
    for word in words:
        expect(word in why, label, "the sentence should name", word, ":", why)
    seen = oracle(t) if same_sentence else None
    if seen is not None and seen[0] != "on":
        expect(why == seen[1], label, "should be hook_state's sentence:", why, "|", seen[1])
    return why


def broken(label: str, change: Callable[[Tree], None], *words: str, same_sentence: bool = True) -> str:
    with tree() as t:
        works(t, label + ": before the change")
        change(t)
        return fails(t, label, *words, same_sentence=same_sentence)


def good(label: str, change: Callable[[Tree], None]) -> None:
    with tree() as t:
        change(t)
        works(t, label)


def only_names(why: str, event: str, label: str) -> None:
    other = EVENTS[1 - EVENTS.index(event)]
    expect(event in why and other not in why, label, "the sentence should name", event, "and not", other, ":", why)


# ------------------------------------------------------------------ changes of settings.json

def drop(event: str) -> Callable[[Tree], None]:
    def change(t: Tree) -> None:
        def inside(settings: Dict[str, Any]) -> None:
            settings["hooks"][event] = [g for g in settings["hooks"][event] if not _holds(g)]
        t.edit_settings(inside)
    return change


def matcher_of(event: str, matcher: Any) -> Callable[[Tree], None]:
    def change(t: Tree) -> None:
        def inside(settings: Dict[str, Any]) -> None:
            for group in settings["hooks"][event]:
                if _holds(group):
                    if matcher is MISSING:
                        group.pop("matcher", None)
                    else:
                        group["matcher"] = matcher
        t.edit_settings(inside)
    return change


def settings_as(data: Any) -> Callable[[Tree], None]:
    return lambda t: t.put_json(("settings.json",), data)


def settings_bytes(raw: bytes) -> Callable[[Tree], None]:
    return lambda t: t.write(("settings.json",), raw)


def edit(change: Callable[[Dict[str, Any]], None]) -> Callable[[Tree], None]:
    return lambda t: t.edit_settings(change)


def settings_hooks(settings: Dict[str, Any], event: str) -> List[Any]:
    return settings["hooks"][event]


# ------------------------------------------------------------------ the table's rows

@test("on for both events and both judges")
def _():
    with tree() as t:
        works(t, "the tree under test")
        seen = oracle(t)
        expect(seen is not None and seen[0] == "on", "hook_state itself should call the hook on:", seen)
        works(t, "a second read of the same tree")

    def both(matcher):
        def change(t):
            for event in EVENTS:
                matcher_of(event, matcher)(t)
        return change
    good("the judges in the other order", both("|".join(reversed(JUDGES))))
    good("a third name after them", both(MATCHER + "|Explore"))
    good("a third name before them", both("Explore|" + MATCHER))
    good("a third name between them", both("compliance-judge|Explore|observability-judge"))

    def bad_group_first(t):
        def inside(settings):
            for event in EVENTS:
                settings_hooks(settings, event).insert(0, _judge_group("Explore"))
        t.edit_settings(inside)
    good("a group with another matcher beside the right one", bad_group_first)

    def with_sibling(t):
        def inside(settings):
            for event in EVENTS:
                for group in settings_hooks(settings, event):
                    if _holds(group):
                        group["hooks"].insert(0, {"type": "command", "command": OTHER_COMMAND})
        t.edit_settings(inside)
    good("another hook in the same group", with_sibling)

    def also_elsewhere(t):
        t.edit_settings(lambda s: s["hooks"].setdefault("PreToolUse", []).append(_judge_group()))
    good("the hook under a third event too", also_elsewhere)

    def twice(t):
        t.edit_settings(lambda s: [settings_hooks(s, e).append(_judge_group()) for e in EVENTS])
    good("the same group twice", twice)


@test("switched off, kept off and all-off say so")
def _():
    until = "until %d\n" % (NOW + HOUR)
    cases = (("its own switch", ("board-judge", until), "off", "Switched off"),
             ("its own keep note", ("board-judge", "keep\n"), "kept-off", "Kept off"),
             ("the all-off switch", ("all", until), "off", "Switched off"))
    sentences = []
    for label, (name, text), state, words in cases:
        with tree() as t:
            works(t, label + ": before the note")
            t.note(name, text)
            seen = oracle(t)
            expect(seen is not None and seen[0] == state, label, "hook_state calls it", seen)
            why = fails(t, label, words)
            expect("off" in why.lower(), label, why)
            sentences.append(why)
    expect(len(set(sentences)) == 3, "three different sentences:", sentences)
    with tree() as t:
        t.note("board-judge", "until %d\n" % (NOW - 10))
        works(t, "a note that ran out")
    with tree() as t:
        t.note("judge-guard", "keep\n")
        works(t, "a note for another hook")
    with tree() as t:
        t.note("board-judge", "until %d\n" % (NOW + HOUR))
        expect(verdict(t, NOW + 2 * HOUR) == (True, ""), "the clock it was given is the clock of the note")


@test("missing, not executable, not in settings.json, settings.json unreadable, not in the catalog")
def _():
    broken("script missing", lambda t: os.remove(t.path("hooks", SCRIPT)), SCRIPT)
    broken("script not executable", lambda t: os.chmod(t.path("hooks", SCRIPT), 0o644), "not executable")

    def both_gone(t):
        for event in EVENTS:
            drop(event)(t)
    broken("not in settings.json", both_gone)
    broken("hooks switched off for all", edit(lambda s: s.update(disableAllHooks=True)))

    broken("settings.json missing", lambda t: os.remove(t.path("settings.json")), same_sentence=False)

    def a_folder(t):
        os.remove(t.path("settings.json"))
        os.mkdir(t.path("settings.json"))
    broken("settings.json is a folder", a_folder, same_sentence=False)
    if os.geteuid() != 0:
        broken("settings.json without permission", lambda t: os.chmod(t.path("settings.json"), 0), same_sentence=False)
    for label, raw in (("invalid JSON", b"{\"hooks\": "), ("empty", b""), ("not UTF-8", b"\xff\xfe{}"),
                       ("null", b"null"), ("a number", b"7")):
        broken("settings.json " + label, settings_bytes(raw), same_sentence=False)
    for label, data in (("a list", []), ("a list of groups", [{"hooks": []}]), ("an empty object", {}),
                        ("hooks a string", {"hooks": "SubagentStart"}), ("hooks a list", {"hooks": [1, 2]}),
                        ("hooks null", {"hooks": None}),
                        ("events not lists", {"hooks": {"SubagentStart": {}, "SubagentStop": "x"}}),
                        ("groups not objects", {"hooks": {"SubagentStart": [1, None], "SubagentStop": ["x"]}}),
                        ("entries not lists", {"hooks": {"SubagentStart": [{"hooks": "x"}], "SubagentStop": [{"hooks": 3}]}})):
        broken("settings.json with " + label, settings_as(data), same_sentence=False)

    broken("not in the catalog", lambda t: t.edit_catalog(
        lambda c: c.update(hooks=[h for h in c["hooks"] if h["id"] != HOOK_ID])), same_sentence=False)
    broken("catalog missing", lambda t: os.remove(t.path("hooks", "catalog.json")), same_sentence=False)
    broken("catalog not JSON", lambda t: t.write(("hooks", "catalog.json"), b"[1, 2"), same_sentence=False)
    broken("catalog breaks its own rules", lambda t: t.edit_catalog(lambda c: c["hooks"][0].pop("summary")),
           same_sentence=False)
    broken("switch rules missing", lambda t: os.remove(t.path("hooks", "switch-rules.conf")), same_sentence=False)
    broken("the launcher missing", lambda t: os.remove(t.path("hooks", "run-hook.sh")), "run-hook.sh")
    broken("the launcher not executable", lambda t: os.chmod(t.path("hooks", "run-hook.sh"), 0o644), "not executable")
    broken("the launcher's own check missing", lambda t: os.remove(t.path("hooks", "lib", "launcher-check.sh")),
           "launcher-check.sh")
    broken("the launcher exits with an error", lambda t: t.write(("hooks", "run-hook.sh"), LAUNCHER_FAILS, 0o755),
           "exited 1")
    broken("the launcher exits 2", lambda t: t.write(("hooks", "run-hook.sh"), LAUNCHER_BLOCKS, 0o755), "block")

    def no_hooks(t):
        shutil.rmtree(t.path("hooks"))
    broken("no hooks folder", no_hooks, same_sentence=False)
    check = check_fn()
    for root in (os.path.join(_HOME, "nothing-here"), _HOME):
        expect(check(NOW, root)[0] is False, "a folder that holds none of it:", root)
    expect(check(NOW, "")[0] is False and check(NOW, "\0")[0] is False, "a root that is no path")


@test("there for one event only, or with a matcher that lacks a judge")
def _():
    for event in EVENTS:
        only_names(broken("hook missing under " + event, drop(event), event), event, "hook missing")
    wrong = (("compliance-judge only", "compliance-judge"), ("observability-judge only", "observability-judge"),
             ("another agent", "Explore"), ("an empty matcher", ""), ("no matcher", MISSING),
             ("a null matcher", None), ("a number", 7), ("a list", list(JUDGES)),
             ("a name that only looks right as text", "compliance-judge-old|observability-judge"),
             ("a second name that only looks right as text", "compliance-judge|observability-judge-old"),
             ("a name with a prefix", "xcompliance-judge|observability-judge"),
             ("a comma, not a bar", "compliance-judge,observability-judge"),
             ("an empty part", "compliance-judge||"))
    for event in EVENTS:
        for label, matcher in wrong:
            only_names(broken("%s, %s" % (event, label), matcher_of(event, matcher), event), event, label)

    def under_other_event(t):
        def inside(settings):
            group = [g for g in settings_hooks(settings, "SubagentStop") if _holds(g)][0]
            settings["hooks"]["SubagentStop"] = [g for g in settings_hooks(settings, "SubagentStop") if g is not group]
            settings["hooks"].setdefault("PreToolUse", []).append(group)
        t.edit_settings(inside)
    only_names(broken("the hook moved to another event with the right matcher", under_other_event, "SubagentStop"),
               "SubagentStop", "moved to another event")

    def only_under_other_event(t):
        def inside(settings):
            for event in EVENTS:
                settings["hooks"][event] = [g for g in settings_hooks(settings, event) if not _holds(g)]
            settings["hooks"]["PreToolUse"] = [_judge_group()]
        t.edit_settings(inside)
    broken("the hook under another event only", only_under_other_event, "SubagentStart")

    def other_hook_in_right_group(t):
        def inside(settings):
            for group in settings_hooks(settings, "SubagentStart"):
                if _holds(group):
                    group["matcher"] = "Explore"
            settings_hooks(settings, "SubagentStart").append(_judge_group(MATCHER, OTHER_COMMAND))
        t.edit_settings(inside)
    only_names(broken("the right matcher holds another hook", other_hook_in_right_group, "SubagentStart"),
               "SubagentStart", "the right matcher holds another hook")

    def not_a_command(t):
        def inside(settings):
            for group in settings_hooks(settings, "SubagentStop"):
                if _holds(group):
                    group["hooks"][0]["type"] = "prompt"
        t.edit_settings(inside)
    only_names(broken("an entry that is no command", not_a_command, "SubagentStop"),
               "SubagentStop", "an entry that is no command")

    def one_bad_group_only(t):
        def inside(settings):
            for group in settings_hooks(settings, "SubagentStop"):
                if _holds(group):
                    group["matcher"] = "compliance-judge"
            settings_hooks(settings, "SubagentStop").append(_judge_group("observability-judge"))
        t.edit_settings(inside)
    only_names(broken("each judge in a group of its own", one_bad_group_only, "SubagentStop"),
               "SubagentStop", "each judge in a group of its own")


@test("a launcher that hangs is not working within 4 seconds")
def _():
    with tree() as t:
        works(t, "before the launcher hangs")
        t.write(("hooks", "run-hook.sh"), LAUNCHER_HANGS, 0o755)
        began = time.monotonic()
        ok, why = verdict(t)
        took = time.monotonic() - began
        expect(ok is False and len(why.split()) >= 3, "a hanging launcher:", (ok, why))
        expect(took < HANG_LIMIT_SECONDS, "it took", round(took, 2), "seconds")


@test("this checkout's settings.json runs the script in one group under each event, the spec's, with async true")
def _():
    with open(J(_ROOT, "settings.json"), encoding="utf-8") as handle:
        settings = json.load(handle)
    for event in EVENTS:
        ours = [group for group in settings_hooks(settings, event) if _holds(group)]
        expect(ours == [_judge_group()], event, "should hold exactly the group of the spec:", ours)
        expect(ours[0]["hooks"][0]["async"] is True, event, "async should be true itself:", ours)


# ------------------------------------------------------------------ one running engine

def _engine_reads(w: Any, t: Tree) -> None:
    fn = check_fn()
    w.r_hook = lambda now: fn(now, t.root)


def _judges_ok(w: Any) -> bool:
    return w.snap()["health"]["judges"]["ok"]


def _restoring(t: Tree, parts: Tuple[str, ...]) -> Callable[[], None]:
    raw = t.read(*parts)
    mode = os.stat(t.path(*parts)).st_mode & 0o7777

    def put_back() -> None:
        t.write(parts, raw, mode)
    return put_back


@test("one running engine sees a settings entry, a catalog entry, a note and a launcher that change between two reads")
def _():
    with tree() as t, world() as w:
        _engine_reads(w, t)
        w.up()
        expect(_judges_ok(w) is True, "the first read of a tree that works")
        at = [0]

        def read_again() -> bool:
            at[0] += 10
            w.eng.rang(w.sessfile(0))
            run_to(w, at[0])
            return _judges_ok(w)

        def note_on() -> None:
            t.note("board-judge", "keep\n")

        def note_off() -> None:
            os.remove(t.path("hooks", "state", "switches", "board-judge"))
        changes = (
            ("a settings entry", drop("SubagentStop"), _restoring(t, ("settings.json",))),
            ("a matcher in settings", matcher_of("SubagentStart", "compliance-judge"), _restoring(t, ("settings.json",))),
            ("a catalog entry", lambda _t: t.edit_catalog(lambda c: c.update(
                hooks=[h for h in c["hooks"] if h["id"] != HOOK_ID])), _restoring(t, ("hooks", "catalog.json"))),
            ("a note", lambda _t: note_on(), note_off),
            ("a launcher", lambda _t: t.write(("hooks", "run-hook.sh"), LAUNCHER_FAILS, 0o755),
             _restoring(t, ("hooks", "run-hook.sh"))),
        )
        for label, change, undo in changes:
            change(t)
            expect(read_again() is False, label, "changed: the board still says the judges are tracked")
            undo()
            expect(read_again() is True, label, "put back: the board still says they are not")
        expect(w.snap()["health"]["judges"]["at"] is not None, "the time of the last good read")


@test("scenario: The judge hook is switched off")
def _():
    with tree() as t, world() as w:
        _engine_reads(w, t)
        w.up(page=True)
        expect(_judges_ok(w) is True, "Given a page is open and the judge hook works")
        t.note("board-judge", "until %d\n" % (START + HOUR))
        w.eng.rang(w.sessfile(0))
        run_to(w, 10)
        expect(_judges_ok(w) is False, "the next read of the list should say judges are not tracked")
        os.remove(t.path("hooks", "state", "switches", "board-judge"))
        w.eng.rang(w.sessfile(0))
        run_to(w, 20)
        expect(_judges_ok(w) is True, "with the next read after switching it on, the banner should go")


# ------------------------------------------------------------------ the two places that ask

def _copy_board(t: Tree) -> str:
    target = t.path("session-board")
    os.mkdir(target)
    for name in os.listdir(_HERE):
        if name.endswith(".py") and not name.endswith(".test.py"):
            shutil.copy2(J(_HERE, name), J(target, name))
    return J(target, "collect.py")


@contextlib.contextmanager
def user_home(live: bool = True) -> Iterator[Tuple[str, Tree]]:
    """A home folder of its own and the tree at its `.claude`: one in which the hook works, or with `live` False none."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="judge-hook-user-"))
    try:
        claude = J(folder, ".claude")
        if live:
            shutil.copytree(_master(), claude, symlinks=True)
        yield folder, Tree(claude)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _python(script: str, args: List[str], home: str) -> "subprocess.CompletedProcess[str]":
    # Without -I, as board.sh runs it: the script's own folder must be on the path for its sibling imports.
    env = {"HOME": home, "PATH": "/usr/bin:/bin"}
    return subprocess.run([sys.executable, "-B", script] + args, capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL, cwd=os.path.dirname(script), timeout=CLI_LIMIT_SECONDS)


def _command_line(script: str, home: str) -> "subprocess.CompletedProcess[str]":
    return _python(script, ["judge-hook"], home)


def _sentence(done: "subprocess.CompletedProcess[str]", label: str) -> str:
    """The one line of an exit 0, which must be a sentence and not `on`."""
    sentence = done.stdout.rstrip("\n")
    expect(done.returncode == 0 and done.stdout.endswith("\n") and "\n" not in sentence and len(sentence.split()) >= 3
           and sentence != "on", label, "wanted a sentence:", done.returncode, repr(done.stdout))
    return sentence


@test("command line: judge-hook prints on, or the sentence, in one line and exits 0 in both cases")
def _():
    with tree() as checkout, user_home() as (home, t):
        script = _copy_board(checkout)
        done = _command_line(script, home)
        expect((done.returncode, done.stdout) == (0, "on\n"), "a tree that works:", done.returncode, repr(done.stdout))
        t.note("board-judge", "keep\n")
        sentence = _sentence(_command_line(script, home), "kept off:")
        seen = oracle(t, int(time.time()))
        expect(seen is not None and seen[0] == "kept-off" and sentence == seen[1], "kept off:", repr(sentence), seen)
        os.remove(t.path("hooks", "state", "switches", "board-judge"))
        t.write(("settings.json",), b"[")
        _sentence(_command_line(script, home), "settings.json broken:")


@test("command line: judge-hook checks ~/.claude of the home folder, not the checkout collect.py lies in")
def _():
    with tree() as checkout, user_home() as (home, live):
        script = _copy_board(checkout)
        works(checkout, "the checkout the script lies in")
        works(live, "the tree at ~/.claude")
        done = _command_line(script, home)
        expect((done.returncode, done.stdout) == (0, "on\n"), "both work:", done.returncode, repr(done.stdout))
        live.note(HOOK_ID, "keep\n")
        sentence = _sentence(_command_line(script, home), "switched off in ~/.claude:")
        seen = oracle(live, int(time.time()))
        expect(seen is not None and sentence == seen[1], "the sentence of ~/.claude:", repr(sentence), seen)
        os.remove(live.path("hooks", "state", "switches", HOOK_ID))
        checkout.note(HOOK_ID, "keep\n")
        done = _command_line(script, home)
        expect((done.returncode, done.stdout) == (0, "on\n"), "switched off in the checkout only:", repr(done.stdout))
    with tree() as checkout, user_home(live=False) as (home, _live):
        script = _copy_board(checkout)
        works(checkout, "the checkout the script lies in")
        _sentence(_command_line(script, home), "a home without .claude:")


# Run from a copy of the board, so that the checkout `collect.py` lies in is one the test made. One bundle answers for
# every home in turn, so an answer that follows HOME was looked up at its call.
ASK_READS = """import json
import os
import sys

import collect
import reads
import store

config = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo", ("/work/example",), False)
bundle = reads.reads_for(config, collect.Tools("claude", "gh", "git"))
answers = []
for home in sys.argv[2:]:
    os.environ["HOME"] = home
    answers.append(bundle.judge_hook(int(sys.argv[1])))
print(json.dumps(answers))
"""


@test("reads_for: the judge hook read checks ~/.claude of the home folder, looked up at each call")
def _():
    with tree() as checkout, user_home() as (on_home, _on), user_home() as (off_home, off), \
            user_home(live=False) as (bare_home, _bare):
        _copy_board(checkout)
        checkout.write(("session-board", "ask_reads.py"), ASK_READS)
        off.note(HOOK_ID, "keep\n")
        works(checkout, "the checkout the board lies in")
        done = _python(checkout.path("session-board", "ask_reads.py"), [str(NOW), on_home, off_home, bare_home, on_home],
                       on_home)
        expect(done.returncode == 0, "the reads did not run:", done.returncode, done.stderr)
        first, switched_off, bare, again = json.loads(done.stdout)
        expect(first == [True, ""], "a ~/.claude in which the hook works:", first)
        seen = oracle(off)
        expect(seen is not None and switched_off == [False, seen[1]], "switched off in ~/.claude:", switched_off, seen)
        expect(bare[0] is False and len(bare[1].split()) >= 3, "a home without .claude:", bare)
        expect(again == [True, ""], "back to the first home:", again)


@test("reads_for: the judge hook read asks the check, with the time it is given")
def _():
    asked: List[int] = []
    answer = (False, "an answer of this test")

    def fake(now: int, root: str = "") -> Tuple[bool, str]:
        asked.append(now)
        return answer
    had = hasattr(collect, "judge_hook")
    before = getattr(collect, "judge_hook", None)
    collect.judge_hook = fake
    try:
        config = store.Config("desk.example.ts.net", "you@example.com", "example/watched-repo", ("/work/example",), False)
        bundle = reads.reads_for(config, collect.Tools("claude", "gh", "git"))
        got = bundle.judge_hook(1234)
    finally:
        if had:
            collect.judge_hook = before
        else:
            del collect.judge_hook
    expect(got == answer, "reads_for did not give the check's answer:", got)
    expect(asked == [1234], "the check was asked with", asked)


if __name__ == "__main__":
    sys.exit(kit.main("judge_hook"))
