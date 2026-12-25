"""The rules of the session board: which stage and which status line a card shows, which pull request belongs
to it, and how many pull requests wait for a merge. Pure functions over plain values: no file, no command, no
clock. The caller reads the world and passes it in; nothing here changes an argument.

Spec: docs/features/session-board.md, Contract 1 ("what a card shows"). Standard library only, Python 3.9.
"""

import re
from typing import AbstractSet, Any, Dict, List, NamedTuple, Optional, Pattern, Set, Tuple

DEFAULT_BRANCH = "main"

PHASE_PLANNING = "planning"
PHASE_IMPLEMENTATION = "implementation"
PHASE_REVIEW = "review"
PHASES = (PHASE_PLANNING, PHASE_IMPLEMENTATION, PHASE_REVIEW)
NO_BRANCH_WORDS = ("", "none", "tbd", "null")

HEADER_RULE = "---"
# A value ends at a "#" that starts a word, or at the end of the line.
COMMENT_RE = re.compile(r"(^|\s)#")
QUOTES = "'\""
# A fence opens with three or more backticks or tildes after any indentation; text may follow on that line.
FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
# A closer is nothing but that sign, indented or followed by blanks.
FENCE_RUN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")
BACKTICK = "`"
NO_LIMIT = float("inf")
HEADING_SIGN = "#"
MAX_HEADING_SIGNS = 6
BLANKS = " \t"
BOX_RE = re.compile(r"\[([ xX])\]")
EMPTY_BOX = " "

APPROVAL_REASONS = ("permission prompt", "sandbox request")
ANSWER_REASON = "input needed"

STATUS_WAITING = "waiting"
STATUS_BUSY = "busy"
STATUS_IDLE = "idle"

LINE_NEEDS_APPROVAL = "needs_approval"
LINE_NEEDS_ANSWER = "needs_answer"
LINE_NEEDS_OTHER = "needs_other"
LINE_JUDGE = "judge"
LINE_WORKING = "working"
LINE_IDLE = "idle"
LINE_UNKNOWN = "unknown"

SINCE_EXACT = "exact"
SINCE_AT_LEAST = "at_least"
SINCE_NONE = "none"

PULL_DRAFT = "draft"
PULL_OPEN = "open"
PULL_MERGED = "merged"
PULL_CLOSED = "closed"
PULL_UNKNOWN = "unknown"
FINISHED_PULLS = (PULL_MERGED, PULL_CLOSED)

STAGE_PR_OPEN = "pr_open"
STAGE_PLANNING = "planning"
STAGE_BUILDING = "building"
STAGE_DONE = "done"
STAGE_MERGED = "merged"
STAGE_REVIEW = "review"
STAGE_NO_CARD = "no_card"
STAGE_OF_PHASE = {PHASE_PLANNING: STAGE_PLANNING, PHASE_IMPLEMENTATION: STAGE_BUILDING, PHASE_REVIEW: STAGE_REVIEW}
STEPS_LEFT = "left"
STEPS_UNKNOWN = "unknown"


class Card(NamedTuple):
    phase: Optional[str]
    branch: Optional[str]
    title: Optional[str]
    left: int
    ticked: int


class Pull(NamedTuple):
    branch: str
    state: str  # open, merged, closed
    draft: bool
    created: int
    finished: Optional[int]


class Pulls(NamedTuple):
    open: Tuple[Pull, ...]
    finished: Tuple[Pull, ...]
    full: bool  # GitHub's list of open ones was cut at 100


# ------------------------------------------------------------------ the feature card

def _lines_of(text: str) -> List[str]:
    # split() on the newline alone: str.splitlines() would also cut at form feeds and U+2028 inside a step
    return [line.rstrip("\r") for line in text.split("\n")]


def _header_span(lines: List[str]) -> Optional[Tuple[int, int]]:
    rules = [number for number, line in enumerate(lines) if line.rstrip() == HEADER_RULE]
    if len(rules) < 2:
        return None
    return rules[0], rules[1]


def _header_value(raw: str) -> str:
    cut = COMMENT_RE.search(raw)
    if cut:
        raw = raw[:cut.start()]
    return raw.strip().strip(QUOTES).strip()


def _header_fields(lines: List[str], span: Optional[Tuple[int, int]]) -> Tuple[Optional[str], Optional[str]]:
    if span is None:
        return None, None
    phase = branch = None
    seen_phase = seen_branch = False
    for line in lines[span[0] + 1:span[1]]:
        if line.startswith("phase:") and not seen_phase:
            seen_phase = True
            word = _header_value(line[len("phase:"):]).lower()
            phase = word if word in PHASES else None
        elif line.startswith("branch:") and not seen_branch:
            seen_branch = True
            name = _header_value(line[len("branch:"):])
            branch = None if name.lower() in NO_BRANCH_WORDS else name
    return phase, branch


def _opening_mark(line: str) -> Optional[str]:
    """The run of signs that opens a fence on this line, or None. A backtick opener may not have another backtick
    later on its line: that is inline code."""
    opener = FENCE_OPEN_RE.match(line)
    if opener is None:
        return None
    mark, rest = opener.group(1), opener.group(2)
    if mark[0] == BACKTICK and BACKTICK in rest:
        return None
    return mark


def _closing_line(runs: List[Tuple[int, str]], first: int, mark: str) -> Optional[int]:
    """The line of the first run, from index `first` on, that has the opener's sign and at least its length."""
    for index in range(first, len(runs)):  # not a slice: a copy of the rest would make every search cost the file
        number, run = runs[index]
        if run[0] == mark[0] and len(run) >= len(mark):
            return number
    return None


def _fenced_lines(lines: List[str]) -> Set[int]:
    """Numbers of the lines from an opening fence to its closer. An opener with no closer is an ordinary line.

    Linear: the runs are walked forward and never from the start again, and once an opener of some length has
    found no closer, no later opener of that sign and at least that length can find one."""
    runs = []
    for number, line in enumerate(lines):
        run = FENCE_RUN_RE.match(line)
        if run:
            runs.append((number, run.group(1)))
    hidden = set()  # type: Set[int]
    shortest_unclosed = {}  # type: Dict[str, float]  # sign -> the shortest opener length with no closer
    first_run = 0  # index of the first run below the current line
    number = 0
    while number < len(lines):
        mark = _opening_mark(lines[number])
        if mark is None or len(mark) >= shortest_unclosed.get(mark[0], NO_LIMIT):
            number += 1
            continue
        while first_run < len(runs) and runs[first_run][0] <= number:
            first_run += 1
        closer = _closing_line(runs, first_run, mark)
        if closer is None:
            shortest_unclosed[mark[0]] = len(mark)
            number += 1
            continue
        hidden.update(range(number, closer + 1))
        number = closer + 1
    return hidden


def _heading_text(line: str) -> Optional[str]:
    """The text of an ATX heading without its signs, or None. Plain string work: a regex backtracks badly on
    a heading with many blanks."""
    signs = len(line) - len(line.lstrip(HEADING_SIGN))
    if not 1 <= signs <= MAX_HEADING_SIGNS or signs == len(line) or line[signs] not in BLANKS:
        return None
    text = line[signs:].strip(BLANKS)
    bare = text.rstrip(HEADING_SIGN)
    # closing signs need a blank before them, so "# C#" keeps its #; a text of signs alone keeps them too
    if bare and bare[-1] in BLANKS:
        return bare.rstrip(BLANKS)
    return text


def _title_of(lines: List[str], skip: Set[int]) -> Optional[str]:
    for number, line in enumerate(lines):
        if number in skip:
            continue
        text = _heading_text(line)
        if text:
            return text
    return None


def _count_steps(lines: List[str], skip: Set[int], step_line: Pattern[str]) -> Tuple[int, int]:
    left = ticked = 0
    for number, line in enumerate(lines):
        if number in skip or not step_line.match(line):
            continue
        box = BOX_RE.search(line)
        if box is None:
            continue
        if box.group(1) == EMPTY_BOX:
            left += 1
        else:
            ticked += 1
    return left, ticked


def parse_card(text: str, step_line: Pattern[str]) -> Card:
    lines = _lines_of(text)
    span = _header_span(lines)
    phase, branch = _header_fields(lines, span)
    skip = _fenced_lines(lines)
    header_lines = set(range(span[0], span[1] + 1)) if span else set()  # type: Set[int]
    left, ticked = _count_steps(lines, skip, step_line)
    return Card(phase, branch, _title_of(lines, skip | header_lines), left, ticked)


# ------------------------------------------------------------------ the status line

def line_of(status: Optional[str], waiting_for: Optional[str], shell: bool, judge: bool) -> Tuple[str, bool]:
    """(line, still_runs). A judge never hides a need for him; `shell` only counts beside busy."""
    if status == STATUS_WAITING:
        if waiting_for in APPROVAL_REASONS:
            return LINE_NEEDS_APPROVAL, False
        if waiting_for == ANSWER_REASON:
            return LINE_NEEDS_ANSWER, False
        return LINE_NEEDS_OTHER, False
    if judge:
        return LINE_JUDGE, False
    if status == STATUS_BUSY:
        return (LINE_IDLE, True) if shell else (LINE_WORKING, False)
    if status == STATUS_IDLE:
        return LINE_IDLE, False
    return LINE_UNKNOWN, False


def since_of(line: str, file_since: Optional[int], judge_at: Optional[int],
             seen: Optional[int]) -> Tuple[Optional[int], str]:
    if line == LINE_UNKNOWN:
        return None, SINCE_NONE
    if line == LINE_JUDGE:
        return (judge_at, SINCE_EXACT) if judge_at is not None else (None, SINCE_NONE)
    if file_since is not None:
        return file_since, SINCE_EXACT
    if seen is not None:
        return seen, SINCE_AT_LEAST
    return None, SINCE_NONE


# ------------------------------------------------------------------ the pull request

def _answer_on(branch: str, pulls: Pulls) -> Tuple[Optional[str], Optional[int]]:
    mine = [pull for pull in pulls.open if pull.branch == branch]
    if any(not pull.draft for pull in mine):
        return PULL_OPEN, None
    if mine:
        return PULL_DRAFT, None
    finished = [pull for pull in pulls.finished if pull.branch == branch]
    if not finished:
        return None, None
    newest = max(finished, key=lambda pull: pull.created)
    return newest.state, newest.finished


def _has_ready_pull(branch: Optional[str], pulls: Pulls) -> bool:
    if branch is None or branch == DEFAULT_BRANCH:
        return False
    return any(pull.branch == branch and not pull.draft for pull in pulls.open)


def pull_for(card_branch: Optional[str], folder_branch: Optional[str],
             pulls: Optional[Pulls]) -> Tuple[Optional[str], Optional[int]]:
    """(draft, open, merged, closed, unknown or None; when the first one finished)."""
    if pulls is None:
        return PULL_UNKNOWN, None
    # a ready pull request on the folder's branch wins, also when the card names another one (even the default
    # branch); the finish stays unset
    if _has_ready_pull(folder_branch, pulls):
        return PULL_OPEN, None
    branch = card_branch or folder_branch
    if branch is None or branch == DEFAULT_BRANCH:
        return None, None
    return _answer_on(branch, pulls)


# ------------------------------------------------------------------ the stage

def _stage_of_phase(card: Optional[Card]) -> str:
    phase = card.phase if card is not None else None
    return STAGE_OF_PHASE.get(phase or "", STAGE_NO_CARD)


def stage_of(line: str, pull: Optional[str], linked: bool, card: Optional[Card]) -> Tuple[str, Optional[str]]:
    """(stage, steps). `steps` is left or unknown only for Merged, and None for every other stage."""
    if pull == PULL_OPEN:
        return STAGE_PR_OPEN, None
    by_phase = _stage_of_phase(card)
    if by_phase in (STAGE_PLANNING, STAGE_BUILDING) or pull not in FINISHED_PULLS:
        return by_phase, None
    if card is not None and card.left > 0:
        return STAGE_MERGED, STEPS_LEFT
    if linked and card is None:
        return STAGE_MERGED, STEPS_UNKNOWN
    if line == LINE_IDLE:
        return STAGE_DONE, None
    return STAGE_MERGED, None


# ------------------------------------------------------------------ the merge count

def merge_count(pulls: Optional[Pulls], branches: AbstractSet[str]) -> Optional[Dict[str, Any]]:
    """{"count", "no_card", "at_least"}: ready open pull requests, those no card or session covers, a full list."""
    if pulls is None:
        return None
    ready = [pull for pull in pulls.open if not pull.draft]
    uncovered = [pull for pull in ready if pull.branch not in branches]
    return {"count": len(ready), "no_card": len(uncovered), "at_least": pulls.full}
