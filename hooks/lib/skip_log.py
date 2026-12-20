"""The record of skipped hooks, as the dashboard reads it: how many times each hook was skipped, and clean-up.

hooks/run-hook.sh appends one line to <hooks dir>/state/skips/<N>.log whenever it skips a switched-off hook,
where N is epoch seconds // 2592000 (30 days). Six tab-separated fields: time, hook ID, note, event, session,
call. This module only reads those files, and deletes the old ones; nothing here writes a line.

    count_skips(hooks_dir, now)  ->  {"days": 30, "by_id": {ID: {"count", "last"}}, "unreadable": lines}
    delete_old(hooks_dir, now)   ->  True when the clean-up went through, False when any part of it did not

count_skips raises SkipLogUnreadable rather than give a total it cannot stand behind: half a record would be a
false number. It never waits on a named pipe and never follows a link: each file is checked with lstat, opened
with O_NOFOLLOW | O_NONBLOCK from the skips folder's own descriptor, and checked again once open.

A last line without its newline is a skip still being written (the launcher writes a whole line in one append),
so it is left out of every number, unreadable included; it counts as soon as its newline arrives. Lines that
cannot be understood count as `unreadable`, and nowhere else. A line older than the window is not counted
whatever it names, so it is never `unreadable` either.

Spec: docs/features/hook-switch-visibility.md, "Contract 2 -- reading it on the dashboard".
Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import errno
import os
import re
import stat
import sys
from typing import Any, BinaryIO, Dict, List, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import hook_switches  # noqa: E402  (needs the path set above)

DAYS = 30
SECONDS_PER_DAY = 86400
PERIOD_SECONDS = 30 * SECONDS_PER_DAY  # 2592000: the launcher's N is epoch seconds divided by this
AHEAD_SECONDS = 60  # a skip written while the page is being answered
SKIPS_SUBDIR = ("state", "skips")
FIELD_COUNT = 6
TIME_MAX_DIGITS = 11
# [0-9] and fullmatch on purpose: \d accepts non-ASCII digits and $ accepts a trailing newline, and the
# launcher writes neither.
LOG_NAME = re.compile(r"([0-9]+)\.log")
# Longer than any real period number; a name beyond it is a number far above this one, so it is never "lower".
MAX_NUMBER_DIGITS = 18


class SkipLogUnreadable(Exception):
    """The record cannot be read in full: no total is given."""


def _skips_path(hooks_dir: str) -> str:
    return os.path.join(hooks_dir, *SKIPS_SUBDIR)


def _is_good_clock(now: object) -> bool:
    return type(now) is int and now >= 0


def _open_skips(path: str) -> Optional[int]:
    """The skips folder's descriptor, or None when there is no such folder yet.

    OSError for a link, anything that is not a folder, or a folder that cannot be opened. A link is refused
    twice, by lstat and by O_NOFOLLOW at the open, so a swap between the two does not get through.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(errno.ENOTDIR, "skips is a link or not a folder")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.ENOTDIR, "skips is not a folder")
    except OSError:
        os.close(fd)
        raise
    return fd


def _open_log(dir_fd: int, name: str) -> Optional[BinaryIO]:
    """The log opened for reading, or None when it is not there. OSError unless it is a plain readable file."""
    try:
        info = os.lstat(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError(errno.EINVAL, "{} is a link or not a regular file".format(name))
    # O_NONBLOCK: if a pipe was swapped in after the lstat, the open still returns at once and fstat refuses it.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "{} is not a regular file".format(name))
        return os.fdopen(fd, "rb")
    except OSError:
        os.close(fd)
        raise


def _tally(handle: BinaryIO, ids: Dict[bytes, str], oldest: int, newest: int,
           found: Dict[str, List[int]]) -> int:
    """Add this file's good lines to `found` ({ID: [count, last]}) and return how many lines were unreadable."""
    unreadable = 0
    for raw in handle:
        if raw[-1:] != b"\n":
            break  # still being written; only the last line of a file can lack its newline
        fields = raw[:-1].split(b"\t")
        if len(fields) != FIELD_COUNT:
            unreadable += 1
            continue
        stamp = fields[0]
        # bytes.isdigit() is ASCII only and false for an empty value, unlike str.isdigit().
        if len(stamp) > TIME_MAX_DIGITS or not stamp.isdigit():
            unreadable += 1
            continue
        when = int(stamp)
        if when < oldest:
            continue
        hook_id = ids.get(fields[1])
        if hook_id is None or when > newest:
            unreadable += 1
            continue
        entry = found.get(hook_id)
        if entry is None:
            found[hook_id] = [1, when]
        else:
            entry[0] += 1
            if when > entry[1]:
                entry[1] = when
    return unreadable


def count_skips(hooks_dir: str, now: int) -> Dict[str, Any]:
    """Skips per hook from 30 days before `now` to 60 seconds after it; raises SkipLogUnreadable if it cannot."""
    if not _is_good_clock(now):
        raise SkipLogUnreadable("the clock reading is not a whole number of seconds")
    try:
        rules = hook_switches.load_rules(hooks_dir)
    except hook_switches.RulesUnreadable as exc:
        raise SkipLogUnreadable("the rules file cannot be read") from exc
    ids = {hook_id.encode("utf-8", "surrogateescape"): hook_id for hook_id in rules}
    oldest, newest = now - DAYS * SECONDS_PER_DAY, now + AHEAD_SECONDS
    found = {}  # type: Dict[str, List[int]]
    unreadable = 0
    try:
        dir_fd = _open_skips(_skips_path(hooks_dir))
        if dir_fd is not None:
            try:
                this_period = now // PERIOD_SECONDS
                for number in (this_period - 1, this_period):
                    handle = _open_log(dir_fd, "{}.log".format(number))
                    if handle is None:
                        continue
                    with handle:
                        unreadable += _tally(handle, ids, oldest, newest, found)
            finally:
                os.close(dir_fd)
    except OSError as exc:
        raise SkipLogUnreadable("the skip record cannot be read: {}".format(exc)) from exc
    by_id = {hook_id: {"count": entry[0], "last": entry[1]} for hook_id, entry in found.items()}
    return {"days": DAYS, "by_id": by_id, "unreadable": unreadable}


def _is_old(name: str, floor: int) -> bool:
    """True for <digits>.log whose number is below `floor`; leading zeros do not make a name different."""
    match = LOG_NAME.fullmatch(name)
    if match is None:
        return False
    digits = match.group(1).lstrip("0") or "0"
    return len(digits) <= MAX_NUMBER_DIGITS and int(digits) < floor


def _delete_files(dir_fd: int, floor: int) -> bool:
    """Delete the old regular files; every one is tried. False if any could not be deleted."""
    clean = True
    for name in os.listdir(dir_fd):
        if not _is_old(name, floor):
            continue
        try:
            if stat.S_ISREG(os.lstat(name, dir_fd=dir_fd).st_mode):  # a link, folder or pipe is left alone
                os.unlink(name, dir_fd=dir_fd)
        except FileNotFoundError:
            continue  # already gone is what was wanted
        except OSError:
            clean = False
    return clean


def delete_old(hooks_dir: str, now: int) -> bool:
    """Delete skip files older than the previous period. Never raises: any problem is False, and the rest still runs.

    No folder yet is True. A linked or non-folder skips deletes nothing and is False.
    """
    try:
        if not _is_good_clock(now):
            return False
        dir_fd = _open_skips(_skips_path(hooks_dir))
        if dir_fd is None:
            return True
        try:
            return _delete_files(dir_fd, now // PERIOD_SECONDS - 1)
        finally:
            os.close(dir_fd)
    except Exception:  # the dashboard must start whatever went wrong here
        return False
