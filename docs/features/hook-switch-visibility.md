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
- Everything else below is Claude's pick.

### Approaches considered

| Question | Picked | Not picked, and why |
|---|---|---|
| Where Mark sees it | Status line and start message | Start message only: chats already open show nothing. Status line only: no notice when a chat starts. |
| What is recorded | One line per skipped check, with IDs | Run the hook silently and record its verdict: the truest answer, but a hook switched off because it hangs would still run. A bare count: cannot be looked up. |
| How the launcher reads the IDs | `/usr/bin/jq`, in place of the `cat` that throws the input away today | Python: 42 to 58 ms more per skip. Bash text matching: 255 ms on a 2 MB input. |

Timings for the last row, 2026-12-19: median of 15 runs, each reader alone rather than inside the launcher,
load average 3 to 4. `cat` / `jq`: 5.4 / 5.1 ms at 500 bytes, 10.4 / 10.4 ms at 200 KB, 14.9 / 17.9 ms at 2 MB.

```mermaid
flowchart LR
  CC[Claude Code event] --> L[run-hook.sh]
  L -->|hook is on| H[the real hook]
  L -->|hook is off| R[(hooks/state/skips/N.log)]
  R --> D[Dashboard: skipped N times]
  N[(hooks/state/switches)] --> L
  N --> SL[Status line]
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
- The folder is created `0700` and files `0600`, whatever the umask. A log path that is a link or not a
  regular file is not written to.
- Each line is one append, so hooks skipped in parallel do not mix lines.
- **The record never changes the decision.** If `jq` is missing, the input is not JSON, or the file cannot
  be written, the launcher still reads all its input, prints nothing and exits 0. If only the input is
  bad, the line is still written, with `-` in the last three fields.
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

Scenario Outline: The record cannot be made in full
  Given a switched-off hook and <fault>
  Then the launcher still exits 0, prints nothing and reads all its input
  Examples: jq missing | input that is not JSON | an empty input | a log folder it cannot write | a log path that is a link

Scenario: Many skips at once
  Given 20 launchers skipping at the same time
  Then the log holds 20 whole lines
```

### Contract 2 — reading it on the dashboard

`hooks/lib/skip_log.py` (standard library only) has `count_skips(hooks_dir, now)`, which returns
`{"days": 30, "by_id": {<ID>: {"count", "last"}}, "unreadable": <lines>}`. It reads the current and previous
files and counts lines dated within the last 30 days and not in the future. A line without six fields, with
a bad time, or naming a hook that is not in `switch-rules.conf` counts as `unreadable` and in nothing else.

- `GET /api/hooks` gains `skips`: that object plus `"status": "ready"`, or `{"status": "failed"}` when the
  record exists and cannot be read. No folder yet is `ready` and empty. A failure never fails the request.
- The page shows, per hook, "Skipped 14 times in the last 30 days, last on <date and time>". A hook with no
  recorded skip shows no line, never a zero: nothing was recorded before this shipped. `failed` shows "The
  skip record could not be read". A non-zero `unreadable` is stated beside the refusal totals.
- The page says a skip means "not checked", not "would have been refused".
- When the server starts it deletes files in `state/skips/` whose name is digits plus `.log`, whose number is
  lower than the previous period's, and which are regular files. So a record lasts 30 to 60 days. Claude
  Code deletes chat logs after 30 days by default, and without the chat the ID finds nothing.

**Looking one up** (goes in `hooks/README.md`): take the call ID from the log and search
`~/.claude/projects` for it. Search by call ID, not session: a helper agent's calls carry its parent's session.

```gherkin
Scenario: The page shows what was skipped
  Given 14 lines for doc-guard in the last 30 days and 3 older ones
  Then skips.by_id gives doc-guard a count of 14, and the page says "Skipped 14 times"

Scenario: A damaged line is not guessed
  Given a line with four fields
  Then unreadable is 1 and no hook's count changes

Scenario: Old files are removed, nothing else is
  Given files for this period, the last one and the one before, and a file named "notes.log"
  When the server starts
  Then only the oldest numbered file is gone
```

### Contract 3 — the status line

One segment, in the amber used for `git-guard: quiet`, shown whatever the session, because a switch affects
every chat on the Mac. The first row that applies wins:

| State | Text |
|---|---|
| No note counts | No segment |
| The all-off note is valid | `all switchable hooks off until 4:10 PM` |
| One hook is off | `doc-guard: off until 4:10 PM`, or `doc-guard: kept off` |
| Several are off, at least one on a timer | `3 hooks off, next back 4:10 PM` |
| Several are off, all kept off | `3 hooks kept off` |
| A note file exists but the helper below fails | `hook switches: unknown` |

- **`git-guard: on` and `git-guard: quiet` are shown only when git-guard is known to be running.** While it
  is skipped, or the state is unknown, that segment is left out.
- The decision comes from `hooks/lib/hook_switches.py` through a small helper script, so the status line
  gains no switch rules of its own. If the rules file cannot be read the launcher runs every hook, so that
  counts as no note. The helper starts only when `state/switches` holds a name that does not begin with `.`.
- Times are local, 12-hour. A note lasts at most 8 hours and 1 minute, so no date is needed.
- Width is declared with the text, as for the other segments.
- `settings.json` gains `"refreshInterval": 60` under `statusLine`. Without it the bar updates only on
  activity (code.claude.com/docs/en/statusline.md), so an idle chat would not show a flip. One render takes
  154 ms (median of 15, 2026-12-19); 30 open chats would spend about 5 seconds a minute on it.

```gherkin
Scenario: The status line stops claiming git-guard is on
  Given git-guard's own note is valid until 4:10 PM
  When the status line is drawn
  Then it shows "git-guard: off until 4:10 PM" and not "git-guard: on" or "git-guard: quiet"

Scenario: An expired note
  Given the only note has expired
  Then no switch segment is shown and "git-guard: on" is

Scenario: The state cannot be read
  Given a note file exists and the helper exits non-zero
  Then it shows "hook switches: unknown" and no git-guard segment
```

### Contract 4 — the start message

When one or more hooks' own notes count, `verify-hook-wiring.sh` adds one sentence to `systemMessage`:
"Switched off: doc-guard (kept off), git-guard (until 2026-12-19 16:10). Use /hook-dashboard to switch them
back on." IDs are in alphabetical order and times use the script's existing format. It follows the launcher
and all-off sentences when those apply. The lines Claude gets are unchanged.

This replaces one rule in the parent card's Contract 2, "In every other case its output stays plain text":
a single switched-off hook now also makes the output JSON. With nothing switched off it stays plain text.

```gherkin
Scenario: One hook off
  Given doc-guard is kept off and nothing else is
  When a session starts
  Then systemMessage names doc-guard, and additionalContext still has its line

Scenario: Nothing off
  Given no valid note and a working launcher
  Then the output has no systemMessage
```

### Not doing

- Saying what a hook would have refused, or copying any command text.
- Changing which hooks can be switched, for how long, or how a note is judged.
- Sounds, notifications, or a sign that a hook came back on.

### Known limits

- A skip that could not be written leaves no trace.
- The notes and the log are plain files that Claude could edit. This is a reminder, not a boundary.
- The status line reads notes only. If a hook is not routed through the launcher its note does nothing, yet
  the bar would say it is off. The dashboard already checks routing.
- The `settings.json` change means the next pull into `~/.claude` is refused while Mark's own settings are
  uncommitted there. Use the same steps as for PR #132: back up, restore the tracked file, pull, put his
  settings back.

## Tasks

Each task: tests first, seen to fail, then the code, in separate steps.

- [ ] Task 1 — `hooks/run-hook.sh`: the skip record (Contract 1), with cases in `hooks/run-hook.test.sh`
- [ ] Task 2 — `hooks/lib/skip_log.py`, the server's `skips` field and clean-up, the page (Contract 2)
  - `page_browser.test.py` is at 799 lines, so new browser cases go in a new suite.
- [ ] Task 3 — the status line segment, its helper and `refreshInterval` (Contract 3)
- [ ] Task 4 — the start message (Contract 4)
- [ ] Task 5 — docs: an ADR that extends 0057, the catalog and rebuilt guide, `hooks/README.md` with the
  look-up steps, the `rules/gates.md` hook-switch bullet, the README Roadmap
- [ ] Task 6 — verify: every touched suite on both Pythons; a skip with the record adds no more than 10 ms
  (median) to today's skip; `GET /api/hooks` answers within 1 second with 100,000 log lines; in a real session,
  the start message, the status line and one look-up from call ID to command

## Verification
