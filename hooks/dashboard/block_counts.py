"""Counts how often each hook refused a tool call, from Claude Code's session logs, for the hook dashboard.

When a hook blocks a tool call, Claude Code writes the refusal into the session log
(~/.claude/projects/**/*.jsonl) as a failed tool result whose text starts
"<event> hook error: [<label>]: <what the hook printed>". This module reads those logs and returns
numbers only: a total, a count per hook ID, and how many refusals had no date or could not be matched to
a hook. It never returns, prints or stores any log text, file name or tool-call ID.

Matching a refusal to a hook, first rule that applies wins: (1) a script path other than run-hook.sh in
the bracketed label names the hook; (2) the output starts "<ID>:" for a known ID; (3) exactly one entry of
PATTERNS matches the output. Anything else is "unattributed" -- never guessed.

Spec: docs/features/hook-dashboard.md, "Contract 4 -- the server" (the `counts` paragraphs).
Fail direction: a log that cannot be read, or a line that is not a refusal, is skipped, so a problem makes
the numbers smaller, never wrong in the other direction. An unreadable projects folder gives zeros.

Runs on Python 3.9 (the system python3) and later: standard library only, no 3.10+ syntax or APIs.
"""

import calendar
import datetime
import json
import os
import re
from typing import Dict, Iterable, Optional

DAYS = 30
SECONDS_PER_DAY = 86400
LOG_SUFFIX = ".jsonl"
# A line is only parsed as JSON if it carries this; every refusal text contains it.
LINE_MARKER = b"hook error"

# "PreToolUse:Bash hook error: [" -- how Claude Code starts every hook refusal it logs.
REFUSAL_START = re.compile(r"\w+:\S+ hook error: \[")
# The label (a hook's command line, which may itself hold "[" and "]") ends at the first "]: ", or at a "]"
# that ends the text or is followed by a newline.
LABEL_END = re.compile(r"\]: |\]\n|\]\Z")
LAUNCHER_NAME = "run-hook.sh"
SCRIPT_SUFFIX = ".sh"

# "2026-12-18T19:06:07.123Z", "2026-12-18T21:06:07+02:00": a date, a time with optional fraction, and an
# offset that must be present.
TIMESTAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)\Z")

# Hooks whose refusal text does not begin "<ID>:". Only scan-secrets needs one: it starts with a file name.
PATTERNS = {
    # "/tmp/demo/config.txt:2: possible secret [AWS access key id]" (also "<write payload>:1: ..." and
    # "<path> (edit 2):1: ..."); scan-secrets' other messages start "scan-secrets:" and need no pattern.
    "scan-secrets": re.compile(r"[^\n]*:\d+: possible secret \["),
}  # type: Dict[str, "re.Pattern[str]"]


def _label_and_rest(text):
    """Split a refusal's text into (label, rest). rest is "" when the label is the end of the text."""
    start = REFUSAL_START.match(text)
    if start is None:
        return None
    body = text[start.end():]
    end = LABEL_END.search(body)
    if end is None:
        return body, ""
    rest = body[end.end():] if end.group() == "]: " else ""
    return body[:end.start()], rest


def _script_id(label):
    """The ID named by the first path-like word of the label that is not the launcher, None if no word is one."""
    for word in label.split():
        if "/" not in word:
            continue
        base = word.rsplit("/", 1)[1]
        if base == LAUNCHER_NAME:
            continue
        return base[:-len(SCRIPT_SUFFIX)] if base.endswith(SCRIPT_SUFFIX) else base
    return None


def attribute(text, known_ids):
    # type: (str, Iterable[str]) -> Optional[str]
    """The hook ID one refusal's tool_result text belongs to, or None when no rule places it."""
    split = _label_and_rest(text)
    if split is None:
        return None
    label, rest = split
    script = _script_id(label)
    if script is not None:
        # Rule 1 decides alone: a label naming some other script is never matched by guessing.
        return script if script in known_ids else None
    leading = rest.partition(":")
    if leading[1] and leading[0] in known_ids:
        return leading[0]
    matches = [hook for hook, pattern in PATTERNS.items() if pattern.match(rest)]
    if len(matches) == 1 and matches[0] in known_ids:
        return matches[0]
    return None


def _timestamp(value):
    """Epoch seconds (float) for an ISO 8601 string with an offset, else None."""
    if not isinstance(value, str):
        return None
    parts = TIMESTAMP.match(value)
    if parts is None:
        return None
    year, month, day, hour, minute, second = (int(parts.group(i)) for i in range(1, 7))
    zone = parts.group(8)
    offset = 0
    if zone != "Z":
        offset = (int(zone[1:3]) * 3600 + int(zone[4:6]) * 60) * (1 if zone[0] == "+" else -1)
        if int(zone[1:3]) > 23 or int(zone[4:6]) > 59:
            return None
    try:
        moment = datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    fraction = float("0." + parts.group(7)) if parts.group(7) else 0.0
    return calendar.timegm(moment.timetuple()) - offset + fraction


def _refusal_texts(entry):
    """Yield (tool_use_id or None, text) for each refusal block in one parsed log line."""
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "tool_result" or item.get("is_error") is not True:
            continue
        body = item.get("content")
        if isinstance(body, list):
            body = "\n".join(part["text"] for part in body if isinstance(part, dict)
                             and part.get("type") == "text" and isinstance(part.get("text"), str))
        if not isinstance(body, str) or REFUSAL_START.match(body) is None:
            continue
        tool_id = item.get("tool_use_id")
        yield (tool_id if isinstance(tool_id, str) else None), body


def _log_files(projects_dir):
    """Every regular (not symlinked) *.jsonl under projects_dir, at any depth. Unreadable folders are skipped."""
    for folder, _dirs, files in os.walk(projects_dir, followlinks=False):
        for name in files:
            path = os.path.join(folder, name)
            if name.endswith(LOG_SUFFIX) and not os.path.islink(path):
                yield path


def _log_lines(path):
    """The lines of one log that could hold a refusal. An unreadable file yields nothing."""
    try:
        with open(path, "rb") as handle:
            for raw in handle:
                if LINE_MARKER in raw:
                    yield raw
    except OSError:
        return


def _scan(projects_dir, known_ids):
    """Collect refusals once per call: ({tool_use_id: [earliest epoch or None, ID or None]}, [per-occurrence])."""
    by_call = {}
    anonymous = []
    for path in _log_files(projects_dir):
        for raw in _log_lines(path):
            try:
                entry = json.loads(raw.decode("utf-8", errors="replace"))
            except (ValueError, RecursionError):
                continue
            if not isinstance(entry, dict):
                continue
            stamp = None
            stamped = False
            for tool_id, text in _refusal_texts(entry):
                if not stamped:
                    stamp, stamped = _timestamp(entry.get("timestamp")), True
                if tool_id is None:
                    anonymous.append([stamp, attribute(text, known_ids)])
                    continue
                seen = by_call.get(tool_id)
                if seen is None:
                    by_call[tool_id] = [stamp, attribute(text, known_ids)]
                elif stamp is not None and (seen[0] is None or stamp < seen[0]):
                    seen[0] = stamp
    return list(by_call.values()) + anonymous


def count_refusals(projects_dir, now, known_ids, days=DAYS):
    # type: (str, float, Iterable[str], int) -> dict
    """Refusals in the last `days` days under projects_dir. Only numbers and known hook IDs are returned."""
    known = frozenset(known_ids)
    cutoff = now - days * SECONDS_PER_DAY
    total = undated = unattributed = 0
    by_id = {}  # type: Dict[str, int]
    for stamp, hook in _scan(projects_dir, known):
        if stamp is None:
            undated += 1
        elif stamp >= cutoff:
            total += 1
            if hook is None:
                unattributed += 1
            else:
                by_id[hook] = by_id.get(hook, 0) + 1
    return {"days": days, "total": total, "by_id": by_id, "undated": undated, "unattributed": unattributed}
