---
phase: review
model_tier: high
branch: none  # merged in PR #138 (e5294f5d); the branch is deleted
---

# phase-guard lets files through that git ignores

**In one line:** `phase-guard` stops refusing notes and result files in scratch folders, so Mark can switch it back on.

One small pull request, ahead of `docs/features/hook-python-isolation.md`, so that Mark has the hook back sooner. Both change `hooks/phase-guard.sh`, but in different places: step 10 here, step 3 there.

## Why

`phase-guard` refuses code edits while a plan is still being written (`docs/features/phase-guard-hook.md`). In 30 days it refused 149 edits:

| Where the file was | Refusals | Does git ignore it? |
|---|---|---|
| `panes/state/`: briefs and results of helper sessions | 123 | yes, all |
| `jobs/`: Claude Code's own job notes | 11 | yes, all |
| `.superpowers/`: task briefs | 9 | yes, 7; the worktree of the other 2 is gone |
| real project files | 6 | no, 4; the worktree of the other 2 is gone |

So 143 of 149 were notes, briefs and results in scratch folders. Git confirms for 141 that it ignores them; the worktree of the other 2 is gone. Mark switched the hook off on December 30, 2026 until that is fixed. While it is
off, only the written rule keeps Claude from coding during planning.

## Evidence (2026-12-30, main at 6b1f7948)

Scripts: `.claude/prototypes/phase-guard-ignored-files/2026-12-30-plan/` (on this Mac only). Copies and throwaway repositories, nothing live.

- **The new step does what it should** in 15 of 15 cases: ignored folders, endings and a `.gitignore` further down are let through, also with accented letters or a
  line break in the name. Refused as today: source, tests, a file taken back with `!`, a tracked file inside an ignored folder, `.gitignore` itself, a file behind a link,
  names with `:` or `*`.
- **The way of asking matters.** `git check-ignore` with the full path was right in 15 of 15 cases. With a short path, a name such as `:out/x.py` was let through by mistake.
  With `--literal-pathspecs` git turns the question down.
- **Without `-c core.fsmonitor=false`** the question starts the program that the repository's own settings name. With it, nothing starts.
- **Without `GIT_NO_LAZY_FETCH=1`** the question starts one more program in a partial clone with a missing `.gitignore`: the one in `remote.origin.uploadpack`. With it, nothing starts (measured by both judges).
- **Cost:** about 10 ms (16 to 24 on a busy machine), and only when the hook is about to refuse. An edit that is allowed today takes as long as before.

## Ways to do it

| Way | For | Against |
|---|---|---|
| **Ask git whether it ignores the file (Claude's choice; Mark accepts it with "gate confirmed")** | One rule for every project; no list to keep up | An ignored file that is code is let through too |
| Name the three folders in the hook | No extra git call | The next tool with a scratch folder of its own brings the false alarms back |
| Let `.md`, `.txt` and `.json` through anywhere | Simple | 52 of the 143 were scripts; and an agent file such as `agents/x.md` can be the feature itself |

## What gets built

**R1. One question ahead of the refusal.** In step 10 of `hooks/phase-guard.sh`, before anything is printed:

```bash
GIT_NO_LAZY_FETCH=1 git -c core.fsmonitor=false -C "$root" check-ignore -q -- "$root/$rel" 2>/dev/null && exit 0
```

- Exit code 0 means that git ignores the file: the edit goes through, without a message, like the other files that are none of the hook's business.
- Exit code 1 (not ignored) and any error leave the refusal as it is today, word for word.
- A tracked file counts as not ignored, whatever `.gitignore` says. That is how git answers.

**R2. Nothing else changes.** No new `# --- Step N` header, because the suite compares the headers with the list in `phase-guard-hook.md` (group D). No other exit, no other text, no
setting to switch the question off.

**R3. The texts that list what is let through** name the new rule: item 10 of the list in `docs/features/phase-guard-hook.md`, whose first line must keep the word "deny" (check D2 of the suite); the table
"Justifiably silent" in the same file and the comment at group A4 of the suite, which both name every silent exit; the phase gate in `rules/gates.md`; the entry in `hooks/catalog.json` and the guide built from it.

**Tools:** `/bin/bash` 3.2.57, git 2.54.0 (Apple Git-157); Python 3.9.6 and 3.14.6 for `build_guide.test.py`. Nothing is installed.

## How it must behave

```gherkin
Background:
  Given a repository with a plan in the planning phase and no branch that claims it
  And a .gitignore with "/out/", "*.tmp" and "!keep.tmp"

Scenario Outline: files that git ignores
  When Claude writes <file>
  Then phase-guard lets it through and says nothing
  Examples:
    | file             |
    | out/result.md    |
    | out/deep/x.py    |
    | notes.tmp        |
    | out/é.py         |

Scenario Outline: everything else is refused as today
  When Claude writes <file>
  Then phase-guard refuses it with the text it has today
  Examples:
    | file                                                   |
    | src/new.py                                             |
    | keep.tmp                                               |
    | .gitignore                                             |
    | out/tracked.py, which is tracked in spite of the rule  |
    | alias/new.py, where alias is a link to src             |
    | :out/x.py                                              |

Scenario: git cannot answer
  Given "git check-ignore" ends with an error
  When Claude writes out/result.md
  Then phase-guard refuses it with the text it has today

Scenario Outline: asking starts nothing
  Given the repository <with>
  When Claude writes src/new.py
  Then phase-guard refuses it and the program has not run
  Examples:
    | with                                                                                                          |
    | has a setting core.fsmonitor that names a program                                                             |
    | is a partial clone whose .gitignore is missing, with a setting remote.origin.uploadpack that names a program  |

Scenario: an open gate stays open
  Given the branch is claimed by a card in the implementation phase
  When Claude writes src/new.py
  Then phase-guard lets it through without asking git about ignored files
```

## What could slip through

- Code in an ignored file. Such a draft can be copied into place later, or the ignore rule can change; from the moment it is tracked it is refused again.
- **New source under a broad ignore rule.** With a rule such as `plugins/` or `cache/`, a new `src/plugins/feature.py` passes, and `git status` does not show it either (measured). In 54 checkouts on this Mac the ignored files are
  build output, installed packages and scratch scripts, not project source.
- Notes in `hooks/state/` can be written with the edit tools during planning, because that folder is ignored: the hook switches, and also the approvals of the secret guard, the notes of quiet mode and the test receipts. The shell could always do that.
- A file that is itself a link, lies in an ignored folder and points to tracked source; and a tracked file in an ignored folder when its name is typed in other capitals. Both are rare.
- Whoever changes the ignore rules can open the gate. `.gitignore` itself stays refused during planning. `.git/info/exclude` does not: the hook lets that write through today, with a
  note (measured). The hook is a reminder, not a lock.
- Files written by shell commands are not seen, as today.

## Decisions by Mark (2026-12-30)

1. `phase-guard` is off until this is fixed. He switches it back on himself, or names it to Claude.
2. Plan this fix next.

No ADR: it is one more exemption of the kind that the hook has had from the start, and `phase-guard-hook.md` records it.

## Tasks

- [x] 0 — Compliance and observability judges on this card (Opus xhigh); fix findings; commit card and ledger rows
  - PASS round 2, committed as passed in df8a73ad. Gate confirmed 2026-12-31.
- [x] 1 — Tests first: a new group A9 in `hooks/phase-guard.test.sh` with the scenarios above; see it red for the right reason and write that down under *Verification*
  - Done 2026-12-31: red 183/7, see below.
- [x] 2 — Code: R1; the suite green; commit
  - Also updated the two comments in `hooks/phase-guard.sh` that the new exit made wrong.
  - Found, not fixed (outside this card; same on `main`): in a partial clone where a tracked plan card's content was never downloaded, step 8 starts the program in `remote.origin.uploadpack`, and the hook then lets the write through (measured 2026-12-31 in a throwaway clone).
- [x] 3 — Texts: R3; `hooks/dashboard/build_guide.test.py` green
  - Also updated the sentence under the order of operations in `phase-guard-hook.md` that the new exit made wrong.
- [x] 4 — Reviewer (Opus xhigh), observability judge, pull request
  - Done 2026-12-31: pull request #138; results under *Verification*.
- [x] 5 — After the merge and the pull: hand two requests straight to `~/.claude/hooks/phase-guard.sh`, a write into an ignored folder and one into a source file of a throwaway repository. (Not through the launcher: the switch is off, so it
  would let both through.) Then tell Mark that he can switch `phase-guard` back on; after that, one refused edit through Claude Code itself

## Verification

- **Before group A9** (2026-12-31): `bash hooks/phase-guard.test.sh`, 159 passed, 0 failed.
- **Task 1, red:** 183 passed, 7 failed. The 4 ignored files were refused (exit 2), and the 3 rows "the hook asked git" counted 0. Both "the bare question starts the program" controls passed.
- **Task 2, green:** 190 passed, 0 failed. On a scratch copy, leaving out `core.fsmonitor=false` or `GIT_NO_LAZY_FETCH=1`, or asking with the short path, each fails only its own rows.
- **Task 3:** `build_guide.test.py` 78 passed and `catalog.test.py` 282 passed, on Python 3.9.6 and 3.14; `phase-guard.test.sh` 190 passed again.
- **Task 4, review** (Opus xhigh, 2026-12-31): nothing important, three minor findings, all fixed.
  - No row noticed a missing `-C "$root"` or the raw path from the request. Rows A9.6 and A9.7 do now.
  - `pager.check-ignore` could start a program when the hook's output is a terminal. The line now ends in `>/dev/null 2>&1`, not `2>/dev/null` as in R1; row A9.8 was red before that (195 passed, 1 failed).
  - A comment in `hooks/worktree-guard.sh` cited line numbers of `phase-guard.sh` that this change moved. It names Step 10 now.
- **After the review:** `phase-guard.test.sh` 196 passed, `worktree-guard.test.sh` 243 passed and 1 skipped, `build_guide.test.py` 78 passed. On scratch copies, undoing each of the three points in the line fails only its own rows.
- **Observability judge** (Opus xhigh, 2026-12-31, on 06b6b00f): low risk, high confidence, one concern (traceability). From its findings: "What could slip through" now names all of `hooks/state/`, not only the switches.
  The message of e9e73eb8 says 143 refusals were in ignored folders; git confirmed 141. The step 8 gap under task 2 has its own card since 2027-01-01: `docs/features/phase-guard-partial-clone.md`.
- **Task 5** (2027-01-01, pull request #138 merged as e5294f5d and pulled): handed straight to the live hook, a write into an ignored folder passed (exit 0, no text) and one into a source file was refused (exit 2).
  Mark then switched `phase-guard` back on. Through Claude Code itself, in the same throwaway repository, `src/new.py` was refused with the usual text and `out/result.md` was written. Card closed.
