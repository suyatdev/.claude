---
phase: planning
model_tier: high
branch: none
---

# Show switched-off hooks on screen, and record what they skipped

## Spec

### Why

Mark can switch hooks off from `/hook-dashboard` (`docs/features/hook-dashboard.md`, ADR 0057). The
observability judge found two gaps before that merged, and Mark sent both to this card:

1. **One hook switched off is easy to forget.** At session start only Claude is told. Mark's screen shows
   a message for all-off or a broken launcher, never for a single hook.
2. **Nothing records what went unchecked.** `hooks/state/switches.log` holds flips made on the page, not
   the calls that passed while a hook was off.

Found while planning, and worse than gap 1: **the status line says `git-guard: on` while git-guard is
switched off.** Run 2026-12-19 in a throwaway `$HOME` with a valid one-hour note: `hook_switches.is_skipped`
returned true and `statusline-command.sh` printed `git-guard: on`. It knows about quiet mode, not switches.

### Who decided what

- **Mark, 2026-12-19:** show it in the status line and in the start message; record which calls were
  skipped, with an ID that finds the command later, never the command itself; plan on Opus 5.5.
- **Mark, 2026-10-29** (`docs/features/statusline-quiet-indicator.md`): the status line shows both
  `git-guard: on` and `git-guard: quiet`, so that quiet being off does not look like a missing segment. Neither
  text is dropped or renamed here.
- Everything else below is Claude's pick. Four that Mark will notice and may overrule: the bar says
  `git-guard: not running` when git-guard is broken rather than switched off; each redraw of the bar takes
  about 40 ms longer; the all-off text adds "then 1 stays off" when a hook will stay off after it; old skip
  files are deleted only when the dashboard is started.

### Approaches considered

| Question | Picked | Not picked, and why |
|---|---|---|
| Where Mark sees it | Status line and start message | Start message only: chats already open show nothing. Status line only: no notice when a chat starts. |
| What is recorded | One line per skipped check, with IDs | Run the hook silently and record its verdict: the truest answer, but a hook switched off because it hangs would still run. A bare count: cannot be looked up. |
| How the launcher reads the IDs | `/usr/bin/jq`, then the `cat` that throws the input away today, because `jq` stops reading at an early error | Python: 42 to 58 ms more per skip. Bash text matching: 255 ms on a 2 MB input. |
| When the bar may say `git-guard: on` | When the dashboard's own check finds it on, asked at every redraw | Reading the notes only: still says on when the launcher cannot start. File tests in the shell: no extra process, but they miss a launcher that starts and fails, and a hook missing from `settings.json`. |

Timings for the launcher row, 2026-12-19: median of 15 runs, each reader alone rather than inside the launcher,
load average 3 to 4. `cat` / `jq`: 5.4 / 5.1 ms at 500 bytes, 10.4 / 10.4 ms at 200 KB, 14.9 / 17.9 ms at 2 MB.
Inside a trial launcher, the whole record added 3.1 ms to a skip at 500 bytes, 4.1 ms at 200 KB and 7.0 ms at
2 MB (same day, median of 40 pairs, load average about 4).

```mermaid
flowchart LR
  CC[Claude Code event] --> L[run-hook.sh]
  L -->|hook is on| H[the real hook]
  L -->|hook is off| R[(hooks/state/skips/N.log)]
  R --> D[Dashboard: skipped N times]
  N[(hooks/state/switches)] --> L
  N --> SS[switch_status.py: same check as the dashboard]
  SJ[(settings.json and the hook files)] --> SS
  SS --> SL[Status line]
  N --> V[verify-hook-wiring.sh: start message]
```

Toolchain: `/bin/bash` 3.2.57, `/usr/bin/python3` 3.9.6 (the Python must also pass on 3.14.6), `/usr/bin/jq`
1.7.1-apple. Nothing to install.

### Contract 1 — the skip record

When `run-hook.sh` skips a hook it appends one line to `<hooks dir>/state/skips/<N>.log`, where `N` is the
current epoch seconds divided by 2592000 (30 days), rounded down. Six fields, separated by tabs:

| Field | Value |
|---|---|
| time | Epoch seconds, the same reading the launcher used to decide |
| hook | Hook ID |
| note | `own` if the hook's own note counts, else `all` |
| event | `hook_event_name`: ASCII letters, 1 to 128 |
| session | `session_id`: ASCII letters, digits, `_`, `-`, 1 to 128 |
| call | `tool_use_id`, same rule. Events that are not tool calls have none |

- A field that is missing, not a string or breaks its rule is written as `-`. Nothing else from the input
  is written, in any form. The command, file text and prompt never reach the file.
- Each rule covers the whole value: `\A…\z` in `jq`. `^…$` is wrong, because it accepts `abc` plus a newline
  (checked), and that would split the line in two.
- The folder is created `0700` and files `0600`, whatever the umask. Nothing is written if `skips` is a link
  or not a folder, or if the log path is a link or not a regular file. A named pipe there would hang a
  launcher that only looked for links (tried: still waiting after 4 seconds).
- Each line is one append, so hooks skipped in parallel do not mix lines.
- **The record never changes the decision.** Whatever goes wrong, the launcher reads all its input, prints
  nothing and exits 0. There are two outcomes:

  | What went wrong | The line |
  |---|---|
  | The IDs cannot be read: `jq` is missing or fails, or the input is not exactly one JSON object | Written, with `-` in the last three fields |
  | The log cannot be written: no permission, or a path ruled out above | Not written |

- The run path (no note at all) stays as it is: builtins only, no extra process.

```gherkin
Scenario: A skipped command is recorded without its text
  Given git-guard is switched off and a Bash call whose command contains "CANARY-7"
  When the launcher runs
  Then it exits 0 and prints nothing
  And the log gains one line naming git-guard, "own", PreToolUse, the session and the call ID
  And "CANARY-7" is nowhere under hooks/state

Scenario: All hooks off
  Given only the all-off note is valid
  When doc-guard is skipped
  Then its line says "all"

Scenario: A hook that runs leaves no record
  Given no note, or an expired or doubtful one
  Then the hook runs and no line is written

Scenario Outline: The IDs cannot be read
  Given a switched-off hook and <fault>
  Then the launcher exits 0 and prints nothing
  And the log gains exactly one line, with "-" in its last three fields
  Examples: jq missing | input that is not JSON | an object cut off in the middle | two objects | an empty input

Scenario: An ID that breaks its rule
  Given a session_id of "abc" followed by a newline, and a good call ID
  Then the log gains exactly one line, with "-" for the session and the call ID in place

Scenario: Input that jq gives up on is still read to the end
  Given a switched-off hook and the 1 MB input described below
  Then the program sending it does not get a broken pipe

Scenario Outline: The log cannot be written
  Given a switched-off hook and <fault>
  Then the launcher exits 0 within 5 seconds, prints nothing and reads all its input
  And no line is written, not even where a link points
  Examples: a skips folder it cannot write | skips is a link | skips is a file | the log path is a link | the log path is a named pipe | the log path is a folder

Scenario: Many skips at once
  Given no skips folder yet and 20 launchers skipping at the same time
  Then the log holds 20 whole lines
```

Two of these tests are easy to write so that they prove nothing:

- **Read to the end.** The input must be one object with an error near its start and a lot of text after it:
  `{"a": nope, "b": "aaa…"}`, 1 MB long. A trial launcher without the `cat` broke the sender's pipe on that
  shape at 200 KB, 1 MB and 3 MB, 5 runs of 5. It did not on the same sizes of `x`, of NUL bytes or of an
  object cut off inside its text, nor on anything at 100 KB. So the suite's existing 1 MB of NULs is no proof.
- **`jq` missing.** The path is fixed, so a fake `jq` on PATH changes nothing (tried). The suite already runs a
  copy of the launcher: for this case it changes `/usr/bin/jq` in that copy to a path that does not exist, and
  fails unless the path was there exactly once. The unchanged copy gets the same input and must record the
  IDs. The launcher has no setting for the path, because a caller could use one to change what it does.

### Contract 2 — reading it on the dashboard

`hooks/lib/skip_log.py` (standard library only) has `count_skips(hooks_dir, now)`, which returns
`{"days": 30, "by_id": {<ID>: {"count", "last"}}, "unreadable": <lines>}`. Every number is a whole one;
`now` and `last` are epoch seconds, and `last` is the newest line counted for that hook. It reads the current
and previous files and counts lines dated from 30 days before `now` to 60 seconds after it. The 60 seconds are
for a skip written while the page is being answered. An older line is not counted. A line without six fields,
with a bad time, dated further ahead, or naming a hook that is not in `switch-rules.conf` counts as
`unreadable` and in nothing else. A line with `-` in its last three fields counts like any other.

It raises an error, and gives no total, if the rules file cannot be read, if `skips` is a link or not a folder,
or if one of the two files is there but is a link, is not a regular file or cannot be read. Half a record would
give a false total. It never waits on a named pipe.

- `GET /api/hooks` gains `skips`: that object plus `"status": "ready"`, or `{"status": "failed"}` when the
  record exists and cannot be read. Both forms also carry `"cleanup": "ok"` or `"cleanup": "failed"`. No
  folder yet is `ready` and empty. A failure never fails the request.
- `POST /api/switch-all` answers with the same body, so it gains `skips` too. `POST /api/switch` does not
  change. The two existing tests that list the body's exact keys, in `hook_state.test.py` and
  `server_writes.test.py`, change on purpose.
- The page shows, per hook, "Skipped 14 times in the last 30 days, last on <date and time>" ("1 time" for
  one). A hook with no recorded skip shows no line, never a zero: nothing was recorded before this shipped.
  `failed` shows "The skip record could not be read". A non-zero `unreadable` is stated beside the refusal
  totals, and so is a failed clean-up: "Old skip records could not be deleted".
- The page says a skip means "not checked", not "would have been refused".
- When the server starts it deletes files in `state/skips/` whose name is digits plus `.log`, whose number is
  lower than the previous period's, and which are regular files. This is `delete_old(hooks_dir, now)`, also in
  `skip_log.py`. It runs once the server has its port and before it answers anything.
- **No clean-up problem stops the dashboard from starting**, because that is where hooks are switched back on.
  If `skips` cannot be listed, is a link or is not a folder, nothing is deleted. If one file cannot be
  deleted, the others still are. In each case `cleanup` is `failed` until the next start. No folder yet, or a
  file that is already gone, is not a problem.
- So a line is deleted at the first dashboard start after it is 30 to 60 days old, and not before. Nothing
  else deletes it, so old files stay for as long as the dashboard is not started. They cost little: a line is
  about 104 bytes, so one hook kept off on every Bash command writes about 8 MB in 30 days (the review counted
  75,442 such commands in the last 30). Claude Code deletes chat logs after 30 days by default, and without
  the chat the ID finds nothing.

**Looking one up** (goes in `hooks/README.md`): take the call ID from the log and search
`~/.claude/projects` for it. Search by call ID, not session: a helper agent's calls carry its parent's session.

```gherkin
Scenario: The page shows what was skipped
  Given 14 lines for doc-guard in the last 30 days and 3 older ones
  Then skips.by_id gives doc-guard a count of 14, and the page says "Skipped 14 times"

Scenario: A damaged line is not guessed
  Given a line with four fields
  Then unreadable is 1 and no hook's count changes

Scenario Outline: Which dates count
  Given one whole doc-guard line dated <date>
  Then doc-guard's count is <count> and unreadable is <unreadable>
  Examples:
    | date                       | count   | unreadable |
    | 30 days ago                | 1       | 0          |
    | 30 days and 1 second ago   | no line | 0          |
    | 60 seconds from now        | 1       | 0          |
    | 61 seconds from now        | no line | 1          |

Scenario Outline: The record cannot be read
  Given this period's log is <fault>
  Then GET /api/hooks answers 200 within 1 second, with skips.status "failed" and no counts
  And the page says "The skip record could not be read"
  Examples: a named pipe | a link to a good log | a file without read permission

Scenario: Switching everything off or on returns the record too
  When POST /api/switch-all succeeds
  Then its body has the same skips as GET /api/hooks

Scenario: Old files are removed, nothing else is
  Given files for this period, the last one and the one before, and a file named "notes.log"
  When the server starts
  Then only the oldest numbered file is gone, and skips.cleanup is "ok"

Scenario Outline: Clean-up fails
  Given an old numbered file in a skips folder that <fault>
  When the server starts
  Then GET /api/hooks answers 200 with skips.cleanup "failed"
  And the page says "Old skip records could not be deleted"
  Examples: cannot be listed | does not allow deleting

Scenario: A linked skips folder is left alone
  Given skips is a link to another folder that holds an old numbered file
  When the server starts
  Then that file is still there, and skips.status and skips.cleanup are both "failed"
```

### Contract 3 — the status line

One segment, in the amber used for `git-guard: quiet`, shown whatever the session, because a switch affects
every chat on the Mac. The first row that applies wins:

| State | Text |
|---|---|
| The helper below fails | `hook switches: unknown` |
| No hook is off | No segment |
| The all-off note is valid, and some hooks will stay off after it ends | `all switchable hooks off until 4:10 PM, then 1 stays off` (or `then 2 stay off`) |
| The all-off note is valid | `all switchable hooks off until 4:10 PM` |
| One hook is off | `doc-guard: off until 4:10 PM`, or `doc-guard: kept off` |
| Several are off, at least one on a timer | `3 hooks off, next back 4:10 PM` |
| Several are off, all kept off | `3 hooks kept off` |

- A hook is "off" here when the dashboard shows it as off or kept off. So a note that does nothing, because
  its hook does not go through the launcher, is not shown as off.
- The hooks that "stay off" are those kept off, and those whose own timer ends later than all-off does.
- **`git-guard: on` and `git-guard: quiet` are shown only when the dashboard's own check finds git-guard on:**
  it is connected in `settings.json`, hooks are not disabled there, the launcher and `git-guard.sh` are there
  and can start, the launcher passes its self-check, and no note counts. This replaces one rule in
  `docs/features/statusline-quiet-indicator.md`: "`git-guard: on` otherwise".
- If git-guard is not running for any reason other than a switch, the bar says `git-guard: not running`, in the
  same amber, so a broken guard is not shown by a missing segment alone. While it is switched off, or the
  state is unknown, the git-guard segment is left out and the segment above speaks for it.
- Times are local, 12-hour. A note lasts at most 8 hours and 1 minute, so no date is needed.
- Width is declared with the text, as for the other segments.
- `settings.json` gains `"refreshInterval": 60` under `statusLine`. Without it the bar updates only on
  activity (code.claude.com/docs/en/statusline.md), so an idle chat would not show a flip. Searching the
  installed program (2.1.353) did not settle whether it knows the setting, so Task 6 tries it in an idle chat.

**The helper** is `hooks/dashboard/switch_status.py`. It sits beside `hook_state.py` and asks that file's
`build()`, unchanged, so the bar and the dashboard answer by the same check and the status line gains no switch
rules of its own.

- **Call:** `/usr/bin/python3 -I -X pycache_prefix=<hooks>/state/pycache <hooks>/dashboard/switch_status.py`,
  with no arguments, on every render. `<hooks>` is the `hooks` folder beside `statusline-command.sh`. The
  helper finds its files from its own location too, so a test copy judges itself.
- **It reads** `settings.json`, the catalog, the rules and the notes, and runs the launcher's self-check. It
  writes nothing except Python's compiled copies, in the git-ignored `hooks/state/pycache`. If the rules file
  cannot be read the launcher runs every hook, so no hook is off and the helper still succeeds.
- **Output:** exactly two lines of plain ASCII. Line 1 is `running`, `switched-off` or `not-running`, for
  git-guard. Line 2 is the segment text, or empty.
- **Exit code:** 0 with both lines, or 1 with nothing printed, for any error such as an unreadable
  `settings.json`.

| What the shell gets | Switch segment | git-guard segment |
|---|---|---|
| Exit 0 and `running` | Line 2, unless empty | `git-guard: on` or `git-guard: quiet`, by today's rules |
| Exit 0 and `switched-off` | Line 2 | None |
| Exit 0 and `not-running` | Line 2, unless empty | `git-guard: not running` |
| Any other exit code, or any other first line | `hook switches: unknown` | None |

The shell strips control characters from line 2, as it does for every other value, and counts its width after
that.

**What it costs.** One render takes 105 ms today and 144 ms with a trial helper (medians of 30 alternating runs,
2026-12-19, load average 2 to 4). At one render a minute, 30 open chats would spend about 4 seconds a minute in
all. An expired note that nobody deleted costs nothing extra, because the helper runs with or without notes.
The `pycache_prefix` option matters: without it the system Python recompiles its own modules at every start, and
the helper takes 83 ms instead of 40. A launcher that hangs is stopped after 2 seconds, so the bar comes 2 to 3
seconds late and says `git-guard: not running` (tried).

**Where the code goes.** `statusline-command.sh` is 857 lines, already over the 800-line limit, so it gains only
the call and the reading of the answer, 11 lines in the trial. Every rule is in the helper. Splitting that file
is not part of this card. Two of its comments become wrong and are corrected: "Shown in both states", and "at
most nine" segments, which becomes ten.

```gherkin
Scenario: The status line stops claiming git-guard is on
  Given git-guard's own note is valid until 4:10 PM
  When the status line is drawn
  Then it shows "git-guard: off until 4:10 PM" and not "git-guard: on" or "git-guard: quiet"

Scenario: An expired note
  Given the only note has expired
  Then no switch segment is shown and "git-guard: on" is

Scenario Outline: The state cannot be read
  Given <fault>
  Then it shows "hook switches: unknown" and no git-guard segment
  Examples: the helper file is missing | settings.json is not valid JSON | a helper that exits 0 and prints "maybe"

Scenario Outline: A broken git-guard is not called on
  Given no switch note and <fault>
  Then it shows "git-guard: not running", and neither "git-guard: on" nor "git-guard: quiet"
  Examples: run-hook.sh is not executable | run-hook.sh is empty | run-hook.sh has a syntax error | git-guard.sh is missing | git-guard is not in settings.json | settings.json has disableAllHooks true

Scenario: All-off does not hide a hook that stays off
  Given all-off is valid until 4:10 PM, doc-guard is kept off, and git-guard's own timer ends at 3:00 PM
  Then it shows "all switchable hooks off until 4:10 PM, then 1 stays off"

Scenario Outline: Several hooks off
  Given <notes>
  Then it shows "<segment>", and <git-guard segment>
  Examples:
    | notes                                                              | segment                        | git-guard segment    |
    | doc-guard kept off, git-guard until 4:10 PM, judge-guard until 5 PM | 3 hooks off, next back 4:10 PM | no git-guard segment |
    | doc-guard and judge-guard kept off                                 | 2 hooks kept off               | "git-guard: on"      |

Scenario: A note that does nothing
  Given doc-guard has a "keep" note but settings.json runs it without the launcher
  Then no switch segment is shown and "git-guard: on" is
```

### Contract 4 — the start message

When one or more hooks' own notes count, `verify-hook-wiring.sh` adds one sentence to `systemMessage`:
"Switched off: doc-guard (kept off), git-guard (until 2026-12-19 16:10). Use /hook-dashboard to switch them
back on." IDs are in alphabetical order and times use the script's existing format. It follows the launcher
and all-off sentences when those apply. The lines Claude gets are unchanged.

This replaces one rule in the parent card's Contract 2, "In every other case its output stays plain text":
a single switched-off hook now also makes the output JSON. With nothing switched off and a working launcher it
stays plain text. A broken or untested launcher makes it JSON by itself, as today.

Some cases in `hooks/verify-hook-wiring.launcher.test.sh` change on purpose. Four expect plain text and turned
red against a trial of this contract, on both Pythons: "own until note on doc-guard", "own until note on a timer
hook", "own keep note on doc-guard" and "two own notes". The case after them, on alphabetical order, stayed green
but would stop proving anything, because one JSON line holds every name. All five move to the suite's JSON check.

```gherkin
Scenario: One hook off
  Given doc-guard is kept off and nothing else is
  When a session starts
  Then systemMessage names doc-guard, and additionalContext still has its line

Scenario: All-off and one hook kept off
  Given the all-off note is valid, judge-guard is off on a timer and doc-guard is kept off
  Then systemMessage has the all-off sentence first, then one that names doc-guard before judge-guard

Scenario: Nothing off
  Given no valid note and a working launcher
  Then the output has no systemMessage
```

### Not doing

- Saying what a hook would have refused, or copying any command text.
- Changing which hooks can be switched, for how long, or how a note is judged.
- Sounds, notifications, or a sign that a hook came back on.

### Known limits

- A skip that could not be written leaves no trace. If a link or the wrong kind of file is in the way, the
  dashboard does say the record could not be read. If the launcher only lacks permission to write, nothing says so.
- The notes and the log are plain files that Claude could edit. This is a reminder, not a boundary. The
  launcher checks the log path just before it writes, so a file swapped in between is not caught.
- `git-guard: on` means the dashboard's own check found nothing wrong. The bar cannot see hooks turned off
  outside `~/.claude/settings.json`, for example with `claude --settings`, or a git-guard that starts but
  judges wrongly. Only git-guard's own tests can show that.
- The start message reads notes only. If a hook is not routed through the launcher its note does nothing, yet
  the message would say it is off. The dashboard and the status line check routing.
- The `settings.json` change means the next pull into `~/.claude` is refused while Mark's own settings are
  uncommitted there. Use the same steps as for PR #132: back up, restore the tracked file, pull, put his
  settings back. Then check that `refreshInterval` is in the live file. The start check compares `statusLine`
  with the committed copy, so it also tells Claude if the setting is missing.

## Tasks

Each task: tests first, seen to fail, then the code, in separate steps. Three of the new suites below have no
script of the same name (`page_skips`, `server_skips`, `statusline-command.switches`). The commit guard skips
such suites, so run them by hand before each commit that touches their code.

- [ ] Task 1 — `hooks/run-hook.sh`: the skip record (Contract 1) and the header comment, with cases in
  `hooks/run-hook.test.sh` (561 lines today, so there is room)
- [ ] Task 2 — `hooks/lib/skip_log.py` with `hooks/lib/skip_log.test.py`, the server's `skips` field and
  clean-up, the page (Contract 2)
  - `page_browser.test.py` is at 799 lines and `server.test.py` at 759, so new cases go in two new suites:
    `hooks/dashboard/page_skips.test.py` for the browser and `hooks/dashboard/server_skips.test.py`.
- [ ] Task 3 — the status line segment, its helper and `refreshInterval` (Contract 3):
  `hooks/dashboard/switch_status.py` with `hooks/dashboard/switch_status.test.py`, and the call in
  `statusline-command.sh`
  - `statusline-command.test.sh` is at 1176 lines, so new cases go in `statusline-command.switches.test.sh`.
    The existing suite passed 134 of 134, unchanged, against a trial status line, and must still do so.
- [ ] Task 4 — the start message (Contract 4) and the header comment on output form, with cases in
  `hooks/verify-hook-wiring.launcher.test.sh` (591 lines today)
- [ ] Task 5 — docs: an ADR that extends 0057, the catalog and rebuilt guide, `hooks/README.md` with the
  look-up steps, the `rules/gates.md` hook-switch bullet, the README Roadmap
  - Sentences that become false: in `hooks/catalog.json` under `verify-hook-wiring`, "Every other finding is
    plain text that Claude sees but you do not", and "It is plain text, so it does not appear on your screen" in
    the example "One hook is kept off"; in `hooks/README.md`, "Every other finding is still a plain line".
  - The two older cards whose rules change, `hook-dashboard.md` and `statusline-quiet-indicator.md`, each get a
    line that points here.
- [ ] Task 6 — verify:
  - every touched suite on both Pythons
  - a skip with the record adds no more than 10 ms (median of 40 pairs) to today's skip, at 500 bytes and at
    200 KB of input. At 2 MB write the number down, with no limit: it was 7 ms in the trial and 12 in the review.
  - a render with the helper adds no more than 60 ms (median of 30 pairs) to today's render
  - `GET /api/hooks` answers within 1 second with 300,000 log lines, about twice what one hook kept off on
    every Bash command writes in 60 days. A trial counter took 0.19 s on Python 3.9.6 and 0.14 s on 3.14.6.
  - in a real session, the start message, the status line and one look-up from call ID to command
  - in a real chat left idle, switch a hook off on the page: the bar changes within 2 minutes. This is the only
    proof that the installed Claude Code honours `refreshInterval`.

## Verification

Empty until Task 6, which puts its results here.
