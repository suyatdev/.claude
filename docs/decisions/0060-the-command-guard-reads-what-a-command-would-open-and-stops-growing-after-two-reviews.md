# 0060 — The secret-command guard reads what a command would open, not only the names it spells, and stops growing after two reviews

- **Status:** Accepted (rules decided by Mark on 2026-12-21, 2026-12-23 and 2026-12-24; built 2026-12-24 and
  2026-12-25). Amends **ADR 0039**. **Not live and not merged:** hooks load from `~/.claude`, so nothing described
  here runs until `feature/secret-names-and-command-check` is merged and pulled there.
- **Context:** `hooks/lib/secret_names.py`, `hooks/lib/secret_reads.py` and `hooks/lib/secret_folder_search.py` (all
  new), `hooks/lib/classify-secret-command.py`, `hooks/secret-command-guard.sh`, and the `Read(...)` rules in
  `settings.json`. The rules, the scenarios and the list of what still gets through:
  `docs/features/git-guard-folder-checks-and-secret-reads.md` ("the card"), B-R2 and "What could slip through",
  Part B. This record keeps the reasoning that has to outlive the card.
- **Note on the number:** `0059` is taken on another branch. `0060` was checked free on 2026-12-25 over every local and
  remote ref. Re-check at merge time.

## Context

ADR 0039 refuses a command when the path of a secret file is a whole trailing component of one of its words. It
recorded the shapes that rule cannot see and pinned each as allowed: `cat < ~/.zshrc`, `F=~/.zshrc; cat "$F"`,
`bash -c "cat ~/.zshrc | head -5"`, and a file named `config/prod.env`. Nor did it see a command that names no secret
file at all and prints one all the same: `cat .e*`, or `grep -rn KEY .` in a folder that holds one.

## Decision

1. **The guard also asks what the command would open.** It checks input redirections, variables set on the line,
   program text (`bash -c`, `python3 -c`, a heredoc or here-string fed to a shell or interpreter), wildcards, `cd`, git
   paths, and searches over a folder. For wildcards and searches it looks up names on disk. It never opens a file.
2. **This reverses a boundary of ADR 0039.** A listed path in the middle of quoted program text is refused, not only one
   at its end. The other decisions of 0039 stand: there is no permitted read shape, and `SECRET_EXEMPT` needs an approval.
3. **One list of names** (`secret_names.py`) feeds the command check and the `Read` rules, and a test fails when
   `settings.json` lacks a rule for a name on it. Wildcards and folder searches look for this list only, not for the older names
   such as `.zshrc` and `credentials.json`. Those stay protected when a command names them.
4. **When the text does not tell, a search is refused and prose is let through.** An unclear folder or filter of a
   search is refused, with a message that says how to go on. A commit message, a search pattern, `echo` text and a
   heredoc that is only written to a file are not read as file names.
5. **A plain `grep` that is given a folder counts as a search one level deep,** because Claude's own `grep` reads the folder,
   hidden files too. `rg` behind a pipe and `rg --files` pass.
6. **The new checks fail open, the old ones keep running.** After a crash of the new code the ten patterns of 0039 and the
   environment-dump check still decide, and Mark sees a warning. A limit that is reached is not a crash: a search past
   50,000 entries or 2 seconds is refused.
7. **After two reviews the check stops growing.** A separate reviewer attacked the built code twice, and the second round
   still found ways through. By the stop rule on the card only what the first round of repairs had broken was fixed after
   that. Every other way found so far is written on the card, and most are pinned by a test row named "still gets through B1".

## Why stop, when more gaps are known

- **Text cannot decide it.** A script or a `Makefile` that opens the file itself leaves nothing in the command to
  read. No further text check closes that.
- **Repairs opened holes.** The first round of repairs let three shapes through that the version before it had refused
  (`cat "$PWD"/env/*`, `rg --files --json`, `grep -rn KEY $W:h`). The tests of that round were green. The second
  reviewer found them.
- **The remaining step is of another kind:** a lock on the Mac that refuses the file to every program Claude starts
  (B3 on the card). It is planned, not built, and Mark decides on it after its measurements.

## Options not taken

- **Keep adding a check per finding.** Rejected by the stop rule, for the reasons above.
- **Refuse every recursive search and every wildcard.** Simple and tight, but it stops ordinary work in folders that hold
  no secret file at all.
- **Drop the new checks and wait for the lock.** The lock may fail its measurements, and the shapes that B1 closes
  are the ordinary ones.
- **A list of the `rg` options that bring hidden files back.** It was wrong in two rounds of planning, so hidden files
  always count as read, and only one plain `!` glob leaves a file out.

## Consequences

- Some harmless commands are refused. Of 8,105 recorded commands, 52 are newly refused against `main` (measured on
  2026-12-25, on the disk of that day). By a helper's reading, 2 of them would really search a listed file, 20 are harmless,
  and 30 cannot be judged because their folders are gone. Nothing that `main` refuses passes.
- `docs/hooks-guide.md` gives the wordings that get a harmless command through.
- The guard now needs the folder Claude Code reports. It can be one `cd` behind, and then the check looks in the wrong
  folder.
- An approval is tied to the session and the exact text of a command, not to a folder.
- The check is still a momentum guardrail, not a security boundary. A passed command is no proof that no secret was read.
