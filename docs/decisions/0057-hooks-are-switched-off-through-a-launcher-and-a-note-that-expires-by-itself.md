# 0057 — Hooks are switched off through a launcher and a note that expires by itself, not by editing `settings.json` or checking inside each hook

- **Status:** Accepted (decisions taken 2026-12-17, recorded 2026-12-18). **Not live:** hooks load from
  `~/.claude`, so nothing described here runs until `feat/hook-dashboard` is merged and pulled there.
- **Context:** `hooks/run-hook.sh` (the launcher), `hooks/switch-rules.conf`, `hooks/lib/hook_switches.py`,
  `hooks/catalog.json`, `docs/hooks-guide.md`, `hooks/dashboard/`, `commands/hook-dashboard.md`, and the
  26 `settings.json` registrations that now start with the launcher. Full design, scenarios and the
  list of what was not done: `docs/features/hook-dashboard.md`. This record keeps the reasoning that
  has to outlive the card.
- **Note on the number:** `0057` was checked free with `git log --all --name-only --pretty=format: --
  'docs/decisions/0056*' 'docs/decisions/0057*'` on 2026-12-18, which printed only a `0056` file.
  Re-check at merge time: another branch may take it first.

## Context

Mark asked on 2026-12-17 for one place that lists every hook in plain English, and a way to switch
any of them off while working fast. The first thing to settle was whether switching hooks off would
actually make work faster. The card recorded two measurements, taken before any design, at repo
commit `eeaa451`:

- **Running time is small.** Started side by side, the 10 Bash guards took a median of 177 ms and the
  4 edit guards 114 ms (9 runs each, Orca left out). Claude Code runs matching hooks in parallel, so
  removing one that is not the slowest saves almost nothing.
- **Refusals are the bigger cost.** The chat logs then on disk held 1,033 refused tool calls, about
  half of them by `git-guard`.

So the speed-up Mark wants comes from not being refused, not from fewer processes. That is why the
dashboard shows refusal counts and no run times. (These two figures are the card's; they were not
re-measured when this record was written.)

A switch has to be changed often, by a person, while a session is running, and it has to be undone
without anyone remembering to. Three places could hold it.

## Decision

1. **Every switchable hook is started through one launcher.** `settings.json` runs
   `$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/<script> [args]` instead of the script. The
   launcher looks for a small note file at `hooks/state/switches/<hook id>`. With no note, it hands
   over to the hook, which behaves exactly as before. With a valid note that says the hook is off, it
   reads and throws away the input, prints nothing and exits 0. Every one of the 23 switchable hooks
   is registered this way, in 26 registrations (some hooks are registered on more than one event).
2. **A note is `until <epoch seconds>` or `keep`, and a timer is capped at 8 hours.** Mark chose the
   8 hours on 2026-12-17: a switched-off hook comes back by itself, with nothing needing to run. A
   note more than 8 hours and 60 seconds ahead does not count.
3. **A rules file decides who may stay off.** `hooks/switch-rules.conf` lists 7 hooks as `timer`
   (`secret-command-guard`, `scan-secrets`, `git-guard`, `merge-guard`, `worktree-guard`,
   `dependency-guard`, `git-quiet-toggle`): they protect secrets or git history, or are what turns
   such a guard's prompt back on, so a `keep` note for them is ignored. 16 are `keep` and may also be
   kept off until switched back on. Mark chose this split. A hook not listed can never be switched off.
4. **One all-off note.** `hooks/state/switches/all` skips every listed hook for at most 8 hours. It
   is always a timer, never `keep`. Mark asked for both individual switches and an all-off switch; how
   all-off works is Claude's pick.
5. **Two hooks are deliberately outside it.** `verify-hook-wiring` is the alarm for a broken launcher,
   so it must not depend on the launcher. `create-worktree` can never be skipped, because Claude Code
   fails worktree creation if that hook prints no path.
6. **Anything doubtful runs the hook.** No rules file, an unlisted hook, a note that is unreadable,
   malformed, expired, too far ahead or not a plain file, or a clock that cannot be read: the hook
   runs. A guard switched off by mistake is recoverable; a guard that cannot run because its own
   switch was misread is not.
7. **The dashboard is a local page that writes the notes.** `/hook-dashboard` starts
   `hooks/dashboard/server.py` (127.0.0.1 only, port 8423, stops after 30 minutes without a request).
   The plain-English text lives only in `hooks/catalog.json`, and `docs/hooks-guide.md` is generated
   from it.

## Who decided what

- **Mark:** a switched-off hook returns after 8 hours, and "keep off" exists only for hooks that do
  not protect secrets or git history (Option 2, 2026-12-17).
- **Mark:** both individual switches and one all-off switch (2026-12-17).
- **Mark:** if the launcher itself breaks, commands go through and the next session start warns him.
  The stricter choice, `"onFailure": "block"` on the protective hooks, was offered and not taken.
- **Mark, 2026-12-17:** accepted that this cannot hold for one kind of break, a syntax error in the
  launcher (see Consequences), after the second rules check raised it twice. A second script in front
  of the launcher, so that even a syntax error lets commands through, was offered and not taken.
- **Mark:** `gate confirmed`, typed twice (before the card existed, and again to accept the fixes from
  the first design review). The card records why its spec was edited after it opened at
  `implementation`.
- **Claude:** everything else, including the shape of the launcher, the note format and the dashboard.

## Alternatives considered

| Approach | For | Against |
|---|---|---|
| **A launcher in front of each hook (chosen)** | One place checks the switch. The hook scripts are untouched, so their own test suites still test the real hook. A timer needs no process running. | Every switchable command in `settings.json` changes once, and the two checkers that read that file had to learn the new shape. |
| A check inside each hook script | No `settings.json` change. | 23 scripts to edit, and a hook that switches itself off would make its own test suite pass or fail for the wrong reason. |
| The dashboard adds and removes `settings.json` entries | No launcher cost. | The file is tracked, so every flip is git drift that `verify-hook-wiring.sh` reports. `/model` rewrites the same file. A timer needs a process alive to undo it. |

Also rejected, and recorded on the card under "Not doing":

- `"onFailure": "block"` on the protective hooks (Mark's choice above).
- An all-off that lasts past 8 hours.
- `disableAllHooks` as the all-off switch: it would mean editing the tracked `settings.json` and
  would also stop the alarm.
- Run-time numbers on the page (the measurement above says they would mislead).
- Connecting the four scripts that are not registered, and changing any guard's behaviour.

## Consequences

- **It fails open, with one exception.** A missing, empty or non-executable launcher lets commands
  through, and a launcher that skips everything does the same. `verify-hook-wiring.sh` now runs the
  launcher once at session start on `hooks/lib/launcher-check.sh` (a script that only exits 47) and
  warns Mark on screen when the answer is wrong, so a broken launcher is reported at the next session
  start, not at the moment it breaks.
- **A syntax error in the launcher blocks everything.** Bash exits 2 on a syntax error, and Claude
  Code reads exit 2 as "block", so every command, edit and prompt is refused, and so are custom
  slash commands; built-in ones such as `/help` still work. Measured 2026-12-18: a two-line script
  containing `if then` run with `/bin/bash` 3.2.57 exited 2. Repair, in Mark's own terminal: `cd ~/.claude && git checkout -- hooks/run-hook.sh`. If
  the committed copy is the broken one, start one session with no hooks,
  `claude --settings '{"disableAllHooks": true}'`, and repair it there. The page and the alarm's
  message give both commands; the guide describes them in words. (The `disableAllHooks` step is the
  card's; it was not run while writing this record.)
- **It is a convenience, not a security boundary.** A note is an ordinary file, so Claude could write
  one without Mark. It reaches further than `git-guard quiet` (ADR 0051): a note covers every session
  and agent on this machine, and it removes refusals, including the environment-dump block that
  otherwise has no way past it. Hence the standing rule, now in `rules/gates.md`: Claude flips a
  switch only when Mark names that hook, and turns all-off on only when Mark asks for all-off in so
  many words. `/hook-dashboard` starts the page and flips nothing.
- **Nothing is live until merged and pulled.** The launcher, the registrations and the page all
  resolve under `~/.claude`.
- **Registration changed for every switchable hook.** A new switchable hook must be added to
  `switch-rules.conf` and `hooks/catalog.json` and registered through the launcher; a test asserts the
  three sets are the same.
- **A hook behind the launcher is checked at both ends.** `verify-hook-wiring.sh` and
  `hooks/lib/registered_hook_modes.py` check both the launcher and the hook it names, so a missing or
  non-executable hook behind the launcher is still reported.
- **`worktree-guard` can show as "on" while blocking nothing**, because it records would-denies only
  while `WORKTREE_GUARD_MODE` is absent or `log`. The page says so for that hook.
- **What the page cannot say.** Refusal counts cover only refused tool calls found in the last 30 days
  of chat logs, name one hook per refusal, and do not include permission prompts.
- **Open item:** Claude Code's docs describe a `hook failed` notice in the terminal. What actually
  appears when the launcher breaks mid-session is recorded by task 8 of the card, not here.
