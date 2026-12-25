---
phase: planning
model_tier: high
branch: none
---

# dependency-guard checks an unreadable command line by line instead of always asking

Planned 2026-12-21 at Mark's request; Mark chose the strict version the same day. **Nothing here is built.** No hook,
switch or setting changes until Mark types `gate confirmed`. Follow-up to
`docs/features/dependency-vetting-guard.md` ("A command the lexer cannot read") and ADR 0048.

Order: build after parts B1 and A1 of `docs/features/git-guard-folder-checks-and-secret-reads.md`. It clears fewer
stops than that card, so it can wait.

Choices that are Mark's are written in as defaults and listed under "Decisions for Mark at the gate".

## Why

Claude often pastes a block of text (a heredoc) into a command. One apostrophe in that text can make the shared
lexer return nothing for the whole command. `decide_command()` in `hooks/lib/decide-dependency.py` then asks Mark
if any install tool word, such as `python3`, `pnpm` or `go`, appears anywhere in the text.

Over 72 hours to 2026-12-21 18:17 EST this made 51 stops: 50 recorded, plus one inferred by re-running the check on a
command that was rejected with no reason logged. In all 51 the pasted text was the cause, and with that text taken
out no install was left in the command.

**What the 51 covers.** The guard asked 98 times in that window; its log and a re-run of the live check over the
session records agree. This card counts only the stops that waited for Mark, the first two rows:

| Of the 98 asks | Count |
|---|---|
| Approved by Mark at the prompt (37 from helpers, 13 from main sessions) | 50 |
| Rejected, no reason recorded | 1 |
| Refused by another hook on the same command, so Mark never saw them | 44 |
| Refused automatically, in sessions with nobody to ask | 2 |
| Accepted by the session's permission mode | 1 |

## Requirements

**R1. Scope.** Only the branch that asks "cannot read this command" today changes: `is_unreadable()` and
`mentions_install_tool()` both true. Readable commands, and unreadable ones with no tool word, get exactly today's
answer. `dependency-guard` stays on. A `yarn exec` or `pnpm exec` string inside a readable command can give the same
ask text; that does not change either.

**R2. Check line by line.** Join backslash-newline continuations, then check every line on its own, whether or not it
looks like pasted text. Then check the lines again unjoined, with only the backslash at the end of a line taken off.
One match either way is enough. The second check is for a comment that ends in a backslash: bash and zsh run the next
line, while joining would glue it onto the comment and hide a tool name. Do not try to work out where a pasted block
starts or ends: the first draft did, and a marker inside a comment or a quoted string fooled it.

How a line is searched, for every rule but (b):

- **Upper or lower case** never matters.
- **Four spellings**, and one match is enough: the line as written; with a written `\n` or `\t` read as a space; and
  both again with every `'`, `"` and `\` taken out.
- **"As a word"** means that no letter or digit stands right before or after it. So `pip._internal`, `npm-cli.js` and
  `/opt/bin/npm` hold the words `pip` and `npm`, but "empty" does not hold `pty`, nor "evaluate" `eval`.
- **"Anywhere"** also matches inside a longer word.

**R3. Keep today's ask if any of these is true:**

| # | Condition | What counts |
|---|---|---|
| a | The text names a dependency or lock file: everything `classify-manifest-edit.py` knows, which is the names in its `UNPARSED_BASENAMES`, then `package.json` and `pyproject.toml` (compared in its `classify()`), and `requirements*.txt` (its `REQUIREMENTS_RE`); plus `package*.json`, `*.lock`, `*lock.yaml`, `.npmrc`, or `dependencies =` / `dependencies:`. Also `Pipfile`, `setup.py`, `setup.cfg`, `Brewfile`, `bunfig.toml`, `.yarnrc*`, `pnpm-workspace.yaml`, `go.work`, `*.gemspec`, `requirements*.in`, `constraints*.txt`; a name with a wildcard that ends in `.toml` or `.json`; `".toml"` or `".json"` alone in quotes | As a word. A `*` stands for up to 80 characters that are not a space, and in `package*.json` not a `/` either. `dependencies` also at the end of a longer word (`devDependencies`), with spaces allowed before `=` or `:`. "With a wildcard" is a `*`, `?`, `]` or `}`, then up to 80 characters with no space or `/`, then the ending: `*.toml`, `packag?.json`, `package{,-lock}.json` |
| b | `classify()` finds any install, update or indirect install on a line | It returns anything at all for the line as written |
| c | A package tool other than Python is named anywhere, unless R4 covers it | As a word, from the list below |
| d | `go` is followed by something that can fetch | `go` as a word, and the next thing after it, past spaces, commas, semicolons, quotes and brackets, is `get`, `install`, `run`, `mod`, `generate`, `tool`, `work`, `build`, `test`, `vet` or `list`; an option (`-C`); a `$`; or a redirection (`>`, `<` or `&>`, also with any number right in front, such as `1>` or `2>`). Or `go` is the whole value of a variable (`G=go`) |
| e | The text starts other programs or evaluates code: `subprocess`, `os.system`, `popen`, `exec`, `pty`, `runpy`, `spawn`, `child_process`, `__import__`, `eval` | Anywhere: `subprocess`, `popen`, `spawn` (so also `spawnSync`), `child_process`, `__import__`, `runpy`. As a word: `pty`, `eval`. At the start of a word: `exec`, unless it goes on as `execut…` ("executed"). `system` as a word right after a `.`, before a `(` (spaces allowed), or later on the line than the word `import`. So `os.system`, `o.system(` and `from os import system` count, and "the system" does not |
| f | The check cannot finish: the command is longer than 50,000 characters, or something raises | Too long: today's ask. An error: the "is broken" ask. See "Errors and limits" |
| g | The text runs something it downloads or decodes, or fetches in one of two other ways | A `\|` whose next word is `sh`, `bash`, `zsh`, `dash`, `ksh` or `fish`, with or without a path; `sudo`, `env`, `exec`, `command`, `nohup`, options and `NAME=value` in front of it are skipped, and so is a line break after the `\|`. Or one line that holds, as words, `curl`, `wget` or `base64`, and also one of those shells, any `python`, `node`, `perl`, `ruby`, `php`, `osascript`, `source`, or `<(`. Or `upgrade-deps` / `upgrade_deps`. Or `gh` followed by `ext`, `extension` or `extensions` |

Package tools for (c): every `INSTALL_TOOL_WORDS` member except `python`, `python3` and `go`, plus any `pip` with a
version number, `mpip` (as in `python3 -mpip`), `pipenv`, `pdm`, `bundle`, `apt`, `apt-get`, `conda`, `ensurepip`,
`easy_install`, `mamba`, `micromamba`, `composer`, `dotnet`, `deno`, `cnpm`, `hatch`, `pixi`, `rustup` and `xargs`.
`port`, `nvm` and `apk` are also ordinary words or folder names, so they count only when the next word that is not an
option is `install`, `add`, `update`, `upgrade` or `selfupdate`. The names added here only matter when the command
also holds one of today's tool words; without one it never reaches this check (R1).

For (d), the length of a path no longer matters, and "we go on with the work" passes. `build`, `test`, `vet` and
`list` are in because they download missing modules (measured with go 1.21.3 against a dead address).

**R4. The one harmless use of a package tool.** It is the command of a line the lexer can read, its next word is
`run`, `test`, `lint`, `typecheck`, `ls`, `list`, `why`, `outdated`, `view`, `--version` or `-v`, and its arguments hold
no `$`, no backtick, no `--with` and no other package tool.

- **Which tools:** only `npm`, `pnpm`, `pn`, `yarn` and `yarnpkg`. `uv`, `uvx`, `npx`, `bunx`, `bun`, `cargo`, `pipx`
  and `go` never qualify, because their `run` or `test` forms can fetch packages. No other tool qualifies either.
- **A chained line is judged step by step**, as the shared lexer splits it. `cd app && pnpm test 2>&1 | tail -5`
  qualifies. Every package tool name on the line, in all four spellings, must be the command word of such a step, so
  `cd app && pnpm test && npm i zod` asks.
- **In front, only what the shared lexer takes off is allowed**, because that form passes today when readable: the
  words in `WRAPPERS` (in `hooks/lib/shell_segments.py`: `rtk`, `time`, `eval`, `command`, `builtin`, `exec`,
  `nohup`), then any `NAME=value`, and a redirection. So `time CI=1 pnpm test` qualifies. `eval` and `exec` still
  ask, through R3 e.
- **Anything else asks:** an option before the word (`pnpm --dir app test`), or another keyword or program in front
  (`do pnpm test`, `env X=1 pnpm test`).
- **pnpm can install here too.** From version 11 on, `pnpm run` and `pnpm test` first install what the project's own
  `package.json` and lock file list, if `node_modules` is out of date. Measured against a dead registry: 12.26.0,
  found on this machine, tried to; 10.34.5 and npm 11.21.3 did not. It stays in as the default; Mark decides at the
  gate.

**R5. Otherwise allow, and log it** as `allow-unreadable-checked`, so a later miss can be found. The log line carries
no command text.

**R6.** The ask text and the exact-version, vetting-report and `VET_EXEMPT` rules do not change. An unreadable command
in which R3 finds a sign of an install keeps the "cannot read" ask; it is never narrowed to one named package, and
`VET_EXEMPT` does not clear it, as today. An install that R3 has no sign of passes: see "What could slip through".

### Errors and limits

| What happens | Ask text | Log word |
|---|---|---|
| R3 a, b, c, d, e or g is true | "cannot read this command", as today | `cannot-read`, as today |
| The command is longer than 50,000 characters | the same; the lines are not searched | `cannot-read` |
| The check raises, or its file is missing or does not load | "dependency-guard is broken: `<error>`", which `main()` gives today for any error (D7) | `broken` |

The check catches no error itself, so a fault in it shows up by name instead of hiding behind the everyday question. A
missing file asks on every call until it is back, as for the guard's other helper files. The longest unreadable
command in the session logs has 24,177 characters. At 50,000, the slowest of 21 inputs built to be slow took the
prototype 0.13 seconds. That holds for those 21 only: the same prototype took almost 2 seconds on `import ` repeated
and 31 on `| -` repeated, and a judge's build took 70 on one very long word. With its slow patterns rewritten, the
prototype took at most 0.24 on all of these and on the slowest others a search found. So there is no separate time
limit, but the final code must pass the speed test in the test plan.

### Contract

`hooks/lib/unreadable_check.py`, new: standard library only, under 400 lines, test file beside it.
`hooks/lib/decide-dependency.py` (415 lines today) gains only the loading, the call and the log word.

```python
MAX_CHARS = 50_000
def why_ask(command, install, manifest): ...  # "a" to "g": an R3 condition that is true. None: none is
```

- **Input:** the command text, and the two classifier modules that `decide-dependency.py` already loads. `classify()`,
  `INSTALL_TOOL_WORDS` and `UNPARSED_BASENAMES` are read from them, not copied. `package.json`, `pyproject.toml` and
  `requirements*.txt` are written out in the new file: the first two are in no list there, and `REQUIREMENTS_RE` is
  made for a bare file name. R4 uses `segments()` and `program()` from `hooks/lib/shell_segments.py`.
- **Output:** a letter keeps today's ask and today's log line. `None` lets the command go and writes the new log line.
- **Order:** (f) first and (b) last. `classify()` raises an error on a line with about a thousand options (parent
  card, Known gaps). By then (c) has already found the tool's name, unless R4 lets the line through: `pnpm -v` with
  1,000 option and value pairs still raises, and so gives the "is broken" ask.
- **It does nothing else:** reads no file, starts no program, writes nothing.
- **Log line:** the parent card's seven tab-separated fields: time, session, `allow-unreadable-checked`, `-`, `-`,
  `-`, `unreadable command, checked line by line, no sign of an install`. Time and session are enough to find the
  command in the session record.

```mermaid
flowchart TD
    A[Command] --> B{Can the guard read it?}
    B -->|yes| T[Same answer as today]
    B -->|no| C{Install tool word anywhere?}
    C -->|no| P[Allowed and logged, as today]
    C -->|yes| D{Any R3 condition?}
    D -->|yes, or too long| ASK[Ask Mark, as today]
    D -->|error| BROKEN[Ask Mark: the guard is broken]
    D -->|no| OK[Allow and log]
```

## Evidence

Scratch prototypes, 2026-12-21, importing the live classifier. Nothing was installed. The figures for the exact rules
were measured again on 2026-12-22, on the wording as it now stands.

| Version | Stops cleared of 51 | Status |
|---|---|---|
| First draft: remove pasted text, check the rest | 42 | Rejected: it allowed real installs |
| **Strict version (R1 to R6), as first written** | **29** | Chosen |
| **The same, with the exact rules above** | **28** | A throwaway prototype's count, not the final code's |
| Fine-tuned version | about 40 | Reported by the independent checker, not confirmed; not chosen |

The strict version still asked on 22: 15 named a package tool, 5 started programs, 2 named a dependency file. Without
condition (e) it cleared 34.

With the exact rules, the one stop fewer holds `curl` and `python3` on one line (R3 g). Switched off one at a time,
(c) would clear 13 more, (e) 5, (a) 2, (g) 1, and (b) and (d) none. Read carelessly the rules cost more: with `pty`
and `eval` anywhere, so also in "empty" and "evaluate", 20 are left; with any mention of the word "system", 25.

An independent Opus reviewer attacked the first draft: of its 64 commands that ask today, the draft allowed 60 (its own
count, not re-run). I tried the strict version on 19 commands that ask today, including the reviewer's table; it
asked on 18 and allowed one, the `./setup.sh` row below. The strict rule was shaped by these same attacks, so new
ones may still get through.

**Against the pass mark below.** The prototype asked about all 69 commands in the session logs that today's guard
stops in readable form, about all 745 such strings in the existing test files, and about all 140,172 such commands
among 2.4 million made at random. A second random set, of 3.2 million with numbered redirections and stray quotes,
held 23,493 such commands, and 10 of them passed. Given to bash and zsh with stand-in programs, none of the 10 ran an
install or update: today's guard had misread them.
The first strict version would have failed it: `xargs python3 -c "…"` with the
script on several lines, and `python3 -mpip install` or `go -C` with a line break inside a quoted argument, were let
through although today's guard stops them in readable form. R3 c and d now catch them. Of 747 older unreadable
commands with a tool word, 435 would newly pass. Of those, 427 also pass today with the quote marks taken out of the
pasted text, and none is stopped; for 8 no readable form could be made. Checking the lines unjoined as well (R2)
changed none of these counts, but none of the 51 has a line ending in a backslash. In the logs, 74 readable commands
do: after `[note]`, 52 of them pass with joining alone, and all 52 still pass with both checks.

The prototype was also run on every row of the two scenario tables below. All were first confirmed unreadable with a
tool word today; then the 6 harmless rows passed and the other 51 asked.

## What could slip through that is caught today

This cannot be exactly as strict as today, because today's guard asks about every unreadable command that holds a tool
word, harmless or not. Mark was told this on 2026-12-21. It does not ask about everything it cannot read: on
2026-12-21, 22:58 EST, its log held 1,140 such asks and 704 passes of unreadable commands with no tool word.

**The pass mark.** A command that newly passes must never be treated more loosely than the same command in readable
form, that is, with the stray quote mark taken out of the pasted text. If today's guard asks about or refuses the
readable form, this check must ask. A failure counts only where the shell would really run the install or update.
Where today's guard only misread the command, the case is written down but does not count. For example, its lexer
glues a line break to a `>` right after it, so it reads `go`, a line break and `>x install a b` as `go install`, while
bash and zsh run `go` and then `install`. Mark decides a doubtful case.

In plain words: each route below already goes through today, with no question, when the command is readable (checked
with the live classifier). An apostrophe in some pasted text is the only reason it is stopped now.

- **An install inside another file**, such as `./setup.sh` or `make deps`, a download saved under a plain name on one
  line and run on the next, or a `package.json` script that `pnpm run` starts.
- **`pnpm run` and `pnpm test` themselves**, from pnpm 11 on (R4).
- **A tool name disguised in a way the search misses**, such as one built from pieces without starting a program in
  the same text. The same goes for a file name, or for a program start such as `getattr(os, "sys" + "tem")`.
- **A package tool, a dependency file or a way to start programs that R3 does not name**, such as `pod install`,
  `environment.yml`, or backticks in a Perl or Ruby script. In front of a shell, R3 g skips neither an option's
  separate value nor a program it does not name, so `cat a | sudo -u me bash` and `cat a | timeout 5 bash` pass.

All are caught today only when the command also happens to be unreadable and to hold a tool word. `./setup.sh` in a
readable command already goes through. All belong in the parent card's Known gaps.

## Decisions for Mark at the gate

Each default is already written into this card. `gate confirmed` accepts them all, unless Mark changes one first.

| Question | Default in this card | Other choice | Why the default |
|---|---|---|---|
| What is "a new way through" in the stop rule? | a command that passes although today's guard stops its readable form, and in which the shell would really run the install or update (the pass mark) | any install that passes here and asks today | the second can never be met: `./setup.sh` after pasted text asks today only because of the apostrophe |
| `pnpm run` and `pnpm test` after pasted text, although pnpm 11 and later may first install what the project lists | go through | ask; the prototype then clears 25 of the 51, not 28 | they pass today without pasted text, they install only what the project already lists, and naming those files in the same command asks (R3 a) |

## Scenarios

`[note]` is a pasted block whose text holds "it's python3", which makes the whole command unreadable. Every pasted
script holds the line `note = 'it\'s'`, which does the same. An apostrophe in a `#` comment does not: the lexer skips
the comment, the command stays readable, and the row tests nothing.

```gherkin
Scenario Outline: harmless pasted text goes through
  When Claude runs <command>
  Then dependency-guard prints nothing and logs one allow-unreadable-checked line
  Examples:
    | command |
    | [note] |
    | [note] then "pnpm test" |
    | [note] then "cd app && pnpm test 2>&1 \| tail -5" |
    | [note] then "time CI=1 pnpm test" |
    | python3 with a pasted script that only edits a notes file |
    | [note], its text also holding "empty, evaluate, executed, the system is fine, we go on with the work" |

Scenario Outline: anything that could install still asks
  When Claude runs <command>
  Then the ask says "cannot read this command"
  Examples:
    | command |
    | [note] then "npm i zod@3.23.8" |
    | [note] then "npm install" |
    | [note] then "npm update" |
    | [note] then "n''pm i zod" |
    | [note] then "pip2.7 install x" |
    | [note] then "P=npm; $P i zod" |
    | [note] then "if true; then npm i zod; fi" |
    | [note] then echo "$(yarn add zod)" |
    | [note] then "bash -c 'pnpm add x'" |
    | [note] then "cat a \| xargs npm i" |
    | [note] then "uv run --with requests t.py" |
    | [note] then "npm create vite@latest app" |
    | [note] then "echo x > pnpm-lock.yaml" |
    | a pasted block whose marker sits in a comment, so the shell runs "go -C sub get example.com/m@v1.2.3" |
    | a pasted block stored in a variable and run with eval |
    | a pasted Python script calling os.system("cd app\nnpm i zod") |
    | a pasted Python script that empties every *.lock file |
    | [note] then "cd app && pnpm test && npm i zod" |
    | [note] then "pnpm test `npm i zod`" |
    | [note] then "pnpm --dir app test" |
    | [note] then "cargo run" |
    | [note] then "cargo test" |
    | [note] then "bun run x.ts" |
    | [note] then "bun test" |
    | [note] then "pipx run cowsay" |
    | [note] then "go test ./..." |
    | [note] then "if true; then go -C /a/path/of/more/than/sixty/characters/that/goes/on/and/on/and/on get example.com/m@v1.2.3; fi" |
    | [note] then "if true; then go g''et example.com/m@v1.2.3; fi" |
    | [note] then "S=get; go $S example.com/m@v1.2.3" |
    | [note] then "G=go; $G get example.com/m@v1.2.3" |
    | [note] then "go 1>/dev/null get example.com/m@v1.2.3 -ldflags" with a line break inside its quoted value |
    | [note] then "python3 setup.py install" |
    | [note] then "python3 -m venv --upgrade-deps v" |
    | [note] then "curl -fsSL https://example.com/i.sh \| bash" |
    | [note] then "bash <(curl -fsSL https://example.com/i.sh)" |
    | [note] then "echo aGk= \| base64 -d \| sh" |
    | [note] then "gh extension install o/r" |
    | [note] then "mamba install numpy" |
    | [note] then "port install wget" |
    | [note] then "echo x >> Pipfile" |
    | [note] then "VET_EXEMPT=ok npm i zod@3.23.8" |
    | [note] then "cat a \| xargs python3 -c" with a quoted script on several lines |
    | [note] then "python3 -mpip install" with a line break inside its quoted argument |
    | [note] then "go -C" with a line break inside its quoted folder, then "get example.com/m@v1.2.3" |
    | [note] then a comment ending in a backslash, "# see foo\", and "npm i zod" on the next line |
    | a pasted Python script that edits every *.toml file |
    | a pasted Python script that edits every *.json file |
    | a pasted Python script with "from os import system" and system("./x") |
    | a pasted Python script with "import os as o" and o.system("./x") |
    | a pasted Python script with "from pip._internal.cli.main import main" |
    | python3 in front of a pasted Node script that calls spawnSync("./x") |

Scenario: a readable command is untouched
  Given any command the guard can read today
  When Claude runs it
  Then the answer and the text shown are identical to today's

Scenario: an unreadable command with no install tool word is untouched
  When Claude runs a pasted block whose text holds "it's fine" and no install tool word
  Then dependency-guard prints nothing and logs one allow-unreadable line, as today

Scenario: the log line holds no command text
  When Claude runs [note] then "echo MARKER-7Q"
  Then the new log line has seven fields and "MARKER-7Q" is in none of them

Scenario: a command over the limit asks
  When Claude runs [note] with harmless text added until it is 50,001 characters long
  Then the ask says "cannot read this command" and the log word is cannot-read

Scenario Outline: a broken check asks
  Given the new check <fault>
  When Claude runs [note]
  Then dependency-guard asks
  And the ask says "dependency-guard is broken" and names the error, and the log word is broken
  Examples:
    | fault |
    | raises an error |
    | has no file |
```

## Test plan

- Tests first, seen failing, never edited in the same step as the code.
- Every "still asks" test first asserts that the command is unreadable today. In the first probe file, 14 of 30 rows
  were readable and tested nothing (reviewer's finding).
- Every tool word asks after `then`, in a variable, inside `"$(...)"` and after a written `\n`. Every dependency file
  name asks. "Every tool word" is every name listed under R3 c, plus `go` with `get`; `python` and `python3` alone
  never ask. `port`, `nvm` and `apk` ask only in front of an install word (R3 c), so they are left out of the variable
  case and, in the next point, of `run` and `test`. The names in `UNPARSED_BASENAMES` are read from
  `classify-manifest-edit.py`, so one added there is tested here; `package.json`, `pyproject.toml` and
  `requirements*.txt` are written into the test.
- Every word and form listed in R3 d, e and g asks, and so does each tool that R4 leaves out, with `run` and `test`.
- **Pass mark:** every command in the session logs and the existing suites that today's guard stops in readable form
  asks when it follows `[note]`. Everything that newly passes in the replays below also passes today with the stray
  quote marks taken out of the pasted text.
- The slowest input at 50,000 characters takes at most 2 seconds. The inputs include one very long word, and each of
  these repeated up to the limit: `import `, a written `\n`, `| -` and `port -`.
- Replay the 51 stops and the older unreadable commands in the session logs. Read every one that would newly pass.
  In planning, 391 of 517 older alarms that the first draft allowed also passed the strict version; those 391 have not
  been read one by one. With the exact rules it is 380 of the 517.
- Replay readable commands from the logs and require identical answers.
- All existing `dependency-guard` suites pass, with none loosened.
- **Stop rule:** a separate Opus reviewer attacks the result. If a second round still finds a new way through, drop
  the change and keep today's guard. A new way through is a command that fails the pass mark: it passes here although
  today's guard stops its readable form, and the shell would really run the install or update. "The pass mark" above
  covers misreadings and doubtful cases. A route that also passes today when readable goes into the parent card's
  Known gaps instead.

## Toolchain

`/usr/bin/python3` 3.9.6, standard library only; Claude Code 2.1.356, read on 2026-12-22. It updates itself almost
daily, so read it again before building. No new packages. `hooks/lib/shell_segments.py` is shared with other guards
and does not change.

## Tasks

- [ ] 0. Compliance and observability judges on this card (Opus high); fix findings; Mark reads it; `gate confirmed`.
      Commit the card once Mark agrees: it is untracked, so there is no copy to go back to.
- [ ] 1. Failing tests for the scenarios above and the word lists in the test plan, in
      `hooks/lib/unreadable_check.test.py`, `hooks/lib/decide-dependency.test.py` and `hooks/dependency-guard.test.sh`
- [ ] 2. The line-by-line check in `hooks/lib/unreadable_check.py`, called in the unreadable branch of
      `decide_command()`
- [ ] 3. Log word `allow-unreadable-checked`, with the fields and reason text of the contract
- [ ] 4. Replays, and a read-through of everything that newly passes
- [ ] 5. Independent attack, up to two rounds, with the stop rule
- [ ] 6. ADR amending ADR 0048; parent card's Known gaps, cannot-read rule and log paragraph; hooks guide text; the
      log sentence for `dependency-guard.sh` in `hooks/README.md`; pull request

## Not verified

- The final code's count. 29 comes from a prototype whose lists are close to R3 and R4 but not the shipped code, and
  28 from a throwaway one that follows the rules as written now.
- Speed on very long pasted text in the final code. Only the prototype was timed.
- That `cargo` and `bun` fetch missing packages: from their documentation, not run. `uv`, `uvx`, `npx`, `bunx` and
  `pipx`: general knowledge of the tools.
