"""Works out what state each hook is in, for the hook dashboard: on, off, kept off, not working, not connected.

The dashboard server hands this module what it has just read (settings.json, the catalog, the rules file),
the clock, and a way to test the hook launcher; it gets back one object per catalog hook, in catalog order,
plus the scripts settings.json runs that the catalog does not know. Nothing here speaks HTTP or writes a file.
The status line asks the same question through hooks/dashboard/switch_status.py, so the bar and the page agree.
The switch decision itself (is this hook skipped right now?) is hook_switches.py's; this module has no
switch rules of its own.

A registration is a `type: "command"` entry in settings.json. Its command is read the way
hooks/verify-hook-wiring.sh reads it (one simple command, an optional interpreter first, the launcher
optionally in front of the script), with one difference: only a path that starts $HOME/.claude/,
${HOME}/.claude/ or ~/.claude/ is ours, and it resolves into the tree this copy lives in, so a test copy
judges itself. Any other path is not ours and registers nothing.

Spec: docs/features/hook-dashboard.md, "Contract 4 -- the server" (the state paragraphs).
Fail direction: a command that cannot be read with certainty registers nothing, so the hook shows as
not connected rather than as working.

Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import os
import shlex
import signal
import subprocess
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import hook_switches

LAUNCHER_NAME = "run-hook.sh"
CHECKER_RELATIVE = os.path.join("lib", "launcher-check.sh")
PROBE_TIMEOUT_SECONDS = 2
PROBE_OK_EXIT = 47
# Claude Code reads exit 2 from a hook as "block this call".
PROBE_BLOCKING_EXIT = 2
RESTORE_LAUNCHER = "cd ~/.claude && git checkout -- hooks/run-hook.sh"
# A command with any of these is more than one simple command, so the script it runs cannot be named.
SHELL_METACHARACTERS = ";&|<>`()\n"
INTERPRETERS = frozenset(("bash", "sh", "zsh", "python3", "/bin/bash", "/bin/sh", "/bin/zsh"))
OUR_PREFIXES = ("$HOME/.claude/", "${HOME}/.claude/", "~/.claude/")
LOGGING_ONLY_ID = "worktree-guard"
LOGGING_ONLY_ENV = "WORKTREE_GUARD_MODE"
LOGGING_MODE = "log"

STATE_OUTSIDE = "outside"
STATE_NOT_CONNECTED = "not-connected"
STATE_NOT_WORKING = "not-working"
STATE_KEPT_OFF = "kept-off"
STATE_OFF = "off"
STATE_ON = "on"
KIND_SWITCHABLE = "switchable"
KIND_NOT_CONNECTED = "not-connected"
NO_SWITCH = "This hook has no switch."


class Registration(NamedTuple):
    script: str  # absolute path of the script that runs (the hook behind the launcher when routed)
    routed: bool  # goes through the launcher
    interpreter: bool  # an interpreter word comes first, so the script itself needs no execute bit


class ProbeResult(NamedTuple):
    blocking: bool
    reason: str  # a plain sentence; only a blocking one contains the word "block"


class LauncherProbe:
    """Runs the launcher check at most once, however many hooks ask: the answer is kept for this request.

    The time limit is the dashboard's 2 seconds unless the caller gives another: the status line gives 1."""

    def __init__(self, hooks_dir: str, timeout_seconds: int = PROBE_TIMEOUT_SECONDS) -> None:
        self._launcher = os.path.join(hooks_dir, LAUNCHER_NAME)
        self._checker = os.path.join(hooks_dir, CHECKER_RELATIVE)
        self._timeout = timeout_seconds
        self._done = False
        self._result = None  # type: Optional[ProbeResult]

    def __call__(self) -> Optional[ProbeResult]:
        """None when the launcher is healthy, otherwise why not."""
        if not self._done:
            self._result = self._run()
            self._done = True
        return self._result

    def _run(self) -> Optional[ProbeResult]:
        # Its own process group, so a hang can be killed whole instead of leaving what it started running.
        try:
            process = subprocess.Popen([self._launcher, self._checker], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
        except OSError:
            return ProbeResult(False, "The hook launcher could not be started to check it.")
        try:
            code = process.wait(timeout=self._timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass  # already gone
            process.wait()
            return ProbeResult(False, "The hook launcher's self-check did not finish within {} seconds, "
                               "so its hooks may not be running.".format(self._timeout))
        if code == PROBE_OK_EXIT:
            return None
        if code == PROBE_BLOCKING_EXIT:
            return ProbeResult(True, "The hook launcher is broken: its self-check exited 2, which Claude Code "
                               "reads as \"block\", so it is refusing every command. Fix it from your own "
                               "Terminal with: {}".format(RESTORE_LAUNCHER))
        return ProbeResult(False, "The hook launcher's self-check failed (it exited {} instead of {}), so its "
                           "hooks may not be running.".format(code, PROBE_OK_EXIT))


def _our_path(word: str, tree_root: str) -> Optional[str]:
    """The absolute path inside this tree that a ~/.claude/... word names, or None when it is not ours."""
    for prefix in OUR_PREFIXES:
        if word.startswith(prefix):
            rest = word[len(prefix):]
            if not rest or "$" in rest or "~" in rest:
                return None
            return os.path.normpath(os.path.join(tree_root, rest))
    return None


def parse_command(command: str, hooks_dir: str, tree_root: str) -> Optional[Registration]:
    """The script a hook command runs, or None when it is not one of ours or cannot be named with certainty."""
    if any(mark in command for mark in SHELL_METACHARACTERS):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if not words:
        return None
    index = 0
    if words[0] in INTERPRETERS:
        index = 1
    elif "=" in words[0]:
        return None  # a leading VAR=value assignment: the script is elsewhere
    if index >= len(words):
        return None
    first = _our_path(words[index], tree_root)
    if first is None:
        return None
    if first != os.path.join(hooks_dir, LAUNCHER_NAME):
        return Registration(first, False, index == 1)
    if index + 1 >= len(words):
        return None  # the launcher with nothing to run
    target = _our_path(words[index + 1], tree_root)
    return None if target is None else Registration(target, True, index == 1)


def registrations(settings: Dict[str, Any], hooks_dir: str, tree_root: str) -> List[Registration]:
    """Every command registration we can name, in settings order; wrong shapes are skipped."""
    found = []  # type: List[Registration]
    events = settings.get("hooks")
    if not isinstance(events, dict):
        return found
    for groups in events.values():
        if not isinstance(groups, list):
            continue
        for group in groups:
            entries = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("type") != "command":
                    continue
                command = entry.get("command")
                parsed = parse_command(command, hooks_dir, tree_root) if isinstance(command, str) else None
                if parsed is not None:
                    found.append(parsed)
    return found


def _file_problem(path: str, label: str, needs_exec: bool) -> Optional[str]:
    if not os.path.exists(path):
        return "{} is missing, so it cannot run.".format(label)
    if not os.path.isfile(path):
        return "{} is not a file, so it cannot run.".format(label)
    if needs_exec and not os.access(path, os.X_OK):
        return "{} is not executable, so it cannot run (fix with chmod +x).".format(label)
    return None


def _working_problem(regs: List[Registration], settings: Dict[str, Any], hooks_dir: str,
                     launcher_problem: Optional[str], probe: Any) -> Optional[str]:
    """Why a registered hook cannot run, as a sentence, or None when nothing is known to be wrong."""
    if settings.get("disableAllHooks") is True:
        return "Claude Code has all hooks turned off (disableAllHooks is true in settings.json), so this one does not run."
    for reg in regs:
        label = "Its script {}".format(os.path.relpath(reg.script, hooks_dir))
        problem = _file_problem(reg.script, label, reg.routed or not reg.interpreter)
        if problem:
            return problem
    if any(reg.routed for reg in regs):
        if launcher_problem:
            return launcher_problem
        result = probe()
        if result is not None:
            return result.reason
    return None


def _launcher_problem(hooks_dir: str) -> Optional[str]:
    problem = _file_problem(os.path.join(hooks_dir, LAUNCHER_NAME), "The hook launcher run-hook.sh", True)
    if problem:
        return problem
    return _file_problem(os.path.join(hooks_dir, CHECKER_RELATIVE), "The launcher's self-check script lib/launcher-check.sh", True)


def _cannot_switch_reason(entry: Dict[str, Any], registered: bool, all_routed: bool, rule: Optional[str]) -> str:
    if entry["kind"] != KIND_SWITCHABLE:
        return "{} {}".format(NO_SWITCH, entry["kind_reason"])
    if not registered:
        return "It is not connected in settings.json, so a switch would do nothing."
    if not all_routed:
        return "settings.json runs it directly in at least one place, not through the launcher, so a switch would not stop it."
    if rule is None:
        return "It is not listed in the switch rules, so it can never be switched off."
    return ""


def _note_reason(applies: Tuple[str, ...]) -> str:
    names = {"own": "its own switch", "all": "the all-off switch"}
    return "Switched off by {}.".format(" and by ".join(names[name] for name in applies))


def _hook_object(entry: Dict[str, Any], regs: List[Registration], settings: Dict[str, Any], rules: Dict[str, str],
                 hooks_dir: str, now: int, launcher_problem: Optional[str], probe: Any) -> Dict[str, Any]:
    hook_id = entry["id"]
    rule = rules.get(hook_id)
    registered = bool(regs)
    all_routed = registered and all(reg.routed for reg in regs)
    can_switch = entry["kind"] == KIND_SWITCHABLE and all_routed and rule is not None
    env = settings.get("env")
    mode_set = isinstance(env, dict) and LOGGING_ONLY_ENV in env
    logging_only = hook_id == LOGGING_ONLY_ID and (not mode_set or env[LOGGING_ONLY_ENV] == LOGGING_MODE)
    hook = dict(entry)
    hook.update({"state": STATE_ON, "state_reason": "", "logging_only": logging_only, "off_until": None,
                 "can_switch": can_switch, "can_keep_off": can_switch and rule == hook_switches.RULE_KEEP,
                 "cannot_switch_reason": "" if can_switch else _cannot_switch_reason(entry, registered, all_routed, rule)})
    if entry["kind"] == "outside":
        # state_reason already carries the hook's own reason, so the page must not show it a second time.
        hook.update(state=STATE_OUTSIDE, state_reason=entry["kind_reason"], cannot_switch_reason=NO_SWITCH)
        return hook
    if not registered:
        if entry["kind"] == KIND_NOT_CONNECTED:
            hook.update(state=STATE_NOT_CONNECTED, state_reason=entry["kind_reason"], cannot_switch_reason=NO_SWITCH)
        else:
            hook.update(state=STATE_NOT_CONNECTED,
                        state_reason="This hook should be connected in settings.json and is not, so it is not running.")
        return hook
    problem = _working_problem(regs, settings, hooks_dir, launcher_problem, probe)
    if problem:
        hook.update(state=STATE_NOT_WORKING, state_reason=problem)
        return hook
    if can_switch:
        switch = hook_switches.hook_switch(hooks_dir, hook_id, now, rules)
        if switch.kept_off:
            hook.update(state=STATE_KEPT_OFF, state_reason="Kept off by its own switch until you turn it back on.")
        elif switch.skipped:
            hook.update(state=STATE_OFF, off_until=switch.off_until, state_reason=_note_reason(switch.applies))
    if hook["state"] == STATE_ON and logging_only:
        hook["state_reason"] = "It runs, but only writes down what it would block; it blocks nothing right now."
    return hook


def _scripts_by_hook(catalog: Dict[str, Any], hooks_dir: str) -> Dict[str, str]:
    by_path = {}  # type: Dict[str, str]
    for entry in catalog["hooks"]:
        by_path.setdefault(os.path.normpath(os.path.join(hooks_dir, entry["script"])), entry["id"])
    return by_path


def _unlisted(regs: List[Registration], known: Dict[str, str], hooks_dir: str) -> List[str]:
    launcher = os.path.join(hooks_dir, LAUNCHER_NAME)
    inside = hooks_dir.rstrip(os.sep) + os.sep
    paths = {reg.script for reg in regs if reg.script not in known and reg.script != launcher
             and reg.script.startswith(inside)}
    return sorted(os.path.relpath(path, hooks_dir) for path in paths)


def build(settings: Dict[str, Any], catalog: Dict[str, Any], rules: Dict[str, str], hooks_dir: str,
          tree_root: str, now: int, probe: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """(hook objects in catalog order, unlisted scripts). `probe` is a LauncherProbe: it is called only when a
    routed hook needs it, and only the first call runs anything."""
    regs = registrations(settings, hooks_dir, tree_root)
    known = _scripts_by_hook(catalog, hooks_dir)
    per_hook = {}  # type: Dict[str, List[Registration]]
    for reg in regs:
        if reg.script in known:
            per_hook.setdefault(known[reg.script], []).append(reg)
    launcher_problem = _launcher_problem(hooks_dir)
    hooks = [_hook_object(entry, per_hook.get(entry["id"], []), settings, rules, hooks_dir, now, launcher_problem, probe)
             for entry in catalog["hooks"]]
    return hooks, _unlisted(regs, known, hooks_dir)
