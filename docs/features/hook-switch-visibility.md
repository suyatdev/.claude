---
phase: review
model_tier: low
branch: none  # merged via PR #134 (8ae7f92), 2026-12-20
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
- Everything else below is Claude's pick. Six that Mark will notice and may overrule: the bar says
  `git-guard: may not be running` when git-guard is broken rather than switched off; it says
  `all switchable hooks: may not be running` when the launcher is broken; it says
  `hook launcher: blocking all commands` when the launcher is broken in the way that makes Claude Code refuse
  every command; each redraw of the bar takes about 40 ms longer; the all-off text adds "then 1 stays off" when a
  hook will stay off after it; old skip files are deleted only when the dashboard is started.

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
| The launcher's self-check exits 2, as with a syntax error in `run-hook.sh`, so Claude Code refuses every command | `hook launcher: blocking all commands` |
| The dashboard can switch at least one hook, and shows every such hook as not working, as when the launcher cannot start | `all switchable hooks: may not be running` |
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
  and executable, the launcher passes its self-check, and no note counts. This replaces one rule in
  `docs/features/statusline-quiet-indicator.md`: "`git-guard: on` otherwise".
- If that check fails for any reason other than a switch or a launcher that blocks all commands, the bar says
  `git-guard: may not be running`, in the same amber, so a broken guard is not shown by a missing segment alone.
  It says "may" because the check also fails when only the self-check script, `hooks/lib/launcher-check.sh`, is
  missing and the launcher still works (tried). While git-guard is switched off, the state is unknown or the
  launcher is blocking all commands, the git-guard segment is left out and the segment above speaks for it.
- If the input has no `session_id`, `git-guard: on` and `git-guard: quiet` are left out, as today. The warning
  `git-guard: may not be running` still shows, because it is true for every chat.
- If the rules file cannot be read, the dashboard can switch no hook. A launcher that cannot start then shows
  only `git-guard: may not be running`. One whose self-check exits 2 still shows the blocking text.
- Times are local, 12-hour. A note lasts at most 8 hours and 1 minute, so no date is needed.
- Width is declared with the text, as for the other segments.
- `settings.json` gains `"refreshInterval": 60` under `statusLine`. Without it the bar updates only on
  activity (code.claude.com/docs/en/statusline.md), so an idle chat would not show a flip. Claude Code 2.1.353
  honours it: with a value of 4, an idle chat ran the script every 4 seconds for 24 seconds, and a chat without
  it ran the script twice at the start and then not again (measured 2026-12-19). Task 6 tries the real value, 60.

**The helper** is `hooks/dashboard/switch_status.py`. It sits beside `hook_state.py` and asks that file's
`build()`, unchanged, so the bar and the dashboard answer by the same check and the status line gains no switch
rules of its own.

- **Call:** `/usr/bin/python3 -I -X pycache_prefix=<hooks>/state/pycache <hooks>/dashboard/switch_status.py`,
  with no arguments, on every render. `<hooks>` is the `hooks` folder beside `statusline-command.sh`. The
  helper finds its files from its own location too, so a test copy judges itself.
- **It reads** `settings.json`, the catalog, the rules and the notes, and runs the launcher's self-check. It
  writes nothing except Python's compiled copies, in the git-ignored `hooks/state/pycache`. If the rules file
  cannot be read the launcher runs every hook, so no hook is off and the helper still succeeds.
- **Output:** exactly two lines of plain ASCII. Line 1 is `running`, `switched-off`, `not-running` or
  `blocking`, for git-guard. Line 2 is the segment text, or empty. Line 1 is `blocking` when any hook counts as
  not working and the `LauncherProbe` handed to `build()` has `blocking` true in its answer, which means exit 2.
- **Exit code:** 0 with both lines, or 1 with nothing on stdout, for any error such as an unreadable
  `settings.json`. On an error it prints one line on stderr that names the cause and quotes no file:
  `switch_status.py: cannot read settings.json`, the same for `hooks/catalog.json`, or
  `switch_status.py: unexpected error (KeyError)`, with the error's type only. The shell lets stderr through.
  `claude --debug` logs a status line script's stderr (same docs page as above), and running the call above in
  Terminal shows it too.
- **When told to stop,** it carries on to its normal end, and it gives the launcher's self-check 1 second, not
  the dashboard's 2. Claude Code cancels a status line script that is still running when the next update arrives
  (same docs page). In 2.1.353 it sends SIGTERM to the script and everything it started, and about 1.5 seconds
  later it kills the helper outright, but not the launcher (measured 2026-12-19). The SIGTERM ends an ordinary
  hung launcher. One that ignores SIGTERM has to be stopped by the helper in time. In real chats, with 13
  cancelled redraws for each design, such a launcher was left running 13 times with no signal handling, 7 times
  with a 2-second limit and never with 1 second, where the helper was done within 0.7 seconds of the cancel.
- **Why 1 second is enough:** a healthy self-check took 12 ms alone, and 86 ms at worst in 300 runs with 30
  redraws at once. A launcher that needs between 1 and 2 seconds would look broken on the bar and not on the
  dashboard. The limit is a new optional argument of `LauncherProbe` in `hook_state.py`. Its default stays 2, so
  the dashboard behaves as before.
- **Signals:** before it starts the launcher, the helper sets an empty handler for SIGTERM, SIGINT and SIGHUP.
  Ignoring them with `SIG_IGN` is wrong, because the launcher would inherit that (tried).

| What the shell gets | Switch segment | git-guard segment |
|---|---|---|
| Exit 0 and `running` | Line 2, unless empty | `git-guard: on` or `git-guard: quiet`, by today's rules |
| Exit 0 and `switched-off` or `blocking` | Line 2 | None |
| Exit 0 and `not-running` | Line 2, unless empty | `git-guard: may not be running` |
| Any other exit code, or any other first line | `hook switches: unknown` | None |

The shell strips control characters from line 2, as it does for every other value, and counts its width after
that.

**What it costs.** One render takes 105 ms today and 144 ms with a trial helper (medians of 30 alternating runs,
2026-12-19, load average 2 to 4). At one render a minute, 30 open chats would spend about 4 seconds a minute in
all. An expired note that nobody deleted costs nothing extra, because the helper runs with or without notes.
The `pycache_prefix` option matters: without it the system Python recompiles its own modules at every start, and
the helper takes 83 ms instead of 40. A launcher that hangs is stopped after 1 second, so the warning comes
about 1 second late (tried). In a busy chat it may not come at all: while updates arrive faster than that, each
run is cancelled before it answers, and the bar may keep its last text.

**Where the code goes.** `statusline-command.sh` is 857 lines, already over the 800-line limit, so it gains only
the call and the reading of the answer, 11 lines in the trial. Every rule is in the helper. Splitting that file
is not part of this card. Three of its comments become wrong and are corrected: "Shown in both states"; "at most
nine" segments, which becomes ten; and that a segment is left out when "its state can't be read".

```gherkin
Scenario: The status line stops claiming git-guard is on
  Given git-guard's own note is valid until 4:10 PM, once with quiet mode on for the chat and once with it off
  When the status line is drawn
  Then it shows "git-guard: off until 4:10 PM" and not "git-guard: on" or "git-guard: quiet"

Scenario: An expired note
  Given the only note has expired
  Then no switch segment is shown and "git-guard: on" is

Scenario Outline: The state cannot be read
  Given <fault>, once with quiet mode on for the chat and once with it off
  Then it shows "hook switches: unknown" and no git-guard segment
  Examples: the helper file is missing | settings.json is not valid JSON | a helper that exits 0 and prints "maybe"

Scenario: The reason for "unknown" can be found
  Given settings.json is not valid JSON and contains "CANARY-9"
  When the status line script runs
  Then its stderr is the one line "switch_status.py: cannot read settings.json"

Scenario Outline: A broken git-guard is not called on
  Given no switch note and <fault>, once with quiet mode on for the chat and once with it off
  Then it shows "git-guard: may not be running", and neither "git-guard: on" nor "git-guard: quiet"
  Examples: run-hook.sh is not executable | run-hook.sh is empty | git-guard.sh is missing | git-guard is not in settings.json | settings.json has disableAllHooks true

Scenario Outline: A broken launcher is not only git-guard's problem
  Given doc-guard is kept off and <fault>, once with quiet mode on for the chat and once with it off
  Then it shows "<segment>", and <git-guard segment>
  Examples:
    | fault                          | segment                                  | git-guard segment               |
    | run-hook.sh is not executable  | all switchable hooks: may not be running | "git-guard: may not be running" |
    | run-hook.sh hangs              | all switchable hooks: may not be running | "git-guard: may not be running" |
    | run-hook.sh has a syntax error | hook launcher: blocking all commands     | no git-guard segment            |
    | only git-guard.sh is missing   | doc-guard: kept off                      | "git-guard: may not be running" |

Scenario: A cancelled redraw leaves nothing running
  Given run-hook.sh hangs and ignores SIGTERM, and a redraw has just started it
  When the script's process group gets SIGTERM 0.1 seconds later, and SIGKILL 1.4 seconds after that
  Then 1 second later neither the helper nor the launcher it started is running

Scenario Outline: All-off does not hide a hook that stays off
  Given all-off is valid until 4:10 PM and <other notes>
  Then the switch segment is exactly "<segment>"
  Examples:
    | other notes                                                  | segment                                                  |
    | none                                                         | all switchable hooks off until 4:10 PM                   |
    | doc-guard kept off, git-guard's own timer ends at 3:00 PM    | all switchable hooks off until 4:10 PM, then 1 stays off |
    | doc-guard's own timer ends at 5:00 PM                        | all switchable hooks off until 4:10 PM, then 1 stays off |
    | doc-guard kept off, git-guard's own timer ends at 5:00 PM    | all switchable hooks off until 4:10 PM, then 2 stay off  |

Scenario Outline: One or several hooks off
  Given <notes>
  Then it shows "<segment>", and <git-guard segment>
  Examples:
    | notes                                                              | segment                        | git-guard segment    |
    | doc-guard kept off                                                 | doc-guard: kept off            | "git-guard: on"      |
    | doc-guard kept off, git-guard until 4:10 PM, judge-guard until 5 PM | 3 hooks off, next back 4:10 PM | no git-guard segment |
    | doc-guard and judge-guard kept off                                 | 2 hooks kept off               | "git-guard: on"      |

Scenario: The rules file cannot be read
  Given git-guard has a valid note and switch-rules.conf is missing
  Then no switch segment is shown and "git-guard: on" is

Scenario Outline: The declared width matches the text
  Given a bar that ends with "<text>" and is W visible characters long in all
  Then it is one line when COLUMNS is W + 2, and two lines when COLUMNS is W + 1
  Examples: all switchable hooks off until 4:10 PM, then 1 stays off | hook switches: unknown | hook launcher: blocking all commands | git-guard: may not be running

Scenario: A note that does nothing
  Given doc-guard has a "keep" note but settings.json runs it without the launcher
  Then no switch segment is shown and "git-guard: on" is
```

The `disableAllHooks` example tests the script alone. In a real chat there would be no bar (see Known limits).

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
- `git-guard: on` means the dashboard's own check found nothing wrong. That check does not look at which event
  git-guard is connected to, or inside `git-guard.sh`. Connected only to `PostToolUse` on `Write`, or with a
  syntax error in `git-guard.sh`, it still showed as on (both tried). Whether git-guard judges rightly, only its
  own tests can show.
- When `disableAllHooks` is true, in `settings.json` or through `claude --settings`, Claude Code turns the status
  line off too (code.claude.com/docs/en/statusline.md). Mark then sees no bar at all, not a warning. Tried through
  `--settings`: the script ran 0 times in 15 seconds, against 7 times without `disableAllHooks`.
- If the helper is killed outright with no warning first, a hung launcher it started stays behind (tried, 3 of
  3). Claude Code 2.1.353 warns about 1.5 seconds ahead. Its docs do not promise that, so a later version could
  bring the problem back.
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

- [x] Task 1 — `hooks/run-hook.sh`: the skip record (Contract 1) and the header comment, with cases in
  `hooks/run-hook.test.sh` (561 lines today, so there is room)
  - Done 2026-12-20. Beside the `jq` rules, the launcher checks what `jq` printed before it writes the line.
- [x] Task 2 — `hooks/lib/skip_log.py` with `hooks/lib/skip_log.test.py`, the server's `skips` field and
  clean-up, the page (Contract 2)
  - Done 2026-12-20. Two picks the contract leaves open: a last line with no newline yet is a skip still being
    written, so it counts in nothing until its newline arrives; a line older than 30 days is never
    `unreadable`, whatever hook it names.
  - `page_browser.test.py` is at 799 lines and `server.test.py` at 759, so new cases go in two new suites:
    `hooks/dashboard/page_skips.test.py` for the browser and `hooks/dashboard/server_skips.test.py`.
  - The header of `hooks/dashboard/server.py` says it "writes only the switch notes" and "one log line per flip".
    It now deletes old skip files too.
- [x] Task 3 — the status line segment, its helper and `refreshInterval` (Contract 3):
  `hooks/dashboard/switch_status.py` with `hooks/dashboard/switch_status.test.py`, the call in
  `statusline-command.sh`, and the optional time limit in `hooks/dashboard/hook_state.py`
  - Done 2026-12-20. `statusline-command.sh` grew by 16 lines, not the trial's 11. A catalog without git-guard,
    which the contract does not mention, gives `not-running`. With `disableAllHooks` on, the launcher is never
    checked, so the answer is not `blocking`.
  - The case for that limit goes in `switch_status.test.py`: with a launcher that hangs, the helper answers after
    1 second and before 2. `hook_state.test.py` does not import the module and tests only through the server,
    which never passes the limit. Its case that expects about 2 seconds must pass unchanged.
  - `statusline-command.test.sh` is at 1176 lines, so new cases go in `statusline-command.switches.test.sh`.
  - Both suites run a copy of the script from a throwaway folder, beside copies of `settings.json` and of `hooks/`
    without `state/`. Today the existing suite runs the script in its own checkout, so the helper would judge the
    real switch notes there: with a git-guard note in place, 13 of its 134 cases failed against a trial status
    line. Run from a copy, with the same note still in the checkout, all 134 passed. Only its setup changes.
  - `statusline-command.falsify.py` runs that suite in a folder that holds only the script and the suite, so it
    must copy `settings.json` and `hooks/` there too. In such a folder 3 of the 134 cases already fail today,
    because they need `hooks/git-quiet-toggle.sh`.
  - The headers of `hook_state.py` and `hook_switches.py` name who uses them, and gain the status line.
- [x] Task 4 — the start message (Contract 4) and the header comment on output form, with cases in
  `hooks/verify-hook-wiring.launcher.test.sh` (591 lines today)
  - Done 2026-12-20.
- [x] Task 5 — docs: an ADR that extends 0057, the catalog and rebuilt guide, `hooks/README.md` with the
  look-up steps, the `rules/gates.md` hook-switch bullet, the README Roadmap
  - Done 2026-12-20 (ADR 0058). The Roadmap line gets its PR number when the PR is opened.
  - Sentences that become false or incomplete, beside the file headers named in the tasks above:
    - `hooks/catalog.json`, under `verify-hook-wiring`: "When the launcher is broken, or all-off is on, it shows a
      message on your screen"; "Every other finding is plain text that Claude sees but you do not"; and, in the
      example "One hook is kept off", "It is plain text, so it does not appear on your screen".
    - `hooks/README.md`: "it reads and throws away the input, prints nothing and exits 0"; "When the launcher is
      broken or untested, or the all-off note is valid, its output is one JSON object"; "Every other finding is
      still a plain line".
    - `README.md`: the `statusline-command.sh` row, which names only one test suite.
  - The two older cards whose rules change, `hook-dashboard.md` and `statusline-quiet-indicator.md`, each get a
    line that points here.
- [x] Task 6 — verify (done 2026-12-20, results under Verification):
  - every touched suite on both Pythons
  - a skip with the record adds no more than 10 ms (median of 40 pairs) to today's skip, at 500 bytes and at
    200 KB of input. At 2 MB write the number down, with no limit: it was 7 ms in the trial and 12 in the review.
  - a render with the helper adds no more than 60 ms (median of 30 pairs) to today's render
  - `GET /api/hooks` answers within 1 second with 300,000 log lines, about twice what one hook kept off on
    every Bash command writes in 60 days. A trial counter took 0.19 s on Python 3.9.6 and 0.14 s on 3.14.6.
  - in a real session, the start message, the status line and one look-up from call ID to command
  - in a real chat left idle, switch a hook off on the page: the bar changes within 2 minutes. So far only a
    `refreshInterval` of 4 has been tried, not 60.
  - in a real chat, with a test copy of the status line whose launcher hangs and ignores SIGTERM, cancel 10
    redraws with shift+tab: no helper or launcher is left running

## Verification

Task 6, 2026-12-20, on commit 0d8a141. "Before" is `origin/main`. Everything passed.

| Check | Result | Limit |
|---|---|---|
| Every touched suite, and the rest of `hooks/dashboard/`: 6 shell suites, the falsifier, 15 Python suites on 3.9.6 and on 3.14.6 | All exit 0. `server.test.py` skips one case, as before this card | All green |
| Skip with the record, median of 40 pairs, load 4 | +3.7 ms at 472 bytes, +4.2 ms at 200 KB | 10 ms |
| The same at 2 MB | +7.1 ms | None |
| Render with the helper, median of 30 pairs, load 6 | +42.0 ms with no note, +41.4 ms with one | 60 ms |
| `GET /api/hooks` with 300,000 log lines, slowest of 12 | 280 ms on 3.9.6, 168 ms on 3.14.6, counts exact | 1 s |
| Real chat, doc-guard kept off | Named on screen at the start and in the bar. One `echo` gave one line in the log, its text was nowhere under `hooks/state`, and its call ID led to the command | All three seen |
| Real idle chat, `refreshInterval` 60 | The bar changed 54 s after the switch off and 51 s after the switch on (one try each). Without the setting it had not changed after 200 s | 2 minutes |
| Real chat, 13 cancelled redraws, launcher that hangs and ignores SIGTERM | 0 left running. The same code without its signal handlers: 13 left running | 0 |

- All of this ran on copies of the branch. It is not live in `~/.claude` until it is merged and pulled there.
- **Contract 3 says Claude Code kills the helper "but not the launcher". That is not always so.** In the setup above
  it left the launcher running 13 times of 13. In two others, one with another test launcher and one with a chat
  started from inside Claude Code, it killed the launcher too, 8 of 8 each. What decides it was not found. The
  helper does not depend on it: it stopped its launcher before Claude Code's kill came.
- A helper whose chat has gone ends with `unexpected error` in place of its answer, because nobody is reading
  any more. Nothing shows on the bar.
- **Review, 2026-12-20:** the observability judge gave risk low, confidence high, no dimension failed, on 001ba10.
  Two findings were fixed after it: the launcher hung when a switched-off hook was started with its input closed
  (`origin/main` exits at once), and ADR 0058 still said Task 6 had not been done.
  A second review on 191356a passed all ten dimensions. PR #134.
- Open, left for later. The first three affect only the skip record: the count, and for a lost line its call ID
  too. No check is blocked or wrongly skipped:
  - If a line was cut off halfway, the next good line joins it. Both are lost and count as one `unreadable` line.
  - A line for a hook that has since left `switch-rules.conf` counts as `unreadable`, so the page calls it damaged.
  - On a full disk the line is lost with no message (the judge's trial, with a file size limit of 0).
  - `hooks/run-hook.test.sh` leaves one process behind when its named-pipe case fails, because it stops only direct
    children (line 596). A passing run leaves none.
- **Live, 2026-12-21:** Mark pulled PR #134 into `~/.claude`. Checked there: every file the PR changed matches
  `origin/main` byte for byte except `settings.json` (`git diff --name-only 8ae7f92^1 8ae7f92`, each hashed with
  `git hash-object`). `settings.json` has `refreshInterval` 60 and differs from `origin/main` only in `model` and
  `modelSettings.*.effortLevel` keys, which `/model` writes (compared by key name, values not shown). The helper
  answered `running` with no segment. No switch was flipped to try it.
