# 0061 — git-guard lets one narrow pattern of look-ups pass in any folder, and judges a commit in the folder it names

- **Status:** Accepted (decided by Mark on 2026-12-21, 2026-12-22, 2026-12-23, 2026-12-26 and 2026-12-27; built on
  2026-12-26 and 2026-12-27). Amends **ADR 0051**. **Not live and not merged:** hooks load from `~/.claude`, so nothing
  described here runs until `feature/git-folder-lookups` is merged and pulled there.
- **Context:** `hooks/lib/git_folder_check.py` (new) and its call in `hooks/git-guard.sh`. The rules, the pattern letter
  for letter, the measurements and the list of what still gets through:
  `docs/features/git-guard-folder-checks-and-secret-reads.md` ("the card"), Part A. This record keeps the reasoning that
  has to outlive the card.
- **Note on the number:** `0059` is taken on another branch. `0061` was checked free on 2026-12-27 over every local and
  remote ref. Re-check at merge time.

## Context

git-guard asks about every `git -C <folder>` line, because it does not look at the folder. In the 72 hours that were
measured this stopped sessions 135 times. ADR 0051 gave Mark a switch for that, `git-guard quiet`, which he types per
session.

The same blindness cuts the other way. `cd <repo on main> && git commit` passed without a question, because the guard
judged the session's own folder. So did `git push origin +HEAD`, a forced push that is spelled without `--force`.

## Decision

1. **One pattern; everything else asks.** A line passes without the `-C` question only when the whole line fits one
   narrow pattern and each step is a listed look-up, a plain `fetch` or a listed reader. Quiet mode is not needed for
   it. Anything the pattern does not know keeps the answer it had.
2. **A commit is judged in the folder it names.** For a line that opens with one written-out `cd`, and for
   `git -C <folder> commit`, git-guard runs again in that folder, with its own rules and exemptions. There is no second
   set of rules.
3. **Forced pushes are refused in three spellings:** `--force`, `-f`, and a ref that starts with `+`, with or without
   `-C`, also beside `--force-with-lease`. Joined or shortened options (`git push -uf`, `--forc`) are not seen; the card
   lists them.
4. **This amends ADR 0051 in one point.** There, quiet off meant that every `-C` line asks. Now some pass with quiet off,
   and some that asked are refused, with quiet on or off. The rest of 0051 stands: quiet turns asks into allows and
   never adds or clears a refusal.
5. **The check runs as a child process and never allows by accident.** A crash, a strange answer or 10 seconds
   without one leaves a `-C` line with its question, and on another commit or push it asks and says that the check is broken.
6. **Python runs apart from the judged folder** (`-I`). A project file named `types.py` or `json.py` used to be loaded in
   place of Python's own: the guard then let everything through, and it ran that file.

## Why one pattern, and why commits still ask

- **A list of bad shapes does not end.** A pattern that says what may stand on the line turns an unknown trick into a
  question. ADR 0051 made the same choice for quiet mode. The larger plan, which also let commits, merges and pushes on
  other branches pass, is parked since 2026-12-21; Mark chose this small version on 2026-12-22.
- **Text cannot show everything.** A folder in a variable, a script file or a shell alias hides what will run. The ways
  that are open today stay open, are listed on the card, and are pinned by test rows.
- **A look-up that passes wrongly costs little, a commit costs more.** So the pattern holds only what reads, prints or
  fetches.

## The stop rule, and the exception Mark made

The card says: if a second reviewer still finds a way through, the look-ups do not ship. The second reviewer found two
ways to make git print a token stored in a remote's address, and none that changes a branch, a project file, a setting
or a remote. Mark was told that the rule applied and made an exception on 2026-12-27: one way (`@{push}`) is closed, the
other (a `fetch` that the server turns down) is listed as a gap, and the look-ups ship.

Why it was recommended: `cat <folder>/.git/config` shows the same token without a question today, and none of the 14
repositories looked at on this machine holds a login in an address.

**The exception is used up.** If a line that passes is found to change something, the look-ups go and only the refusals
stay. Cases that the card listed on that day do not count, such as `fetch` in a mirror, which moves the mirror's branches.
The judge then found that `fetch --prune` in a mirror also deletes branches. That was not listed; Mark had it ask again
on 2026-12-27 and kept the look-ups. Where the settings ask for a prune, a plain `fetch` still deletes without a question; the card lists the cases.
Mark was also told that a plain `fetch` in a mirror can leave a commit made only there on no branch, and shipped it
(2026-12-28).

## Options not taken

- **Only the refusals.** What the stop rule asked for. Safe, but every look-up in another folder keeps asking.
- **Let every program pass beside a look-up that is not on a list of dangerous ones:** 22 of the 135 stops instead of 19.
  Such a list is never complete, and a line that passes could then change files.
- **Let a folder variable without quotes pass** when the line sets it first. The quotes do the same job, and in earlier
  drafts rules about variables let a commit through.

## Consequences

- Of the 135 stops 19 passed on 96439644, an upper limit, because `fetch --prune` still passed then; 23 passed on the
  prototype when the folder variable stands in quotes. So the rules ask for `git -C "$W"`. Most stops held a commit, a push or a program that is not on the list, and still ask.
- A plain commit or push takes 0.04 to 0.08 seconds longer, one that is judged in another folder 0.13 to 0.31.
- With `-C`, `git log -p` and `git show` could print a secret that was committed long ago, and asked first. Now they do
  not ask. `secret-command-guard` refuses only commands that name such a file.
- **Not a security boundary.** It lowers the number of questions and catches the plainest accidents on `main`.
- Other hooks have the same Python calls without `-I`. They are repaired in a change of their own.

```mermaid
flowchart TD
    A[the refusals git-guard has today] --> B{line with -C, or a commit or push?}
    B -->|no| OK[passes, as today]
    B -->|yes| C[git_folder_check.py]
    C -->|refuse| R[refused, quiet on or off]
    C -->|pass| OK2[passes without a question]
    C -->|same| D{line with -C?}
    C -->|broken| E{line with -C?}
    D -->|no| OK
    D -->|yes| Q[quiet mode, then the question, as in ADR 0051]
    E -->|no| ASK[asks, and says that the check is broken]
    E -->|yes| Q
```
