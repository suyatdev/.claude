# Record: the larger step A1, and step A2 of the git-guard card. NOT to be built

Companion of `git-guard-folder-checks-and-secret-reads.md`. **Nothing in this file is to be built,** and no rule in it
is live. Everything needed to build is in the main card. This file keeps what was planned, tried and measured, so that
nobody has to find it out again.

Mark's two decisions:

- **2026-12-21: step A2 is set aside** (`-C` commits, merges and pushes on other branches). Until he takes it up again
  they keep asking.
- **2026-12-22: the small version of step A1.** The choice was between the step A1 below, a much smaller one, and only
  the secrets part. He was told: only very plain look-ups pass and everything else asks; about 24 of the 135 stops go;
  roughly a quarter of the code; some unusual ways of committing to `main` that already work today stay open and are
  listed.

Both parts stand as they were written on 2026-12-22, word for word. "Now", "today", "above" and "below" mean the card
of that day. A-R5 and A-R10 did not change and are only in the main card.

## Tasks

`feature-sync-guard` compares the task numbers of the two files, so they stand here too. Boxes are ticked in the main
card.

- [ ] 0 — in the main card
- [ ] B1.1 — in the main card
- [ ] B1.2 — in the main card
- [ ] B1.3 — in the main card
- [ ] B1.4 — in the main card
- [ ] B1.5 — in the main card
- [ ] A1.1 — in the main card
- [ ] A1.2 — in the main card
- [ ] A1.3 — in the main card
- [ ] A1.4 — in the main card
- [ ] B2.1 — in the main card
- [ ] B2.2 — in the main card
- [ ] B3.0 — in the main card
- [ ] B3.0a — in the main card
- [ ] B3.1 — in the main card

## Step A1 as planned before the small version

Why it was replaced: it had its own reader for shell lines, about 700 lines of code in the prototype, to clear 51 of
the 135 stops, and the judges kept finding lines that ask today, would have passed, and changed a repository.

### Opening of the card

- **Part A (git):** approved by Mark 2026-12-21. This card builds step A1: look-ups and fetches in any folder pass
  without a question, plus the two main-branch fixes. Step A2, commits, merges and pushes on other branches, was set
  aside by Mark the same day and is kept under "Parked: step A2" at the end. So **`git -C` commits and pushes keep
  asking, as today**. That includes the third of Mark's three waiting commands, a `-C` push. The other two pass.

Not in this card: the `dependency-guard` false alarms (separate plan, not approved yet); any change to `merge-guard`;
retiring `git-guard quiet`; closing the blind spots of the shared lexer for the other guards (A-R1).

### Evidence

Measured 2026-12-21 with a throwaway prototype that imports the live lexer and quiet classifier. The last column is a
run of 2026-12-22 on the same stops, with the rules and lists as written out below.

| Result for the 135 stops | First run | Rules below |
|---|---|---|
| Passes without a question | 58 (one of these is still stopped by `dependency-guard`, so 57 stops go) | 51 (50 go) |
| Still asks | 77 | 84; 58 of them hold a commit, a push or another change |

Of the lines the first run passed, those with a variable in a look-up (A-R2), a `.git` path or an unquoted heredoc ask
now. So do three more: one with `@{...}` outside quotes, one with a program word that cannot be read, and one with a
bare `$NAME` folder that is not surely set. The plain-text rule in A-R2 costs most: without it, 57 would pass.

Limits: branches were read on 2026-12-21 and 2026-12-22, not at the time of each stop, and the prototype is not the
final code. Of 3,482 older `-C` commands, 2,055 pass with the rules below when every folder is assumed to be on a
feature branch. Without the plain-text rule, 2,244 would.

The prototype was also tried on 150,000 made-up lines full of odd quotes, comments, brackets, redirections and
variables; today's guard already refuses 23,266 of them as unreadable. Each line it passed was run in bash and in zsh,
with a stand-in `git` that only records its arguments. In 3,226 runs of look-up lines git was called, and every call
was a listed look-up or fetch. In 3,522 runs of other lines a call held `commit`, with the session on a feature branch
or on `main`, and none of them committed in a folder on `main`. The rules as they stood before the plain-text rule
failed this test on 369 of 8,000 lines.

Today's guard, run on made-up payloads with the session in a feature-branch repository:

| Command | Today |
|---|---|
| `cd <repo on main> && git commit -m x` | **passes, no question** |
| `for F in <repo on main>; do git -C $F commit -m x; done` | **passes, no question** |
| `git -C <repo on main> commit -m x` | asks, does not block |
| `git -C <feature repo> push --force origin HEAD` | asks, does not block |
| `cd <repo on main> && git push --force` | blocks |
| `if`, `env`, `timeout 5`, `xargs` or `bash -c` in front of `git -C <repo on main> commit -m x` | **passes, no question** |
| `GIT_DIR=<repo on main>/.git git commit -m x` | **passes, no question** |
| `G=git; $G -C <repo on main> commit -m x` | **passes, no question** |
| Two `cd`s, or a `cd` in a pipe or in the background, before `git commit`; `time -p`, `command -p`, `noglob`, `exec -a`, `stdbuf` or `nice` in front of `git -C <repo on main> commit -m x` | **passes, no question** |
| `cd <repo on main> && git merge feat/x` (or `cherry-pick`); `git push origin +HEAD`; `git push origin HEAD:main` | **passes, no question** |
| `S=commit; cd <repo on main> && git $S -m x`; `cd <repo on main> && git {commit,-mx}`; `C=-C; git $C <repo on main> commit -m x`; `F=--force; git push $F` | **passes, no question** |
| `echo hi` and, on the next line, `>/dev/null git commit -m x`, session in a repository on main | **passes, no question**: the shared lexer misses the commit (A-R1) |
| `cd <feature repo> && git commit -m x`, session in a repository on main | blocks |

After a `cd`, 16 commands in the 72 hours committed or pushed; in 6 of them the folder could not be worked out
from the text. Of 300 commands with a commit or push in their text that passed without a question, A-R6 would have
asked about 8 and refused none. Over all 2,423 commands with the word `git` that passed without a question, the
prototype asks about the same 8.

### Rules

**A-R1. Every step is judged.** A line that gets the `-C` ask today is split into steps, including the steps inside
`$(...)`. It passes only if every step passes. Any doubt, error, time-out or unreadable text keeps today's ask.
The check runs after the refusals `git-guard` makes today, which stay as they are, so a crash of the check can never
undo one. On one line, a refusal wins over a question.

**The check reads the line itself,** once, from left to right, by the shell's quote rules. The shared lexer is not
enough here. It drops the quotes, which A-R2 needs, and it misses commands that bash and zsh run (each measured):

- on the line after a comment that ends in `\`, or after a line that ends in `\\`;
- after `$'\''`, `${x:- # }` or `((1 # 2))` on the same line;
- behind a redirection that starts a step, such as `>/dev/null git commit -m x` on a new line.

`git-guard`, `doc-guard` and `merge-guard` miss all of these today (measured). Closing that for them is a task of its
own. Two rules keep the check itself from guessing:

- **What it can read:** quotes, `\`, comments, `$NAME`, `$(...)`, `$((...))`, `${...}` without a space, quote, `\`,
  `$`, `;`, `&`, `|`, `<`, `>`, `(` or `{` inside, heredocs, redirections, `;`, `&`, `|`, `&&`, `||`, new lines, and
  `( )` around steps or in `NAME=(...)`. Anything else makes the line unreadable, such as `$'...'`, a backtick,
  `((...))`, a `(` behind a word, a lone `{` or `}` as an argument, `<1-5>`, or `case` inside `$(...)`.
- **A second reader:** the shared lexer reads the line too. If it finds other words, the line asks. Of the 8,105
  commands of the 72 hours, 141 were unreadable; on all others the two found the same words.

The steps are found like this:

1. The body of a quoted heredoc (`<<'EOF'`) is text and is taken out. If it mentions git, the line asks. An unquoted
   heredoc asks. This is for lines with the `-C` question. On a plain commit or push line a heredoc asks only when it
   is fed to a shell (A-R6), so a commit message in one may mention git. The text after `<<<` is treated the same way.
   A `<<` inside quotes is text and hides nothing.
2. Each `$(...)` outside single quotes is taken out and judged as a line of its own, at most three deep. This comes
   before the split, because the shared lexer keeps a quoted `"$(...)"` as one word. Inside it, a change asks.
   Arithmetic, `$((...))`, is text if it holds no `$(`, quote or `\`.
3. The rest is split into steps. `if`, `then`, `else`, `elif`, `while`, `until`, `do`, `!` and `{` in front of a step
   are dropped, like the wrappers the lexer drops today (`rtk`, `time`, `command`, `builtin`, `exec`, `nohup`). `fi`,
   `done`, `}` and the head of a loop (`for NAME in …`) are not steps.
4. Redirection targets are read with their step. A digit belongs to a redirection only when it touches the sign: in
   `git branch 7 > f` it is a word.

**A-R2. Step A1 look-ups, allowed for any folder.** The read list in `hooks/lib/git_quiet_class.py`, plus the others
in this table. Only these forms pass. **An option passes only when it is spelled exactly as listed**, here and in
A-R3, with or without `=value`. A shortened, joined or unlisted option asks: `git grep --op=PROG` and
`git cat-file --te` run a program (measured).

**A look-up or fetch must be plain written text,** so that nothing can hide in it. This says what the step may hold.
Everything else asks.

- **Frame:** it starts with `git`, spelled just so, with nothing in front but the words A-R1 drops. It ends at `;`,
  `&`, `|`, `)` or the end of a line. It may write to a file with `>` but takes nothing in with `<`. `--no-pager` and
  `--no-optional-locks` may stand before the command.
- **Outside quotes:** the letters a to z in either case, digits, and `. _ - + / : , @ % ^ = ~`. No word starts with
  `^`, `=` or `~`, except with `~/`.
- **In double quotes:** anything but `$` and a backtick. **In single quotes, or behind a `\`:** anything.
- **The `-C` folder** may also hold `$NAME`, `${NAME}` or `$(...)` in double quotes (not `"$@"`, `"$*"` or an array),
  or be a bare `$NAME` that is surely set (A-R6). In any other form the shell can split it or drop it:
  `git -C $(echo <main> commit -a -m) log` committed to `main` (measured).
- **After `--`** wildcards may stand too, because only paths follow there. `--` passes in the first row of the table
  and in `grep`. Elsewhere it asks: `git stash list -- --output=f` wrote the file (measured).

So a variable, `$(...)`, a brace list or a wildcard asks. `git -C <feat> diff` wrote a file with `$O`
(`O=--output=f`), with `{--output=f,HEAD}`, and with `*` next to a file of that name (measured). `--output`,
`--ext-diff`, `--textconv` and `--filters`, which write a file or run a program, are on no list. Written out they ask,
and every disguise that was tried asks too.

| Command | Forms that pass; any other asks |
|---|---|
| The read list: `status`, `log`, `diff`, `show`, `cat-file`, `rev-parse`, `ls-files`, `ls-tree`, `show-ref`, `merge-base`, `describe`, `blame`, `shortlog`, `for-each-ref`. Also `rev-list`, `merge-tree`, `diff-tree`, `diff-index`, `name-rev`, `cherry`, `range-diff`, `check-ignore`, `check-attr`, `count-objects` | the options Claude's look-ups really used, and close relatives: `-<number> -n -U<number> -S<text> -p -s -t -r -v -w -q -e -b -z -sb --short --branch --porcelain --oneline --format --pretty --date --stat --numstat --name-only --name-status --word-diff --diff-filter --cached --staged --check --quiet --no-color --all --not --merges --no-merges --first-parent --graph --follow --since --until --grep --count --left-right --is-ancestor --abbrev-ref --symbolic-full-name --show-toplevel --git-dir --git-common-dir --path-format --verify --error-unmatch --ignored --untracked-files --sort --write-tree` |
| `hash-object` | file names only, no option |
| `ls-remote` | `-q --quiet -b --branches --heads -t --tags --refs --symref --exit-code --sort`, then a plain remote name, then any patterns. A URL, a path or `--upload-pack` asks. So does leaving out the remote name: git then prints the remote's address with a token stored in it (measured) |
| `branch` | alone, or with `-a --all -r --remotes -v -vv --verbose --show-current --sort=… --format=…`, or `--merged --no-merged --contains --no-contains --points-at` with their commit. A name passes only after `--list` or `-l` as the first word: `git branch -v NAME` creates a branch (measured) |
| `worktree` | `list`, with `-v --verbose --porcelain -z` |
| `stash` | `list` or `show`; options as in the first row |
| `reflog` | alone, or with `show`, `list`, `exists`, `HEAD` or an option as the first word; options as in the first row. `write`, `drop`, `expire` and `delete` ask |
| `grep` | `-i -w -v -n -l -L -c -o -h -H -E -F -G -P -a -I -W -p -q -z -e -A -B -C -<number>`, alone or joined, and `--cached`. `-O`, `--no-index` and `--untracked` ask |
| `config` | `--get` or `get` with one key that starts with `core.`, `merge.`, `pull.`, `push.`, `rebase.` or `user.`, in any case. `--list` and a remote's key ask, because they print stored tokens (measured with a made-up one) |

A plain name, here and below, starts with a letter or digit and holds only letters, digits, `.`, `_` and `-`; a ref
name may also hold `/`.

**A-R3. Step A1 fetch.** `fetch` passes with a plain remote name, plain ref names, and these options:
`-q --quiet -v --verbose -p --prune -t --tags -n --no-tags --all --dry-run --progress --no-progress`. A ref
containing `:` or starting with `+`, a URL, `--force` or `--upload-pack` asks, because those can move a local
branch or run a program. So does `--depth`, which hides history in a full clone (measured).

**A-R4. Mixed lines.** On a line with the `-C` question only look-ups and fetches pass. A program beside them can do
no more than on a line of its own, where `git-guard` does not ask today. So every other step passes, also inside
`$(...)` and also when it writes an ordinary file, except these, which ask:

- **`gh` steps** other than the view commands (`pr view|list|checks|diff|status`, `run view|list|watch`,
  `issue view|list`, `repo view`).
- **Steps that run a shell or another command:** `bash sh zsh dash ksh fish env timeout xargs sudo nice parallel ssh
  docker osascript trap source .`
- **Steps whose program word is not plain written text** (A-R2), such as `$G`, `$(echo git)`, `/usr/bin/gi?` or
  `=git`, or is one of git's own programs, such as `git-commit`. Each of these changed a repository when tried. `[`
  and `[[` may stand.
- **Steps with the word `git` in their arguments, or in a value they set** (the word alone, with or without a path in
  front, in any letter case: `/usr/bin/git`, `GIT`; not `.git` or `git-guard`). Not meant are the arguments of
  programs that do not run them: `cd`, `gh`, `echo`, `printf`, `grep`, `egrep` and `fgrep`.
- **The `.git` rule:** a non-git step or a redirection target that names a path with a part called `.git`, in any
  case.

**A-R6. Main-branch fix 1: `cd`.** The main-branch and force-push blocks judge the folder the commit or push will run
in, following `cd`, `pushd` and literal `VAR=/path` on the line. If that folder is on `main`/`master`, today's
block applies, with the same documentation and judge-ledger exemptions, read from that folder's own staged files or,
when nothing is staged there, from the paths the commit names after `--`, relative to that folder.
If the folder cannot be worked out, it asks.

There is one set of rules, not two: the check runs `git-guard.sh` again in that folder, on that one step with its
`-C <folder>` taken out, and uses its answer. (Tried on throwaway repositories: the exemptions, a detached HEAD and
rebases came out as today's guard gives them, at about 0.07 seconds a run.)

This covers every line with the word `git`, counted as in A-R4, also one that gets no question today. On such a line
only the commit and push steps are judged, and git steps with hidden words (table); the rest keeps today's answer. If
the line cannot be read (A-R1), it asks when its text holds `git` and also `commit` or `push`, in any order.

**Which folder a line points at.** Only the opening of a line can set folders: first any number of `NAME=/path` steps,
then at most one `cd` or `pushd`, each followed by `&&`, `;` or a new line. The path is absolute, starts with `~/`, or
is `$NAME` from the opening. A `cd` path with a part `..` does not count: behind a link the shell and git go to
different folders, and `cd <link>/.. && git commit` committed to `main` (measured). After the opening, `NAME` may
stand on the line only as `$NAME` or `${NAME}`, and not joined to an option (`printf -vNAME`). Names the shell itself
sets never count, in any letter case: `_`, `REPLY`, `MATCH`, `OPTARG`, `MAPFILE`, `DIRSTACK`, `PWD`, `OLDPWD`, `argv`,
all that start with `BASH` and all that end in `path`. Eight such names sent a `cd` to `main` unseen (measured). If a
line touches its folders in any other way, the folder is unknown and a commit or push asks. That covers a name that is
set only sometimes or set again (`read`, `printf -v`, `for`, `unset`). `chdir` counts as `cd`, which it is in zsh. For
`cd` it depends on `-C`:

- **Without `-C`,** a commit or push is judged in the folder of the opening. Any other `cd`, `pushd` or `popd`,
  wherever it stands on the line, makes that folder unknown. That covers a second `cd`, and a `cd` in a pipe, in the
  background, in `( )` or `{ }`, or after `||`.
- **With `-C`,** it is judged in the folder `-C` names: an absolute path, or a name the opening sets. A `cd` changes
  nothing here, wherever it stands: `git -C <main> commit -m x; cd <feat>` is refused. An empty `-C` is unknown,
  because git then uses the session's folder. A-R7 uses this rule.

**A bare `$NAME` folder is surely set** (A-R2) when an earlier step sets it: the opening, a later `NAME=/path` of its
own behind `;` or a new line, or `for NAME in /path …`. No other loop, `if`, `case` or bracket may stand before that
step. The path holds no space and no wildcard, and the limits on names above hold. With a single `&`, `IFS` or `HOME`
on the line nothing is sure. If the name is empty, the shell drops it and git takes the next word as the folder:
`git -C $W log commit -m x; W=<feat>` committed in a folder called `log` (measured).

Most of the shapes that make a folder unknown committed to `main` when tried on throwaway repositories. A relative
path is never followed: the folder Claude Code reports to a hook can be one `cd` behind (measured for
`git-guard quiet`).

| Where the commit or push sits | Answer |
|---|---|
| In the session's own folder, with no `cd` on the line | judged there too, because today's guard may have missed it (A-R1); if not refused, today's answer |
| After a `cd` in the opening | judged in that folder; if not refused there, today's answer |
| In an unknown folder, one that does not exist yet, or one that is no repository | asks |
| With `-C $F` in a loop `for F in …` over folders written out on the line | refused if one of them is on `main`, otherwise asks |
| Behind `if`, `then`, `do` and the like, with or without `-C` | the same as without that word |
| Behind any other first word: the step does not start with `git`, but its text holds the word `git` (A-R4) and later `commit` or `push`. Such as `env`, `timeout`, `time -p`, `command -p`, `noglob`, `exec -a`, `stdbuf`, `nice`, `sudo`, `xargs`, `find -exec`, `bash -c`, `sh -c`, `zsh -c`, `ssh`, `eval`, a heredoc or `<<<` text fed to a shell; also git's own programs `git-commit` and `git-push` | asks; the text is not unpacked. Not meant are `NAME=value` steps and the programs that do not run their arguments (list in A-R4, `cd` and `gh` included) |
| In a step that starts with a variable, `$(...)`, a wildcard or braces, so that its program is unknown, and that holds `commit` or `push` | asks |
| With hidden words after `git`: a word before the command name, or any word of a `push`, is not plain written text, or the `-C` folder is not as A-R2 allows. Such as `git $S -m x`, `git {commit,-mx}`, `git $C <main> commit -m x`, `git "$@"`, `git push $F` | asks, also when the text does not say `commit` or `push` |
| On a line that sets `HOME`, `PATH` or `IFS` in a step of its own, with `export`, or in front of `git`; or that names `GIT_DIR`, `GIT_WORK_TREE`, any other `GIT_*` variable or `XDG_CONFIG_HOME` other than to read it (`$NAME`) | asks. `HOME=<other>; cd ~/feat && git commit` commits in another folder than the text says (measured) |
| Inside `$(...)` | refused when it has a `-C` folder on `main`, or no `-C` in a session on `main`; otherwise asks |
| In a folder with a detached HEAD, or in a rebase of `main` | refused, as today; a rebase of another branch passes, as today |
| `cd <feature folder> && git commit`, from a session on `main` | refused, as today. `git -C <feature folder> commit` does the same job and asks, as today |
| `push` with a ref that starts with `+` | refused on every branch, with or without `-C`, like `--force` |
| `merge`, `cherry-pick`, `revert`, `rebase` or `pull` on `main` | not part of this fix: asks with `-C`, passes without it, as today |

**A-R7. Main-branch fix 2: `-C`.** `git -C <folder> commit` on `main`/`master` is refused under the same rule and
exemptions. A bare `--force`/`-f` push, or a `+ref` push, with `-C` is refused on every branch.
`--force-with-lease` with `-C` keeps asking. `git-guard quiet` never clears a refusal.
The lease push asks for a folder on `main` too; for a push with `-C`, this wins over the re-run in A-R6.
A documentation commit on `main` that the exemptions allow still asks when it uses `-C`. Quiet is consulted after this
check, and only about today's `-C` question, so it does not silence the new questions in A-R6.

**A-R8** (changes on other branches) is parked with step A2.

**A-R9. Still asks, with `-C`:** `add`, `commit`, `merge`, `push` and every other change; `reset`, `clean`,
`checkout`, `switch`, `rebase`, `pull`, `branch -d|-D|-f`, `worktree add|remove`, `config` writes, `update-ref`, `-c`,
`--git-dir`, `--work-tree`, `GIT_*` and `XDG_CONFIG_HOME` as in the A-R6 table, `eval`, backticks, functions and
aliases. Also `<(...)`, `>(...)`, two `-C` on one step, and every git command or option that A-R2 and A-R3 do not
name.

### Contract

`hooks/lib/git_folder_check.py`, run by `git-guard.sh` as a child process. Input: one JSON object on stdin with
`command` and `cwd`. Output: exactly `allow`, `ask`, `ask<TAB><reason>` or `deny<TAB><reason>`. A crash, an unknown
answer or a time-out (3 seconds per git call or guard run) is `ask`. `allow` prints nothing to Claude Code, so other
hooks still judge the line.

- **Two kinds of question.** `ask` alone is today's `-C` question. `git-guard.sh` then goes on as today: quiet may
  silence it. `ask<TAB><reason>` is a new question from A-R6: `git-guard.sh` asks with that reason and never consults
  quiet. If a line earns both, the check gives the second. A bare `ask` on a line without the `-C` question can only
  be a failed check; that is a new question too if the text holds `git` and also `commit` or `push`, in any order.
  Otherwise today's answer stands.
- **When it runs:** after Guards 0 to 2 in `git-guard.sh`, which hold every refusal made today, on a line that gets
  the `-C` question or that holds the word `git` (A-R4), `git-commit` or `git-push` once quotes and `\` are taken out.
  That was 2,965 of the 8,105 commands in the 72 hours. Without the `-C` question, `allow` means today's answer.
- **Whole line:** at most 10 seconds, then `ask`. Claude Code lets a command run when a hook passes Claude Code's own
  limit (600 seconds by default, by its documentation), so the check has to end first.
- **Files:** each new one, in Part B too, stays under 400 lines and has a test file beside it.

| File | What it holds |
|---|---|
| `hooks/lib/shell_steps.py` (new, comes with B1) | the reader of A-R1: takes out heredocs and `$(...)`, marks which characters are quoted, splits the line into steps, reads redirection targets, and compares its words with the shared lexer's |
| `hooks/lib/git_step_lists.py` (new) | the lists of A-R2, A-R3 and A-R4, as plain functions |
| `hooks/lib/git_folder_check.py` (new) | walks the steps, follows the folder, gives the answer |
| `hooks/git-guard.sh` (547 lines today) | gains only the call and its exit codes |

```mermaid
flowchart TD
    R[Refusals made today run first, unchanged] --> A[Line with a -C question or the word git]
    A --> C{Commit on main outside the exemptions, or force push?}
    C -->|yes| DENY[Refuse]
    C -->|no| B{Can every step that counts be read?}
    B -->|no| ASK[Ask Mark]
    B -->|yes| Q{Does the line get the -C question today?}
    Q -->|no| SAME[Answer as today]
    Q -->|yes| D{Only look-ups, fetches and steps A-R4 lets pass?}
    D -->|yes| OK[Go through]
    D -->|no| ASK
```

### What could slip through

Points that did not change are only in the main card.

- A program sharing a line with a look-up no longer stops, also inside `$(...)`. The same program alone does not stop
  today. That includes a program that runs git under a name the text does not show: `find . -exec $G …` with
  `G=$(printf 'gi%s' t)` passes alone today, and next to a look-up from A1 on (measured).
- A line can change which branch a folder is on by writing into its git folder without spelling `.git`: `D=$(git -C
  <feat> rev-parse --path-format=absolute --git-dir); echo 'ref: refs/heads/main' > "$D/HEAD"`. It asks today and
  passes from A1 on; without `-C` it passes today (measured). A commit on the same line still asks, and a later one is
  judged on the branch the folder then has.
- A repository's own git settings or hooks can run programs during an allowed step. So can the git settings of another
  `HOME` that the line sets (measured with `diff`), another `git` in a `PATH` that it sets (measured with `log`), and
  a `GIT_*` variable whose name it puts together at run time (`export $E=…`, measured with `GIT_EXTERNAL_DIFF`).
- A git alias for commit or push (`git ci`) is not recognised without `-C`, as today (measured).
- `merge`, `cherry-pick`, `revert`, `rebase` and `pull` on `main` without `-C`, a push without `-C` that names `main`
  (`git push origin HEAD:main`) or sends every branch (`git push --mirror origin`, measured), and a line without `-C`
  that switches to `main` and then commits (`git switch main && git commit`) pass as they do today.

### Decisions

Rows that left the table of the main card:

| Question | Default in this card | Other choice | Why the default |
|---|---|---|---|
| A commit or push behind another first word (`env`, `xargs`, `bash -c`) or `GIT_*`, or in a folder that the line's opening does not give, passes today. So does any git step with hidden words (`git $S`, or `git -C $F` with `F` not surely set) | asks | leave it silent | one extra word or a second `cd` would walk around the fix; the cost is about 8 new questions in 72 hours |
| A look-up that is not plain written text: a variable or `$(...)` that is not the `-C` folder, such as `git -C F show "$REV"`, or a brace or wildcard outside quotes, such as `@{u}` | asks | let it pass and list it as a gap | it can hide an option that writes a file or runs a program; the cost is 6 of the 135 stops |
| Next to a look-up, a step whose program word cannot be read, such as `$PY x.py` | asks | let it pass and list it as a gap, because it passes alone today | it can be git under another name; the cost is 1 of the 135 stops |

### Scenarios

Scenarios that did not change are only in the main card.

```gherkin
Scenario Outline: two of Mark's three waiting commands pass (paths shortened)
  Given a session with quiet off
  When Claude runs <line>
  Then git-guard prints nothing
  Examples:
    | line |
    | P="<repo>"; git -C "$P" log -3; git -C "$P" worktree list \| grep x; git -C "$P" ls-remote origin 'refs/heads/*x*'; gh pr list --state all |
    | G=<wt>; git -C $G fetch -q origin; echo "$(git -C $G rev-parse HEAD)"; cd "<repo>" && gh pr view 190 |

Scenario: Mark's third waiting command, a push with -C, keeps asking
  Given a session with quiet off
  When Claude runs "W=<wt>; git -C "$W" push origin HEAD 2>&1 | tail -1; cd "$W" && git hash-object docs/x.md"
  Then git-guard asks today's question

Scenario Outline: other programs may share a line with look-ups
  When Claude runs <line>
  Then git-guard prints nothing
  Examples:
    | line |
    | N=$(python3 count.py); git -C <feat> log -3 |
    | git -C <feat> diff \| tee out.txt |
    | echo "then git commit"; git -C <feat> status |
    | git -C <feat> log -3 --format='%h {a,b} $x *' HEAD~1 -- *.js |
    | date; W=<feat>; git -C $W log -3 |

Scenario Outline: main and force pushes are refused
  Given <main> is on main with source code staged, and <feat> is on feat/x
  And <detached> has source code staged and no branch checked out
  And <newline> stands for a line break
  When Claude runs <line>
  Then git-guard refuses it, with quiet on or off
  Examples:
    | line |
    | cd <main> && git commit -m x |
    | git -C <main> commit -m x |
    | for F in <main>; do git -C $F commit -m x; done |
    | git -C <feat> push --force origin HEAD |
    | git -C <feat> push origin +HEAD |
    | git push origin +HEAD |
    | if git -C <main> commit -m x; then echo ok; fi |
    | echo "$(git -C <main> commit -m x)" |
    | cd <detached> && git commit -m x |
    | git -C <main> commit -m x; cd <feat> |
    | cd <main> && /usr/bin/git commit -m x |
    | cd <main> # note \<newline>git commit -m x |
    | echo hi<newline>>/dev/null git -C <main> commit -m x |

Scenario: a commit that the shared lexer misses is still refused
  Given the session's own folder is on main with source code staged
  When Claude runs "echo hi" and, on the next line, ">/dev/null git commit -m x"
  Then git-guard refuses it

Scenario Outline: a commit whose folder cannot be known asks
  Given the session's own folder is on a feature branch
  And <link> is a link inside <main> to a folder inside <feat>
  When Claude runs <line>
  Then git-guard asks
  Examples:
    | line |
    | cd sub && git commit -m x |
    | cd "$NOT_SET_HERE" && git commit -m x |
    | cd <main> \|\| cd <feat>; git commit -m x |
    | cd <main>; cd <feat> \| cat; git commit -m x |
    | W=<feat>; printf -v W %s <main>; cd "$W" && git commit -m x |
    | git -C "" commit -m x |
    | time -p git -C <main> commit -m x |
    | noglob git -C <main> commit -m x |
    | env git -C <main> commit -m x |
    | timeout 5 git -C <main> commit -m x |
    | echo <main> \| xargs -I% git -C % commit -m x |
    | bash -c 'git -C <main> commit -m x' |
    | GIT_DIR=<main>/.git git commit -m x |
    | HOME=<other>; cd ~/feat && git commit -m x |
    | [ -d <missing> ] && W=<feat>; cd "$W" && git commit -m x |
    | G=git; $G -C <main> commit -m x |
    | cd <link>/.. && git commit -m x |
    | _=<feat>; true <main>; cd $_ && git commit -m x |

Scenario Outline: hidden words after git ask
  Given the session's own folder is on a feature branch
  When Claude runs <line>
  Then git-guard asks
  Examples:
    | line |
    | S=commit; cd <main> && git $S -m x |
    | cd <main> && git {commit,-mx} |
    | C=-C; git $C <main> commit -m x |
    | F=--force; git push $F |

Scenario: quiet silences only today's question
  Given the session's own folder is on a feature branch, and quiet is on
  When Claude runs "cd sub && git commit -m x"
  Then git-guard asks
  And "git -C <feat> commit -m x" passes with no question, as today

Scenario Outline: doubtful lines still ask
  Given <newline> stands for a line break
  When Claude runs <line>
  Then git-guard asks
  Examples:
    | line |
    | git -C <feat> fetch origin main:main |
    | git -C <feat> ls-remote --upload-pack=/tmp/x origin |
    | git -C <feat> status; gh api -X PUT repos/o/r/pulls/5/merge |
    | git -C <feat> switch main && git -C <feat> commit -m x |
    | git -C <feat> status > <main>/.git/HEAD |
    | git -C <feat> log -1 \| tee <main>/.git/HEAD |
    | git -C <feat> branch -v newname |
    | git -C <feat> reflog drop refs/heads/feat/x |
    | git -C <feat> ls-remote https://example.invalid/x.git |
    | git -C <feat> config --list |
    | git -C <feat> config --get remote.origin.URL |
    | git -C <feat> ls-remote |
    | git -C <feat> cat-file --te HEAD:a.js |
    | git -C <feat> push origin feat/x |
    | git -C <feat> commit -m x |
    | O=--output=out.txt; git -C <feat> diff $O |
    | git -C <feat> diff $(echo --output=out.txt) |
    | git -C <feat> diff {--output=out.txt,HEAD} |
    | git -C <feat> diff * |
    | git -C <feat> stash list -- --output=out.txt |
    | git -C $(echo <main> commit -a -m) log |
    | set -- <main> commit -a -m; git -C "$@" log |
    | git -C $W log -3; W=<feat> |
    | git -C <feat> branch 7 > /dev/null |
    | git -C <feat> status # note \<newline>git -C <feat> commit -m x |
    | git -C <feat> status; echo a\\<newline>git -C <feat> commit -m x |
    | git -C <feat> status; echo $'\'' ; git -C <feat> commit -m x #' |
    | echo "<<'X'"; git -C <feat> status<newline>$(echo GIT) -C <feat> reset --hard<newline>X |
    | G=git; git -C <feat> status; $G -C <feat> reset --hard |
    | git -C <feat> status; $(echo git) -C <feat> reset --hard |
    | git -C <feat> status; find . -exec /usr/bin/GIT -C <feat> gc \; |

```

### Test plan, stop rule, toolchain, tasks, not verified

The parts of the main card that changed or left, in their old wording.

- Part A: replay the 135 stops and the older `-C` commands, and list every result that changed. Re-run the sneak
  attempts from planning, plus writes into `.git/`, which the first draft let through.
- The reader (A-R1) and the plain-text rule (A-R2) are tested on made-up lines, as in planning: run each line in bash
  and zsh with a stand-in `git` that only records its arguments. On a line that passes, every recorded call must be a
  listed look-up or fetch, and no commit in a folder on `main` may go unseen. The test must first be seen failing on a
  reader with one rule taken out.
- **Stop rule:** a separate Opus reviewer attacks each part. Part A has already fallen back to look-ups and fetches
  (step A2 is parked). If a second round still finds a way through A1, its look-ups and fetches do not ship: every
  `-C` line keeps today's question, and only the refusals and questions of A-R6 and A-R7 ship, because they open
  nothing. If a second round still finds a way through Part B, it stops adding text checks and relies on the lock. B1
  still ships then, with the checks that held, because A1 needs it (A-R5). If Mark drops the lock after B3.0, Part B
  stays at B1 and B2, and this card then says plainly that "never" is not met. In that case these stay open: a script
  that opens the file itself, a copy or archive of its whole folder (`cp -r`, `tar`), a name put together at run time.

Bash 3.2.57 as shipped with macOS; zsh 5.9; `/usr/bin/python3` 3.9.6, standard library only; git 2.54.0; `gh` 2.96.0;
Claude Code 2.1.355 as of 2026-12-22 (Part B was measured on 2.1.354); macOS 27.2.1 `sandbox-exec` (DEPRECATED, by its
manual page). No new packages.

> - [ ] 0. Compliance and observability judges on this card (Opus high); fix findings; commit the card, so that there is
>   a copy to go back to (documentation may go straight to `main`); Mark reads it; `gate confirmed`.
> - [ ] B1.1 Shared secret-name list, tests first, with the test that compares it with `settings.json`
> - [ ] B1.2 Settings rules, checked live with dummies, upper case included
> - [ ] B1.3 `secret-command-guard`: redirects, variables, quoted text, wildcards, `cd`, git, recursive search. With the
>   new `hooks/lib/shell_steps.py`, which A1 uses too, and `hooks/lib/secret_folder_search.py`; tests first, among them
>   that a filter which names a folder, or differs in letter case, does not count as leaving the listed file out, and
>   the made-up lines for the reader (test plan)
> - [ ] B1.4 Update its card, `rules/gates.md` and the hooks guide
> - [ ] B1.5 Replay for Part B; ADR. It amends ADR 0039 and reverses a boundary recorded there: a listed path in the
>   middle of quoted program text, such as `bash -c "cat p/.env | head"`, is refused from now on
> - [ ] A1.1 `git_folder_check.py` with look-ups, fetches and mixed lines, tests first; among them that
>   `git -C <feat> branch 7 > /dev/null` asks (the shared lexer drops the digit, and git creates branch `7`), and that a
>   heredoc marker inside quotes does not hide the lines after it
> - [ ] A1.2 Main-branch fixes for `cd`, loops and `-C`, and the other rows of the A-R6 table; among the tests, that
>   `cd <link>/.. && git commit` asks
> - [ ] A1.3 Replay, sneak attempts, made-up lines, ADR (amends ADR 0051; also says why the check has its own reader),
>   guide and rules text
> - [ ] A1.4 Merge, then a few clean days: Mark reviews what passed and what asked
> - [ ] B2.1 Check for non-Bash tools, tests first; add to the launcher, catalog and switch rules (`timer`); take the
>   list of tools without a path or command field from the installed version
> - [ ] B2.2 ADR: a check on every non-Bash tool, and why it refuses when it breaks; guide and rules text
> - [ ] B3.0 Measure Claude Code's sandbox against `sandbox-exec` on dummies and on ordinary work, with the full lock and no app exceptions; report to Mark
> - [ ] B3.0a Mark chooses the lock, or drops or reworks B3. A chosen lock gets its contract here first: back to
>   `planning`, both judges, a new `gate confirmed` (B-R4)
> - [ ] B3.1 Turn on the chosen lock, tests first; ADR; add its list to the drift test; take the folder search out of
>   the B1 command check (B2's `Grep` check keeps it)

- Whether the reader (A-R1) holds for other shells than bash 3.2.57 and zsh 5.9. Only those two were tried, zsh also
  with the options Claude's shell has here.

### Part B and the rest: changed lines in their old wording

**How often the checks would act.** Of the 8,105 Bash commands Claude ran in the 72 hours, today's rules refuse 29,
and a prototype of the text rules in B-R2 would have refused 1 more. The rules that need the disk were not replayed.
They would look at 342 recursive searches (in 14 the text does not give the folder) and at about 297 commands with a
wildcard that could match a listed name (the judge's rough count). Of the 88 searched folders that still exist, 86
hold at most 50,000 entries, walked at about 133,000 entries a second. How many hold a listed file was not measured.

| A file word of any program, `cd` included, and what follows `=`, `@` or `:` in it (`--env-file=…`, `f=@…`, `<rev>:<path>`); not the value of a filter that leaves files out (below) | a part of the path is a listed name | `cat notes.txt` |

| Program text: after `-c` or `-e` of a shell or interpreter, after `eval` or `ssh <host>`, or a heredoc fed to one | a listed name is in it as a quoted string, a shell word, or part of a path with `/` | `python3 -c "print(cfg.secret)"` |

| An unquoted wildcard | it is looked up on disk, in the step's folder, and matches a listed file | `cat *` in a folder with no listed file |

**Command check (B1).** `hooks/lib/classify-secret-command.py` keeps its two arguments, its exit codes and today's ten
patterns, and adds B-R2. It gets a third argument, the folder Claude Code reports (`cwd` in the hook payload). The
folder search is `hooks/lib/secret_folder_search.py`.

| B1 | the new checks are skipped; today's ten patterns and the environment-dump check still run. `secret-command-guard.sh` then shows Mark a warning (`systemMessage`): today it drops what the classifier says on a pass, and by Claude Code's documentation stderr on a pass only reaches the debug log. If the old checks crash too, the command passes, as today (ADR 0039: a broken check must not ban the shell) | the folder search refuses |

## Parked: step A2 (Mark, 2026-12-21)

Mark set this step aside. It is not part of this build, and it needs his approval and a new judges' read before
anybody takes it up. Until then `git -C` commits and pushes keep asking, as today.

**Why:** it would clear 13 of the 135 stops, and in the second and in the third read the judges each time found a new
way for it to change `main` without a question.

What was learned is kept here as it was written. "A1", "A2" and the rule numbers mean the same as above. It was
described as:

> - **Part A (git):** approved by Mark 2026-12-21 as a two-step build. Step A1 is look-ups and fetches plus the
>   two main-branch fixes. Step A2 is commits, merges and pushes on other branches, and starts only after A1 has
>   run cleanly for a few days and Mark says to go on.

### A2: what a later version must answer

All measured by the observability judge in the third read, on throwaway repositories. Each comes with the judge's
suggested fix.

1. **A rewritten `HEAD`.** A line can rewrite the file that says which branch a repository is on, through a git folder
   whose path does not spell `.git`, and then commit or push to `main`. Today asks, A2 passes and `main` moves, for
   `D=$(git -C <feat> rev-parse --path-format=absolute --git-dir); echo 'ref: refs/heads/main' > "$D/HEAD"; git -C
   <feat> commit -m x`. The same with `tee`, `sed -i` and `sort -o`; with `<feat>/.gi?/HEAD` and
   `<feat>/.gi{t,}/HEAD`; through a symbolic link to the git folder; and in a linked worktree of a bare repository
   (`hub.git/worktrees/x/HEAD`). `push origin HEAD` after such a write updated `main` on the server. Fix: a line with
   a change asks if any step writes a file. Cost: 0 of the 13 lines A2 passes, 5 of the 339 older ones, 0 of the 122
   older commit lines.
2. **A path without `--`.** `git -C <feat> commit -m x a.js` (also with `.`, or with `$P` holding a path or `-a`)
   records 60 unstaged lines. `doc-guard` sees only what is staged, and A2 passes. The rule below excludes only paths
   after `--`. Fix: a commit with any word that is not a listed option or its value asks.
3. **`HOME=` on the line.** `HOME=<other>; git -C ~/feat commit -m x` committed to `main` in `<other>/feat`. Fix: a
   line that sets `HOME`, `PATH` or `IFS` asks. The A-R6 table now has this rule for every commit and push; `merge`
   and the other changes of A2 need it too.
4. **File-writing tools on a line with a change.** `tee`, `sort -o` and `sed -i` do the same harm as a redirect, but
   no line A2 passes, new or old, uses them to write. The fix for number 1 takes them off such lines.
5. **The hooks folder.** A line that writes `pre-commit` into a `core.hooksPath` folder and then commits runs it, and
   A2 passes. The fix for number 1 covers one line. Two commands stay open, as today. The global hooks folder on this
   Mac has no part called `.git`.

### A2: rules

**A-R1, the steps.** In step 1, the heredoc asks if it mentions git and another program is on the line; a commit
message may then mention git. In step 2, inside `$(...)`, a change asks, and so does a program off the A-R4 list.

A-R4 as it stood. A1 no longer needs the list of plain tools, because no line with a change passes there:

**A-R4 (old, A2). Mixed lines.** Non-git steps pass if they are on a list of plain text and file-viewing tools, a
`cd`, or a `gh` view command (`pr view|list|checks|diff|status`, `run view|list|watch`, `issue view|list`,
`repo view`). Any other `gh` step asks. A step that runs a shell, or text that mentions git inside another program's
arguments, asks. In A1, any other program on the line passes only if every git step is a look-up or fetch. In A2 it
asks on a line with a change.

- **The plain tools:** `echo printf cat head tail grep egrep fgrep wc cut tr nl comm cmp diff ls stat du file date
  basename dirname pwd realpath readlink test [ [[ true false sleep seq shasum md5 jq column sort uniq sed tee mktemp
  exit`.
- **With one-dash options only.** A plain tool with a `--` option counts as "any other program", because some of those
  start one (`sort --compress-program`). `echo` and `printf` take any text. `awk`, `rg` and `find` are left out for
  the same reason.
- **Steps that run a shell or another command, and ask:** `bash sh zsh dash ksh fish env timeout xargs sudo nice
  parallel ssh docker osascript source .`
- **Writing an ordinary file** passes, by redirection or by a plain tool (`sort -o`, `sed -i`, `tee`), as it does
  today without `-C`.
- **The `.git` rule, from A1 on:** a non-git step or a redirection target that names a path with a part called `.git`,
  in any case, asks.

**A-R8. Step A2 changes on other branches.** `add`, `commit`, `merge`, `rm`, `mv`, `restore --staged`, `cherry-pick`,
`revert` and `push` pass when all of these hold: exactly one `-C` naming an absolute folder (or a variable that the
line's opening sets, see A-R6); that folder is on a branch other than `main`/`master` (case-folded) with no
operation in progress; and no earlier step could switch the branch. A push must be `<remote> HEAD`.
A bare push, `:`, `+`, `--delete`, `--mirror`, `--all` and `--tags` ask.
Anything writing into a `.git/` folder asks (the `.git` rule in A-R4, live from A1).
`<remote> <that folder's own branch>` asks as well: `push.default` or `remote.<name>.push` can send it to `main`. On
throwaway repositories it did so in 28 of 216 combinations of such settings, and `HEAD` in none.

| Change | Options that pass; any other asks |
|---|---|
| `add` | `-A --all -u` |
| `commit` | `-m -F -q --quiet --amend --no-edit --trailer --allow-empty` |
| `merge` | `--no-edit --ff --ff-only --no-ff --no-commit -q --quiet -m` |
| `cherry-pick`, `revert` | `--no-commit --no-edit -m`; for `cherry-pick` also `-x` |
| `rm`; `mv` | `-r -q --quiet --cached`; none |
| `restore` | `--staged` as the first word, then only paths |
| `push` | `-u --set-upstream -q --quiet -v --verbose --progress --no-progress --porcelain` |

**The documentation check stays.** `doc-guard` and `feature-sync-guard` do not see a commit that uses `-C`: a 60-line
commit that `doc-guard` refuses passes once it is written with `-C` (measured), and today's question is the only
moment Mark sees it. So before an A2 commit passes, the check runs both guards through `run-hook.sh`, in the commit's
folder, on the commit step with its `-C <folder>` taken out. If both pass, the commit passes. Anything else asks, with
that guard's message in the question. In `~/.claude` itself `test-marker-guard` still refuses `-C` commits, as today.

Both guards judge what is staged when the check runs. So a commit passes only when it records just that: it is the
first change on its line and names no paths after `--`. **A line that adds and commits asks.** That shape is common:
26 of the 58 `-C` commits in the 72 hours had an `add` earlier on the line. Staging in one command and committing in
the next passes.

The exact spelling of options (A-R2) holds for A-R8 too. A-R8 finds its `-C` folder by the rule in A-R6, and the
changes it lists then leave the list in A-R9. A session on `main` stays refused for
`cd <feature folder> && git commit` in A2 too; `git -C <feature folder> commit` does the same job and passes once A2
is on.

### A2: evidence

Both steps together, with the rules as they stood before A2 was parked:

Measured 2026-12-21 with a throwaway prototype that imports the live lexer and quiet classifier. The last column
is a second run, later the same day, with the lists as written out below.

| Result for the 135 stops | Count | Rules below |
|---|---|---|
| Step A1 rules pass it | 58 (one of these is still stopped by `dependency-guard`, so 57 stops go) | 54 (53 go) |
| Step A2 rules pass it, folder's branch checked | 28 | 13 |
| Step A2 rules would pass it, but the folder no longer exists, so its branch could not be checked | 11 | 0 |
| Still asks | 38 | 68 |

Four of the 58 now ask: one names a `.git` path, one holds an unquoted heredoc, two use `awk` inside `$(...)`. A2
passes fewer mostly because of the documentation rule in A-R8; without it, A2 would pass 24, and 5 more whose folder
is gone. The missing-folder row is empty because its lines now ask for another reason first.

Limits: branches were read on 2026-12-21, not at the time of each stop, and the prototype is not the final code.
Of 3,380 older `-C` commands, 2,838 passed when every folder was assumed to be on a feature branch. A text search
of the 503 that change something found no force push, push to main, or pull request merge.
With the rules below, 2,597 of 3,439 pass (2,258 already in A1). The same search of the 339 that change something,
`add` included, found none either.

### A2: contract

The input also holds `step` (`A1` or `A2`), and `hooks/lib/git_step_lists.py` also holds the lists of A-R8.

- **`step`** is a constant in `git-guard.sh`: `A1` until the A2 pull request changes it. No switch, setting or
  variable sets it.
- **The question of the documentation check** goes out as `ask<TAB><reason>`, so quiet does not silence it.
- **In the flowchart,** the last "no" leads to one more question:

```mermaid
flowchart TD
    D{Only look-ups and fetches?}
    D -->|yes| OK[Go through]
    D -->|no| E{A2 on, known feature-branch folder, documentation check passed?}
    E -->|yes| OK
    E -->|no| ASK
```

### A2: gaps and decisions

- Claude commits or pushes to another session's feature branch without Mark seeing it (A2).
- With `-C` such lines ask (A-R8): files added on the same line as the commit, or named after `--`.

| Question | Default in this card | Other choice | Why the default |
|---|---|---|---|
| `cd <feature folder> && git commit` from a session on `main`, refused today | stays refused, in A1 and A2 | let it pass once A2 is on | nothing new passes silently; `git -C` does the same job |
| `-C` commits in A2 and the documentation check | the check runs in the commit's folder; if it does not pass, ask | let `-C` commits skip it | today's question is the only moment Mark sees them |
| A line that adds and commits with `-C`, in A2 | asks, because the documentation check runs before the add | let it pass unchecked, as 60 of 147 plain commits did in the 72 hours | the check would be a promise it cannot keep. The price: A2 passes 13 of the 135 stops instead of 29. Claude can stage first and commit in the next command |
| A push in A2 | only `<remote> HEAD` | also `<remote> <own branch>` | a git setting can send the second to `main`; 362 of 404 older `-C` pushes used `HEAD` |

### A2: scenarios

The rows of "doubtful lines still ask", without the plain commit, and "a session on main gains no silent commit" hold
with step A1 and with step A2.

```gherkin
Scenario Outline: Mark's third waiting command passes (paths shortened)
  Given a session with quiet off
  When Claude runs <line>
  Then git-guard prints nothing from step <step>
  Examples:
    | step | line |
    | A2 | W=<wt>; git -C "$W" push origin HEAD 2>&1 \| tail -1; cd "$W" && git hash-object docs/x.md |

Scenario: a folder variable that is set only sometimes is not followed
  Given step A2, the session's own folder on main, <feat> on feat/x, and no folder at <missing>
  When Claude runs "[ -d <missing> ] && W=<feat>; git -C "$W" commit -m x"
  Then git-guard asks

Scenario: a commit with -C gets the documentation check
  Given step A2, and <feat> has 60 changed source lines staged and nothing under docs/
  When Claude runs "git -C <feat> commit -m x"
  Then git-guard asks, and the question holds doc-guard's message

Scenario: a line that adds and commits asks
  Given step A2, and <feat> has 60 changed source lines in a.js that are not staged
  When Claude runs "git -C <feat> add a.js && git -C <feat> commit -m x"
  Then git-guard asks
  And once a.js and docs/a.md are staged, "git -C <feat> commit -m x" passes with no question
```

### A2: tasks

No boxes here, so that the card can close without them.

| Part | Branch | Pull request |
|---|---|---|
| A2 | `feature/git-folder-commits` | |

- A2.1 Commits, merges and pushes on other branches, with the documentation check, only after Mark says A1 ran
  cleanly
- A2.2 Replay, sneak attempts, ADR (amends the one from A1.3), update docs
