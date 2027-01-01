---
phase: planning
model_tier: high
branch: none
---

# phase-guard in a partial clone starts a program and lets the edit through

**In one line:** in a clone where git downloads files only when they are needed, `phase-guard` can start a program named in that repository's settings, and then does not refuse the edit.

Only the problem is written down here. The plan is not: no solution is chosen, no scenarios are written and no judge has read it. Found while building `docs/features/phase-guard-ignored-files.md` (task 2 there).

## The problem

Step 8 of `hooks/phase-guard.sh` reads the plan cards on every local branch with `git cat-file --batch`. In a partial clone, a card that was never downloaded makes git fetch it first. To do that it starts the program in `remote.origin.uploadpack`.
If that fails, the hook takes it for a failed git query: it prints a warning and lets the edit through.

## Evidence (2027-01-01, live hook at e5294f5d, git 2.54.0)

A throwaway clone made with `--filter=blob:none`. A plan card is at `planning` on `main`; the same card on a second local branch is not downloaded. The edit is a new source file on `main`.

| Clone | Card on the second branch | Answer today | With `GIT_NO_LAZY_FETCH=1` |
|---|---|---|---|
| `uploadpack` names a program that fails | `planning` | program runs, edit **let through** with a warning | program does not run, edit refused |
| `uploadpack` names a program that fails | `implementation` | program runs, edit let through with a warning | program does not run, edit **refused** |
| ordinary | `planning` | refused, which is right | not measured |
| ordinary | `implementation` | let through, which is right | not measured |

Script: `.claude/prototypes/phase-guard-partial-clone/step8.sh` (on this Mac only).

## Why it is not a one-word fix

Step 10 already asks its question with `GIT_NO_LAZY_FETCH=1`. Doing the same in step 8 stops the program and the unwanted pass. But git then reports the card as `missing`, and the hook reads that as "not there". A plan that has moved on to `implementation` on a branch that is not downloaded would no longer count, so the hook would refuse an edit that it should allow.

## To decide when this is planned

1. What the hook should do with a card that it cannot read without a download: refuse, or let the edit through with a warning as it does for other failed queries.
2. Whether that is worth doing at all. It needs a partial clone, a card that was not downloaded, and, for the program, a changed setting in that clone. How many clones on this Mac are partial has not been checked.

## Tasks

- [ ] 0 — Plan it: the decisions above, scenarios, both judges
