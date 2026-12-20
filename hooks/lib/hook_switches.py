"""Python mirror of the hook launcher's switch decision: is this hook switched off right now?

hooks/run-hook.sh decides in bash whether to run a hook or skip it. This module makes the same decision
for the dashboard server, the session-start wiring check and (through hook_state.py) the status line, so
none of them carries switch rules of its own.
It must agree with the launcher row for row: hooks/lib/switch-cases.tsv is run through both, and a
disagreement turns one of the two suites red. Spec: docs/features/hook-dashboard.md, "Contract 1 -- the switch".

Everything here fails toward "not skipped": a note, a clock or a rules file that cannot be trusted means the
hook runs. It only reads; nothing in this module writes a note.

Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import os
import re
import stat
from typing import Dict, NamedTuple, Optional, Tuple

MAX_AHEAD_SECONDS = 8 * 3600 + 60
RULES_FILE_NAME = "switch-rules.conf"
SWITCHES_SUBDIR = ("state", "switches")
ALL_NOTE_NAME = "all"

RULE_TIMER = "timer"
RULE_KEEP = "keep"
VALID_RULES = (RULE_TIMER, RULE_KEEP)

KIND_MISSING = "missing"
KIND_DOUBTFUL = "doubtful"
KIND_KEEP = "keep"
KIND_UNTIL = "until"

# The longest valid note is "until " + 11 digits + "\n" = 18 bytes; reading a few more is enough to tell
# a valid note from an oversized one, without ever reading a huge file.
NOTE_READ_LIMIT = 64
# Only these two separate rule fields or are trimmed from a rules line: str.split() would also split on
# a no-break space and other Unicode whitespace, which the launcher does not.
RULES_BLANKS = b" \t"
RULES_FIELD_SPLIT = re.compile(rb"[ \t]+")
# Bytes and [0-9] on purpose: in Python's re, `$` also matches before a trailing newline and \d matches
# non-ASCII digits, and either would accept a note the launcher refuses.
NOTE_KEEP = re.compile(rb"keep\n?")
NOTE_UNTIL = re.compile(rb"until ([0-9]{1,11})\n?")


class RulesUnreadable(Exception):
    """The rules file is missing, unreadable or not a file: nothing can be called switchable."""


class Note(NamedTuple):
    kind: str  # missing | doubtful | keep | until
    until: Optional[int]  # the expiry, only for a format- and time-valid "until" note


class Switch(NamedTuple):
    rule: Optional[str]  # timer | keep | None (not listed)
    own: Note
    all: Note
    skipped: bool
    kept_off: bool
    off_until: Optional[int]
    applies: Tuple[str, ...]  # which notes count, in the order "own", "all"


_MISSING = Note(KIND_MISSING, None)
_DOUBTFUL = Note(KIND_DOUBTFUL, None)


def load_rules(hooks_dir: str) -> Dict[str, str]:
    """{hook ID: rule} for every ID listed exactly once with a valid rule."""
    path = os.path.join(hooks_dir, RULES_FILE_NAME)
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:  # a missing file, a folder and a permission error are all "unreadable"
        raise RulesUnreadable("cannot read {}: {}".format(path, exc)) from exc
    rules = {}  # type: Dict[str, str]
    seen = set()
    for line in data.split(b"\n"):
        stripped = line.strip(RULES_BLANKS)
        if not stripped or stripped.startswith(b"#"):
            continue
        fields = RULES_FIELD_SPLIT.split(stripped)
        # surrogateescape keeps a line of invalid UTF-8 from stopping the later lines.
        hook_id = fields[0].decode("utf-8", "surrogateescape")
        # An ID on more than one line is ambiguous, valid or not, so it is not listed at all.
        if hook_id in seen:
            rules.pop(hook_id, None)
            continue
        seen.add(hook_id)
        if len(fields) == 2 and fields[1] in (b"timer", b"keep"):
            rules[hook_id] = fields[1].decode("ascii")
    return rules


def _is_good_clock(now: object) -> bool:
    return type(now) is int and now >= 0


def _read_note_bytes(path: str) -> Optional[bytes]:
    """The note's first bytes, or None when it is not a plain readable file."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        # O_NOFOLLOW and a second check close the gap between the lstat above and the open.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            return os.read(fd, NOTE_READ_LIMIT)
        finally:
            os.close(fd)
    except OSError:
        return None


def read_note(path: str, now: int) -> Note:
    """Judge one note on its own. A note that does not exist is "missing" whatever the clock says."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return _MISSING
    except OSError:
        return _DOUBTFUL
    if not _is_good_clock(now):
        return _DOUBTFUL
    data = _read_note_bytes(path)
    if data is None:
        return _DOUBTFUL
    if NOTE_KEEP.fullmatch(data):
        return Note(KIND_KEEP, None)
    match = NOTE_UNTIL.fullmatch(data)
    if match is None:
        return _DOUBTFUL
    until = int(match.group(1))
    if now < until <= now + MAX_AHEAD_SECONDS:
        return Note(KIND_UNTIL, until)
    return _DOUBTFUL


def _switches_dir(hooks_dir: str) -> str:
    return os.path.join(hooks_dir, *SWITCHES_SUBDIR)


def hook_switch(hooks_dir: str, hook_id: str, now: int, rules: Dict[str, str]) -> Switch:
    switches = _switches_dir(hooks_dir)
    own = read_note(os.path.join(switches, hook_id), now)
    all_note = read_note(os.path.join(switches, ALL_NOTE_NAME), now)
    rule = rules.get(hook_id)
    if rule is None:
        # Not listed: it can never be switched off, but its notes are still shown as they are.
        return Switch(None, own, all_note, False, False, None, ())

    own_counts = own.kind == KIND_UNTIL or (own.kind == KIND_KEEP and rule == RULE_KEEP)
    all_counts = all_note.kind == KIND_UNTIL
    applies = tuple(name for name, counts in (("own", own_counts), ("all", all_counts)) if counts)
    skipped = bool(applies)
    kept_off = rule == RULE_KEEP and own.kind == KIND_KEEP
    off_until = None
    if skipped and not kept_off:
        untils = [note.until for note, counts in ((own, own_counts), (all_note, all_counts))
                  if counts and note.until is not None]
        off_until = max(untils)
    return Switch(rule, own, all_note, skipped, kept_off, off_until, applies)


def all_off_until(hooks_dir: str, now: int) -> Optional[int]:
    """When the all-off note expires, or None when it is missing, doubtful or not an "until" note."""
    note = read_note(os.path.join(_switches_dir(hooks_dir), ALL_NOTE_NAME), now)
    return note.until if note.kind == KIND_UNTIL else None


def is_skipped(hooks_dir: str, hook_id: str, now: int) -> bool:
    """The launcher's answer. Never raises: any error means the hook runs."""
    try:
        rules = load_rules(hooks_dir)
        return hook_switch(hooks_dir, hook_id, now, rules).skipped is True
    except Exception:  # fail toward running the hook, whatever went wrong
        return False
