#!/usr/bin/env python3
"""Tests for session-board/stage.py, the rules that turn a session, a feature card and a pull request into one
stage and one status line.
Run: /usr/bin/python3 -I session-board/stage.test.py        (and again with Homebrew python3.14)

Spec: docs/features/session-board.md, Contract 1 ("what a card shows") and the Tests lines Rules, Steps,
Pull request and Merge count. Plan: docs/superpowers/plans/2026-12-24-session-board.md, Task 3.

Each test is named as in the plan's table. TEST_ONLY=<part of a name> runs only those; such a run never
writes a receipt. A missing stage.py turns the whole suite red (ModuleNotFoundError), never a quiet pass.

Must run on Python 3.9 (the system python3): no `match`, no `X | Y` types, no 3.10+ APIs.
"""

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# `-I` keeps this script's folder off sys.path. Both are appended, never put in front: hooks/dashboard
# holds a server.py of its own, and hooks/lib must not shadow the stdlib.
sys.path.append(_HERE)
sys.path.append(os.path.join(_ROOT, "hooks", "lib"))

import testkit as kit  # noqa: E402
import stage  # noqa: E402
from feature_tasks import STRICT_RE  # noqa: E402

expect = kit.expect
test = kit.test

STAGES = ("pr_open", "planning", "building", "done", "merged", "review", "no_card")
LINES = ("needs_approval", "needs_answer", "needs_other", "judge", "working", "idle", "unknown")
NEEDS_HIM = ("needs_approval", "needs_answer", "needs_other")
BRANCH = "feat/a"
OTHER_BRANCH = "feat/b"
MERGED_FINISH = 50
CLOSED_FINISH = 40
FILLER_BYTES = 500 * 1024


# ------------------------------------------------------------------ builders

def doc(*header, body=""):
    """A card text: a header of the given lines between two --- lines, then the body."""
    return "---\n" + "\n".join(header) + "\n---\n" + body


def parse(text):
    return stage.parse_card(text, STRICT_RE)


def steps_of(body):
    card = parse(body)
    return card.left, card.ticked


def card(phase, left=0, ticked=0, branch=BRANCH, title="Phone layout"):
    return stage.Card(phase, branch, title, left, ticked)


def pull(branch, state, draft=False, created=1, finished=None):
    return stage.Pull(branch, state, draft, created, finished)


def pulls(open_=(), finished=(), full=False):
    return stage.Pulls(tuple(open_), tuple(finished), full)


# ------------------------------------------------------------------ header

@test("header: phase and branch are read between the first two --- lines, the first of each")
def _():
    text = doc("phase: planning", "phase: review", "branch: feat/a", "branch: feat/z",
               body="phase: implementation\nbranch: feat/other\n---\nphase: review\n")
    got = parse(text)
    expect(got.phase == "planning", "phase", got.phase)
    expect(got.branch == "feat/a", "branch", got.branch)
    # nothing in the header, and a phase and a branch below it: they do not count
    below = parse(doc("title: x", body="phase: review\nbranch: feat/a\n"))
    expect(below.phase is None, "a phase below the header counted", below.phase)
    expect(below.branch is None, "a branch below the header counted", below.branch)
    # a line between the second and a third --- is still outside the header
    third = parse("---\nbranch: feat/a\n---\nphase: review\n---\nphase: planning\n")
    expect(third.phase is None, "phase between the second and third ---", third.phase)
    expect(third.branch == "feat/a", "branch", third.branch)


@test("header: a value ends at space and #, quotes and gaps go, the phase counts in any case")
def _():
    got = parse(doc('phase: "Review"  # x', "branch: 'feat/a' # y"))
    expect((got.phase, got.branch) == ("review", "feat/a"), got.phase, got.branch)
    got = parse(doc("phase:   IMPLEMENTATION   ", "branch:    feat/a   "))
    expect((got.phase, got.branch) == ("implementation", "feat/a"), got.phase, got.branch)
    got = parse(doc("phase: Planning", 'branch: "feat/a"'))
    expect((got.phase, got.branch) == ("planning", "feat/a"), got.phase, got.branch)
    # a # that is not after a space belongs to the value
    got = parse(doc("phase: review", "branch: feat/a#b"))
    expect(got.branch == "feat/a#b", got.branch)
    got = parse(doc("phase: review", "branch: feat/a #b"))
    expect(got.branch == "feat/a", got.branch)


@test("header: the words that name no branch")
def _():
    headers = [
        ("a missing line", ["phase: review"]),
        ("empty", ["phase: review", "branch:"]),
        ("empty with spaces", ["phase: review", "branch:    "]),
        ("empty quotes", ["phase: review", "branch: ''"]),
        ("none", ["phase: review", "branch: none"]),
        ("None", ["phase: review", "branch: None"]),
        ("NONE", ["phase: review", "branch: NONE"]),
        ("TBD", ["phase: review", "branch: TBD"]),
        ("tbd", ["phase: review", "branch: tbd"]),
        ("null", ["phase: review", "branch: null"]),
        ("Null", ["phase: review", "branch: Null"]),
        ("None  # later", ["phase: review", "branch: None  # later"]),
        ("# none yet", ["phase: review", "branch: # none yet"]),
    ]
    for label, lines in headers:
        got = parse(doc(*lines))
        expect(got.branch is None, label, "gave", repr(got.branch))
        expect(got.phase == "review", label, "lost the phase", got.phase)
    # a branch that only starts with such a word is a branch
    for name in ("feat/none", "nonesuch", "tbd-cleanup", "nullable"):
        got = parse(doc("phase: review", "branch: " + name))
        expect(got.branch == name, name, "gave", repr(got.branch))


@test("header: no header, one --- line or another phase word gives no phase; Windows line ends read the same")
def _():
    body = "phase: review\nbranch: feat/a\n# Phone layout\n- [ ] a\n"
    for label, text in (("no header", body), ("one --- line", "---\n" + body), ("empty text", "")):
        got = parse(text)
        expect(got.phase is None, label, "phase", got.phase)
        expect(got.branch is None, label, "branch", got.branch)
    for word in ("parked", "done", "reviewing", ""):
        got = parse(doc("phase: " + word, "branch: feat/a"))
        expect(got.phase is None, "phase word", repr(word), "gave", got.phase)
    expect(parse(doc("branch: feat/a")).phase is None, "no phase line")
    lf = doc("phase: Review  # now", "branch: feat/a",
             body="# Phone layout #\n```\n- [ ] hidden\n```\n- [ ] one\n- [x] two\n")
    crlf = lf.replace("\n", "\r\n")
    want = stage.Card("review", "feat/a", "Phone layout", 1, 1)
    expect(parse(lf) == want, "LF card", parse(lf))
    expect(parse(crlf) == want, "CRLF card", parse(crlf))


# ------------------------------------------------------------------ steps and title

@test("steps: empty, ticked, capital X, dropped, indented")
def _():
    body = "# T\n- [ ] one\n- [x] two\n- [X] three\n- [-] four\n  - [ ] five\n"
    expect(steps_of(body) == (2, 2), steps_of(body))
    expect(steps_of("# T\nplain text\n") == (0, 0), "a card without boxes")
    expect(steps_of("") == (0, 0), "an empty file")
    expect(steps_of("- [-] a\n- [-] b\n") == (0, 0), "dropped steps do not count")


@test("steps: nothing between code fences counts")
def _():
    cases = [
        ("backticks", "```\n- [ ] a\n- [x] b\n```\n- [ ] c\n", (1, 0)),
        ("tildes", "~~~\n- [ ] a\n~~~\n- [ ] c\n", (1, 0)),
        ("a shorter closer inside a longer fence", "````\n- [ ] a\n```\n- [ ] b\n````\n- [ ] c\n", (1, 0)),
        ("another sign does not close", "```\n- [ ] a\n~~~\n- [ ] b\n```\n- [ ] c\n", (1, 0)),
        ("a closer with more signs closes", "```\n- [ ] a\n`````\n- [ ] c\n", (1, 0)),
        ("a closer with other text on its line does not", "```\n- [ ] a\n``` x\n- [ ] b\n```\n- [ ] c\n", (1, 0)),
        ("an indented opener with a word after it", "  ```python\n- [ ] a\n```\n- [ ] c\n", (1, 0)),
        ("an indented fence closed by an indented closer", "  ```\n- [ ] a\n  ```\n- [ ] c\n", (1, 0)),
        ("an indented tilde fence, a deeper indented closer", "  ~~~\n- [ ] a\n    ~~~\n- [ ] c\n", (1, 0)),
        ("a closer followed by trailing blanks", "```\n- [ ] a\n```   \n- [ ] c\n", (1, 0)),
        ("a closer followed by a tab", "~~~\n- [ ] a\n~~~\t\n- [ ] c\n", (1, 0)),
        ("an indented closer with trailing blanks", "  ```\n- [ ] a\n  ```  \t \n- [x] c\n", (0, 1)),
        # a backtick opener has no other backtick later on its line: this one is inline code, no fence at all
        ("a line that begins with inline code is no fence", "```x``` is the word\n- [ ] last step\n```\ncode\n```\n", (1, 0)),
        ("a backtick opener with a backtick behind it is no fence", "```a`\n- [ ] one\n```\n- [ ] two\n", (2, 0)),
        ("a backtick opener with a word behind it is a fence", "```python x y\n- [ ] a\n```\n- [ ] c\n", (1, 0)),
        ("a tilde opener may have backticks behind it", "~~~ `x` ```\n- [ ] a\n~~~\n- [ ] c\n", (1, 0)),
        ("a tilde opener may have tildes behind it", "~~~x~~~\n- [ ] a\n~~~\n- [ ] c\n", (1, 0)),
        ("ticked ones inside hide too", "~~~\n- [x] a\n- [x] b\n~~~\n", (0, 0)),
        ("two fences in a row", "```\n- [ ] a\n```\n- [ ] b\n```\n- [ ] c\n```\n- [x] d\n", (1, 1)),
    ]
    for label, body, want in cases:
        got = steps_of(body)
        expect(got == want, label, "gave", got, "wanted", want)


@test("steps: a fence that is never closed hides nothing")
def _():
    expect(steps_of("```\n- [ ] a\n") == (1, 0), "an opener alone", steps_of("```\n- [ ] a\n"))
    expect(steps_of("~~~\n- [ ] a\n- [x] b\n") == (1, 1), "tildes, never closed")
    # a backtick opener has no closer here: the tilde pair after it is an ordinary fence
    mixed = "```\n- [ ] a\n~~~\n- [ ] b\n~~~\n- [ ] c\n"
    expect(steps_of(mixed) == (2, 0), "a backtick opener, then a closed tilde pair", steps_of(mixed))
    expect(parse("intro\n```\n# Heading\n- [ ] a\n").title == "Heading", "a heading after an opener with no closer")


@test("steps: outside the task list, and at the end of 500 KB, they count")
def _():
    expect(steps_of("# T\n## Notes\n- [ ] note\n## Task list\n- [x] done\n") == (1, 1), "under any heading")
    line = "a line of ordinary prose that only makes the file big\n"
    filler = line * (FILLER_BYTES // len(line) + 1)
    expect(len(filler) >= FILLER_BYTES, "the filler is too short", len(filler))
    got = steps_of("# T\n" + filler + "- [ ] last\n")
    expect(got == (1, 0), "a step at the end of 500 KB", got)


@test("title: the first heading outside a fence, without its signs")
def _():
    expect(parse("# Phone layout #\n").title == "Phone layout", parse("# Phone layout #\n").title)
    expect(parse("#   Spaced out   \n").title == "Spaced out", repr(parse("#   Spaced out   \n").title))
    fenced = "```\n# Fake\n```\n# Phone layout #\n# Later\n"
    expect(parse(fenced).title == "Phone layout", parse(fenced).title)
    tildes = "~~~\n# Fake\n~~~\n# Phone layout\n"
    expect(parse(tildes).title == "Phone layout", parse(tildes).title)
    after_header = doc("phase: review", "branch: feat/a", body="# Phone layout\n## Later\n")
    expect(parse(after_header).title == "Phone layout", parse(after_header).title)
    expect(parse("## Second level\n# Top\n").title == "Second level", "the first heading of any level")
    expect(parse("no heading here\n- [ ] a\n").title is None, "no heading gives None")
    # a comment line inside the header is never the title
    commented = doc("phase: review", "# branch: to be cut later", body="# Phone layout\n")
    expect(parse(commented).title == "Phone layout", "a # comment in the header", parse(commented).title)
    expect(parse(doc("# only a comment", "phase: review")).title is None, "a header with only a comment")
    # closing signs go only behind a blank; a heading of signs alone keeps them
    expect(parse("# C#\n").title == "C#", parse("# C#\n").title)
    expect(parse("# Phone layout ## \n").title == "Phone layout", parse("# Phone layout ## \n").title)
    expect(parse("####### seven\n# six\n").title == "six", "seven signs are no heading")


COST_LIMIT_SECONDS = 5  # generous on purpose: the reading takes well under a second
ONE_MIB = 1024 * 1024


def _timed(text):
    began = time.monotonic()
    got = parse(text)
    return got, time.monotonic() - began


@test("cost: a 1 MB card full of fences or blanks is read in seconds")
def _():
    # (a) about 1 MiB of closed fences, each with a hidden step inside, then one step that counts
    unit = "```sh\n- [ ] hidden\n```\n"
    text = "# Big card\n" + unit * (ONE_MIB // len(unit)) + "- [ ] end\n"
    got, took = _timed(text)
    expect(took < COST_LIMIT_SECONDS, "closed fences took", round(took, 1), "seconds")
    expect((got.title, got.left, got.ticked) == ("Big card", 1, 0), "closed fences read wrong", got)
    # (b) thousands of openers that never close, then thousands of closed pairs with a step between each
    pair = "```\n- [ ] hidden\n```\n- [ ] seen\n"
    pairs = (ONE_MIB - 4000 * len("````x\n")) // len(pair)
    text = "````x\n" * 4000 + pair * pairs + "- [ ] end\n"
    got, took = _timed(text)
    expect(took < COST_LIMIT_SECONDS, "openers with no closer took", round(took, 1), "seconds")
    expect((got.left, got.ticked) == (pairs + 1, 0), "openers with no closer read wrong", got.left, "wanted", pairs + 1)
    # (c) one heading with 200,000 blanks in the middle and text at the end; then one with closing signs
    blanks = " " * 200000
    got, took = _timed("# Phone" + blanks + "layout x\n")
    expect(took < COST_LIMIT_SECONDS, "a heading with many blanks took", round(took, 1), "seconds")
    expect(got.title == "Phone" + blanks + "layout x", "the heading read wrong", len(got.title or ""))
    got, took = _timed("#" + blanks + "Phone" + blanks + "layout ##" + blanks + "\n")
    expect(took < COST_LIMIT_SECONDS, "a heading with many blanks and closing signs took", round(took, 1), "seconds")
    expect(got.title == "Phone" + blanks + "layout", "the second heading read wrong", len(got.title or ""))


# ------------------------------------------------------------------ line and since

@test("line: every status and reason has one line")
def _():
    rows = [
        ("L1 permission prompt", ("waiting", "permission prompt", False, False), "needs_approval"),
        ("L1 sandbox request", ("waiting", "sandbox request", False, False), "needs_approval"),
        ("L2 input needed", ("waiting", "input needed", False, False), "needs_answer"),
        ("L3 any other reason", ("waiting", "something nobody has seen", False, False), "needs_other"),
        ("L3 no reason", ("waiting", None, False, False), "needs_other"),
        ("L3 empty reason", ("waiting", "", False, False), "needs_other"),
        ("L5 busy", ("busy", None, False, False), "working"),
        ("L6 idle", ("idle", None, False, False), "idle"),
        ("L7 hibernating", ("hibernating", None, False, False), "unknown"),
        ("L7 no status", (None, None, False, False), "unknown"),
        ("L7 empty status", ("", None, False, False), "unknown"),
    ]
    for label, args, want in rows:
        got = stage.line_of(*args)
        expect(got == (want, False), label, "gave", got, "wanted", (want, False))
    # a reason is read only beside waiting
    expect(stage.line_of("busy", "permission prompt", False, False) == ("working", False), "busy with a reason")
    expect(stage.line_of("idle", "input needed", False, False) == ("idle", False), "idle with a reason")


@test("line: the word shell counts only beside busy")
def _():
    expect(stage.line_of("busy", None, True, False) == ("idle", True), stage.line_of("busy", None, True, False))
    expect(stage.line_of("busy", None, False, False) == ("working", False), "busy without it")
    expect(stage.line_of("idle", None, True, False) == ("idle", False), "idle with it", stage.line_of("idle", None, True, False))
    for reason, want in (("permission prompt", "needs_approval"), ("input needed", "needs_answer"), (None, "needs_other")):
        got = stage.line_of("waiting", reason, True, False)
        expect(got == (want, False), "waiting with it", reason, got)
    expect(stage.line_of("hibernating", None, True, False) == ("unknown", False), "hibernating with it")
    expect(stage.line_of(None, None, True, False) == ("unknown", False), "no status with it")


@test("line: a judge wins over working, idle and unknown, never over needing him")
def _():
    for status, shell in (("busy", False), ("idle", False), ("busy", True), ("hibernating", False), (None, False)):
        got = stage.line_of(status, None, shell, True)
        expect(got == ("judge", False), "judge beside", status, shell, "gave", got)
    for reason in ("permission prompt", "sandbox request", "input needed", "other", None):
        with_judge = stage.line_of("waiting", reason, False, True)
        without = stage.line_of("waiting", reason, False, False)
        expect(with_judge == without, "a judge changed a waiting line", reason, with_judge, without)
        expect(with_judge[0] in NEEDS_HIM, "waiting is not a need", with_judge)
    expect(stage.line_of("waiting", "input needed", True, True) == ("needs_answer", False), "waiting, shell and judge")


@test("since: the file is exact, the board's own is at_least, neither is none; a judge counts from its record; unknown has no time")
def _():
    for line in ("needs_approval", "needs_answer", "needs_other", "working", "idle"):
        got = stage.since_of(line, 1000, None, 2000)
        expect(got == (1000, "exact"), line, "file time", got)
        got = stage.since_of(line, None, None, 2000)
        expect(got == (2000, "at_least"), line, "the board's own time", got)
        got = stage.since_of(line, None, None, None)
        expect(got == (None, "none"), line, "no time at all", got)
        got = stage.since_of(line, 1000, 500, 2000)
        expect(got == (1000, "exact"), line, "a judge record does not change a line that is not judge", got)
    got = stage.since_of("judge", 1000, 500, 2000)
    expect(got == (500, "exact"), "judge counts from its record", got)
    got = stage.since_of("judge", None, 500, None)
    expect(got == (500, "exact"), "judge with no other time", got)
    for args in ((1000, None, 2000), (None, None, 2000), (None, 500, 2000), (1000, 500, 2000), (None, None, None)):
        got = stage.since_of("unknown", *args)
        expect(got == (None, "none"), "unknown has no time", args, got)


# ------------------------------------------------------------------ the 1,008 combinations

CARD_INPUTS = [("no card", False, None), ("unreadable", True, None)]
for _phase in ("planning", "implementation", "review", None, "parked"):
    for _left in (0, 2):
        CARD_INPUTS.append(("{} with {} left".format(_phase, _left), True, card(_phase, _left, 1)))
PULL_STATES = (None, "draft", "open", "merged", "closed", "unknown")
SESSION_STATES = (
    ("approval", ("waiting", "permission prompt", False), "needs_approval"),
    ("question", ("waiting", "input needed", False), "needs_answer"),
    ("other wait", ("waiting", "something else", False), "needs_other"),
    ("working", ("busy", None, False), "working"),
    ("idle", ("idle", None, False), "idle"),
    ("idle with a command running", ("busy", None, True), "idle"),
    ("unknown", ("hibernating", None, False), "unknown"),
)
PHASE_STAGE = {"planning": "planning", "implementation": "building", "review": "review"}


def _wrong(combo, stage_name, steps, line, still, card_in, linked, pull_state, judge):
    """The first invariant this answer breaks, as text, or None. Each one is a fact about the inputs."""
    left = card_in is not None and card_in.left > 0
    unreadable = linked and card_in is None
    finished = pull_state in ("merged", "closed")
    phase = card_in.phase if card_in is not None else None
    if stage_name not in STAGES:
        return "stage {!r} is none of the seven".format(stage_name)
    if line not in LINES:
        return "line {!r} is none of the seven".format(line)
    if stage_name != "merged" and steps is not None:
        return "steps {!r} beside stage {}".format(steps, stage_name)
    if stage_name == "merged":
        want = "left" if left else ("unknown" if unreadable else None)
        if steps != want:
            return "merged says steps {!r}, wanted {!r}".format(steps, want)
    if stage_name == "done":
        if not finished:
            return "Done without a finished pull request"
        if line != "idle":
            return "Done while the line is {}".format(line)
        if left or unreadable:
            return "Done with steps left or unknown"
    if line in NEEDS_HIM and stage_name == "done":
        return "Done while it needs him"
    if finished and line == "idle" and not left and not unreadable and phase not in ("planning", "implementation") \
            and stage_name != "done":
        return "a finished pull request, idle, nothing left, and the stage is {}".format(stage_name)
    # beside any pull request that is not open, a Planning card stays Planning and a Building card stays Building,
    # a finished one included (the tag shows the merge); every other card input shows a finished one as Done or Merged
    if pull_state != "open" and phase == "planning" and stage_name != "planning":
        return "a planning card beside a {} pull request is {}".format(pull_state, stage_name)
    if pull_state != "open" and phase == "implementation" and stage_name != "building":
        return "an implementation card beside a {} pull request is {}".format(pull_state, stage_name)
    if finished and phase not in ("planning", "implementation") and stage_name not in ("merged", "done"):
        return "a {} pull request, phase {!r}, and the stage is {}, not Done or Merged".format(pull_state, phase, stage_name)
    if pull_state == "open" and stage_name != "pr_open":
        return "an open ready pull request, and the stage is {}".format(stage_name)
    if pull_state != "open" and stage_name == "pr_open":
        return "pr_open without an open ready pull request"
    if pull_state in (None, "draft", "unknown"):
        want = PHASE_STAGE.get(phase, "no_card")
        if stage_name != want:
            return "no finished or open pull request, phase {!r}, and the stage is {}, not {}".format(phase, stage_name, want)
    return None


@test("1,008 combinations: one stage and one line each, no wrong Done, both forms of Idle alike, a finished pull request always shows")
def _():
    n = 0
    bad = []
    seen_stages, seen_lines = set(), set()
    by_key = {}
    for card_label, linked, card_in in CARD_INPUTS:
        for pull_state in PULL_STATES:
            for session_label, args, plain_line in SESSION_STATES:
                for judge in (False, True):
                    n += 1
                    combo = (card_label, pull_state, session_label, judge)
                    line, still = stage.line_of(args[0], args[1], args[2], judge)
                    got_stage, steps = stage.stage_of(line, pull_state, linked, card_in)
                    seen_stages.add(got_stage)
                    seen_lines.add(line)
                    by_key[combo] = (line, still, got_stage, steps)
                    waiting = args[0] == "waiting"
                    want_line = plain_line if (waiting or not judge) else "judge"
                    if line != want_line:
                        bad.append((combo, "line {!r}, wanted {!r}".format(line, want_line)))
                    want_still = session_label == "idle with a command running" and not judge
                    if still != want_still:
                        bad.append((combo, "still_runs {!r}, wanted {!r}".format(still, want_still)))
                    problem = _wrong(combo, got_stage, steps, line, still, card_in, linked, pull_state, judge)
                    if problem:
                        bad.append((combo, problem))
    expect(n == 1008, "the number of combinations", n)
    expect(not bad, "{} wrong answers, the first ones:".format(len(bad)), bad[:4])
    expect(seen_stages == set(STAGES), "stages never reached", set(STAGES) - seen_stages)
    expect(seen_lines == set(LINES), "lines never reached", set(LINES) - seen_lines)
    # both forms of Idle give the same stage, the same steps and the same line, beside the same everything else
    for card_label, _linked, _card in CARD_INPUTS:
        for pull_state in PULL_STATES:
            for judge in (False, True):
                a = by_key[(card_label, pull_state, "idle", judge)]
                b = by_key[(card_label, pull_state, "idle with a command running", judge)]
                expect(a[0] == b[0] and a[2:] == b[2:], "the two forms of Idle differ", card_label, pull_state, judge, a, b)


@test("stage: the examples nobody has a word for")
def _():
    # a status nobody has seen: State unknown, no time, no bell
    line = stage.line_of("hibernating", None, False, False)
    expect(line == ("unknown", False), line)
    expect(stage.since_of(line[0], 100, None, 200) == (None, "none"), "unknown has a time")
    # a busy session whose file says a word nobody has seen: the caller passes shell=False, and it works
    expect(stage.line_of("busy", None, False, False) == ("working", False), "busy, an unknown word")
    # a linked card with no phase, or phase: parked: Stage unknown, the line as usual
    for text in (doc("branch: feat/a"), doc("phase: parked", "branch: feat/a")):
        parsed = parse(text)
        expect(parsed.phase is None, "phase", parsed.phase)
        for status, want in (("idle", "idle"), ("busy", "working"), ("waiting", "needs_other")):
            line = stage.line_of(status, None, False, False)
            expect(line[0] == want, "line as usual", status, line)
            expect(stage.stage_of(line[0], None, True, parsed) == ("no_card", None), "stage", status)
    # branch: TBD, branch: None  # later, or no branch line: the folder's own branch finds the pull request
    found = pulls(open_=(pull("feat/folder", "open"),))
    for text in (doc("phase: review", "branch: TBD"), doc("phase: review", "branch: None  # later"), doc("phase: review")):
        parsed = parse(text)
        expect(parsed.branch is None, "branch", parsed.branch)
        expect(stage.pull_for(parsed.branch, "feat/folder", found) == ("open", None), "the folder's branch did not find it")
    # a merged pull request, an idle session and a linked card that cannot be read: green, steps unknown
    got = stage.stage_of("idle", "merged", True, None)
    expect(got == ("merged", "unknown"), got)
    # a merged pull request, an idle session, and no linked card or review without boxes: gray Done
    expect(stage.stage_of("idle", "merged", False, None) == ("done", None), "no card linked")
    expect(stage.stage_of("idle", "merged", True, card("review", 0, 0)) == ("done", None), "review, no boxes")
    expect(stage.stage_of("idle", "closed", False, None) == ("done", None), "closed, no card linked")
    # the scenarios: merged with a question open is green, wrapping up; a step left is green, steps left
    expect(stage.stage_of("needs_answer", "merged", True, card("review", 0, 3)) == ("merged", None), "question open")
    expect(stage.stage_of("idle", "merged", True, card("review", 1, 3)) == ("merged", "left"), "a step left")
    expect(stage.stage_of("idle", "merged", True, card("implementation", 0, 3)) == ("building", None), "never moved on")
    expect(stage.stage_of("working", "open", True, card("planning", 0, 0)) == ("pr_open", None), "open wins")


# ------------------------------------------------------------------ pull request

def _ready(branch, created=6):
    return pull(branch, "open", False, created)


def _draft(branch, created=5):
    return pull(branch, "open", True, created)


def _merged(branch, created=10):
    return pull(branch, "merged", False, created, MERGED_FINISH)


def _closed(branch, created=20):
    return pull(branch, "closed", False, created, CLOSED_FINISH)


@test("pull: one branch: open before draft before the newest finished one")
def _():
    # a draft and a ready one: open, whatever the order
    for opens in ((_draft(BRANCH), _ready(BRANCH)), (_ready(BRANCH), _draft(BRANCH))):
        got = stage.pull_for(BRANCH, None, pulls(open_=opens))
        expect(got == ("open", None), "a draft and a ready one", got)
    got = stage.pull_for(BRANCH, None, pulls(open_=(_draft(BRANCH),)))
    expect(got == ("draft", None), "a draft alone", got)
    # a draft and a merged one: the draft
    got = stage.pull_for(BRANCH, None, pulls(open_=(_draft(BRANCH),), finished=(_merged(BRANCH),)))
    expect(got == ("draft", None), "a draft and a merged one", got)
    got = stage.pull_for(BRANCH, None, pulls(open_=(_ready(BRANCH),), finished=(_merged(BRANCH), _closed(BRANCH))))
    expect(got == ("open", None), "a ready one before finished ones", got)
    # the newest finished one, by when it was created, whatever the order
    merged_old, closed_new = _merged(BRANCH, created=10), _closed(BRANCH, created=20)
    for finished in ((merged_old, closed_new), (closed_new, merged_old)):
        got = stage.pull_for(BRANCH, None, pulls(finished=finished))
        expect(got == ("closed", CLOSED_FINISH), "merged, then closed but created later", got)
    closed_old, merged_new = _closed(BRANCH, created=5), _merged(BRANCH, created=15)
    for finished in ((closed_old, merged_new), (merged_new, closed_old)):
        got = stage.pull_for(BRANCH, None, pulls(finished=finished))
        expect(got == ("merged", MERGED_FINISH), "closed, then merged but created later", got)
    got = stage.pull_for(BRANCH, None, pulls(finished=(_merged(BRANCH),)))
    expect(got == ("merged", MERGED_FINISH), "merged alone", got)
    got = stage.pull_for(BRANCH, None, pulls(finished=(_closed(BRANCH),)))
    expect(got == ("closed", CLOSED_FINISH), "closed alone", got)
    # nothing on the branch, or only on another one
    expect(stage.pull_for(BRANCH, None, pulls()) == (None, None), "none at all")
    other = pulls(open_=(_ready("feat/z"),), finished=(_merged("feat/z"),))
    expect(stage.pull_for(BRANCH, None, other) == (None, None), "only another branch")
    # no card branch: the folder's branch finds it, the same way; and both on one branch is one branch
    both = pulls(open_=(_draft(BRANCH), _ready(BRANCH)))
    expect(stage.pull_for(None, BRANCH, both) == ("open", None), "the folder's branch alone")
    expect(stage.pull_for(BRANCH, BRANCH, both) == ("open", None), "the same branch twice")
    got = stage.pull_for(None, BRANCH, pulls(finished=(merged_old, closed_new)))
    expect(got == ("closed", CLOSED_FINISH), "the folder's branch, finished", got)


@test("pull: two branches, each with none, a draft, an open, a merged and a closed one, give one answer")
def _():
    makers = {
        "none": lambda branch: (),
        "draft": lambda branch: (("open", _draft(branch)),),
        "open": lambda branch: (("open", _ready(branch)),),
        "merged": lambda branch: (("finished", _merged(branch)),),
        "closed": lambda branch: (("finished", _closed(branch)),),
    }
    card_answer = {"none": (None, None), "draft": ("draft", None), "open": ("open", None),
                   "merged": ("merged", MERGED_FINISH), "closed": ("closed", CLOSED_FINISH)}
    n = 0
    for card_state, card_make in makers.items():
        for folder_state, folder_make in makers.items():
            n += 1
            entries = card_make(BRANCH) + folder_make(OTHER_BRANCH)
            opened = tuple(p for kind, p in entries if kind == "open")
            done = tuple(p for kind, p in entries if kind == "finished")
            got = stage.pull_for(BRANCH, OTHER_BRANCH, pulls(open_=opened, finished=done))
            # an open ready one on the folder's branch takes its place; any other one there changes nothing
            want = ("open", None) if folder_state == "open" else card_answer[card_state]
            expect(got == want, "card", card_state, "folder", folder_state, "gave", got, "wanted", want)
            swapped = stage.pull_for(BRANCH, OTHER_BRANCH, pulls(open_=tuple(reversed(opened)), finished=tuple(reversed(done))))
            expect(swapped == want, "another order changed it", card_state, folder_state, swapped)
    expect(n == 25, "mixes", n)
    # a draft on the folder's branch beside a merged one on the card's: the first one's answer, never a second draft
    got = stage.pull_for(BRANCH, OTHER_BRANCH, pulls(open_=(_draft(OTHER_BRANCH),), finished=(_merged(BRANCH),)))
    expect(got == ("merged", MERGED_FINISH), "a draft is not a second one", got)
    # a ready open one on a third branch, neither the card's nor the folder's, never counts
    third = _ready("feat/third")
    got = stage.pull_for(BRANCH, OTHER_BRANCH, pulls(open_=(third,), finished=(_merged(BRANCH),)))
    expect(got == ("merged", MERGED_FINISH), "a third branch beside a merged one", got)
    got = stage.pull_for(BRANCH, OTHER_BRANCH, pulls(open_=(third,)))
    expect(got == (None, None), "a third branch, nothing on either of the two", got)
    got = stage.pull_for(None, OTHER_BRANCH, pulls(open_=(third,)))
    expect(got == (None, None), "a third branch, a card that names none", got)
    # a card that names no branch: the folder's own answers, every state
    for state, want in card_answer.items():
        entries = makers[state](OTHER_BRANCH)
        got = stage.pull_for(None, OTHER_BRANCH, pulls(open_=tuple(p for k, p in entries if k == "open"),
                                                       finished=tuple(p for k, p in entries if k == "finished")))
        expect(got == want, "no card branch,", state, "gave", got)


@test("pull: never the default branch, and none without a branch")
def _():
    expect(stage.DEFAULT_BRANCH == "main", stage.DEFAULT_BRANCH)
    found = pulls(open_=(_ready("main"), _draft("main")), finished=(_merged("main"),))
    expect(stage.pull_for(None, "main", found) == (None, None), "the folder is on the default branch")
    expect(stage.pull_for("main", "main", found) == (None, None), "the card names it too")
    expect(stage.pull_for("main", None, found) == (None, None), "the card names it, no folder branch")
    expect(stage.pull_for(None, None, found) == (None, None), "no branch at all")
    expect(stage.pull_for(None, None, pulls()) == (None, None), "no branch, no pulls")
    # a second pull request is never found on the default branch either
    first = pulls(open_=(_ready("main"),), finished=(_merged(BRANCH),))
    got = stage.pull_for(BRANCH, "main", first)
    expect(got == ("merged", MERGED_FINISH), "the folder is on the default branch beside a first one", got)
    # the card names the default branch, the folder is on another one: only the default branch itself is skipped
    got = stage.pull_for("main", OTHER_BRANCH, pulls(open_=(_ready(OTHER_BRANCH),)))
    expect(got == ("open", None), "the card names the default branch, the folder's has a ready one", got)
    for label, other in (("a draft", pulls(open_=(_draft(OTHER_BRANCH),))),
                         ("a merged one", pulls(finished=(_merged(OTHER_BRANCH),))),
                         ("a closed one", pulls(finished=(_closed(OTHER_BRANCH),)))):
        got = stage.pull_for("main", OTHER_BRANCH, other)
        expect(got == (None, None), "the card names the default branch,", label, "on the folder's gives", got)


@test("pull: before GitHub's first answer it is unknown")
def _():
    expect(stage.pull_for(BRANCH, None, None) == ("unknown", None), "a card branch")
    expect(stage.pull_for(None, BRANCH, None) == ("unknown", None), "a folder branch")
    expect(stage.pull_for(BRANCH, OTHER_BRANCH, None) == ("unknown", None), "both")
    # every card shows the tag before the first answer: no branch at all, and the default branch, too
    for card_branch, folder_branch in ((None, None), ("main", "main"), (None, "main"), ("main", None), (BRANCH, "main")):
        got = stage.pull_for(card_branch, folder_branch, None)
        expect(got == ("unknown", None), "before the first answer", card_branch, folder_branch, got)


# ------------------------------------------------------------------ merge count

@test("merge count: each ready one once, drafts not, without a card if no branch covers it, at least with a full list")
def _():
    a, b, c = _ready("feat/a"), _ready("feat/b"), _draft("feat/c")
    first = pulls(open_=(a, b, c), finished=(_merged("feat/d"), _closed("feat/e")))
    # the scenario: A is shown by two cards, B by none, C is a draft
    got = stage.merge_count(first, frozenset({"feat/a"}))
    expect(got == {"count": 2, "no_card": 1, "at_least": False}, "2 to merge, 1 without a card", got)
    # both sessions that show A end
    got = stage.merge_count(first, frozenset())
    expect(got == {"count": 2, "no_card": 2, "at_least": False}, "2 to merge, 2 without a card", got)
    # a card with an open one on each of its two branches: both have a card
    got = stage.merge_count(first, frozenset({"feat/a", "feat/b"}))
    expect(got == {"count": 2, "no_card": 0, "at_least": False}, "both branches of one card", got)
    # branches that hold a draft, or no open one at all, add nothing
    got = stage.merge_count(first, frozenset({"feat/a", "feat/b", "feat/c", "feat/zzz"}))
    expect(got == {"count": 2, "no_card": 0, "at_least": False}, "extra branches", got)
    expect(stage.merge_count(pulls(), frozenset()) == {"count": 0, "no_card": 0, "at_least": False}, "no open ones")
    only_drafts = pulls(open_=(_draft("feat/a"), _draft("feat/b")))
    expect(stage.merge_count(only_drafts, frozenset()) == {"count": 0, "no_card": 0, "at_least": False}, "only drafts")
    # a full list: 100 open ones, 3 of them drafts, so "at least 97 to merge"
    names = ["feat/n{}".format(i) for i in range(100)]
    hundred = [_ready(name) if i < 97 else _draft(name) for i, name in enumerate(names)]
    got = stage.merge_count(pulls(open_=tuple(hundred), full=True), frozenset(names[:10]))
    expect(got == {"count": 97, "no_card": 87, "at_least": True}, "a full list", got)
    # `at_least` follows the list's own full flag and nothing else: not the length, not the count
    got = stage.merge_count(pulls(open_=tuple(hundred), full=False), frozenset())
    expect(got == {"count": 97, "no_card": 97, "at_least": False}, "100 open ones, not full", got)
    got = stage.merge_count(pulls(open_=(a, b), full=True), frozenset({"feat/a"}))
    expect(got == {"count": 2, "no_card": 1, "at_least": True}, "a short list, full", got)
    # before GitHub's first answer: no number at all
    expect(stage.merge_count(None, frozenset()) is None, "no answer yet")
    expect(stage.merge_count(None, frozenset({"feat/a"})) is None, "no answer yet, with branches")


# ------------------------------------------------------------------ run

if __name__ == "__main__":
    rc = kit.main("stage")
    if rc == 0:
        kit.receipt("hooks/lib/write-test-marker.py", __file__)
    sys.exit(rc)
