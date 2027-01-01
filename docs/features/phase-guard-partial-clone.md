---
phase: planning
model_tier: high
branch: none
---

# phase-guard in a partial clone lets the edit through when a download fails

**In one line:** in a clone where git downloads files only when they are needed, `phase-guard` may have to download a plan card before it can read it; if that fails, for example offline, it does not refuse the edit.

Only the problem is written down here. The plan is not: no solution is chosen, no scenarios are written and no judge has read a plan for it. Found while building `docs/features/phase-guard-ignored-files.md` (task 2 there).

## The problem

Step 8 of `hooks/phase-guard.sh` reads the plan cards on every local branch with `git cat-file --batch`. In a partial clone, a card that was never downloaded makes git fetch it first.

- **If the fetch fails, the edit goes through.** The hook takes it for a failed git query: it prints a warning, once per session, and lets this edit and the following ones pass. An unreachable server is enough; nobody has to change a setting.
- **The fetch can start a program named in the repository's settings.** With a folder or `file://` address that is the one in `remote.origin.uploadpack`.

## Evidence (2027-01-01, live hook at e5294f5d, git 2.54.0)

Throwaway clones made with `--filter=blob:none`. A plan card is at `planning` on `main`; the same card on a second local branch is not downloaded. The edit is a new source file on `main`.

| Clone | Card on the second branch | Today | With `GIT_NO_LAZY_FETCH=1` |
|---|---|---|---|
| server reachable | `planning` | refused, right | refused, right |
| server reachable | `implementation` | let through, right | **refused, wrong** |
| server unreachable (`https`) | `planning` | **let through, wrong** | refused, right |
| server unreachable (`https`) | `implementation` | let through with the same warning | **refused, wrong** |
| `uploadpack` names a program that fails (`file://`) | `planning` | **program runs, let through, wrong** | program does not run, refused, right |
| `uploadpack` names a program that fails (`file://`) | `implementation` | **program runs**, let through with the same warning | program does not run, **refused, wrong** |

With the server unreachable, a second edit in the same session went through without any text.

Script: `.claude/prototypes/phase-guard-partial-clone/step8.sh` (on this Mac only).

## Why it is not a one-word fix

Step 10 already asks its question with `GIT_NO_LAZY_FETCH=1`. Doing the same in step 8 stops the program and the unwanted pass. But git then reports the card as `missing`, and the hook reads that as "not there". A plan that has moved on to `implementation` on a branch that is not downloaded no longer counts, so the hook refuses an edit that it should allow, even in a clone where everything works today.

## To decide when this is planned

1. What the hook should do with a card that it cannot read without a download: refuse, or let the edit through with a warning as it does for other failed queries.
2. Whether that is worth doing at all. It needs a partial clone, a card that was not downloaded, and a download that fails. For the program, it also needs a changed setting in that clone. How many clones on this Mac are partial has not been checked.

## Tasks

- [ ] 0 — Plan it: the decisions above, scenarios, both judges
