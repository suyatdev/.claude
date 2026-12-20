"""What the status line shows about switched-off hooks: two plain lines, asked on every redraw.

    /usr/bin/python3 -I -X pycache_prefix=<hooks>/state/pycache <hooks>/dashboard/switch_status.py

It takes no arguments and reads the same inputs the dashboard does (settings.json, the catalog, the rules and
the switch notes), then asks hook_state.build() what state each hook is in, so the bar and the dashboard answer
by one check and the bar has no switch rules of its own. It writes nothing except Python's compiled copies, and
those only where -X pycache_prefix points.

Output on success, exit 0: exactly two lines of plain ASCII.
  line 1: git-guard's state: running, switched-off, not-running, or blocking (the launcher's self-check exits
          2, so Claude Code refuses every command);
  line 2: the segment text, or empty.
On any error, exit 1 with nothing on stdout and one line on stderr that names the cause and quotes no file.

When the status line is cancelled it is sent SIGTERM; this carries on to its normal end (an empty handler, not
SIG_IGN: an ignored signal would be inherited by the launcher it starts, which then could not be stopped by
it), and gives the launcher's self-check 1 second, not the dashboard's 2.

Spec: docs/features/hook-switch-visibility.md, "Contract 3 -- the status line".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import json
import os
import signal
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
ROOT_TREE = os.path.dirname(HOOKS)
for _folder in (os.path.join(HOOKS, "lib"), HERE):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import catalog as catalog_module  # noqa: E402  (needs the path set above)
import hook_state  # noqa: E402
import hook_switches  # noqa: E402

PROGRAM = "switch_status.py"
GIT_GUARD_ID = "git-guard"
LAUNCHER_LIMIT_SECONDS = 1
HANDLED_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

WORD_RUNNING = "running"
WORD_SWITCHED_OFF = "switched-off"
WORD_NOT_RUNNING = "not-running"
WORD_BLOCKING = "blocking"

TEXT_BLOCKING = "hook launcher: blocking all commands"
TEXT_ALL_BROKEN = "all switchable hooks: may not be running"
OFF_STATES = (hook_state.STATE_OFF, hook_state.STATE_KEPT_OFF)
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60
HOURS_ON_CLOCK = 12


class Stop(Exception):
    """An error with a fixed one-line cause."""


def _carry_on(_signum: int, _frame: Any) -> None:
    """Do nothing: the helper finishes its answer whatever it is told while the bar is being redrawn."""


def clock_text(epoch: int) -> str:
    """4:10 PM: local time, 12-hour, no leading zero, whatever the locale (no strftime, so no %p)."""
    local = time.localtime(epoch)
    return "{}:{:02d} {}".format(local.tm_hour % HOURS_ON_CLOCK or HOURS_ON_CLOCK, local.tm_min,
                                 "AM" if local.tm_hour < HOURS_ON_CLOCK else "PM")


def read_inputs() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    """settings.json, the catalog and the rules. An unreadable rules file is {}: the launcher then runs every
    hook, so no hook is off and no hook can be switched."""
    try:
        with open(os.path.join(ROOT_TREE, "settings.json"), "rb") as handle:
            settings = json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise Stop("cannot read settings.json") from None
    if not isinstance(settings, dict):
        raise Stop("cannot read settings.json")
    try:
        catalog = catalog_module.load(os.path.join(HOOKS, "catalog.json"))
    except catalog_module.CatalogError:
        raise Stop("cannot read hooks/catalog.json") from None
    try:
        rules = hook_switches.load_rules(HOOKS)
    except hook_switches.RulesUnreadable:
        rules = {}
    return settings, catalog, rules


class RecordingProbe:
    """Hands build() the launcher check and remembers its answers, so "the probe said blocking" can be asked
    afterwards without running the check again (or running it when build() never needed it)."""

    def __init__(self, probe: Any) -> None:
        self._probe = probe
        self.answers = []  # type: List[Optional[hook_state.ProbeResult]]

    def __call__(self) -> Optional[hook_state.ProbeResult]:
        result = self._probe()
        self.answers.append(result)
        return result

    @property
    def blocking(self) -> bool:
        return any(answer is not None and answer.blocking for answer in self.answers)


def git_guard_word(hooks: List[Dict[str, Any]]) -> str:
    """Line 1 for git-guard alone. A hook the catalog does not list cannot be found on, so it is not running."""
    for hook in hooks:
        if hook["id"] != GIT_GUARD_ID:
            continue
        if hook["state"] == hook_state.STATE_ON:
            return WORD_RUNNING
        return WORD_SWITCHED_OFF if hook["state"] in OFF_STATES else WORD_NOT_RUNNING
    return WORD_NOT_RUNNING


def stay_off_count(off: List[Dict[str, Any]], all_until: int) -> int:
    """How many off hooks will still be off after the all-off note ends: kept off, or on a later timer."""
    return sum(1 for hook in off if hook["state"] == hook_state.STATE_KEPT_OFF or hook["off_until"] > all_until)


def segment_text(hooks: List[Dict[str, Any]], all_until: Optional[int], blocking: bool) -> str:
    """The first row of the contract's table that applies."""
    if blocking:
        return TEXT_BLOCKING
    switchable = [hook for hook in hooks if hook["can_switch"]]
    if switchable and all(hook["state"] == hook_state.STATE_NOT_WORKING for hook in switchable):
        return TEXT_ALL_BROKEN
    off = [hook for hook in hooks if hook["state"] in OFF_STATES]
    if not off:
        return ""
    if all_until is not None:
        text = "all switchable hooks off until {}".format(clock_text(all_until))
        staying = stay_off_count(off, all_until)
        if staying:
            text += ", then {} {} off".format(staying, "stays" if staying == 1 else "stay")
        return text
    if len(off) == 1:
        hook = off[0]
        if hook["state"] == hook_state.STATE_KEPT_OFF:
            return "{}: kept off".format(hook["id"])
        return "{}: off until {}".format(hook["id"], clock_text(hook["off_until"]))
    timed = [hook["off_until"] for hook in off if hook["state"] != hook_state.STATE_KEPT_OFF]
    if timed:
        return "{} hooks off, next back {}".format(len(off), clock_text(min(timed)))
    return "{} hooks kept off".format(len(off))


def answer() -> str:
    """The two output lines, ending in a newline. Raises Stop for a cause that has a fixed line."""
    for number in HANDLED_SIGNALS:
        signal.signal(number, _carry_on)  # before the launcher starts, so it never starts ignoring them
    now = int(time.time())
    settings, catalog, rules = read_inputs()
    probe = RecordingProbe(hook_state.LauncherProbe(HOOKS, LAUNCHER_LIMIT_SECONDS))
    hooks, _unlisted = hook_state.build(settings, catalog, rules, HOOKS, ROOT_TREE, now, probe)
    not_working = any(hook["state"] == hook_state.STATE_NOT_WORKING for hook in hooks)
    blocking = not_working and probe.blocking
    word = WORD_BLOCKING if blocking else git_guard_word(hooks)
    text = segment_text(hooks, hook_switches.all_off_until(HOOKS, now), blocking)
    return "{}\n{}\n".format(word, text).encode("ascii").decode("ascii")


def main() -> int:
    try:
        lines = answer()
        sys.stdout.write(lines)
        sys.stdout.flush()
    except Stop as why:
        sys.stderr.write("{}: {}\n".format(PROGRAM, why))
        return 1
    except Exception as exc:  # whatever else went wrong: the type is the only thing safe to name
        sys.stderr.write("{}: unexpected error ({})\n".format(PROGRAM, type(exc).__name__))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
