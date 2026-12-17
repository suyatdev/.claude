---
phase: implementation
model_tier: low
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
- Refusals are the bigger cost: 1,033 tool calls refused by a hook in chat logs modified in the last
  60 days, about half by `git-guard`. So the dashboard shows refusal counts, not run times.

### Who decided what

- **Mark:** a switched-off hook comes back by itself after 8 hours. "Keep off" exists only for hooks
  that do not protect secrets or git history. (Option 2, 2026-12-17.)
- **Mark:** `gate confirmed` was typed before this card existed, in reply to "skip the questions and
  I'll write the plan using my picks". Everything below not listed above is Claude's pick.

### Approaches considered

| Approach | For | Against |
|---|---|---|
| **A launcher in front of each hook (picked)** | One place to check the switch. The hook scripts are untouched, so their own suites still test the real hook. A timer needs nothing running. | Every switchable command in `settings.json` changes once; two checkers must learn the new shape. |
| A check inside each hook script | No `settings.json` change | 24 scripts to edit; a hook switched off would make its own test suite pass or fail for the wrong reason. |
| The dashboard adds and removes `settings.json` entries | No launcher cost | The file is tracked, so every flip is git drift that `verify-hook-wiring.sh` reports; `/model` rewrites the same file; a timer needs a process alive to undo it. |

```mermaid
flowchart LR
  CC[Claude Code event] --> L[run-hook.sh]
  L -->|no switch file, or not valid| H[the real hook]
  L -->|switched off and still in time| S[exit 0, hook skipped]
  UI[Dashboard page] -->|POST /api/switch| SV[server.py on 127.0.0.1:8423]
  SV --> F[(hooks/state/switches/ID)]
  F --> L
```

### Parts

1. `hooks/run-hook.sh` — the launcher.
2. `hooks/switch-rules.conf` — which hooks may be switched, and how.
3. `hooks/catalog.json` — the plain-English text, one entry per hook. The only place it is written.
4. `docs/hooks-guide.md` — the guide, generated from the catalog by `hooks/dashboard/build_guide.py`.
5. `hooks/dashboard/server.py`, `hooks/dashboard/block_counts.py`, `hooks/dashboard/index.html`.
6. `commands/hook-dashboard.md` — `/hook-dashboard` opens it.

Toolchain: `/bin/bash` 3.2.57 and Python 3.9.6, both already on this machine; standard library only,
no packages, no build step, no CDN, no web fonts.

### Contract 1 — the switch

**Hook ID** is the script's file name without `.sh` (`handoff/live-handoff.sh` → `live-handoff`).
IDs are unique; a test asserts it.

**Switch file:** `<hooks dir>/state/switches/<ID>`, one line, either `until <epoch seconds>` or
`keep`. `hooks/state/` is already gitignored. No file means on.

**Rules file:** `hooks/switch-rules.conf`, lines of `<ID> <rule>`, `#` comments.

- `timer` — may be off for at most 8 hours; a `keep` file is ignored.
- `keep` — may be off on the timer or kept off.
- Not listed — can never be switched off.

`timer`: `secret-command-guard`, `scan-secrets`, `git-guard`, `merge-guard`, `worktree-guard`,
`dependency-guard` (a bad package is a way to steal secrets, so it is grouped with them).
`keep`: `doc-guard`, `judge-guard`, `feature-sync-guard`, `test-marker-guard`, `hook-exec-pr-guard`,
`pane-dispatch-guard`, `phase-guard`, `verify-hook-wiring`, `memsearch-nudge`, `slim-session-start`,
`pre-compact`, `proactive-handoff`, `pre-compact-handoff`, `live-handoff`, `git-quiet-toggle`,
`handoff-keep-guard`, `post-edit-hook`, `context-handoff-watch`.

**Launcher:** `run-hook.sh <absolute path to hook> [args…]`, stored `100755`.

- Resolves the switches folder and the rules file beside itself, never from the environment.
- No switch file → `exec` the hook with its arguments; stdin, stdout, stderr and exit code are the
  hook's own. This path starts no extra process.
- Off → read and discard stdin, print nothing, exit 0.
- **Anything doubtful runs the hook:** rules file missing, ID not listed, unreadable or malformed
  switch file, expiry in the past, expiry more than 8 hours and 60 seconds ahead, non-digits, a
  number over 11 digits.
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

Scenario: A protected hook cannot be kept off
  Given "git-guard" is a timer hook and its switch file says "keep"
  Then the launcher runs the hook

Scenario Outline: A doubtful switch runs the hook
  Given the switch file for a "keep" hook contains <content>
  Then the launcher runs the hook
  Examples: empty | "off" | "until" | "until soon" | "until 99999999999999999999" | "until" 9 hours ahead
```

### Contract 2 — registration

In `settings.json`, every command whose ID is in `switch-rules.conf` becomes
`$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/<script> [args]`, in the same event, matcher and
order. The second path stays written in full, so tests and messages that look for
`hooks/<script>.sh` still match. Unchanged: `create-worktree.sh` (Claude Code fails worktree creation
if this hook prints no path, so it can never be skipped) and the Orca command (owned by the Orca app).

`verify-hook-wiring.sh` and `hooks/lib/registered_hook_modes.py` must each check **both** paths of a
launcher command. Without that, a missing or non-executable hook behind the launcher goes unreported,
which is the exact failure they were written for.

```gherkin
Scenario: A hook behind the launcher goes missing
  Given settings.json registers "run-hook.sh <path>" and <path> does not exist
  When a session starts
  Then verify-hook-wiring names <path>

Scenario: A hook behind the launcher is stored non-executable
  Given the same registration and <path> stored as 100644
  When registered_hook_modes.py runs
  Then it fails and names <path>
```

`verify-hook-wiring.sh` also prints one line per hook currently switched off, with when it returns, so
a hook kept off is mentioned at every session start. It uses the launcher's own validity rules.

### Contract 3 — the catalog

`hooks/catalog.json` is `{"categories": [...], "hooks": [...]}`. A category is `{id, title, blurb}`.
A hook entry has exactly these fields:

| Field | Meaning |
|---|---|
| `id`, `script` | ID, and path under `hooks/` (or a description for the outside ones) |
| `name` | Short plain name, e.g. "Main-branch guard" |
| `category` | One of the category IDs |
| `kind` | `switchable`, `always-on`, `outside` (Orca, superpowers, the git-level hook) or `not-connected` |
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

`build_guide.py` writes the guide; `build_guide.py --check` exits 1 if the file on disk differs.

### Contract 4 — the server

`python3 hooks/dashboard/server.py [--port N] [--no-open]`. Port 8423 (registered in `PORTS.md`).
Stops after 30 minutes with no request. Folder paths come from its own location.

| Request | Answer |
|---|---|
| `GET /` | The page, with the session token in a `<meta>` tag |
| `GET /api/hooks` | `{now, categories, hooks, counts, unlisted}` |
| `POST /api/switch` `{"id","action"}` | `action` is `on`, `off` (8 h) or `keep`; replies with the hook's new state |
| anything else | 404, or 405 for a wrong method |

Each hook is its catalog entry plus `state` (`on`, `off`, `kept-off`, `not-connected`, `outside`),
`off_until` (epoch or null), `can_switch`, `can_keep_off`, `cannot_switch_reason`. `can_switch` is true
only when the live `settings.json` really routes that hook through the launcher **everywhere** it is
registered; otherwise the switch would do nothing and the page must say so. `unlisted` names any
registered script with no catalog entry.

`counts` is `{status: "counting"|"ready"|"failed", days: 60, files, by_id, unattributed}`: refused tool
calls in `~/.claude/projects/**/*.jsonl`, dated by the log entry, each call counted once. It runs in
the background. Only numbers leave the scanner, never log text. The page says what the number is, and
shows nothing instead of 0 until it is ready. Permission prompts are not in it, and the page says so.

Safety: binds `127.0.0.1` only; `Host` must be `127.0.0.1:<port>`; `POST` also needs a matching
`Origin`, `Content-Type: application/json` and the token in `X-Hooks-Token` (compared with
`hmac.compare_digest`); body at most 1 KiB; `id` must be a switchable catalog ID, never used as a path
before that check; switch files written to a temp file then renamed; `Cache-Control: no-store`, a CSP
allowing only itself, `X-Frame-Options: DENY`. Every flip is appended to `hooks/state/switches.log`
(time, ID, action). If `settings.json` or the catalog cannot be read, `/api/hooks` returns 500 with a
plain message.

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

Scenario: A made-up id
  When the id is "../../settings" or "create-worktree"
  Then the answer is 400 or 409 and no file is written
```

### Contract 5 — the page

One self-contained `index.html`, readable on a phone-width window, light and dark, keyboard usable,
respecting reduced motion. Catalog and API text goes in with `textContent`, never `innerHTML`.

- Top: how many hooks are on, off, and not connected; a "Turn everything back on" button when any is off.
- Search, plus filters by category and "only hooks that block".
- Each hook: name, summary, effect, refusal count, switch. Opening it shows the details, a worked
  example as a short exchange, what you lose while it is off, and the one-time way past it.
- Off hooks show when they return ("Back on at 6:40 PM"). `keep` hooks get a "Keep off" choice.
- A hook that cannot be switched shows why instead of a switch.
- If a flip fails, the switch goes back and the page says why. If the server has stopped, it says how
  to start it again.

### Not doing

A master off switch; run-time numbers on the page; editing hook text in the page; connecting the three
scripts that are not registered; changing any guard's behaviour, including `git-guard`'s "cannot be
read" refusal.

### Known limits

A switch file is an ordinary file, so Claude could write one without Mark. This is a convenience, not a
security boundary, the same as `git-guard quiet` (ADR 0051). Claude must not flip a switch unless Mark
asks for that hook by name.

Hooks load from `~/.claude`, so nothing here is live until the branch is merged and pulled there.

## Tasks

- [ ] Task 1 — launcher, rules file and their suite
- [ ] Task 2 — both checkers follow the launcher; `verify-hook-wiring.sh` names switched-off hooks
- [ ] Task 3 — route the switchable hooks through the launcher in `settings.json`
- [ ] Task 4 — catalog, guide generator, `docs/hooks-guide.md`
- [ ] Task 5 — refusal counter and server, with suites
- [ ] Task 6 — the page and `/hook-dashboard`
- [ ] Task 7 — ADR 0057, `rules/gates.md` bullet, `hooks/README.md` correction
- [ ] Task 8 — full check in a real browser, every hook suite, launcher cost measured

## Verification
