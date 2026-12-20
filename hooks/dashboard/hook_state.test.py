#!/usr/bin/env python3
"""Tests for hooks/dashboard/hook_state.py through the server's API (GET /api/hooks): the shape of the reply,
the state precedence (outside, not-connected, not-working, kept-off, off, on), can_switch / can_keep_off,
logging_only, the launcher probe (exit 47 / 2 / other / hang), registration parsing and `unlisted`.
Run: /usr/bin/python3 -I hooks/dashboard/hook_state.test.py        (and again with Homebrew python3)

hook_state.py's own function names are not pinned by the contract, so nothing here imports it: every case runs
the real server.py on a temp tree and reads the answer. Shared kit: server_testkit.py. SERVER_UNDER_TEST=<path
to a server.py> loads a different server (its sibling hook_state.py comes along); an override never writes a
test marker. A missing server.py turns every test red.
"""

import copy
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time

_KIT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server_testkit.py")
_spec = importlib.util.spec_from_file_location("server_testkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
sys.modules["server_testkit"] = kit
_spec.loader.exec_module(kit)
globals().update({k: v for k, v in vars(kit).items() if not k.startswith("__") and k not in ("main", "finish")})

STATES = ("on", "off", "kept-off", "not-working", "not-connected", "outside")
EXTRA_FIELDS = {"state", "state_reason", "logging_only", "off_until", "can_switch", "can_keep_off", "cannot_switch_reason"}
# id: (state, can_switch, can_keep_off) for the fixture's default settings with every script healthy
BASELINE = {
    "git-guard": ("on", True, False), "doc-guard": ("on", True, True), "worktree-guard": ("on", True, False),
    "merge-guard": ("on", False, False), "phase-guard": ("on", True, True), "judge-guard": ("on", True, True),
    "no-rule-guard": ("on", False, False), "live-handoff": ("on", True, True),
    "scan-secrets": ("not-connected", False, False), "create-worktree": ("on", False, False),
    "verify-hook-wiring": ("not-connected", False, False), "gamma-app": ("outside", False, False),
    "delta-idle": ("not-connected", False, False)}
ROUTED_WORKING = ("git-guard", "doc-guard", "worktree-guard", "merge-guard", "phase-guard", "judge-guard",
                  "no-rule-guard", "live-handoff")


def mutated(fn, env_=None):
    settings = copy.deepcopy(default_settings(env_))
    fn(settings)
    return settings


def drop(settings, needle):
    """Remove every registration whose command contains needle."""
    for groups in settings["hooks"].values():
        for group in groups:
            group["hooks"] = [h for h in group["hooks"] if needle not in h.get("command", "")]


def table(hooks):
    return {i: (h["state"], h["can_switch"], h["can_keep_off"]) for i, h in hooks.items()}


def reason(h):
    return h["state_reason"].lower()


def probe_script(body):
    return lambda tree: tree.put("hooks/lib/launcher-check.sh", "#!/bin/bash\n" + body + "\n", 0o755)


@test("shape: top-level keys, now, live, categories, catalog order, and every hook's fields and types")
def _():
    s = shared()
    data = s.state()
    expect(set(data) == {"now", "live", "all_off_until", "categories", "hooks", "counts", "unlisted", "skips"}, sorted(data))
    expect(type(data["now"]) is int and abs(data["now"] - now_i()) <= 5, data["now"])
    expect(data["live"] is True and data["all_off_until"] is None and data["unlisted"] == [], data["live"])
    expect(set(data["counts"]) == {"status", "days", "total", "by_id", "undated", "unattributed"}, data["counts"])
    expect(data["counts"]["days"] == 30 and data["counts"]["status"] in ("counting", "ready", "failed"), data["counts"])
    catalog = make_catalog()
    expect(data["categories"] == catalog["categories"], "categories")
    expect([h["id"] for h in data["hooks"]] == IDS, "hooks must be in catalog order")
    for hook, entry in zip(data["hooks"], catalog["hooks"]):
        expect(set(hook) == set(entry) | EXTRA_FIELDS, hook["id"], "fields", sorted(set(hook) ^ (set(entry) | EXTRA_FIELDS)))
        expect(all(hook[k] == v for k, v in entry.items()), hook["id"], "catalog fields must pass through unchanged")
        expect(hook["state"] in STATES and isinstance(hook["state_reason"], str), hook["id"], hook["state"])
        expect(isinstance(hook["logging_only"], bool) and isinstance(hook["can_switch"], bool), hook["id"])
        expect(isinstance(hook["can_keep_off"], bool) and isinstance(hook["cannot_switch_reason"], str), hook["id"])
        expect(hook["off_until"] is None or type(hook["off_until"]) is int, hook["id"])
        expect((hook["cannot_switch_reason"] == "") == hook["can_switch"], hook["id"], "cannot_switch_reason is empty iff can_switch")


@test("baseline: state, can_switch and can_keep_off for every kind of hook in the fixture")
def _():
    got = table(shared().hooks())
    expect(got == BASELINE, {k: (got.get(k), BASELINE.get(k)) for k in BASELINE if got.get(k) != BASELINE[k]})


@test("baseline: a test copy (not under ~/.claude) judges its own files and reaches the same table; $HOME paths resolve into it")
def _():
    with env(live=False) as s:
        got = table(s.hooks())
        expect(got == BASELINE, {k: (got.get(k), BASELINE.get(k)) for k in BASELINE if got.get(k) != BASELINE[k]})


@test("logging_only: worktree-guard with WORKTREE_GUARD_MODE absent or 'log' is true; 'deny' or anything else is false")
def _():
    for env_, want in ((None, True), ({}, True), ({"WORKTREE_GUARD_MODE": "log"}, True),
                       ({"WORKTREE_GUARD_MODE": "deny"}, False), ({"WORKTREE_GUARD_MODE": "banana"}, False),
                       ({"OTHER": "x"}, True)):
        with env(settings=default_settings(env_)) as s:
            hooks = s.hooks()
            expect(hooks["worktree-guard"]["logging_only"] is want, env_, "->", hooks["worktree-guard"]["logging_only"])
            expect(not any(h["logging_only"] for i, h in hooks.items() if i != "worktree-guard"), env_, "other hooks are never logging_only")


@test("not-connected: a switchable or always-on hook with no registration says it should be connected and is not")
def _():
    s = shared()
    hooks = s.hooks()
    for hook_id in ("scan-secrets", "verify-hook-wiring"):
        h = hooks[hook_id]
        expect(h["state"] == "not-connected" and h["can_switch"] is False and h["cannot_switch_reason"], hook_id, h["state"])
        expect("connected" in reason(h) and "should" in reason(h), hook_id, "state_reason:", h["state_reason"])
    expect(hooks["delta-idle"]["state"] == "not-connected" and hooks["delta-idle"]["can_switch"] is False, "catalog kind not-connected")


@test("scenario: git-guard dropped from the live settings is not-connected, can_switch false, and says so")
def _():
    with env(settings=mutated(lambda st: drop(st, "git-guard.sh"))) as s:
        h = s.hooks()["git-guard"]
        expect(h["state"] == "not-connected" and h["can_switch"] is False and h["cannot_switch_reason"], h["state"], h["can_switch"])
        expect("connected" in reason(h) and "should" in reason(h), h["state_reason"])


@test("precedence: a hook registered nowhere is not-connected even with a valid note, all-off, or disableAllHooks")
def _():
    settings = mutated(lambda st: st.update({"disableAllHooks": True}))
    with env(settings=settings) as s:
        s.tree.put_note("scan-secrets", "until {}\n".format(now_i() + 600))
        s.tree.put_note("all", "until {}\n".format(now_i() + 900))
        hooks = s.hooks()
        for hook_id in ("scan-secrets", "verify-hook-wiring", "delta-idle"):
            expect(hooks[hook_id]["state"] == "not-connected", hook_id, hooks[hook_id]["state"])


@test("precedence: an outside hook is outside whatever notes, all-off or disableAllHooks say")
def _():
    with env(settings=mutated(lambda st: st.update({"disableAllHooks": True}))) as s:
        s.tree.put_note("gamma-app", "until {}\n".format(now_i() + 600))
        s.tree.put_note("all", "until {}\n".format(now_i() + 900))
        h = s.hooks()["gamma-app"]
        expect(h["state"] == "outside" and h["can_switch"] is False and h["off_until"] is None, h)


@test("not-working: a missing script, behind the launcher or direct, says it is missing; others stay on")
def _():
    def prepare(tree):
        os.remove(tree.p("hooks/phase-guard.sh"))
        os.remove(tree.p("hooks/create-worktree.sh"))
    with env(prepare=prepare) as s:
        hooks = s.hooks()
        for hook_id in ("phase-guard", "create-worktree"):
            h = hooks[hook_id]
            expect(h["state"] == "not-working" and re_any(reason(h), "missing", "not found", "does not exist"), hook_id, h["state"], h["state_reason"])
        expect(hooks["git-guard"]["state"] == "on" and hooks["doc-guard"]["state"] == "on", "others must stay on")
        expect(hooks["phase-guard"]["can_switch"] is True, "can_switch does not depend on whether the script works")


def re_any(text, *words):
    return any(w in text for w in words)


@test("scenario: doc-guard registered but not executable is not-working and says it is not executable (routed and direct)")
def _():
    def prepare(tree):
        os.chmod(tree.p("hooks/doc-guard.sh"), 0o644)
        os.chmod(tree.p("hooks/create-worktree.sh"), 0o644)
    with env(prepare=prepare) as s:
        hooks = s.hooks()
        for hook_id in ("doc-guard", "create-worktree"):
            expect(hooks[hook_id]["state"] == "not-working" and "executable" in reason(hooks[hook_id]), hook_id, hooks[hook_id]["state"], hooks[hook_id]["state_reason"])
        expect(hooks["doc-guard"]["can_switch"] is True and hooks["git-guard"]["state"] == "on", "can_switch stays, others stay on")


@test("not-working: a missing or non-executable launcher, or a missing launcher-check.sh, stops every routed hook only")
def _():
    for label, prepare in (("launcher missing", lambda t: os.remove(t.p("hooks/run-hook.sh"))),
                           ("launcher not executable", lambda t: os.chmod(t.p("hooks/run-hook.sh"), 0o644)),
                           ("checker missing", lambda t: os.remove(t.p("hooks/lib/launcher-check.sh"))),
                           ("checker not executable", lambda t: os.chmod(t.p("hooks/lib/launcher-check.sh"), 0o644))):
        with env(prepare=prepare) as s:
            hooks = s.hooks()
            for hook_id in ROUTED_WORKING:
                expect(hooks[hook_id]["state"] == "not-working" and hooks[hook_id]["state_reason"], label, hook_id, hooks[hook_id]["state"])
            expect(hooks["create-worktree"]["state"] == "on", label, "a direct hook does not use the launcher")
            expect(hooks["scan-secrets"]["state"] == "not-connected" and hooks["gamma-app"]["state"] == "outside", label)


@test("launcher probe: exit 47 is healthy; exit 2 is not-working and the reason says it is blocking every command")
def _():
    with env(prepare=probe_script("exit 2")) as s:
        hooks = s.hooks()
        for hook_id in ROUTED_WORKING:
            expect(hooks[hook_id]["state"] == "not-working" and "block" in reason(hooks[hook_id]), hook_id, hooks[hook_id]["state_reason"])
        expect(hooks["create-worktree"]["state"] == "on", "direct hook unaffected")


@test("launcher probe: exit 0, 1, 46, 48 or 255 is not-working and the reason does not claim it is blocking")
def _():
    for code in (0, 1, 46, 48, 255):
        with env(prepare=probe_script("exit {}".format(code))) as s:
            hooks = s.hooks()
            for hook_id in ("git-guard", "live-handoff", "merge-guard"):
                h = hooks[hook_id]
                expect(h["state"] == "not-working" and h["state_reason"] and "block" not in reason(h), code, hook_id, h["state"], h["state_reason"])
            expect(hooks["create-worktree"]["state"] == "on", code, "direct hook unaffected")


@test("launcher probe: a probe that hangs is cut off after about 2 seconds, its process group is killed, hooks not-working")
def _():
    holder = []

    def prepare(tree):
        pidfile = os.path.join(tree.base, "probe.pid")
        holder.append(pidfile)
        probe_script("sleep 60 &\necho $! > '{}'\nwait".format(pidfile))(tree)
    with env(prepare=prepare) as s:
        started = time.time()
        hooks = s.hooks()
        elapsed = time.time() - started
        try:
            expect(1.5 <= elapsed < 6.5, "the probe took", round(elapsed, 2), "s; the limit is 2 s")
            expect(hooks["git-guard"]["state"] == "not-working" and "block" not in reason(hooks["git-guard"]), hooks["git-guard"]["state_reason"])
            expect(os.path.exists(holder[0]), "the probe never ran")
            with open(holder[0]) as handle:
                pid = int(handle.read().strip())
            deadline, alive = time.time() + 3, True
            while alive and time.time() < deadline:
                try:
                    os.kill(pid, 0)
                    time.sleep(0.1)
                except OSError:
                    alive = False
            expect(not alive, "the hung probe's child (pid", pid, ") is still running: the process group was not killed")
        finally:
            if os.path.exists(holder[0]):
                try:
                    os.kill(int(open(holder[0]).read().strip()), signal.SIGKILL)
                except (OSError, ValueError):
                    pass


@test("launcher probe: at most once per request, however many hooks are routed (GET and POST)")
def _():
    holder = []

    def prepare(tree):
        holder.append(os.path.join(tree.base, "probe.count"))
        probe_script("echo x >> '{}'\nexit 47".format(holder[0]))(tree)

    def count():
        return len(open(holder[0]).read().split()) if os.path.exists(holder[0]) else 0
    with env(prepare=prepare) as s:
        base = count()
        s.get("/api/hooks")
        got = count() - base
        expect(got == 1, "GET /api/hooks ran the probe", got, "times; want exactly 1 (8 routed hooks exist)")
        base = count()
        expect(s.switch("git-guard", "off").status == 200, "flip")
        got = count() - base
        expect(got <= 1, "POST /api/switch ran the probe", got, "times; the limit is once per request")


@test("not-working: disableAllHooks true stops every registered hook; the string 'true' and false do not")
def _():
    with env(settings=mutated(lambda st: st.update({"disableAllHooks": True}))) as s:
        hooks = s.hooks()
        for hook_id in ROUTED_WORKING + ("create-worktree",):
            expect(hooks[hook_id]["state"] == "not-working" and hooks[hook_id]["state_reason"], hook_id, hooks[hook_id]["state"])
        expect(hooks["scan-secrets"]["state"] == "not-connected" and hooks["gamma-app"]["state"] == "outside", "unregistered and outside keep their state")
    for value in ("true", False, 1, None):
        with env(settings=mutated(lambda st: st.update({"disableAllHooks": value}))) as s:
            expect(table(s.hooks()) == BASELINE, "disableAllHooks", repr(value), "must not count")


@test("precedence: not-working beats kept-off and off (script missing with a keep note, a timer note, or all-off)")
def _():
    def prepare(tree):
        os.remove(tree.p("hooks/phase-guard.sh"))
        os.remove(tree.p("hooks/git-guard.sh"))
        tree.put_note("phase-guard", "keep\n")
        tree.put_note("git-guard", "until {}\n".format(now_i() + 600))
        tree.put_note("all", "until {}\n".format(now_i() + 900))
    with env(prepare=prepare) as s:
        hooks = s.hooks()
        expect(hooks["phase-guard"]["state"] == "not-working" and hooks["git-guard"]["state"] == "not-working", hooks["phase-guard"]["state"], hooks["git-guard"]["state"])
        expect(hooks["doc-guard"]["state"] == "off", "a working hook is off under all-off")


@test("kept-off: a valid keep note on a keep hook is kept-off, with all-off or not, and off_until is null")
def _():
    with env() as s:
        s.tree.put_note("doc-guard", "keep\n")
        h = s.hooks()["doc-guard"]
        expect(h["state"] == "kept-off" and h["off_until"] is None and h["can_keep_off"] is True and h["state_reason"], h)
        s.tree.put_note("all", "until {}\n".format(now_i() + 900))
        h = s.hooks()["doc-guard"]
        expect(h["state"] == "kept-off" and h["off_until"] is None, "all-off must not turn kept-off into off:", h["state"], h["off_until"])


@test("kept-off: a keep note on a timer hook is ignored, the hook stays on (and is off only by a real timer)")
def _():
    with env() as s:
        s.tree.put_note("git-guard", "keep\n")
        expect(s.hooks()["git-guard"]["state"] == "on", "keep on a timer hook must not count")
        s.tree.put_note("all", "until {}\n".format(now_i() + 900))
        h = s.hooks()["git-guard"]
        expect(h["state"] == "off" and h["off_until"] == s.state()["all_off_until"], "all-off still applies:", h["state"])


@test("off: an own timer note gives off with off_until, naming its own switch; all-off alone names the all-off switch")
def _():
    with env() as s:
        t1, t2 = now_i() + 600, now_i() + 1200
        s.tree.put_note("doc-guard", "until {}\n".format(t1))
        h = s.hooks()["doc-guard"]
        expect(h["state"] == "off" and h["off_until"] == t1 and "own switch" in reason(h) and "all-off" not in reason(h), h["state"], h["off_until"], h["state_reason"])
        s.tree.put_note("all", "until {}\n".format(t2))
        hooks = s.hooks()
        expect(s.state()["all_off_until"] == t2, "all_off_until")
        h = hooks["doc-guard"]
        expect(h["state"] == "off" and h["off_until"] == t2 and "own switch" in reason(h) and "all-off" in reason(h), "both notes:", h["off_until"], h["state_reason"])
        h = hooks["git-guard"]
        expect(h["state"] == "off" and h["off_until"] == t2 and "all-off" in reason(h) and "own switch" not in reason(h), "all only:", h["state_reason"])
        s.tree.put_note("doc-guard", "until {}\n".format(now_i() + 3000))
        h = s.hooks()["doc-guard"]
        expect(h["off_until"] == now_i() + 3000 or abs(h["off_until"] - (now_i() + 3000)) <= 2, "off_until is the LATER expiry when the own note is later:", h["off_until"])


@test("on: expired, too-far, malformed and non-file notes do not switch a hook off (a valid one does)")
def _():
    with env() as s:
        s.tree.put_note("git-guard", "until {}\n".format(now_i() + 600))
        expect(s.hooks()["git-guard"]["state"] == "off", "control: a valid note must switch git-guard off")
        for text in ("until {}\n".format(now_i() - 5), "until {}\n".format(now_i() + 99999), "until soon\n", "off\n", "", "until\n",
                     "until {}\r\n".format(now_i() + 600), "until {}\nuntil {}\n".format(now_i() + 600, now_i() + 600)):
            s.tree.put_note("git-guard", text)
            s.tree.put_note("all", text)
            hooks = s.hooks()
            expect(hooks["git-guard"]["state"] == "on" and hooks["doc-guard"]["state"] == "on", repr(text), hooks["git-guard"]["state"])
            expect(s.state()["all_off_until"] is None, repr(text), "all_off_until must be null")
        os.remove(os.path.join(s.tree.sw, "git-guard"))
        os.mkdir(os.path.join(s.tree.sw, "git-guard"))
        expect(s.hooks()["git-guard"]["state"] == "on", "a folder where a note should be")


@test("can_switch false: a hook with one unrouted registration, no rule, or no registration ignores every note")
def _():
    with env() as s:
        until = now_i() + 600
        for hook_id in ("merge-guard", "no-rule-guard", "scan-secrets", "create-worktree"):
            s.tree.put_note(hook_id, "until {}\n".format(until))
        s.tree.put_note("all", "until {}\n".format(until + 100))
        hooks = s.hooks()
        for hook_id, want in (("merge-guard", "on"), ("no-rule-guard", "on"), ("scan-secrets", "not-connected"), ("create-worktree", "on")):
            h = hooks[hook_id]
            expect(h["state"] == want and h["can_switch"] is False and h["can_keep_off"] is False and h["cannot_switch_reason"] and h["off_until"] is None,
                   hook_id, h["state"], h["can_switch"], h["off_until"])
        expect(hooks["git-guard"]["state"] == "off", "a switchable hook still obeys all-off")
        s.tree.put_note("merge-guard", "keep\n")
        expect(s.hooks()["merge-guard"]["state"] == "on", "a keep note on an unrouted hook")


@test("can_switch and can_keep_off: independent of all-off and of whether the script works; keep only for a keep rule")
def _():
    def prepare(tree):
        os.chmod(tree.p("hooks/judge-guard.sh"), 0o644)
        tree.put_note("all", "until {}\n".format(now_i() + 900))
    with env(prepare=prepare) as s:
        hooks = s.hooks()
        expect(hooks["judge-guard"]["state"] == "not-working" and hooks["judge-guard"]["can_switch"] is True and hooks["judge-guard"]["can_keep_off"] is True, hooks["judge-guard"])
        expect(hooks["git-guard"]["can_switch"] is True and hooks["git-guard"]["can_keep_off"] is False, "timer hook")
        expect(hooks["doc-guard"]["can_switch"] is True and hooks["doc-guard"]["can_keep_off"] is True, "keep hook")


@test("registrations: $HOME, ${HOME}, ~ spellings, an interpreter prefix and trailing arguments all register the hook")
def _():
    # the fixture spells doc-guard ${HOME}, worktree-guard ~, phase-guard 'bash ...', judge-guard with --strict
    got = table(shared().hooks())
    for hook_id in ("doc-guard", "worktree-guard", "phase-guard", "judge-guard", "live-handoff"):
        expect(got[hook_id] == BASELINE[hook_id], hook_id, got[hook_id])


@test("registrations: a path that is not under ~/.claude, or a command that is not one simple command, registers nothing")
def _():
    def mut(st):
        drop(st, "git-guard.sh")
        drop(st, "doc-guard.sh")
        drop(st, "worktree-guard.sh")
        drop(st, "phase-guard.sh")
        drop(st, "judge-guard.sh")
        group = st["hooks"]["PreToolUse"][0]["hooks"]
        group += [cmd("/opt/elsewhere/run-hook.sh /opt/elsewhere/hooks/git-guard.sh"),
                  cmd("/opt/elsewhere/hooks/doc-guard.sh"),
                  cmd(routed("worktree-guard.sh") + "; true"),
                  cmd("cd /tmp && " + direct("phase-guard.sh")),
                  cmd("X=1 " + direct("judge-guard.sh")),
                  cmd("$HOME/.claude/hooks/run-hook.sh")]
    with env(settings=mutated(mut)) as s:
        hooks = s.hooks()
        for hook_id in ("git-guard", "doc-guard", "worktree-guard", "phase-guard", "judge-guard"):
            expect(hooks[hook_id]["state"] == "not-connected", hook_id, hooks[hook_id]["state"], "(a registration that is not ours or not identifiable must not count)")
        expect(s.state()["unlisted"] == [], s.state()["unlisted"])


@test("registrations: wrong shapes in settings.json are skipped, never a crash; an http hook does not register a script")
def _():
    def mut(st):
        drop(st, "git-guard.sh")
        st["hooks"]["Stop"] = "nonsense"
        st["hooks"]["SessionStart"] = [7, {"hooks": "x"}, {"hooks": [1, None, {"type": "command"}, {"type": "command", "command": 5},
                                                                  {"type": "http", "command": routed("git-guard.sh")}]}]
        st["hooks"]["PreCompact"] = {"not": "a list"}
    with env(settings=mutated(mut)) as s:
        hooks = s.hooks()
        expect(hooks["git-guard"]["state"] == "not-connected", hooks["git-guard"]["state"])
    for settings in ({}, {"hooks": "x"}, {"hooks": {}}):
        with env(settings=settings) as s:
            hooks = s.hooks()
            expect(all(h["state"] == "not-connected" for i, h in hooks.items() if i not in ("gamma-app",)), settings, table(hooks))
            expect(hooks["gamma-app"]["state"] == "outside" and not any(h["can_switch"] for h in hooks.values()), settings)


@test("unlisted: registered scripts under hooks/ with no catalog entry, sorted, unique, relative, launcher excluded")
def _():
    def mut(st):
        group = st["hooks"]["PreToolUse"][0]["hooks"]
        group += [cmd(direct("zz-stray.sh")), cmd(routed("extra/aa-stray.sh")), cmd(direct("zz-stray.sh")),
                  cmd("bash " + direct("handoff/other.sh")), cmd("$HOME/.claude/scripts/not-under-hooks.sh"),
                  cmd("/usr/bin/true"), cmd("echo hi")]
    with env(settings=mutated(mut)) as s:
        unlisted = s.state()["unlisted"]
        expect(unlisted == ["extra/aa-stray.sh", "handoff/other.sh", "zz-stray.sh"], unlisted)


@test("no-switch reason: outside and not-connected-kind hooks give their reason only in state_reason")
def _():
    # The page shows state_reason and cannot_switch_reason one under the other, so a hook whose state_reason IS its own
    # kind_reason must not carry that same sentence again inside cannot_switch_reason.
    no_switch = "This hook has no switch."
    reasons = {"gamma-app": "GAMMA-REASON.", "delta-idle": "DELTA-REASON.", "create-worktree": "CREATE-REASON.",
               "verify-hook-wiring": "VERIFY-REASON."}
    catalog = make_catalog()
    for entry in catalog["hooks"]:
        if entry["id"] in reasons:
            entry["kind_reason"] = reasons[entry["id"]]
    with env(catalog=catalog) as s:
        hooks = s.hooks()
        expect(hooks["gamma-app"]["state_reason"] == "GAMMA-REASON." and hooks["delta-idle"]["state_reason"] == "DELTA-REASON.",
               "fixture check: these two show their own reason as state_reason",
               hooks["gamma-app"]["state_reason"], hooks["delta-idle"]["state_reason"])
        for hook_id in ("gamma-app", "delta-idle"):
            expect(hooks[hook_id]["cannot_switch_reason"] == no_switch, hook_id, "cannot_switch_reason", hooks[hook_id]["cannot_switch_reason"])
        for hook_id in ("create-worktree", "verify-hook-wiring"):
            want = no_switch + " " + reasons[hook_id]
            expect(hooks[hook_id]["cannot_switch_reason"] == want, hook_id, "cannot_switch_reason", hooks[hook_id]["cannot_switch_reason"])
        for hook_id, h in hooks.items():
            expect(not h["state_reason"] or h["state_reason"] not in h["cannot_switch_reason"],
                   hook_id, "the same sentence is in both:", h["state_reason"], "|", h["cannot_switch_reason"])


@test("settings re-read: a change to settings.json shows in the next reply (nothing is cached)")
def _():
    with env() as s:
        expect(s.hooks()["git-guard"]["state"] == "on", "start")
        s.tree.write_settings(mutated(lambda st: drop(st, "git-guard.sh")))
        expect(s.hooks()["git-guard"]["state"] == "not-connected", "a settings change was not picked up")
        s.tree.write_settings(default_settings())
        expect(s.hooks()["git-guard"]["state"] == "on", "restoring settings was not picked up")


if __name__ == "__main__":
    _rc = kit.main("hook_state")
    if _rc == 0 and kit.SERVER_PATH == kit.DEFAULT_SERVER:
        # A green run against the real server records the receipt; an override run never does.
        subprocess.run([sys.executable, "-I", "hooks/lib/write-test-marker.py", os.path.abspath(__file__)],
                       cwd=kit.MARKER_ROOT, check=True)
    sys.exit(_rc)
