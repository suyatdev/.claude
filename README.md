# .Claude

```
  ┌─────────────────────────────────────────┐
  │                                         │
  │   > follow my rules                     │
  │                                         │
  │   Claude: Understood. Also, you have    │
  │   3 unsanitized prompts, a hardcoded    │
  │   secret, and forgot to branch first.   │
  │                                         │
  │   ████████████████████░░  92% pedantic  │
  └─────────────────────────────────────────┘
         the AI that reads the docs
              so you don't have to

                      YOU:  just write me a quick script, no tests needed
              ___
          ___|   |___
         |           |       CLAUDE.md detected
         |   ◉   ◉   |   ──────────────────────────────
         |     ▽     |   📋 loading 47 rules...
         |___________|   🔒 scanning for hardcoded secrets
        /             \  🌿 checking if you branched first
       /  ┌─────────┐  \ 🧪 requiring tests anyway
      /   │  rules  │   \
     /    └─────────┘    \  "quick script" submitted
    ────────────────────────  "quick script" returned
                              with architecture diagram
```

> My personal Claude Code configuration — rules, conventions, and memory — version-controlled so every machine starts smart.

---

## What's in here

| File / Folder | Purpose |
|---|---|
| `CLAUDE.md` | Root entry point. Imports all rule files. |
| `rules/` | Focused rule files loaded by Claude on every task. |
| `settings.json` | Hooks, enabled plugins, and TUI preferences. Tracked on purpose — it is the only thing that registers the scripts in `hooks/`, so an untracked copy leaves a clone with the guards installed and switched off. Carries `model`/`effortLevel` too, which churn after a deliberate `/model`. |
| `statusline-command.sh` | Status line renderer — oh-my-zsh `robbyrussell` prompt plus model and token count, and a warning segment while any hook is switched off (it asks `hooks/dashboard/switch_status.py`). Tests: `statusline-command.test.sh` and `statusline-command.switches.test.sh`; falsification harness: `statusline-command.falsify.py`. |
| `docs/features/`, `docs/decisions/` | Active session memory: feature cards (phase frontmatter, spec, checklist) and ADRs. |
| `CODING_MEMORY.md`, `coding-memory/` | Retired and frozen — local-only history, still greppable on disk and in git history, no longer tracked or pushed. The two judge verdict ledgers under `coding-memory/` are the exception and stay tracked. |
| `SETUP.md` | New machine checklist: plugins, verification steps. |

## Rules at a glance

- **`core-conduct.md`** — permanent invariants: session defaults, code style, zero-trust rules, parallel-agent safety, context discipline
- **`gates.md`** — judgment-based checkpoints (model-switch gates, default-branch safety, project setup) as short stubs pointing at the skill with the full procedure

## 🗺️ Roadmap

- [x] Terminal-pane orchestration for dispatching subagents (judges, plan implementers) into real headless sessions (#23–#27)
- [x] Two dev-time judges gating PRs: compliance (spec vs. rules) and observability (evaluation + observability rubrics) (#13, #16)
- [x] Local memory RAG index (`memsearch`) over session digests and docs (#14)
- [x] Scheduled index refreshes with honest staleness reporting — a launchd agent plus an eight-state session line that separates "a run happened" from "the content is current" (#42, #45)
- [x] Status line with model and token-usage segments (#18, #20)
- [x] Documentation-enforcement backstop — hooks that block undocumented business-logic changes (#10)
- [x] Phase-frontmatter permission system: a feature file's `phase` survives a session clear and gates what work is allowed on restore
- [x] Treko (formerly the feature-state tracker): surveys which cards, branches, and PRs are in flight and proposes a merge order, backed by a versioned state store and a localhost control server; the skill now launches the server and opens the browser itself instead of printing instructions (#51)
- [x] Per-session pane-split policy with three-lane agent routing (#28)
- [x] `phase-guard.sh` hook computationally enforcing the phase-frontmatter gate (ADR 0010's deferral overridden by ADR 0011 at the user's gate; #30)
- [x] Fixed a blind spot where a global option ahead of the subcommand (`git -C .`, `gh -R o/r pr merge`) hid the command entirely from `git-guard`/`doc-guard`/`merge-guard`; now it either passes through, asks for confirmation, or is refused with an honest reason, never silently allowed (ADR 0029; #54)
- [x] Verification-marker gate: blocks a `git commit` on a file whose paired test has never actually passed against that exact version, using a hash receipt each test suite leaves behind when it goes green — a computational form of "reproduce before fixing, verify before claiming" (ADR 0027)
- [x] Reconcile the remaining files still describing the retired `coding-memory/branches/<branch>.md` workflow (ADR 0031; #59) — the surface was enumerated rather than patched instance-by-instance, and this line is now the only live mention left
- [x] Judge verdicts ranked as their own retrieval tier, and `memsearch` chunk weights resolved from config at query time instead of frozen into each row — retuning a weight is a config edit plus an `index --reclassify` pass, not a full re-embed (ADR 0030; #60)
- [x] Treko's analysis store moved out of every repository into `$XDG_STATE_HOME/treko` — surveying a repo no longer dirties one (a single `reanalyze` used to leave a 6,170-line diff on a tracked file); `TREKO_STORE_DIR` overrides the location, and the existing snapshots are copied across once (ADR 0034; #68)
- [x] `--model` passthrough for pane dispatch: a single worker can run on a model other than the
      session default without giving up the pane for a separate visible session; omitting the flag
      is unchanged (#71)
- [x] Model-aware session-context thresholds: the checkpoint nudge and the status-line bar scale to the running model (100k Sonnet, 130k Opus/Fable, 75k otherwise) instead of a fixed 75k. The anchors are context-rot budgets, not window fractions — they deliberately do not grow with a 1M window — and are still capped by the model's real context window so the warning can never sit past the wall (ADR 0035; #67)
- [x] Hook-wiring health check: a session-start guard that says so when a registered guard cannot actually run, or when the live `settings.json` has drifted from the reviewed one — measured, a missing hook script fails silently and open, so silence had been indistinguishable from approval (#66)
- [x] Non-text contrast is guarded in both themes, on a named 23-token allowlist: the dots, border sides, shadows and SVG shapes that no check had ever looked at — 334 marks in dark and 347 in light — now fail the suite if a palette edit dulls them. Six tokens are held above 3:1, three known-too-faint ones are pinned at exactly their current ratio so a silent *repair* is as visible as a silent regression, and fourteen are exempt with a written reason each. Implementing WCAG 1.4.11 literally was measured and rejected: it fails 78% of the page, including 1px hairlines designed to be nearly invisible. A green run means those 23 tokens have not regressed — it does not mean the board is accessible, and every test docstring says so (ADR 0037; #80)
- [x] Treko's board is themeable: 27 hardcoded colours became a named token layer — 8 tokens at the tokenize commit, 52 distinct custom properties in the shipped file once the accent and neutral ramps landed — which is what makes the rest possible — a light theme, a Configuration drawer behind the gear (Appearance and Layout), and a sidebar you can drag from 190 to 440px and that remembers where you left it. The tokenize pass ships as a provable no-op in its own commit and the repaint in a second, so the colour change has a rollback point; before this branch nothing tested the page's appearance at all (ADR 0036; #79)
- [x] Worktree-location guard: the "work in a worktree, never the primary checkout" rule enforced in two layers that fail in opposite directions — `worktree-guard.sh` reads command text and refuses before git runs (fails open), and the `reference-transaction` git hook watches the ref update itself and fails closed on any `HEAD` write in a primary checkout. `create-worktree.sh` redirects new worktrees to `~/.worktrees/<repo>/<name>` rather than denying them. Ships in `log` mode — it records what it would have blocked and blocks nothing; arming it is a separate deliberate commit, as is layer 2's `core.hooksPath` install. Deliberately covers precision, not coverage: the Bash write surface is undecidable and layer 2 backstops `HEAD` moves only, so six working-tree commands remain layer 1's sole responsibility (ADR 0038; #83)
- [x] Secret-command guard: a `PreToolUse`/`Bash` hook that refuses a command naming a known secret-bearing dotfile (`~/.terminal_aliases`, `~/.zshrc`, `.env`, `credentials.json`, …) or dumping a full environment, written after a single session printed real secrets into its own transcript twice. There is **no permitted read shape** — the first version allowed a `grep -o` call on the theory that `-o` echoes only the match, and the observability judge falsified it: the caller picks the pattern, so `grep -o 'export .*'` reproduced the original leak through the one door left open, with 23 green tests none the wiser. The carve-out was removed whole rather than narrowed, `.env.example`/`.template`/`.sample` are exempt so ordinary work is not caught, and `SECRET_EXEMPT=<reason>` is the logged hatch the first version argued it did not need. Fails **open** — the inverse of its sibling `scan-secrets.sh`, armed in the same change after its "passes its tests" claim turned out to describe a suite that did not exist. Seven bypass shapes are measured, disclosed and pinned by `ALLOW` assertions — including that "any mention" really means "the path is a whole trailing component of a lexed argument" (`bash -c "cat ~/.zshrc"` blocks; adding `| head` allows, and so does `cat foo.zshrc`), and that a read inside a script file — the first leak's own form — is not covered at all (ADR 0039; #85)
- [x] Secret-gate approval: `SECRET_EXEMPT=` no longer clears a secret-command block on its own. The guard prints an approval id, and the flag is honoured only alongside a recorded grant keyed to the session **and** to a fingerprint of that one command, deleted on first use — one approval, one run, one command. The observability judge then falsified the first working version: the fingerprint deliberately excluded the `SECRET_EXEMPT` *value* ("you approve a command, not a wording"), but bash executes that value, so a backtick command substitution in the reason rode in on a grant issued for the plain read — reproduced end to end, same id, grant consumed. Hashing the value in cannot work (the id is issued before a reason exists), so the value is constrained instead, by an **allowlist** rather than a denylist of dangerous characters: a reason must now be one plain word. That narrows real behaviour — two previously passing assertions using quoted multi-word reasons were inverted rather than the rule widened to fit them. Still **not a security boundary**: the approval record is written from inside the session by the agent the gate constrains, so it is forgeable, and the load-bearing control remains the human typing `secret-gate override`. The guard's Known-gaps table stands at **nine** measured `ALLOW` shapes, each pinned by an assertion; two were found during this work and disclosed rather than fixed — an input redirection (`cat < ~/.zshrc` lexes to `['cat']`) and an unquoted `#`, which truncates the lexer six hooks share and is queued as its own card (ADR 0039; #85 for the guard itself)

- [x] Handoff-trim safety: the three handoff hooks used to order the model to shorten `.claude/session-state.md` with no copy kept — one session lost ~1,200 lines silently. Now every trim is preceded by a per-session snapshot, cut text is filed into a gitignored local archive that `memsearch` indexes (never deleted, never leaves the machine), a hook that cannot take the snapshot degrades its directive to append-only and says so, `[KEEP]` headings mark sections a `Stop` hook checks survived (block, re-inject, two strikes, then fail open loudly), session start reports whether that guard is alive, and an over-cap file is truncated and said rather than blanked. The observability judge falsified the first fix twice — a "snapshot was kept" message whose snapshot the next prompt overwrote, and split test runners that stayed green with a part file deleted — and both falsifiers now live in the suites (ADR 0045, ADR 0046; #105)
- [x] Dependency-vetting guard: a `PreToolUse` hook that stops any package install or dependency-file edit it can see until the version is pinned exactly and `vet-dependency` has checked it (registry, OSV advisories via a pinned and SHA-256-verified `osv-scanner` 2.6.0, lookalike names, provenance) and the report has been shown, then asks the human; updates, upgrades and installs fed through `xargs` are asked about with a warning instead of silently allowed. A speed bump, not a boundary — the record is agent-written, the human's yes is the control, and what it cannot see is listed in the card's Known gaps (ADR 0048; #109)
- [x] Hook-exec-bit PR guard: a hook script git stores without its run bit (`100644`) cannot start, so it silently does nothing — this reached `main` twice through a PR. `gh pr create` is now refused, in `~/.claude` and its worktrees only, while the branch's HEAD stores any registered hook as anything but `100755`, listing each bad file and its fix; `HOOK_EXEC_EXEMPT=<reason>` is the logged bypass. The check is one shared module, so the hand-run suite and the guard cannot disagree (ADR 0049; #114)
- [x] `git-guard quiet`: a per-session switch, typed as a whole message, that silences git-guard's `git -C <dir>` "are you sure?" prompt for an allowlist only — read-only lookups, `git add`, and a commit or `push <remote> HEAD` into an absolute/`~` folder on a branch other than `main`/`master` with nothing in progress. Everything else still asks, quiet never adds or removes a block, and `git-guard on` (or a new session) brings the prompt back. The decision runs as a child process whose only allow is an explicit one, so any crash or 3-second git timeout falls back to the prompt. The observability judge measured `push -o HEAD` slipping through as an allowed push while git ran a bare push that moved remote `main`; a remote may no longer start with `-`. Not a security boundary: the flag is a plain file Claude could forge (ADR 0051; #119)
- [x] Treko degraded mode: the board used to refuse to start when it had no cmux control channel to the terminal. It now starts in a reduced mode instead and says why: the board shows and Re-analyze works, Clear and Handoff become "copy this text" chips, and the server itself refuses those two commands with a `503`, so a hidden button is not the only lock. Genuine startup errors (a busy port, a bad index, a corrupt store) still abort (ADR 0055; #126)
- [x] Hook dashboard: a plain-English guide to every hook, generated from one catalog (`docs/hooks-guide.md`), and `/hook-dashboard`, which opens a local page listing every hook with its refusal count over the last 30 days and an on/off switch. 23 hooks now start through one launcher, `hooks/run-hook.sh`, that skips a hook while a note file says it is off; a switched-off hook comes back by itself after 8 hours. 16 may also be kept off; the 7 that protect secrets, git history and installs may not. One all-off switch, 8 hours at most, and a session-start alarm if the launcher itself is broken. Not a security boundary: a note is a plain file (ADR 0057; #132)
- [x] Switched-off hooks are shown on screen and what they skipped is recorded: the status line names the hook that is off and until when (or says how many are off, when there are several), and no longer says `git-guard: on` while git-guard is switched off — it asks the dashboard's own check at every redraw, and says `may not be running` when that check fails for another reason; the session-start message names each hook switched off; and the launcher appends one line per skipped check (time, hook, session and call ID) to `hooks/state/skips/`, never the command text, so the dashboard can show "Skipped 14 times in the last 30 days" and a command can be looked up later by its call ID in the chat log. Not a security boundary: the notes and the log are plain files, and a skip that could not be written leaves no trace (ADR 0058; #134)
- [x] Secret-command guard, second step: it now asks what a command would *open*, not only which names it spells. Input redirections, variables set on the same line, code handed to a shell or Python, wildcards, `cd`, git paths and folder searches are checked against one list of names (`.env`, `<name>.env`, `.secret`, `.secrets`, as files or folders), and the same list drives the `Read` rules in `settings.json`, held together by a test. Still a speed bump, not a lock: after two attack reviews the check stops growing by rule, and the ways past it that were found are listed on the card, most of them pinned by a test row (ADR 0060; #136)
- [x] git-guard looks at the folder a command points at: `cd <folder> && git commit` and `git -C <folder> commit` are refused when that folder is on `main`, and so is a forced push spelled with a `+`. In return a line made only of look-ups, a plain `git fetch` and simple readers no longer asks. Everything the one narrow pattern does not know still asks. Two attack reviews found no passing line that changes a project file, or a branch in another way than `git fetch` does; the ways to print a password stored in a project's address, and the ways round the refusals, are listed on the card (ADR 0061; #137)

## New machine?

See [SETUP.md](SETUP.md) for the full install checklist.
