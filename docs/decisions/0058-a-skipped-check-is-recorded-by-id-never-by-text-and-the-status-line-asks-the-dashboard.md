# 0058 — A skipped check is recorded by ID and never by text, and the status line asks the dashboard's own check at every redraw instead of reading the notes

- **Status:** Accepted (decisions taken 2026-12-19, built 2026-12-20). Extends **ADR 0057**: that record said a
  switched-off hook is skipped silently and is shown on screen only when everything is off or the launcher is
  broken. Neither half holds any more. Every other decision in 0057 stands. **Not live and not merged:** hooks
  load from `~/.claude`, so nothing described here runs until `feat/hook-switch-visibility` is merged and pulled
  there. The real-session checks (start message, status line, one look-up, an idle chat, a cancelled redraw) are
  Task 6 of the card. They passed on 2026-12-20, on copies of the branch; the card's Verification section has the
  results.
- **Context:** `hooks/run-hook.sh` (the skip record), `hooks/lib/skip_log.py` (new), `hooks/dashboard/server.py`
  and `index.html` (the `skips` field, the page, the clean-up), `hooks/dashboard/switch_status.py` (new),
  `hooks/dashboard/hook_state.py` (an optional time limit), `statusline-command.sh` and `settings.json`
  (`refreshInterval`), `hooks/verify-hook-wiring.sh` (the start message), and the new directory
  `hooks/state/skips/`. Full design, scenarios, timings and the list of known limits:
  `docs/features/hook-switch-visibility.md`. This record keeps the reasoning that has to outlive the card.
- **Note on the number:** `0058` was checked free on 2026-12-20 with `git log --all --name-only --pretty=format:
  -- 'docs/decisions/0058*'`, which printed nothing. Re-check at merge time: another branch may take it first.

## Context

The observability judge found two gaps in the dashboard before ADR 0057 merged, and Mark sent both to a new card:

1. **One switched-off hook is easy to forget.** At session start only Claude was told. Mark's screen showed a
   message for all-off or a broken launcher, never for a single hook.
2. **Nothing recorded what went unchecked.** `hooks/state/switches.log` holds flips made on the page, not the
   calls that passed while a hook was off.

While planning, a third problem turned up, and it was worse than the first: **the status line said
`git-guard: on` while git-guard was switched off.** The card records a run on 2026-12-19 in a throwaway `$HOME`
with a valid one-hour note, where `hook_switches.is_skipped` returned true and `statusline-command.sh` printed
`git-guard: on`. The bar knew about quiet mode and not about switches. (That run was not repeated when this
record was written.)

## Decision

1. **Each skipped check is one line in a log.** When `run-hook.sh` skips a hook it appends a line to
   `hooks/state/skips/<N>.log`, where `N` is the epoch seconds divided by 2592000 (30 days), rounded down. Six
   fields, separated by tabs: the time, the hook ID, `own` or `all` (which note counted), the event name, the
   session ID and the tool call ID. An ID that is missing or outside its rule is written as `-`. The event is
   1 to 128 ASCII letters. The session and call IDs are 1 to 128 ASCII letters, digits, `_` or `-`.
2. **Nothing else from the input is ever written.** The command, the file text and the prompt never reach the
   file. A call ID is enough to find the command later, because the chat log already holds it (checked
   2026-12-20: a call ID found the `Bash` call, with its command, in a helper agent's log). A second copy in a
   plain file would only add one more place for a secret to sit.
3. **The record never changes the decision.** Whatever goes wrong with it, the launcher still reads all its
   input, prints nothing and exits 0. If the IDs cannot be read, the line is written with `-` in the last three
   fields. If the log cannot be written (no permission, or `skips` or the log is a link or the wrong kind of
   file), no line is written. The path that runs a hook is unchanged: builtins only, no extra process.
4. **The dashboard reads the record, and the server cleans it.** `GET /api/hooks` and `POST /api/switch-all`
   gain a `skips` field: a count and the last time per hook for the last 30 days, a count of damaged lines, and
   `ready` or `failed`. The page shows "Skipped N times in the last 30 days" under a hook that has any, and
   nothing under a hook that has none, because nothing was recorded before this shipped and a zero would be a
   number the data cannot back. The page says a skip means "not checked", not "would have been refused". When
   the server starts it deletes skip files older than the previous 30-day period. A clean-up problem never
   stops the dashboard, because that is where hooks are switched back on.
5. **The start message names every hook whose own note counts.** `verify-hook-wiring.sh` adds one sentence to
   `systemMessage` ("Switched off: doc-guard (kept off), git-guard (until ...)"). A single switched-off hook now
   makes the output JSON, which replaces one rule in `docs/features/hook-dashboard.md`. With nothing off and a
   working launcher it is still plain text.
6. **The status line asks the dashboard's own check at every redraw.** `statusline-command.sh` runs
   `hooks/dashboard/switch_status.py`, which calls `hook_state.build()` and prints two lines: git-guard's state,
   and the text for the bar. The bar has no switch rules of its own. `settings.json` gains
   `"refreshInterval": 60` so an idle chat shows a flip too.
7. **`git-guard: on` and `git-guard: quiet` are shown only when that check finds git-guard on.** Otherwise the
   bar names what is wrong: `doc-guard: off until 4:10 PM` (or `kept off`, or `3 hooks off, next back ...`), the
   all-off text with "then 1 stays off" when a hook outlasts it, `hook switches: unknown`, `hook launcher:
   blocking all commands`, `all switchable hooks: may not be running` or `git-guard: may not be running`. This
   replaces one rule in `docs/features/statusline-quiet-indicator.md`: "`git-guard: on` otherwise". Neither
   `git-guard: on` nor `git-guard: quiet` is dropped or renamed.
8. **The bar says "may not be running", not "is not running".** The dashboard's check also fails when only
   `hooks/lib/launcher-check.sh` is missing and the launcher still works (the card tried it). The check cannot
   tell that from a broken guard, so the words say what is known.

## Who decided what

- **Mark, 2026-12-19:** show it in the status line and in the start message; record which calls were skipped,
  with an ID that finds the command later, never the command itself.
- **Mark, 2026-10-29** (`docs/features/statusline-quiet-indicator.md`): both `git-guard: on` and
  `git-guard: quiet` are shown, so that quiet being off does not look like a missing segment. Kept.
- **Claude:** everything else. The card lists six picks Mark will notice and may overrule: the three "may not be
  running / blocking all commands" texts, the added time per redraw, the "then 1 stays off" text, and that old
  skip files are deleted only when the dashboard starts.

## Alternatives considered

The full table, with its timings and what each was measured on, is on the card under "Approaches considered".

| Question | Picked | Not picked, and why |
|---|---|---|
| Where Mark sees it | Status line and start message | Start message only: chats already open show nothing. Status line only: no notice when a chat starts. |
| What is recorded | One line per skipped check, with IDs | Run the hook silently and record its verdict: the truest answer, but a hook switched off because it hangs would still run. A bare count: it cannot be looked up. |
| How the launcher reads the IDs | `/usr/bin/jq`, then the `cat` that throws the input away today | Python: 42 to 58 ms more per skip. Bash text matching: 255 ms on a 2 MB input. (Both measured 2026-12-19.) |
| When the bar may say `git-guard: on` | When the dashboard's own check finds it on, asked at every redraw | Reading the notes only: still says on when the launcher cannot start. File tests in the shell: they miss a launcher that starts and fails, and a hook missing from `settings.json`. |

## Consequences

- **A skip that could not be written leaves no trace.** If a link or the wrong kind of file is in the way, the
  dashboard says the record could not be read. If the launcher only lacks permission to write, nothing says so.
- **A reminder, not a boundary.** The notes and the log are plain files that Claude could edit. The launcher
  checks the log path just before it writes, so a file swapped in between is not caught. This is the same
  standing as ADR 0057.
- **`git-guard: on` means the dashboard's own check found nothing wrong.** It does not look at which event
  git-guard is connected to, or inside `git-guard.sh`. Connected only to `PostToolUse` on `Write`, or with a
  syntax error in `git-guard.sh`, it still showed as on (both tried, per the card). Whether git-guard judges
  rightly, only its own tests can show.
- **With `disableAllHooks` true, Claude Code turns the status line off too.** Mark then sees no bar, not a
  warning (per the card, from the Claude Code docs and one run through `--settings`).
- **Each redraw takes longer.** The card measured 105 ms before and 144 ms with a trial helper (medians of 30
  alternating runs, 2026-12-19, load average 2 to 4). The built helper adds 42.0 ms with no note and 41.4 ms with
  one (Task 6, medians of 30 pairs, 2026-12-20, load average 6).
- **A hung launcher is stopped by the helper after 1 second.** If Claude Code killed the helper outright with no
  warning, the launcher it started would stay behind (the card tried it on the trial helper, 3 of 3). Claude Code 2.1.353 sends
  SIGTERM about 1.5 seconds first. Its docs do not promise that, so a later version could bring the problem back.
  In the real-chat check (Task 6), 13 cancelled redraws left nothing running.
- **The start message reads notes only.** If a hook is not routed through the launcher, its note does nothing,
  yet the message would say it is off. The dashboard and the status line check the routing.
- **Old skip files stay until the dashboard starts.** A line is deleted at the first start after it is 30 to 60
  days old. One hook kept off on every Bash command writes about 8 MB in 30 days (the card's figure: about 104
  bytes a line, 75,442 such commands counted in 30 days). Claude Code deletes chat logs after 30 days by default
  (per the card), and without the chat the ID finds nothing.
- **The `settings.json` change is refused by the next pull into `~/.claude`** while Mark's own settings are
  uncommitted there. Use the steps for PR #132 (back up, restore the tracked file, pull, put his settings back),
  then check that `refreshInterval` is in the live file.
- **`statusline-command.sh` stays over the 800-line limit.** It gained only the call and the reading of the
  answer. Splitting it is not part of this change.
- **Nothing is live until merged and pulled**, as in ADR 0057.
