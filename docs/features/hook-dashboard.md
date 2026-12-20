---
phase: review
model_tier: high
branch: feat/hook-dashboard
---

# Hook guide, dashboard and on/off switches

## Spec

### Why

Mark wants one place that lists every hook in plain English, with an example of each, and a way to
switch any of them off while working fast. Asked 2026-12-17: "Create a detailed markdown for me and
a UI interface/dashboard, that list out all of the hooks … I want to be able to toggle on/off any of
the hooks to speed up my development process."

Measured the same day, before any design (repo at `eeaa451`):

- Running time is small. Started side by side, the 10 Bash guards take a median 177 ms and the 4
  edit guards 114 ms (9 runs each, Orca left out). Claude Code runs matching hooks in parallel
  (code.claude.com/docs/en/hooks.md), so removing one that is not the slowest saves almost nothing.
- Refusals are the bigger cost: 1,033 refused tool calls in the chat logs then on disk, about half by
  `git-guard`. So the dashboard shows refusal counts, not run times.

### Who decided what

- **Mark:** a switched-off hook comes back by itself after 8 hours. "Keep off" exists only for hooks
  that do not protect secrets or git history. (Option 2, 2026-12-17.)
- **Mark:** `gate confirmed` was typed before this card existed, in reply to "skip the questions and
  I'll write the plan using my picks". It was typed again the same day to accept the fixes from the
  first design review, which is why the spec was edited after the card opened at `implementation`.
- **Mark:** if the launcher itself breaks, commands go through and the next session start warns. The
  stricter choice, `"onFailure": "block"` on the protective hooks, was offered and not taken.
- **Mark:** both individual switches and one all-off switch (2026-12-17). How the all-off switch works
  (a note beside the others, 8 hours at most, the alarm and `create-worktree` unaffected) is Claude's pick.
- **Mark, 2026-12-17, after the second rules check raised it twice running:** accepted that the choice
  above cannot hold for one kind of break. A missing, empty or non-executable launcher lets commands
  through; a syntax error in it blocks them, because bash itself exits 2. The repair steps below cover it.
  The alternative, a second script in front of the launcher so a syntax error also lets commands through,
  was offered and not taken.
- Everything else below is Claude's pick.

### Approaches considered

| Approach | For | Against |
|---|---|---|
| **A launcher in front of each hook (picked)** | One place to check the switch. The hook scripts are untouched, so their own suites still test the real hook. A timer needs nothing running. | Every switchable command in `settings.json` changes once; two checkers must learn the new shape. |
| A check inside each hook script | No `settings.json` change | 23 scripts to edit; a hook switched off would make its own test suite pass or fail for the wrong reason. |
| The dashboard adds and removes `settings.json` entries | No launcher cost | The file is tracked, so every flip is git drift that `verify-hook-wiring.sh` reports; `/model` rewrites the same file; a timer needs a process alive to undo it. |

```mermaid
flowchart LR
  CC[Claude Code event] --> L[run-hook.sh]
  L -->|no switch file, or not valid| H[the real hook]
  L -->|switched off and still in time| S[exit 0, hook skipped]
  CC --> V[verify-hook-wiring.sh, no launcher]
  V -->|warns if broken| L
  UI[Dashboard page] -->|POST /api/switch| SV[server.py on 127.0.0.1:8423]
  SV --> F[(hooks/state/switches/ID)]
  F --> L
```

### Parts

1. `hooks/run-hook.sh` — the launcher.
2. `hooks/switch-rules.conf` — which hooks may be switched, and how. `hooks/lib/hook_switches.py` reads
   switches for the Python side; `hooks/lib/switch-cases.tsv` is the shared test table.
3. `hooks/catalog.json` — the plain-English text, one entry per hook. The only place it is written.
4. `docs/hooks-guide.md` — the guide, generated from the catalog by `hooks/dashboard/build_guide.py`.
5. `hooks/dashboard/server.py`, `hooks/dashboard/block_counts.py`, `hooks/dashboard/index.html`.
6. `commands/hook-dashboard.md` — `/hook-dashboard` starts the copy in `~/.claude` and opens it.

Toolchain: `/bin/bash` 3.2.57 and `/usr/bin/python3` 3.9.6, both already on this machine. New scripts
name them by full path because Homebrew's 3.14.6 is also installed. The existing `verify-hook-wiring.sh`
keeps its plain `python3`, which is why `hook_switches.py` must work on both versions. Standard library only: no packages, no build
step, no CDN, no web fonts.

### Contract 1 — the switch

**Hook ID** is the script's file name without `.sh` (`handoff/live-handoff.sh` → `live-handoff`).
IDs are unique; a test asserts it.

**Switch file:** `<hooks dir>/state/switches/<ID>`, one line, either `until <epoch seconds>` or
`keep`. `hooks/state/` is already gitignored. No file means on. The `switches` folder is created `0700`;
switch files, their temp files and `switches.log` are created `0600`, whatever the umask, matching
`git-quiet-toggle.sh` and `vetting_record.py`.

**All-off note:** `<hooks dir>/state/switches/all`, holding only `until <epoch seconds>` (never `keep`), at
most 8 hours and 60 seconds ahead like any timer. While it is valid, every hook listed in the rules file
is skipped. Hooks not in the rules file are untouched by it. A test asserts no hook has the ID `all`.

**Rules file:** `hooks/switch-rules.conf`, lines of `<ID> <rule>`, `#` comments.

- `timer` — may be off for at most 8 hours; a `keep` file is ignored.
- `keep` — may be off on the timer or kept off.
- Not listed — can never be switched off.

`timer` (7): `secret-command-guard`, `scan-secrets`, `git-guard`, `merge-guard`, `worktree-guard`,
`dependency-guard` (a bad package is a way to steal secrets), `git-quiet-toggle` (it is what turns the
`git-guard` prompt back on).
`keep` (16): `doc-guard`, `judge-guard`, `feature-sync-guard`, `test-marker-guard`,
`hook-exec-pr-guard`, `pane-dispatch-guard`, `phase-guard`, `memsearch-nudge`, `slim-session-start`,
`pre-compact`, `proactive-handoff`, `pre-compact-handoff`, `live-handoff`, `handoff-keep-guard`,
`post-edit-hook`, `context-handoff-watch`.

`verify-hook-wiring` is deliberately not listed: it is the alarm for a broken launcher, so it must not
run through the launcher or be switchable.

**Launcher:** `run-hook.sh <absolute path to hook> [args…]`, stored `100755`.

- Resolves the switches folder and the rules file beside itself, never from the environment.
- No switch file → `exec` the hook with its arguments; stdin, stdout, stderr and exit code are the
  hook's own. This path starts no extra process.
- Off, meaning the hook is listed and either its own note or the `all` note is valid → read and discard
  stdin, print nothing, exit 0. Each note is judged on its own: a doubtful note simply does not count, so
  a broken own note plus a valid `all` note is off, and a valid own note plus a broken `all` note is off.
  (Since `docs/features/hook-switch-visibility.md`, Contract 1: it also appends one line to the skip record first.)
- **Anything doubtful runs the hook:** rules file missing, ID not listed, switch not a regular file,
  unreadable or malformed, expiry in the past, expiry more than 8 hours and 60 seconds ahead,
  non-digits, a number over 11 digits, or a current time that is empty or not digits. Measured on bash
  3.2.57: comparing against an empty time errors and falls through, so the skip is reached only by an
  explicit success and running the hook is the script's last line. No `set -e`.
- No argument → one line on stderr, exit 1 (Claude Code treats 1 as a non-blocking error).

```gherkin
Scenario: A hook with no switch behaves exactly as before
  Given no switch file for "git-guard"
  When the launcher runs git-guard.sh with a payload it refuses
  Then the exit code is 2 and the hook's own message is on stderr

Scenario: A switched-off hook is skipped, then comes back by itself
  Given the switch file for "git-guard" says "until" a time 1 hour ahead
  Then the launcher exits 0 and prints nothing
  When that time has passed
  Then the launcher runs the hook again, with nothing having edited the file

Scenario: The all-off switch skips every switchable hook and nothing else
  Given the "all" note says "until" a time 1 hour ahead and no hook has its own note
  Then the launcher skips git-guard and doc-guard
  And the launcher still runs launcher-check.sh, which is not in the rules file, and gets 47
  When that time has passed
  Then git-guard and doc-guard run again

Scenario: An all-off note cannot keep hooks off
  Given the "all" note says "keep"
  Then the launcher runs every hook

Scenario: A protected hook cannot be kept off
  Given "git-guard" is a timer hook and its switch file says "keep"
  Then the launcher runs the hook

Scenario Outline: A doubtful switch runs the hook
  Given the switch file for a "keep" hook contains <content>
  Then the launcher runs the hook
  Examples: empty | "off" | "until" | "until soon" | "until 99999999999999999999" | "until" 9 hours ahead

Scenario: The clock cannot be read
  Given a valid "until" switch and a `date` that prints nothing
  Then the launcher runs the hook
```

A valid switch file is exactly `keep`, or `until ` and 1 to 11 ASCII digits, with at most one trailing
newline. Anything else is doubtful, including a second line, a Windows line ending, extra spaces and
non-Latin digits.

`switch-cases.tsv` lists rule, own-note content, `all`-note content and expected answer, with a row for
each of those and for every pairing of a missing, valid and doubtful own note with a missing, valid and
doubtful `all` note. The
launcher's suite and the `hook_switches.py` suite both run every row, and both also test what a table
cannot hold: no rules file, a switch that is a folder or a link, an unreadable switch, and a bad clock.
The server and `verify-hook-wiring.sh` use `hook_switches.py` and have no rules of their own.

**Recovery.** A syntax error in the launcher makes bash exit 2, which Claude Code reads as "block", so
every command, edit and prompt is refused, and so are custom slash commands; built-in ones such as `/help`
still work (Task 8 measured both). Mark fixes it in his own terminal:
`cd ~/.claude && git checkout -- hooks/run-hook.sh`. If the broken version is the committed one, he starts
`claude --settings '{"disableAllHooks": true}'`, which runs one session with no hooks, and has it repaired
there. The guide and the page carry both steps, and so does the alarm's message.

### Contract 2 — registration

In `settings.json`, every command whose ID is in `switch-rules.conf` becomes
`$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/<script> [args]`, in the same event, matcher and
order: 26 registrations, 23 hooks. Removing the launcher prefix must give back the old file exactly.
The second path stays written in full, so tests and messages that look for `hooks/<script>.sh` still
match. Unchanged: `verify-hook-wiring.sh`; `create-worktree.sh` (Claude Code fails worktree creation if
this hook prints no path, so it can never be skipped); and the Orca command (owned by the Orca app).

`verify-hook-wiring.sh` and `hooks/lib/registered_hook_modes.py` must each check **both** paths of a
launcher command, and report a launcher command that names no hook. Without that, a missing or
non-executable hook behind the launcher goes unreported, which is the exact failure they were written
for. The drift report in `verify-hook-wiring.sh` must name the hook behind the launcher, not
`run-hook.sh`.

```gherkin
Scenario: A hook behind the launcher goes missing
  Given settings.json registers "run-hook.sh <path>" and <path> does not exist
  When a session starts
  Then verify-hook-wiring names <path>

Scenario: The launcher is missing or not executable
  Given settings.json routes hooks through run-hook.sh and it cannot run
  When a session starts
  Then verify-hook-wiring says so, because it does not depend on the launcher

Scenario Outline: The launcher is present but does not work
  Given run-hook.sh <fault>
  When a session starts
  Then Mark sees a message on his screen saying the switchable hooks are not protecting him
  Examples: has a syntax error | is empty | skips every hook | is missing | is not executable | hangs

Scenario: A routed guard is dropped from the live settings
  Given HEAD registers git-guard.sh through the launcher and the live file does not
  When a session starts
  Then the drift line names git-guard.sh

Scenario: A hook behind the launcher is stored non-executable
  Given the same registration and <path> stored as 100644
  When registered_hook_modes.py runs
  Then it fails and names <path>
```

**Testing the launcher.** Checking that the file exists is not enough: a launcher with a syntax error, or
one that skips everything, passes that test (measured by the second design review). So at session start
`verify-hook-wiring.sh` runs the launcher on `hooks/lib/launcher-check.sh`, a tracked `100755` script that
only exits 47, with a 2-second limit. Any other result means the launcher is broken, and so does a failure
to start it at all (an empty launcher fails that way when started from Python). The message names the
file that failed, the launcher or `launcher-check.sh`, and the hook-mode suite also checks that
`launcher-check.sh` is stored `100755`. `launcher-check` is
not in the rules file, so no switch can skip it.

**Who sees it.** Plain `SessionStart` output reaches Claude but not the screen; the `systemMessage` field
is shown to the user (code.claude.com/docs/en/hooks.md). So when the launcher is broken, and only then,
the script prints one JSON object: `{"systemMessage": "…", "hookSpecificOutput": {"hookEventName":
"SessionStart", "additionalContext": "<the usual finding lines>"}}`. The docs say `hookSpecificOutput`
requires `hookEventName` (code.claude.com/docs/en/hooks.md), and output that fails the check is dropped. The probe's exit code picks the message: 2 means the switchable hooks are blocking
every command (repair from Terminal); 0, 126, 127 or a timeout means they are not running (Claude can
repair it). The same JSON form is used when the all-off note is valid, so Mark sees on screen that the
switchable hooks are off and until when. In every other case its output stays plain text as today.
*Changed by `docs/features/hook-switch-visibility.md` (ADR 0058), Contract 4: a single switched-off hook now also makes the output JSON, with a "Switched off: ..." sentence in `systemMessage`. With nothing switched off and a working launcher it still stays plain text.*

`verify-hook-wiring.sh` also prints one line per hook currently switched off, going through the IDs in
the rules file (never by listing the folder, which can hold temp files), with when it returns, and one
line when the all-off switch is on, so a hook kept off is mentioned at every session start. If `hook_switches.py` cannot be loaded it prints one
line saying the switches could not be read, and still does its other checks. That script runs under plain
`python3`, so `hook_switches.py` must work on both 3.9.6 and 3.14.

### Contract 3 — the catalog

`hooks/catalog.json` is `{"categories": [...], "hooks": [...]}`. A category is `{id, title, blurb}`.
A hook entry has exactly these fields:

| Field | Meaning |
|---|---|
| `id`, `script` | ID, and path under `hooks/` (or a description for the outside ones) |
| `name` | Short plain name, e.g. "Main-branch guard" |
| `category` | One of the category IDs |
| `kind` | `switchable` (23); `always-on` (`create-worktree`, `verify-hook-wiring`); `outside` (Orca, superpowers, the git-level hook); `not-connected` (`checkpoint-before-modify`, `require-project-standards`, `scan-invisible-unicode`, `session-start`) |
| `kind_reason` | Why it has no switch. Empty for `switchable` |
| `events` | Claude Code event names; must match `settings.json`. Empty for `outside` and `not-connected` |
| `when` | When it runs, in plain words |
| `summary` | One sentence |
| `details` | List of short paragraphs: what it does, what it lets through, what it misses |
| `effect` | `blocks`, `asks`, `reminds` or `works-quietly` |
| `examples` | 1–3 of `{"title", "you_or_claude", "hook", "result"}` |
| `if_off` | What you lose while it is off |
| `bypass` | One-time way past it, or empty |

Text rules: plain English a non-programmer follows; first use of a technical term is explained; no
invented numbers; every `examples[].hook` message is what the real script does, checked by running it
or against a case in its own test suite, never from memory.

`build_guide.py` writes the guide; `build_guide.py --check` exits 1 if the file on disk differs. A test
asserts that the rules file, the catalog's `switchable` entries and the hooks `settings.json` routes
through the launcher are the same set.

### Contract 4 — the server

`/usr/bin/python3 hooks/dashboard/server.py [--port N] [--no-open]`. Port 8423; its row was added to the primary
checkout's `PORTS.md` on 2026-12-17 and is uncommitted there, like its neighbours. Stops after 30
minutes with no request. Folder paths come from its own location; when that is not `~/.claude/hooks`
the API says `live: false` and the page shows a "test copy, switches here change nothing" banner.

Port already in use: every reply carries `X-Hook-Dashboard: live` or `test`. If the listener sends the
same value as the copy being started, open that page and exit 0; otherwise exit 1 saying what holds the
port and naming `--port`. It never picks another port by itself.

| Request | Answer |
|---|---|
| `GET /` | The page, with the session token in a `<meta>` tag |
| `GET /api/hooks` | `{now, live, all_off_until, categories, hooks, counts, unlisted}`; `all_off_until` is epoch seconds or null |
| `POST /api/switch-all` `{"action"}` | `off` writes the all-off note for 8 hours. `on` deletes it and every hook's own note. 200 with the same body as `GET /api/hooks` |
| `POST /api/switch` `{"id","action"}` | While the all-off note is valid: 409 `all_off_active`, writes nothing. Otherwise 200 `{"hook": {…}}`, the same object `GET /api/hooks` gives for that hook, re-read after the write. `action` is `on` (deletes the switch file), `off` (8 h) or `keep` |

Every error is `{"error": "<code>", "message": "<plain sentence the page can show>"}` and writes nothing,
except a `write_failed` part-way through "everything back on": the notes already deleted stay deleted,
which leaves those hooks on, the safe direction. The checks run in this order:

| Status | `error` | When |
|---|---|---|
| 403 | `forbidden` | Wrong `Host` (any request); wrong or missing `Origin` or token (`POST`) |
| 404 / 405 | `not_found` / `method_not_allowed` | Unknown path / known path, wrong method |
| 415 | `bad_content_type` | `Content-Type` is not `application/json` |
| 413 | `too_large` | Body over 1 KiB, or no valid `Content-Length` |
| 500 | `read_failed` | `settings.json`, the catalog or the rules file cannot be read |
| 400 | `bad_request` | Not a JSON object with exactly the fields that route takes, as strings; unknown `action`; `id` not in the catalog |
| 409 | `not_switchable` | `kind` is not `switchable` (for example `create-worktree`), or `off`/`keep` while `can_switch` is false. `on` always works for a `switchable` hook |
| 409 | `keep_not_allowed` | `keep` on a `timer` hook |
| 409 | `all_off_active` | `POST /api/switch` while the all-off note is valid |
| 500 | `write_failed` | The switch file cannot be written; the old state stays |

A failed write to `switches.log` does not undo a flip: the reply is still 200, with `"log_failed": true`.

Each hook is its catalog entry plus `state` (`on`, `off`, `kept-off`, `not-working`, `not-connected`,
`outside`), `state_reason`, `logging_only`, `off_until` (epoch seconds or null), `can_switch`,
`can_keep_off`, `cannot_switch_reason`. `now` is epoch seconds too. When several states apply, the first
of these wins: `outside`, `not-connected`, `not-working`, `kept-off`, `off`, `on`. A hook whose own note
is a valid `keep` is `kept-off` whether or not all-off is on. Otherwise a hook skipped by a valid note is
`off`, with `off_until` the later expiry among its valid notes and `state_reason` naming the note or notes
that apply.

- `not-connected`: the live `settings.json` registers it nowhere. That is normal for the four catalog
  entries of that kind. For a `switchable` or `always-on` hook it is a fault, and `state_reason` says it
  should be connected and is not.

- `not-working`: registered but cannot run, because its script is missing or not executable, the launcher
  fails the check above, or `disableAllHooks` is true. It wins over `off` and `kept-off`.
- `logging_only`: true for `worktree-guard` while `WORKTREE_GUARD_MODE` is absent or `log`. It records
  what it would block and blocks nothing.
- `can_switch`: true only when the live `settings.json` registers that hook at least once and routes it
  through the launcher **everywhere** it is registered; otherwise the switch would do nothing and the page
  must say so.
- `unlisted` names any registered script with no catalog entry.

`counts` is `{status: "counting"|"ready"|"failed", days: 30, total, by_id, undated, unattributed}`:
refused tool calls in `~/.claude/projects/**/*.jsonl` dated within the last 30 days, each call counted
once. The window is 30 days because Claude Code deletes older logs by default; a few older ones survive
and are left out. Refusals with no date are reported as `undated` and are in no other number. Claude Code
often names the hook only by position (`[command hook 8]`), so a refusal is matched to a hook by its
message: a script path other than `run-hook.sh` inside the bracketed label that Claude Code puts first,
else a leading `<ID>:` after that label, else a pattern for that hook.
`scan-secrets` needs its own, since its message starts with a file name. Patterns are tested against the
text the scripts print. Refusals that match nothing are reported as `unattributed`, never guessed.

Counting runs once per server start, in the background. While `status` is `counting` the page asks again
every 5 seconds, for at most 2 minutes, then offers a "Check again" button; that is the only repeated
request. Only numbers leave the scanner, never log text. The page says "in the last 30 days"
and shows nothing instead of 0 until it is ready. It also says that permission
prompts are not counted and that only one hook is named per refusal.

Safety: binds `127.0.0.1` only; `Host` must be `127.0.0.1:<port>`; `POST` also needs
`Origin: http://127.0.0.1:<port>` and the token in `X-Hooks-Token` (compared with
`hmac.compare_digest`); `id` is never used as a path before it is found in the catalog; switch files are
written to a temp file then renamed; `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`. Every flip is appended to `hooks/state/switches.log` (time, ID, action).

The page's script and style are inline, so each `GET /` makes a fresh nonce, puts it on the one
`<script>` and the one `<style>`, and sends `Content-Security-Policy: default-src 'none'; script-src
'nonce-…'; style-src 'nonce-…'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none';
frame-ancestors 'none'`. No `unsafe-inline`, so the page uses no `style=` attributes or `on…=` handlers.

```gherkin
Scenario: Switching a hook off from the page
  When POST /api/switch {"id":"doc-guard","action":"off"} arrives with a valid token
  Then the switch file says "until" now + 28800 and the reply's state is "off"

Scenario: Keeping a protected hook off is refused
  When the action is "keep" and the id is "git-guard"
  Then the answer is 409 and no file is written

Scenario: Another website tries to flip a switch
  When the Origin, Host or token is wrong
  Then the answer is 403 and no file is written

Scenario: A made-up or unswitchable id
  When the id is "../../settings" the answer is 400, and for "create-worktree" it is 409
  Then no file is written

Scenario: A hook that only takes notes is not shown as protecting
  Given WORKTREE_GUARD_MODE is "log"
  Then worktree-guard has logging_only true and the page says it blocks nothing

Scenario: A guard that has dropped out of the live settings is not shown as on
  Given the live settings.json does not register git-guard.sh at all
  Then its state is "not-connected", can_switch is false and state_reason says it should be connected

Scenario: A hook whose script cannot run is not shown as on
  Given doc-guard.sh is registered but not executable
  Then its state is "not-working" and state_reason says why
```

### Contract 5 — the page

One self-contained `index.html`, readable on a phone-width window, light and dark, keyboard usable,
respecting reduced motion. Catalog and API text goes in with `textContent`, never `innerHTML`.

- Top: how many hooks are on, off, not working and not connected; a "Turn all off for 8 hours" button; a
  "Turn everything back on" button when any is off; a line saying a switch affects every Claude session
  on this Mac. While all-off is on, a banner says until when, and every single switch is greyed out with
  "Turn everything back on first", because turning one hook on would not beat the all-off note.
- Search, plus filters by category and "only hooks that block".
- Each hook: name, summary, effect, refusal count, switch. Opening it shows the details, a worked
  example as a short exchange, what you lose while it is off, and the one-time way past it.
- Off hooks show when they return ("Back on at 6:40 PM"). `keep` hooks get a "Keep off" choice.
- A hook that cannot be switched shows why instead of a switch.
- A hook that is not working shows why, and no switch, even when it could otherwise be switched: a flip
  would write a note, but "not working" outranks "off", so the switch would spring back with no message
  (added 2026-12-19 after Task 8, Mark's decision).
- Refresh: it re-reads the state when the window regains focus, after every flip, and when the nearest
  timer runs out. No polling beyond the 2-minute count check above, so the 30-minute stop still works.
- If a flip fails, the switch goes back and the page says why. If the server has stopped, it says how
  to start it again.

### Not doing

`"onFailure": "block"` (Mark's choice above); an all-off that lasts past 8 hours; using
`disableAllHooks` for the all-off switch (it would mean editing the tracked `settings.json` and would also
stop the alarm); run-time numbers on the page; editing
hook text in the page; connecting the four scripts that are not registered; changing any guard's
behaviour, including `git-guard`'s "cannot be lexed" refusal.

### Known limits

A switch file is an ordinary file, so Claude could write one without Mark. This is a convenience, not a
security boundary. It reaches further than `git-guard quiet` (ADR 0051): a switch covers every session
and agent on this machine and removes refusals, including the environment-dump block that otherwise has
no way past it. Claude must not flip a switch unless Mark asks for that hook by name, and must not turn
all-off on unless Mark asks for all-off in so many words.

If the launcher breaks in the middle of a session, routed hooks do not run. The warning above comes at the
next session start; Claude Code's docs also describe a `hook failed` notice in the terminal, and Task 8
records what actually appears.

If the launcher hangs, the warning is held back for about 10 minutes: Claude Code shows no start-up
message, the alarm included, until the hung hook reaches its 600-second limit, and the first prompt waits
about as long (measured in Task 8). A hang is unlikely, since the launcher only reads a few small files (and,
when it skips a hook, the input Claude Code sends it) and runs `date`. Preventing it would mean a time limit on every routed registration, which Contract 2 rules
out; Mark chose on 2026-12-19 to record it here instead.

Hooks load from `~/.claude`, so nothing here is live until the branch is merged and pulled there.

## Tasks

- [x] Task 1 — launcher with the all-off note, rules file, `hook_switches.py`, shared case table, suites
- [x] Task 2 — both checkers and the drift report follow the launcher; `verify-hook-wiring.sh` names switched-off hooks
- [x] Task 3 — route the 23 switchable hooks through the launcher in `settings.json`
- [x] Task 4 — catalog, guide generator, `docs/hooks-guide.md`
- [x] Task 5 — refusal counter and server, with suites
  - `hook_state.py` added beside `server.py` (pure state, no HTTP). An unexpected exception answers 500 `internal_error`, a code the table does not list. `server.py` is 523 lines: the test kit copies four named files, so splitting it needs a kit edit.
- [x] Task 6 — the page and `/hook-dashboard`
  - Tests run the page in headless Chrome (`page_browser.test.py`, over `--remote-debugging-pipe`) and skip by name when Chrome is absent. Beyond the spec they also require 4.5:1 text contrast, a distinct name for every switch, and an error message that survives the refresh after a failed flip. A hook with no switch shows its state reason and the server's "This hook has no switch. …" sentence, which repeat each other; left as is for task 8 to judge on screen. Judged and fixed after Task 8: a hook run by another app, or a script nothing registers, now gets just "This hook has no switch.", since its state reason already says why.
- [x] Task 7 — ADR 0057, `rules/gates.md` bullet, `hooks/README.md` correction
  - README fixes, each checked against `settings.json`: `scan-secrets.sh` is registered, so three hooks are not installed, not four; the list of registered hooks was missing six hooks (`worktree-guard`, `secret-command-guard`, `hook-exec-pr-guard`, `scan-secrets`, `git-quiet-toggle`, `create-worktree`) and the `Stop` event; no `rtk` entry is in `settings.json`. Still open and not touched here: no `<name>.test.sh` exists beside the three hooks that are still not installed, so "exist and pass their suites" (README line 3, and the "Dormant hooks" bullet in `rules/gates.md`) may be wrong; README lines 81 and 367 still mention an `rtk` hook.
- [x] Task 8 — real browser check, every hook suite, launcher cost measured, launcher broken six ways on purpose, what actually appears on screen recorded
  - Run 2026-12-19 against HEAD `b93aa42`, every check on a `git archive` copy with a fake `HOME`, so nothing under `~/.claude` changed (file hashes before and after match). Results and open issues are under Verification.
  - Mark's decisions on the open issues (2026-12-19): fix the marker-inventory failure in the three dashboard suites; fix all four page rough edges; correct the empty-launcher alarm's stated reason and the Recovery paragraph (done above); record the hang as a known limit (done above) rather than add time limits.

## Verification

Measured 2026-12-19 at `b93aa42`: bash 3.2.57, Python 3.9.6 and 3.14.6, Claude Code 2.1.353, Chrome 159.0.8154.110.

- **Launcher cost — measured.** 1,200 interleaved rounds × 2 seeds, every run's exit code checked, load average 3–5 (not an idle machine, so trust the differences more than the absolute times). Median extra time from routing: 2.29 ms on a script that only exits (95% CI 2.24–2.34), 2.19 ms on `git-guard` (1.90–2.47), about 3.6% of its 60 ms. A switched-off guard takes about 8.4 ms in total, 44 ms less than a refused one. An expired note that nobody cleared costs about 3 ms on every call.
- **Every hook suite — 53 of 56 pass on both Pythons**, the same three fail in both passes:
  - `hooks/lib/write-test-marker.test.py` — **new on this branch**: its "wired" check wants the literal `hooks/lib/write-test-marker.py` in each suite file, and `block_counts.test.py`, `hook_state.test.py` and `server.test.py` make that call from their test kits instead. Its two `panes/` failures also fail on `main`.
  - `hooks/install-layer2.test.sh` (2 failed) and `hooks/reference-transaction.test.sh` (55 failed) — not touched by this branch, and they fail the same way on a copy of `main` (`git init` aborted by the reference-transaction hook).
  - `page_browser.test.py` ran in real headless Chrome in both passes: 39 passed.
- **Real browser — steps pass; four rough edges.** Timer, keep, all-off, turning back on, refused write, 409 behind the page's back, stopped server, and a not-working launcher all show and write what the contracts say. A 390 px window could not be made in the real browser (the headless suite covers it). Open:
  - The reason shows twice for a hook run by another app and for a script that is not installed: `hook_state.py:210` adds "This hook has no switch." in front of the reason the page already shows. That is the question left from Task 6.
  - A hook marked "not working" still shows a checked, usable switch.
  - After a keyboard flip, focus drops to the page body.
  - The "could not be written" message sits at the top of the page, off screen when scrolled down.
  - All four fixed after Task 8 (Mark's decision): each reason shows once; a not-working hook shows no switch and says it is hidden until the problem is fixed; focus returns to the control used, or to that hook's switch; the message lives in the sticky toolbar. Each has a test that the test worker ran red against a `d3eaba7` snapshot on both Pythons, and that passes now (`hook_state.test.py`, `page_browser.test.py`, new `page_browser_controls.test.py`).
- **Launcher broken six ways — the alarm reaches the screen every time.** Real `claude` sessions in a private tmux, with a canary message and three control runs to prove the capture works. The screen shows "SessionStart:startup says: …", naming whether the switchable hooks are blocking or not running, with `cd ~/.claude && git checkout -- hooks/run-hook.sh` in full. Only `systemMessage` appears; `additionalContext` never does. What else appears:
  - Syntax error: Claude Code's own "SessionStart:startup hook failed" notice; the test prompt and the one custom slash command tried were both refused ("UserPromptSubmit operation blocked by hook"); built-in `/help` still worked. Starting with `--settings '{"disableAllHooks": true}'` gives a working session.
  - Missing or not executable: Claude Code adds its own "hook failed" notice; prompts are answered.
  - Empty, or skipping everything: no notice from Claude Code; prompts are answered.
  - **Hangs: no warning at all for about 10 minutes.** Claude Code holds back every start-up message, the alarm included, until the hung hook reaches its 600 s limit; the first prompt was answered about 631 s after start.
  - The empty-file alarm says "could not start", but Claude Code ran the empty file and got exit 0; "not running" is right, the stated reason is not. Fixed after Task 8: the reason now reads "could not be started in a test run", for an empty, missing or non-executable launcher alike.
  - The Recovery paragraph's "slash commands included" held for the one custom command tried, not for built-in `/help`. Corrected in the Recovery paragraph.
- **After the fixes (staged tree on top of `d3eaba7`):** every dashboard suite, both `verify-hook-wiring` suites and `write-test-marker.test.py` were run on 3.9.6 and 3.14.6. All pass except `write-test-marker.test.py`'s two `panes/` "wired" checks, which also fail on `main`. No stray Chrome or server processes were left behind.
- **Observability judge at `80f0104` (2026-12-19): risk medium, confidence high, no dimension failed.** It re-ran the suites on both Pythons, Chrome ones included, and matched the counts above. Its concerns, with Mark's decisions:
  - Pulling the merge into `~/.claude` can lose 7 deny rules that exist only in the live `settings.json`; `git checkout -- settings.json` would delete them. They go to git in their own PR, merged before this one.
  - Four places still said "slash commands included" (launcher comment, page, hooks README, ADR 0057). Fixed in `eac0c82` on PR #132.
  - A single switched-off hook is told to Claude only, not shown on Mark's screen; nothing records what got through while a hook was off. Both go to a follow-up card. (That card is `docs/features/hook-switch-visibility.md`, ADR 0058: both are now built, not yet merged.)
  - The "pass their suites" sentence about the three uninstalled hooks (`hooks/README.md`, `rules/gates.md`) is false and predates this branch. It gets a separate fix.
