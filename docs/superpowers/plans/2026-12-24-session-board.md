# Session Board Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan
> task-by-task, with the changes listed under "How this plan is run". Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A private page on Mark's phones with one card per Claude Code session, the most important first, that changes when
a session, a feature card or a pull request changes.

**Architecture:** A small Python server on the Mac listens on the loopback address only, and `tailscale serve` passes it on
inside his private network. A changed file rings a bell; `claude agents --json`, `git` and `gh` give the answers; pure rules
turn the answers into one object; a stream pushes that object to every open page. GitHub's bell and Claude's ranking come
last, each on its own, after the board works without them.

**Tech Stack:** `/usr/bin/python3` 3.9.6, standard library only (every suite also passes on Python 3.14.6); bash 3.2.57;
`/usr/bin/jq` 1.7.1-apple; `gh` 2.96.0; launchd; Tailscale serve; one page, joined from a few files when the server starts, without a build step; headless Chrome for
the page tests.

**Spec:** `docs/features/session-board.md` (blob `41dc13f3`; new since 2026-12-27, for
two rulings of Mark: Contract 9 "Connection", the 3 seconds, and the page's script in files of its own) with
`docs/decisions/0059-the-session-board-wakes-only-on-change-and-github-rings-an-empty-bell.md` (blob `11788ac4`). Both are
final. "Contract 1" to "Contract 9" below are the spec's sections. Where this plan and the spec differ, the spec wins and the
plan is the bug.

---

## How this plan is run

- **Who does what.** Helpers write tests and code: Sonnet at high effort, one at a time, inside the session
  (`"$HOME"/.claude/panes/dispatch-pane-agent.sh set-policy inline`, once per session). Reviewers and judges: Opus at high
  effort. The main session checks every report itself, then stages and commits. A helper never stages or commits.
- **What a helper gets:** this plan's "Global Constraints", its own task or part, the "Interfaces" blocks that task names,
  and the spec sections the task names. Nothing else has to be read.
- **One review per task** by a fresh Opus reviewer on that task's diff: does it do what the spec says, and is the code sound?
  Task 4 is long and gets two, after part C and after part F.
- **Tasks 1 and 2 only measure.** They can end the project. Nothing of Task 3 starts before Mark has seen their results.
- **Three shipping steps,** each its own branch and pull request: Tasks 3 to 9, Task 10, Task 11. "Closing a shipping step"
  at the end of this plan says how each one ends.
- **⏸ marks a point where work stops until Mark has answered.** Pushes, pull requests, merges, costs and new services each
  need his OK at that point; an earlier OK never covers a later one.

## Global Constraints

Every helper gets this section word for word.

**The spec and the scope**

- Never edit the spec's rules. If it looks wrong, contradicts itself or leaves out something you need, stop and report it.
  The main session then says "GATE: Spec change needed" to Mark. Do not work around it.
- Standard library only. Nothing is installed. If the dependency guard fires, something is wrong: stop.
- **This repository is public.** No real session, project, repo, account or person's name, no pull request number, no home
  path, no `.ts.net` address and no topic in any file, test, fixture or commit message. Use the spec's examples:
  `phone layout`, `search filters`, `example/watched-repo`, `desk.example.ts.net`, `you@example.com`.
- **Nothing private in the log, in an error that is logged, or on standard error:** no session or card name, folder, branch,
  focus note, topic, or text from Claude, GitHub or ntfy. An unexpected error is logged as its type, file name and line
  number.

**The code**

- Python 3.9.6: no `match`, no `X | Y` types, no newer library calls. Each Python file in `session-board/` stays under 400
  lines, a test file under 800. Named constants, early returns, small functions, a header comment that says what the file is
  for.
- Values are not changed in place: a function returns a new dict or tuple and leaves its argument as it was.
- Commands start by full path with a list of arguments, never through a shell, each with the time limit of Contract 4.
- A function that needs the time takes `now` (epoch seconds) or a clock. It is the wall clock (`time.time`), because the Mac
  sleeps. Tests use a fake one.
- `hooks/dashboard/` holds a `server.py` of its own. So `hooks/lib` and `hooks/dashboard` are **appended** to `sys.path`,
  never inserted at the front.

**The tests**

- Each suite is a plain script in the house style: `@test("name")` functions, `expect(condition, detail...)`, a last line
  `<label>: N passed, M failed`, exit 1 on any failure. Test names are the ones in this plan, word for word.
- Run each suite with `-I` on both Pythons:
  `for py in /usr/bin/python3 /opt/homebrew/bin/python3.14; do "$py" -I session-board/stage.test.py; echo "rc $?"; done`
- A test touches only folders from `tempfile.mkdtemp()`. The real `~/.claude`, `~/.local/state`, launchd, Tailscale, GitHub
  and ntfy are never touched. Fixture repos get `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1` and an identity in
  their environment, because this Mac has a git hook of its own.
- **The loop, for every part of every task.** Tests and code are separate steps, never one edit:
  1. Write the tests of the part's table, nothing else.
  2. Run them and see them fail for the right reason.
  3. Write the code. Do not touch a test. If a test looks wrong, stop and report.
  4. All green on both Pythons. A suite marked **(time)** also runs ten times in a row, all green:
     `for i in 1 2 3 4 5 6 7 8 9 10; do /usr/bin/python3 -I <suite> >/dev/null || echo "run $i RED"; done`
  5. For each line under "Break on purpose": note the file's `shasum`, make that break, run the suite, see the named test
     turn red, put the file back, and check that the `shasum` is the same as before. Do the same for every other check you
     wrote.
  6. Report: files, pass counts on both Pythons, each break with the test that caught it, and anything unclear.
- **Main session, after each report:** read the diff, run the suites again, `git add -- <files>`, run each suite that has a
  partner file once more (this writes the receipt that the commit guard asks for), tick the box or add a one-line note in the
  feature card, and commit the code and the card together: `git commit -F <message file> -- <paths>`, with the session's
  attribution lines.

**The shell**

- Never `git -C`: `cd` into the worktree and run plain commands. Create files with the Write tool, not with heredocs.
- The words `os.environ` and `process.env` in a Bash command are refused by a guard, also inside quotes. Use
  `os.getenv("NAME")`.
- A fake token or key in a test is built at run time (`"x" * 32`), or the secret scan may refuse the file.

## Review Focus

What the spec implies but no test in its list covers, most likely to bite first. Each has a test in the task that owns the
code.

1. **A process that is already gone.** Watching it fails at once, which counts as a bell; if every new watch rang again, the
   board would read in an endless loop. It must ring once. → 4C
2. **Claude Code changes the shape of its session list.** If no line of a non-empty answer fits, that is a failed read with a
   banner, not "all sessions have ended", which would empty the page and drop pins. → 4D
3. **He flips between the board and another app.** Each return opens a new stream. A closed one must free its place at once,
   not at the next heartbeat, or the ninth flip is refused. → Task 5
4. **A feature card with a code fence that is never closed.** The steps below it must still count, or finished work turns
   gray while a step is left. → Task 3
5. **The Mac slept for hours.** The first moment after it wakes brings one read of each kind, not a backlog. → 4F

## Files

The spec names nine Python files and a limit of 400 lines each. The reads, the clock and the model do not fit in that, so
more files are added; they are marked *(added)*.

| File | Task | What it is for |
|---|---|---|
| `session-board/stage.py` | 3 | Pure rules of Contract 1: a feature card's text, stage, line, time, pull request, merge count |
| `session-board/order.py` | 3 | Pure rules of Contract 3: groups, pins, a drop |
| `session-board/testkit.py` | 3 | Shared by the suites; not a suite |
| `session-board/store.py` | 4A | `config.json`, `state.json`, the judges folder, `board.log` |
| `session-board/links.py` *(added)* | 4B | Pure rules of Contract 2: which session, which feature, "Check link", which copy |
| `session-board/watch.py` | 4C | The bell: files, folders and process ends |
| `session-board/collect.py` | 4D, 7 | Every read on this Mac, and the judge hook check |
| `session-board/github.py` *(added)* | 4D, 10 | The one request to GitHub |
| `session-board/view.py` *(added)* | 4E | The one place that writes what a browser may see |
| `session-board/model.py` *(added)* | 4E | What the board knows, without files, commands or a clock |
| `session-board/when.py` *(added)* | 4F, 10, 11 | Pure: what is wanted and when it is due (wishes, the backup clock, GitHub's gap, late bells) |
| `session-board/reads.py` *(added)* | 4F, 7 | Every read as one tuple, and the answer that counts if one raises |
| `session-board/bells.py` *(added)* | 4F | What is watched, what a ring means, and a dead watcher that is started again |
| `session-board/desk.py` *(added)* | 4F, 10, 11 | The one lock: the board, its health, saving, the object, who hears of it |
| `session-board/engine.py` *(added)* | 4F, 7, 10, 11 | Which bell causes which read, in which order |
| `session-board/engine_kit.py` *(added)* | 4F | The fake machine and clock of the engine's suites; not a suite |
| `session-board/wire.py` *(added)* | 5 | The bytes from and to one page, the time limits, and when that page has gone |
| `session-board/checks.py` *(added)* | 5 | Contract 6's table: is this request his, and what does it ask |
| `session-board/server.py` | 5 | The routes, the streams, start-up |
| `session-board/server_kit.py` *(added)* | 5, 6 | The fake engine, a server on a free port and the client of the server's and the page's suites; not a suite |
| `session-board/page_kit.py` *(added)* | 6 | Chrome, the clock, the gate between page and server and the builders of the page's suites; not a suite |
| `session-board/index.html` | 6, 10, 11 | The page: head, style, markup |
| `session-board/page_words.js`, `page_draw.js`, `page_note.js`, `page_live.js`, `page_moves.js`, `page_menu.js` | 6, 10, 11 | The page's script, in parts |
| `session-board/moves_kit.py` *(added)* | 6 | Finger, mouse and menu of the two suites of part 6B; not a suite |
| `session-board/page_join.py` | 6 | Puts the parts into the page |
| `hooks/board-judge.sh` | 7 | Marks a running judge |
| `session-board/board.sh`, `session-board/launchd/local.session-board.plist.template` | 8, 10 | `setup`, `on`, `off`, `status` |
| `session-board/ping.py` | 10 | GitHub's bell |
| `session-board/rank.py` | 11 | Claude's ranking |
| `session-board/fixtures/*.json` | 1, 2, 7 | Real answers, scrubbed, that the tests build their fakes from |

Each `X.py` or `X.sh` has a suite `X.test.py` or `X.test.sh` beside it, except `testkit.py`, `engine_kit.py`, `server_kit.py`, `page_kit.py`, `moves_kit.py` and the six files that
are tested through other suites: `when.py`, `reads.py`, `bells.py`, `desk.py` through the three of the engine, `wire.py` and `checks.py`
through the two of the server. The commit guard does not know that, so after a change in one of them run those suites by hand. Suites without a partner file are `engine_failures.test.py`,
`engine_retry.test.py`,
`store_failures.test.py`, `watch_failures.test.py`, `collect_run.test.py`, `model_scenarios.test.py`,
`engine_live.test.py`, `server_live.test.py`, `page.test.py`, `page_connection.test.py`, `page_moves.test.py`, `page_menu.test.py`, `judge_hook.test.py` and `rank_engine.test.py`: the commit guard
never asks for them, so run them by hand before every commit that touches their code.

Changed: `settings.json`, `hooks/switch-rules.conf`, `hooks/catalog.json`, `hooks/dashboard/catalog.test.py`,
`hooks/run-hook.test.sh`, `docs/hooks-guide.md` (generated), `hooks/README.md`, `panes/inprocess-agents.conf`, `README.md`,
the feature card, ADR 0059.

## Settled before the build

| Open point | Answer | Test |
|---|---|---|
| Which field of a session's file holds the word `shell` | The one Task 1 records. Fake files are copies of Task 1's recorded files with other values, never typed by hand, so a wrong field turns a test red. (A look on 2026-12-24 saw the word in `status`. That is what to expect, not the source.) | 4D: "session file: Task 1's recorded file says that a command still runs" |
| He keeps a pick a second time while the folder names nothing | `over` becomes null, as Contract 2 defines it, so the same planning card asks again. "Does not bring it back" holds for the last time he kept or chose | 4B: "check link: kept again while the folder names nothing, the same planning card asks again" |
| "Keep this link" from a menu that was opened a while ago | It answers what the board knows when the request arrives. The page offers it only if the card asked when the menu opened | 4E: "keep: it answers what the board knows now"; 6B: "menu: Keep is there only if the card asked when the menu opened" |
| The word turns to or from `shell` without a ring while the list still says `busy` | That is a changed status that no bell announced: the banner comes | 4F: "bell: the word shell that comes or goes without a ring raises the banner" |
| A folder on no branch (detached) | git has answered: there is no current branch, so no second pull request, and the branch from before is not used | 4D: "folder: a detached checkout has answered, and has no branch"; 4F: "folder: a detached checkout forgets the branch from before" |
| Which order ends a pick | What the folder named last decides, not what he picked | 4B: "pick: a card the folder named by a change before he picked does not end the pick on its own branch" and "pick: if the folder had named nothing, the first branch of a card ends it" |
| Does "Keep this link" end the reset notice | No, and neither does releasing a pin. A drop, a link choice (a name, "No card" or "What the folder says") or a saved note does | 4E: "reset notice: what ends it and what does not" |
| `1` and `0` as `card` | Refused with 400; only real `true` and `false` pass (`type(value) is bool`). `true` on a card without a link answers ok and changes nothing | 5: "link: 1, 0, 1.0 and 0.0 are not true and false" and "link: true on a card without a link changes nothing" |
| He picks a planning card while the folder is still on the old merged branch | **The spec settles it:** that card names no branch, so the folder's branch finds the old pull request, and T5 adds its tag. The card says "Planning" and "PR merged", although that pull request belongs to the old feature. Changing it needs a spec change, so it is built as written and listed for Mark | 4E: "pull request: a picked card that names no branch shows the one of the folder's branch" |

## Decisions the spec leaves open

Each is Claude's pick. Mark can overrule any of them before Task 3 starts.

| Decision | Why |
|---|---|
| The default branch is always `main` | Contract 2 already says `origin/main` |
| `phase:` and `branch:` count once, the first time they stand in the header | The spec says nothing of a second one |
| The board reads the sessions and folders once when it starts; GitHub waits for a page or a ping | It has to know what to watch |
| A list in which no line fits is a failed read; a single odd line is left out | See Review Focus 2 |
| The first time is not "a change"; a card that appears later counts from when the board saw it | Contract 1, "Times" |
| Pins that no longer fit are placed from the bottom up. If a number from beyond the list needs the place of a pin inside it, that pin moves up one | The spec says "holds that place" and "in the order of their numbers". In this one case the two disagree, and the order wins |
| A dropped card's number is its place in the list he saw, also if a card above it has gone since | The same result as if the drop had come first |
| "Missed pings today" is kept in memory only, and counts from 0 after a restart | `state.json` has no field for it |
| A stream that closes is noticed at once, by watching its socket | See Review Focus 3 |
| Only a pinned card shows the pin mark | It is a place number, and an unpinned card has none |
| The server makes the judges folder when it starts; `board.sh off` removes it | One owner; the hook does nothing without it |
| `board.sh` starts the `server.py` that lies beside it. From `~/.claude/session-board/` that is the path in the template | So Task 9 can test the real script before the merge |
| `board.sh status` takes the five marks from the log, not from the server | Opening a stream for them would count as an open page and could start a ranking |
| `board.sh setup` refuses a first folder that is not a main checkout, and keeps `"ranking": false` on a second run | Folders in the wrong order would leave every card without a feature |
| launchd's standard output and error go to `/dev/null`; the program logs its own errors, without their text | A traceback can quote a session name |
| The page says "1 needs you" for one card, and "Sessions have not been read yet" before the first read | The spec gives only the plural, and "Nothing needs you" would be a guess |
| The row for port 8424 is written in Task 1, not in Task 8 | The spike is the first to use the port, and the registry asks for the row in the same session |

## What Mark does, in order

| When | What |
|---|---|
| Before Task 1 | Read this plan, then type `gate confirmed` |
| Task 1 | On both phones, open the Tailscale app and sign in with the account the Mac uses; on the iPhone you can also turn on "VPN On Demand" in its settings |
| | On login.tailscale.com, open Machines, click the three dots beside the Mac, and choose "Disable key expiry" |
| | ⏸ Say OK to: the page served on the private network, a first message to ntfy.sh, and a few small Claude calls |
| | On each phone, open the address Claude gives you, tell Claude what the browser asks, and lock the phone for 5 minutes when asked |
| | ⏸ Say OK to pushing a throwaway branch and opening a draft pull request in the watched repo (it also starts that repo's normal checks, a few cents) |
| | On GitHub, merge a pull request you want merged anyway, while the test page is open |
| | ⏸ Say OK to closing the draft and deleting its branch |
| Task 2 | ⏸ Say OK to four small Claude calls (about 9,000 tokens together); decide if one takes more than 5,000 |
| | ⏸ Read the results of Tasks 1 and 2, and say whether the project goes on |
| Task 7 | ⏸ Say OK to one small Claude call (it shows what the judge hook receives) |
| | ⏸ Say OK to correcting the sentences that call the judges "always paned" (Task 7, step 9), or leave them |
| Task 9 | Run `board.sh setup` with the two folders, then open the page on both phones and add it to the Home Screen |
| | ⏸ Say OK to a few throwaway sessions on the smallest model for the check list |
| | Pick the feature for each card that says "No card linked", then go through the check list with Claude |
| | ⏸ Say OK to the push and the pull request; read it on GitHub and press Merge |
| | ⏸ Say OK to pulling it into the live folder, with your settings backed up first |
| | On the hook dashboard, switch the judge hook off, look at the page, and switch it on again |
| Task 10 | In your own terminal, run the `gh secret set` line that Claude gives you (it reads the topic from a file and shows nothing) |
| | ⏸ Say OK to the workflow's pull request in the watched repo, and merge it (about 50 cents a month from then on) |
| | Merge one pull request with the page open |
| | ⏸ Say OK to the push and the pull request here, merge it, and say OK to the pull |
| Task 11 | ⏸ Say whether you still want Claude's ranking, after using the board for a while |
| | Drag a card on a phone while a ranking runs |
| | ⏸ Say OK to the push and the pull request, merge it, and say OK to the pull |

## What a measurement can still change

| Task 1 or 2 finds | Then |
|---|---|
| A phone misses an update, or a ping takes over 60 seconds | ⏸ Stop and ask Mark; the project may end here |
| The word `shell` stands in another field, or is not there | 4D takes the recorded field. If it is not there at all, ⏸ tell Mark: such cards would say "Working" |
| `claude agents` still lists a session after a hard kill | 4D leaves out lines whose process is gone (`os.kill(pid, 0)`), and 4F gets a test for it |
| The login header, `Host` or `Origin` look different behind `tailscale serve` | The checks in Task 5 compare against the recorded form. If the login header is missing, ⏸ stop: Contract 6 rests on it |
| `gh` or `claude` is not signed in when launchd starts it | ⏸ Stop and ask Mark; Task 8's template may need more than a path |
| A browser asks something before it opens the page | Task 9 tells Mark in advance |
| A locked phone does not come back by itself | Task 6 needs another way to notice the return; ⏸ report first |
| The ranking call's figures | Contract 8 and ADR 0059 get the measured ones. Over 5,000 tokens a call: ⏸ ask Mark. Slower than 40 seconds: ⏸ ask, because the limit is 60 |

## Gates that will bite

| Gate | When it refuses | What to do |
|---|---|---|
| `git-guard` | Any commit on a detached HEAD, which this worktree is now, and on `main` | The branch comes first (Step 0); `main` changes only through a pull request that Mark merges |
| `phase-guard` | Any Edit or Write of code while no card at `implementation` names the current branch | The card's `phase:` and `branch:` come first, and change again with each new branch |
| `test-marker-guard` | A commit of `X.py`, `X.sh` or their suite if the suite has not passed on exactly these files | Stage first, then run the suite, then commit. A receipt needs a staged suite |
| `doc-guard` | A commit of 3 files or 20 lines without a file under `docs/` | The card goes into the same commit |
| Pinned counts | `hooks/dashboard/catalog.test.py` pins 23 switchable and 32 hooks; `hooks/run-hook.test.sh` pins the list of 16 `keep` hooks and 23 lines; the guide must match the catalog | Task 7, steps 4 and 5. (Tried on a throwaway copy on 2026-12-24: of the 25 suites run, only these turned red, beside the two known ones) |
| `hook-exec-pr-guard` | `gh pr create` while a registered hook is stored without its run bit | `chmod +x` before `git add`; check with `bash hooks/registered-hooks-executable.test.sh` |
| `judge-guard` | `gh pr create` without a verdict for exactly this HEAD, this branch and the folder name `session-board` | The judge runs last; nothing is committed between its verdict and the pull request |
| `scan-secrets` | A Write that holds something like a quoted 16-letter key | Build it at run time |
| Number 0059 | Another branch may take it first | Checked in Step 0 and again before the pull request |

Known red before this work, and not ours: `hooks/lib/write-test-marker.test.py` has 105 passed and 2 failed, both for suites
in `panes/`. Every new pair adds one passed line; the two failures must stay exactly those two.

---

## Step 0: Opening (main session, after `gate confirmed`)

- [ ] **0.1** Start the session in the worktree, so that the hooks look at the right repo. `git fetch origin`, then
  `git status --short` and `git log --oneline -1 origin/main`. Expected: the two design files and this plan untracked, the
  two judge ledgers changed, and `origin/main` at the commit the worktree stands on.
- [ ] **0.2** `git log --all --name-only --pretty=format: -- 'docs/decisions/0059*'` prints nothing. If it prints a name,
  stop: the ADR needs another number, and Mark is told.
- [ ] **0.3** `git switch --no-track -c feat/session-board origin/main`. If git refuses because a ledger has changed on both
  sides, stop and report.
- [ ] **0.4** In the card: `phase: implementation`, `model_tier: low`, `branch: feat/session-board`. In the ADR: `Accepted`,
  with the date on which Mark approved, in place of "Proposed … Nothing is built", as its own status line asks. Nothing else
  in either file.
- [ ] **0.5** Search the new ledger rows, the card, the ADR and this plan for the real names of the watched repo, its account
  and the other projects, and for home paths. Expected: nothing.
- [ ] **0.6** Commit the five files by name: `docs(features): open implementation of the session board`. The message says
  that the design is the text the compliance judge passed (blobs `d34f5be8` and `0bc65057`), that the observability judge
  last read the version before it (card blob `1885095c`), and that only the header lines changed since.
- [ ] **0.7** Save the handoff and ask Mark to `/clear`: the next session needs only the card, which is the spec, the ADR and
  this plan.

---

### Task 1: Spike — can this work at all?

Throwaway code. Only the results and the scrubbed answers are kept. Spec: Tasks, Task 1; "Settled by
Tasks 1 and 2" under "What the design rests on".

**Files:**
- Create: `session-board/fixtures/` with the files under "Produces"
- Modify: the card (a new `## Verification` section at its end), `~/.claude/PORTS.md` in the primary checkout (not in this
  branch)
- Throwaway: everything in one folder from `mktemp -d "$HOME/.local/state/board-spike.XXXXXX"`

**Interfaces — produces** (each file is a real answer with its values replaced):

| Fixture | Holds |
|---|---|
| `agents.json` | `claude agents --json`: at least one idle, one waiting, one busy session, one that is `busy` while its file says `shell`, one background job with a `pid` and one without; cut to those lines |
| `session-idle.json`, `session-busy.json`, `session-waiting.json`, `session-shell.json` | One session file each; `session-shell.json` belongs to the `busy` line in `agents.json` |
| `pulls.json` | The answer of the GraphQL request in Contract 4 |
| `request-headers.json` | The names and forms of the headers that reach the server through `tailscale serve`, for a page load and for a `POST` |
| `tailscale-status.json`, `serve-status.json` | `tailscale status --json` cut to `BackendState`, `Self` and `User`; `tailscale serve status --json` |

Replace every string except these words: `status`, `waitingFor`, `kind`, `state`, `BackendState`, `isDraft`, dates. Folders
become `/tmp/home/code/watched-repo` or `/tmp/home/.worktrees/watched-repo/a`, IDs the spec's example ID with another last
digit. Keys, types and the number of keys stay as they were.

- [ ] **Step 1 (Claude): is the port free?** `lsof -nP -iTCP:8424 -sTCP:LISTEN` is empty and `~/.claude/PORTS.md` has no row
  for 8424. Then add the row there: port 8424, owner `.claude`, "Session board (`session-board/server.py`)", "Local service,
  started at login by launchd", and the note that it binds `127.0.0.1` only and that `tailscale serve` passes it on inside
  the private network.
- [ ] **Step 2 (Mark):** the two Tailscale lines and the first ⏸ of his list. Before the OK: no Tailscale command that
  changes anything, no message to ntfy.sh.
- [ ] **Step 3 (Claude): the spike.** One `spike.py` of at most 250 lines with: a page with a stream (`board` with a running
  number, `beat` every 25 seconds); a bell on the files in `~/.claude/sessions`; a read of `claude agents --json` after each
  ring; the backup read of Contract 4, sessions and the real GraphQL request, every 5 minutes while a stream is open; a
  switch file `deaf` that makes it ignore rings; a stream from `https://ntfy.sh/<spike topic>/json`. The page sends
  `/ack?n=<number>` for each board it has drawn, so that the server can measure the way to the phone and back. The page shows
  counts, status words and times, no names. It logs numbers and fixed words only. A launchd job `local.board-spike` starts it
  with `/usr/bin/python3`.
- [ ] **Step 4 (Claude): is `tailscale serve` free?** `tailscale serve status` shows nothing on port 80; otherwise stop and
  ask. Then `tailscale serve --bg --http=80 8424`. HTTPS and Funnel stay off; if the command asks to turn anything on, stop
  and ask.
- [ ] **Step 5 (Claude and Mark): measure.** Throwaway sessions run on the smallest model in a private `tmux -L spike`.

| # | What is done | What is recorded | Passes when |
|---|---|---|---|
| M1 | A watched file is changed 10 times at uneven gaps, page open on each phone, once in each browser he uses, and on the Mac | Seconds from change to ack: middle and slowest | All 10 arrive, the slowest within 2 seconds |
| M2 | Mark locks each phone for 5 minutes; the file changes twice meanwhile | Seconds after unlocking until the page is right, and whether he had to touch anything | Right by itself within 5 seconds |
| M3 | The server is stopped, and started 2 minutes later | Seconds until the page says it is disconnected; how it comes back | It says so within 60 seconds |
| M4 | A page load and a `POST` | `Host`, `Origin`, `Tailscale-User-Login`, every `X-Forwarded-` name | The login is there; `Host` is the `.ts.net` name; `Origin` is `http://` and that name |
| M5 | Each browser opens the address for the first time | What it asks or shows, in words | — |
| M6 | launchd starts the job; it runs `gh api graphql`, `claude agents --json` and one `claude -p "Reply with ok."` with the flags of Contract 8 | Exit codes | All 0 |
| M7 | `deaf` is set and a session changes | What the page shows, and the minute in which it is right again | Right within 5 minutes and a read |
| M8 | A throwaway session is killed with `kill -9`, page open | When the exit bell rings, what the page then shows and when; at 1, 5, 30, 60 and 300 seconds whether the list still has the line, its `pid` and its `status`, and whether its file is there | The bell rings within 1 second |
| M9 | A throwaway session starts `sleep 240` in the background and ends its turn | At the end of the turn, a minute later, and after the command has ended: **the name of every field of the file that changed, and its word**, and what the list says | One field of the file says `shell` while the list says `busy` |
| M10 | Mark merges a pull request with the page open and no ping | Seconds from the merge to the changed page | At most 5 minutes and a read |
| M11 | One empty ping from the Mac (`curl` line of Contract 7) | Seconds to the page | At most 60 |
| M12 | After Mark's second ⏸: a draft pull request in the watched repo, from a throwaway branch in a worktree of its own, that adds the workflow of Contract 7 with the trigger `pull_request` and a throwaway topic written into it | Seconds from the pull request's `createdAt` to the page | At most 60 |

- [ ] **Step 6 (Claude): the scrubbed answers.** Save them under the names above, with a permission prompt
  (`permission prompt`) and a question (`input needed`) for the waiting ones. Then search them for `/Users/`, `@`, `.ts.net`
  and the real names. Expected: only the examples.
- [ ] **Step 7: decide.** ⏸ **Stop and ask Mark** if M1 or M2 fails on a phone, or if M11 or M12 takes over 60 seconds. ⏸
  Also stop if M4 has no login header or M6 has a failed sign-in. Anything else that fails is reported with what it means for
  the board.
- [ ] **Step 8 (Claude): clean up.** Stop the job and remove its file, `tailscale serve --http=80 off`, delete the spike
  folder and the throwaway sessions, and after Mark's third ⏸ close the draft and delete its branch.
  `lsof -nP -iTCP:8424 -sTCP:LISTEN` is empty again.
- [ ] **Step 9: record and commit.** The card's `## Verification` gets a table "Task 1" with M1 to M12: measured figures,
  pass or fail, the date, no names. Commit the card and the fixtures: `docs(features): record the session board spike`.

---

### Task 2: Measure the ranking call

Spec: Contract 8 ("The call", "Size"). Produces `session-board/fixtures/ranking-result.json`: one real answer, scrubbed, from
which Task 11 takes the names of the four token fields.

- [ ] **Step 1:** ⏸ Mark's OK for four calls.
- [ ] **Step 2: the input.** 11 invented cards in the JSON form of Contract 8, about 1,400 characters: names of 10 to 25
  characters, titles of 15 to 60, every stage name of S1, S2, S3, S6 and S7 at least once, a focus note of 26 characters.
- [ ] **Step 3: three calls** with exactly the command, `$RULES` and environment of Contract 8, each from a new empty folder.
  Record for each: input, cache write, cache read, output, their sum, seconds, and whether `result` is the one JSON object
  with 11 letters.
- [ ] **Step 4: a fourth call** with `--debug-file <scratch>/debug.txt` added. During it, read `claude agents --json` twice.
  Record: does the debug file name any hook that ran; does a file with this `session_id` lie under `~/.claude/projects`; does
  the list show the call, and with which folder.
- [ ] **Step 5: decide.** Pass: at most 5,000 tokens in each call, a usable answer in all three, no hook, no transcript, and
  a folder outside the configured ones. ⏸ **Ask Mark** if a call is over 5,000 tokens. ⏸ Report if anything else fails.
- [ ] **Step 6: record.** Replace the estimates in Contract 8 ("Size") and in ADR 0059 ("It costs", "Still unproven") with
  the measured numbers. These are the only lines of the design this plan may change, because Task 2 of the spec orders it.
  Add a table "Task 2" to `## Verification`.
- [ ] **Step 7: one compliance judge round** on the changed card (Opus, high effort), because a changed spec needs a fresh
  verdict. Then commit card, ADR, fixture and ledger row: `docs(features): replace the ranking estimates by measurements`.
- [ ] **Step 8:** ⏸ Show Mark the results of Tasks 1 and 2 in plain words. Building starts when he says that the project goes
  on.

---

### Task 3: The rules (`stage.py`, `order.py`)

Spec: Contract 1, Contract 3, the "Rules", "Steps", "Pull request", "Merge count" and "Order" lines under Tests.

**Files:** Create `session-board/testkit.py`, `session-board/stage.py`, `session-board/order.py`; tests
`session-board/stage.test.py`, `session-board/order.test.py`.

**Interfaces — consumes:** `STRICT_RE` from `hooks/lib/feature_tasks.py`, only as an argument: the spec's "Parts and
versions" gives that import to `collect.py`, so `stage.py` imports nothing from outside its folder.

**Interfaces — produces:**

```python
# testkit.py
class Fail(Exception): ...
class Skip(Exception): ...
def expect(cond, *detail) -> None: ...
def test(name): ...                                   # decorator; TEST_ONLY=<part of a name> runs only those
def main(label: str) -> int: ...                      # runs the tests, prints the last line, returns 0 or 1
def receipt(writer: str, suite: str) -> None: ...     # runs the marker writer; prints "not staged yet: no receipt" for an unstaged suite
def home(): ...                                       # context manager: an empty home folder, removed afterwards

# stage.py
DEFAULT_BRANCH = "main"
class Card(NamedTuple):  phase: Optional[str]; branch: Optional[str]; title: Optional[str]; left: int; ticked: int
class Pull(NamedTuple):  branch: str; state: str; draft: bool; created: int; finished: Optional[int]   # state: open, merged, closed
class Pulls(NamedTuple): open: Tuple[Pull, ...]; finished: Tuple[Pull, ...]; full: bool                # full: 100 open ones
def parse_card(text: str, step_line: Pattern[str]) -> Card: ...
def line_of(status: Optional[str], waiting_for: Optional[str], shell: bool, judge: bool) -> Tuple[str, bool]: ...    # (line, still_runs)
def since_of(line: str, file_since: Optional[int], judge_at: Optional[int], seen: Optional[int]) -> Tuple[Optional[int], str]: ...
def pull_for(card_branch: Optional[str], folder_branch: Optional[str], pulls: Optional[Pulls]) -> Tuple[Optional[str], Optional[int]]: ...
    # (draft, open, merged, closed, unknown or None; when the first one finished)
def stage_of(line: str, pull: Optional[str], linked: bool, card: Optional[Card]) -> Tuple[str, Optional[str]]: ...   # (stage, steps)
def merge_count(pulls: Optional[Pulls], branches: AbstractSet[str]) -> Optional[Dict[str, Any]]: ...   # {"count", "no_card", "at_least"}

# order.py
class Slot(NamedTuple):    id: str; name: str; stage: str; finish: Optional[int]; pin: Optional[int]
class Dropped(NamedTuple): ranked: List[str]; pins: Dict[str, int]; newer: bool
def active(cards: Sequence[Slot], ranked: Sequence[str]) -> List[str]: ...      # group 1 alone, without pins
def arrange(cards: Sequence[Slot], ranked: Sequence[str]) -> List[str]: ...     # all IDs from the top, the Done ones last
def next_free(pin: int, taken: AbstractSet[int]) -> int: ...
def drop(cards: Sequence[Slot], ranked: Sequence[str], dropped: str, seen: Sequence[str]) -> Dropped: ...
```

Stage and line names are the ones in Contract 1's table (`pr_open` … `no_card`, `needs_approval` … `unknown`); `steps` is
`left`, `unknown` or None.

**What the signatures do not say**

- Code fences: a line that begins, after any indentation, with at least three backticks or tildes opens one. The next line
  with the same sign, at least as many and nothing else, closes it. An opener without a closer is an ordinary line. Headings
  and steps between two such lines do not count. A line with another backtick behind its opening ones is inline code, not a
  fence. (Added after the review of Task 3: the spec counts a step anywhere but between code fences.)
- Places for pins: with N numbered cards, take the pinned ones from the highest number down; each gets
  `min(its number, the place above the last one given)`. The others fill the free places in group order. Two cards with the
  same finish stand by name, then by ID.
- A drop: a card's number is its place in `seen`, for the dropped card and for every other card that has a pin now. A pinned
  card that is not in `seen` keeps its number, or gets `next_free`. `ranked` becomes `seen` without the cards that are gone
  or Done. `newer` is true if the active cards that both lists hold, without the dropped one, stand in another order on the
  board than in `seen`.

**Tests: `stage.test.py`**

| Test | Given → expected |
|---|---|
| `header: phase and branch are read between the first two --- lines, the first of each` | A `phase:` below the header or a second one in it changes nothing |
| `header: a value ends at space and #, quotes and gaps go, the phase counts in any case` | `phase: "Review"  # x`, `branch: 'feat/a' # y` → `review`, `feat/a`; `branch: feat/a#b` → `feat/a#b` |
| `header: the words that name no branch` | missing, empty, `none`, `TBD`, `null`, `None  # later`, `# none yet` → None |
| `header: no header, one --- line or another phase word gives no phase; Windows line ends read the same` | phase None |
| `steps: empty, ticked, capital X, dropped, indented` | `[ ]`, `[x]`, `[X]`, `[-]`, an indented `[ ]` → left 2, ticked 2 |
| `steps: nothing between code fences counts` | backticks, tildes, a shorter closer inside a longer fence |
| `steps: a fence that is never closed hides nothing` | ` ``` ` then `- [ ] a` → left 1 |
| `steps: outside the task list, and at the end of 500 KB, they count` | left 1 |
| `title: the first heading outside a fence, without its signs` | `# Phone layout #` → `Phone layout` |
| `line: every status and reason has one line` | The rows L1 to L7, `sandbox request` and no reason among them |
| `line: the word shell counts only beside busy` | busy → `("idle", True)`; idle, waiting and `hibernating` unchanged |
| `line: a judge wins over working, idle and unknown, never over needing him` | busy, idle, busy with `shell` and `hibernating` → `("judge", False)`; waiting → L1 to L3 as without a judge |
| `since: the file is exact, the board's own is at_least, neither is none; a judge counts from its record; unknown has no time` | `("exact")`, `("at_least")`, `(None, "none")` |
| `1,008 combinations: one stage and one line each, no wrong Done, both forms of Idle alike, a finished pull request always shows` | The invariants of the spec's "Rules" line, over 12 × 6 × 7 × 2 inputs; `n == 1008` |
| `stage: the examples nobody has a word for` | Every row of the outline "Something the rules have no word for" |
| `pull: one branch: open before draft before the newest finished one` | a draft and a ready one → `open`; a draft and a merged one → `draft`; merged, and closed but created later → `closed` with its finish |
| `pull: two branches, each with none, a draft, an open, a merged and a closed one, give one answer` | 25 mixes: an open ready one on the folder's branch → `("open", None)`; any other there changes nothing, the card's branch answers |
| `pull: never the default branch, and none without a branch` | `(None, None)` |
| `pull: before GitHub's first answer it is unknown` | `("unknown", None)` |
| `merge count: each ready one once, drafts not, without a card if no branch covers it, at least with a full list` | The spec's scenario: 2 and 1, then 2 and 2; `at_least` with `full`; None before the first answer |

**Tests: `order.test.py`**

| Test | Given → expected |
|---|---|
| `order: ranked, then by stage and name, then merged, then Done, each newest finish first` | S1, S6, S3, S2, S7 for unranked ones |
| `pins: a place number holds while others come, go and change order` | B at 2 of A, B, C; then a new card, A gone, another order from Claude → B is at 2 each time |
| `pins: a shorter list puts them last, in the order of their numbers, until it grows again` | pins 3 and 5 beside one free card → A, B, C; with 5 cards both are back at 3 and 5 |
| `scenario: Claude ranks while he drags, and the pin holds` | B, C, A, D; A has 3; `newer` true; then the scenario's second half |
| `scenario: A pinned card finishes` | A, C, B, X, then C, B, X; B keeps 3 |
| `scenario: The last step of a pinned card is ticked` | A, B, X; then X green, last, no pin |
| `scenario: Two devices drop at once` | B, C, A with C at 2 and A at 3 |
| `drop: a card that has gone since is skipped and the numbers stay` | seen X, A, B, C with B dropped at 3, X gone → A, C, B and B has 3 |
| `drop: a returned card whose number is taken gets the next free one` | R has 1 and is not in `seen`; B is dropped at 1, C is pinned at 2 → R gets 3 |
| `drop: the same order as on the board overwrites nothing` | `newer` false |
| `random: 20,000 stale drops` | Fixed seed; Claude's orders, other drops, steps ticked and added in between. If only the order and pins changed, the numbered list is exactly `seen`; no two pins are equal; a card that turns Done leaves the other pins' numbers and the relative order of the rest as they were |

**Break on purpose:** let `shell` count beside every status → "the word shell …"; let a step left pass as Done → "1,008 …";
drop the search for a closing fence → "a fence that is never closed …"; drop the check for the default branch → "never the
default branch …"; let a draft be a second one → "two branches …"; place pins without `min` → "a shorter list …"; number a
drop from the filtered list → "a card that has gone since …".

- [ ] **Step 1:** write `testkit.py` and the two suites. Each suite ends with `rc = kit.main("stage")`, then
  `kit.receipt("hooks/lib/write-test-marker.py", __file__)` if `rc == 0`, then `sys.exit(rc)`. The path must stand in the
  suite itself: `hooks/lib/write-test-marker.test.py` looks for it.
- [ ] **Step 2:** red with `ModuleNotFoundError: No module named 'stage'` (and `'order'`).
- [ ] **Step 3:** write `stage.py`, then `order.py`.
- [ ] **Step 4:** green on both Pythons.
- [ ] **Step 5:** the seven breaks.
- [ ] **Step 6 (main session):** check, receipt, card, commit `feat(session-board): the rules for stage, line and order`.
  Then the task's review.

---

### Task 4: What it reads, remembers and watches

Spec: Contracts 2, 4 and 5, and what Contract 1 says of times. Six parts, each with its own loop and commit. The box in the
card is ticked after part F.

#### Part 4A: `store.py`

**Files:** Create `session-board/store.py`; test `session-board/store.test.py`.

**Interfaces — produces:**

```python
class Config(NamedTuple): host: str; login: str; repo: str; folders: Tuple[str, ...]; ranking: bool     # folders absolute, "~" expanded
class Stop(Exception): why: str; field: str                 # fixed words: config_unreadable, config_version, config_type
def state_dir() -> str: ...                                 # ~/.local/state/session-board
def load_config(folder: str) -> Config: ...                 # raises Stop
def fresh(reset_at: Optional[int] = None) -> Dict[str, Any]: ...
def load_state(folder: str, now: int) -> Dict[str, Any]: ...        # never raises
def save_state(folder: str, state: Dict[str, Any]) -> None: ...     # raises OSError; then the old file is still there
def new_id(taken: Container[str]) -> str: ...               # six letters or digits
def judge_times(folder: str) -> Dict[str, int]: ...         # session ID -> start of its newest record
def forget_judges(folder: str, living: AbstractSet[str]) -> None: ...
class Log:
    def __init__(self, folder: str, now: Callable[[], float] = time.time) -> None: ...
    def line(self, event: str, **fields: Any) -> None: ...  # never raises
    def health(self, **marks: Any) -> None: ...             # a line only if a mark changed, and first in a new file
```

`state` is the spec's `state.json` object, field for field. `true` is never a number here: check with `type(value) is int`.
The log takes numbers and words of letters, digits, `_` and `.`; anything else is written as `bad`.

| Test | Given → expected |
|---|---|
| `config: the spec's example loads, and ~ becomes the home folder` | `folders == (home + "/code/watched-repo", home + "/.worktrees/watched-repo")`, the other values as in Contract 5 |
| `config: missing, not JSON, a list, another v and each wrong or missing field stop with their word` | `ranking: 1` and `folders: []` are wrong types; `field` names the field |
| `state: a missing file is a fresh state without a notice` | `reset_at` None |
| `state: the spec's example comes back as it was saved` | Equal, also with `link: {"card": false, "over": null}` and with `link: null` |
| `state: not JSON, another v or any wrong type is set aside, and the notice survives a restart` | `state.json.bad` holds the old bytes; `reset_at` is `now` after a second load too |
| `files: the folder is 0700 and every file 0600 under any umask, and no temporary file stays` | umask 0 and 0o077, one save and one log line → only `state.json` and `board.log` are there |
| `files: a write that fails raises and leaves the old file` | Folder at 0500 → `OSError`, the old bytes |
| `ids: six letters or digits, never one that is taken` | `[A-Za-z0-9]{6}`; a random source that first gives a taken one → the second one |
| `judges: only names of the right form count, the newest start per session, from the file's own time` | `x`, a path, a third agent, 65 letters are ignored |
| `judges: records go only for sessions that are not living any more` | Two sessions with a record, `living` holds one → the other's file is gone |
| `log: one line of numbers and fixed words, everything else is bad` | A session name with a space, a path, a line break → `bad` |
| `log: after 1 MB there is one older file, and the new one begins with the health line` | `board.log` is small again, `board.log.1` is the old one, there is no third; the first line is a `health` line |

**Break on purpose:** skip `os.fchmod` → "the folder is 0700 …"; overwrite instead of setting aside → "is set aside …";
accept `true` as a number → "each wrong or missing field …"; write any word to the log → "everything else is bad".

- [x] **Tests only.** Red: `ModuleNotFoundError: No module named 'store'`.
- [x] **Code only.** Green on both Pythons.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): private files and the log`.

#### Part 4B: `links.py`

**Files:** Create `session-board/links.py`; test `session-board/links.test.py`. Consumes `stage.Card`.

**Interfaces — produces:**

```python
class Entry(NamedTuple):     # one line of the session list
    pid: Optional[int]; started: int; session: str; cwd: str; name: str; status: Optional[str]; waiting_for: Optional[str]; job: Optional[str]
class FileFacts(NamedTuple): since: Optional[int]; shell: bool                                  # from the session's own file
class Named(NamedTuple):     card: Optional[str] = None; by: Optional[str] = None; phase: Optional[str] = None    # by: branch, change
class Folder(NamedTuple):    answered: bool; top: Optional[str]; branch: Optional[str]; named: Named
class Copy(NamedTuple):      tree: str; card: Optional[Card]

def on_page(entries: Sequence[Entry], folders: Sequence[str]) -> Tuple[List[Entry], int]: ...      # the ones with a card, and how many jobs are hidden
def match(cards: Mapping[str, Dict], entries: Sequence[Entry]) -> List[Optional[str]]: ...       # for each entry its card, None for a new one
def folder_names(branch: Optional[str], cards: Mapping[str, Card], changed: Sequence[str], is_main: bool) -> Named: ...
def observe(rec: Dict, named: Named, name: str) -> Dict: ...                    # what a read of the folder does to a card's record
def pick(rec: Dict, card: Union[str, bool], named: Named, name: str) -> Dict: ...    # card: a feature card's name, or False
def keep(rec: Dict, named: Named, name: str) -> Dict: ...
def take_back(rec: Dict, named: Named, name: str) -> Dict: ...
def linked(rec: Dict) -> Optional[str]: ...
def asks(rec: Dict, named: Named, name: str) -> bool: ...                       # "Check link"
def own_copy_answers(rec: Dict, named: Named) -> bool: ...                      # the folder names the card now, and he has picked none
def best_copy(copies: Sequence[Copy]) -> Optional[Copy]: ...                    # else this one, among all worktrees
```

`rec` is one card of `state.json`; `name` is the session's name now. `Entry.started` stays in milliseconds, as the list and
`state.json` have it; every other time is in seconds. `match` runs four passes over all entries, one per sign in Contract 2's
order, so a weaker sign never takes a card that a stronger one claims. `hidden` counts jobs without a `pid` in the configured
folders.

| Test | Given → expected |
|---|---|
| `on page: at or under a folder, in any case, and only with a process` | `/tmp/home/Code/Watched-Repo/x` yes; `/tmp/home/code/watched-repo-2` no; hidden 1 |
| `same card: job, process and start, an old session ID, the name of one missing card, in this order` | `/clear` and a rename keep it; `--resume` keeps it; two missing cards of one name → a new card |
| `same card: a weaker sign never takes a card from a stronger one, and a card takes one entry` | Entry 1 has the card's old name, entry 2 its process and start → entry 2 gets it, entry 1 is new |
| `folder: by its branch if exactly one card names it, else by the only changed one, never by a change in the main checkout` | none, two by branch, two changed |
| `link: every mix of the folder now, before, and his pick gives one link or none` | 3 × 3 × 4 mixes, "No card" too |
| `link: a card the folder names by a change is not remembered while he has a pick` | `folder_said` unchanged |
| `pick: a changed line in another card ends no pick` | Picks A; `Named("b", "change", "review")` → still A, the record is equal |
| `pick: a card the folder named by a change before he picked does not end the pick on its own branch` | named B by a change, picks A, folder goes to B's branch → still A |
| `pick: if the folder had named nothing, the first branch of a card ends it` | picks A, or "No card"; folder goes to B's branch → B, and `link` is null |
| `pick: taken back, the folder's card now counts, or else the one from before` | The folder names P → P, and `folder_said` is P; it names nothing → the one from before; it never named one → None |
| `check link: a rename asks about a picked and a remembered link, not after "No card", and not while the folder names the card, neither then nor later` | Picked → true; remembered → true; "No card" → false; renamed while the folder names the card, then the folder leaves → false. "Not while the folder names the card" is about a link he did not pick (spec, Tests, "Check link"): on a picked card a rename asks then too |
| `check link: planning under a pick or "No card" asks, no other phase does` | `implementation`, `review` and no phase → false; the picked card itself at `planning` → false |
| `check link: kept or chosen, the same planning card is quiet; another one or a rename asks again` | Kept with P: P → false, Q → true, P under a new session name → true; the same with "No card" |
| `check link: kept again while the folder names nothing, the same planning card asks again` | `over` is null afterwards |
| `check link: what ends it` | Keeping, choosing; after a rename also the old name, and on a remembered link the folder naming the card; from planning also a folder that names it no more, or a phase that moves on |
| `check link: keep on a card without any link changes nothing` | The record is equal |
| `copies: the folder's own answers only if it names the card now and he has picked none` | Picked, "No card", remembered → false |
| `copies: furthest phase, most ticked, most left, one that names a branch, the first` | The pairs of Contract 2: 5 ticked before 4 of 5; an added step wins; an unknown phase loses; None if none can be read |

**Break on purpose:** remember a change while he has a pick → "is not remembered …"; end a pick by comparing with his pick
instead of `folder_said` → "before he picked …"; ignore `over` → "the same planning card is quiet …"; one pass instead of
four → "a weaker sign …".

- [x] **Tests only.** Red: `ModuleNotFoundError: No module named 'links'`.
- [x] **Code only.** Green on both Pythons.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): which session and which feature`.

#### Part 4C: `watch.py` (time)

**Files:** Create `session-board/watch.py`; test `session-board/watch.test.py`.

**Interfaces — produces:**

```python
def raise_file_limit(want: int = 4096) -> int: ...          # the new limit of open files
class Watcher:
    def __init__(self, on_path: Callable[[str], None], on_exit: Callable[[int], None]) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def set_paths(self, paths: AbstractSet[str]) -> Set[str]: ...   # files and folders; returns the ones that are watched now
    def set_pids(self, pids: AbstractSet[int]) -> None: ...
```

One thread waits on one `select.kqueue()`. Files and folders are opened with `0x8000` (`O_EVTONLY`) and watched for WRITE,
EXTEND, DELETE and RENAME, **not** for ATTRIB: a read could then ring its own bell. A file that is deleted or replaced rings,
is closed and forgotten, and the next `set_paths` opens it again. A process that is already gone (`ProcessLookupError`) rings
once and is remembered, so that the next `set_pids` does not ring again.

Measured on 2026-12-25 on both Pythons: two changes ring nothing by themselves. The folder above a watched file is renamed, or
a file is replaced after it was opened and before it was registered. So `set_paths` compares each path with the file it holds
(device and inode); if they differ it rings the path once and opens what is there now.

For part 4F: `start()` comes before `set_paths`; `on_path` and `on_exit` run on the watcher's thread, must not raise and must
not call `start` or `stop`. From the review of parts A to C, each with a test in 4F:

- Call `set_paths` also when the read of the list failed: a file that was replaced is watched again only by that call.
- `set_pids` raises on any error but a vanished process, and the processes after that one are then not watched. Catch it and log
  its type, or one odd process stops every read.
- A ring that was already on its way can come just after its path or process was dropped. Ignore one that is not known.
- Never call `stop` under the model's lock: a callback may wait for that lock, and `stop` waits for the callback.
- If the watcher's thread has died, `set_paths` answers with an empty set. That shows the banner "Live updates are not
  working"; log it, then `stop()` and `start()` bring the watcher back.

| Test | Given → expected |
|---|---|
| `files: rewritten in place, replaced, deleted; each rings with its path` | within 1 second |
| `files: a replaced file rings again after the next set_paths` | Replace, `set_paths`, rewrite in place → a second ring |
| `folders: a file that appears in one, or leaves it, rings with the folder's path` | Made, renamed into it, deleted → a ring each |
| `files: reading a watched file does not ring` | Read 20 times, wait 0.5 seconds → no ring |
| `files: more than 256 at once` | 600 files, 3 changed, 3 rings, started with a limit of 256 |
| `processes: one that is killed hard rings, also if it is not our child` | Started through `/bin/sh`, so it is no child → `on_exit(pid)` within 1 second |
| `processes: one that is already gone rings once, however often it is set` | 1 ring after 5 calls |
| `set_paths: a path that is not there is left out of the answer, and works once it is there` | Missing → not in the answer; made and set again → in the answer, and it rings |
| `stop: the thread ends and every file is closed` | As many open files as before `start` |

**Break on purpose:** forget the remembered dead process → "rings once …"; keep the old file open after a replace → "rings
again after …"; do not raise the limit → "more than 256 …".

- [x] **Tests only.** Red: `ModuleNotFoundError: No module named 'watch'`.
- [x] **Code only.** Green on both Pythons, and ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): the bell on this Mac`. Then the first review of
  Task 4 (parts A to C).

#### Part 4D: `collect.py` and `github.py` (time)

**Files:** Create `session-board/collect.py`, `session-board/github.py`; tests `session-board/collect.test.py`,
`session-board/github.test.py`; extend `testkit.py` with `fixture(name) -> Any`, `fake_tool(path, body) -> str` and `Repo`, a
fixture repo with an `origin/main` and worktrees.

**Interfaces — consumes:** `links.Entry`, `FileFacts`, `Folder`, `Named`, `Copy`, `folder_names`; `stage.Card`, `Pull`,
`Pulls`, `parse_card`; Task 1's fixtures.

**Interfaces — produces:**

```python
# collect.py; the only file that adds hooks/lib and hooks/dashboard to sys.path, as its last entries
class Tools(NamedTuple): claude: str; gh: str; git: str
TOOLS = Tools(os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/gh", "/usr/bin/git")
def run(argv: Sequence[str], seconds: float, cwd=None, env=None, stdin: Optional[bytes] = None) -> Optional[bytes]: ...
    # None if it did not start, failed or ran out of time; then its whole process group is gone
def sessions_dir() -> str: ...                                               # ~/.claude/sessions, looked up at each call, so a test can move the home folder
def sessions(tools: Tools) -> Optional[List[Entry]]: ...                     # 5 s
def session_file(folder: str, entry: Entry, now: int) -> FileFacts: ...      # <folder>/<pid>.json
def folder(tools: Tools, cwd: str, main: str) -> Folder: ...                 # 2 s for each git call
def trees(tools: Tools, main: str) -> Optional[List[str]]: ...               # git worktree list, the main checkout first
def read_card(path: str) -> Optional[Card]: ...                              # at most 1 MiB
def copies(trees: Sequence[str], name: str) -> List[Copy]: ...
def offered(trees: Sequence[str]) -> List[str]: ...                          # the names for /api/links, unfinished first

# github.py
def read(tools: Tools, repo: str) -> Optional[Pulls]: ...                    # 15 s
```

**From Task 1:** the field that holds the word `shell` is a constant, `WORD_FIELD`, copied from measurement M9 (`status` is
expected). If M8 shows that a killed session stays in the list, `sessions` leaves out every line whose process is gone
(`os.kill(pid, 0)`), with a test of its own.

**What the signatures do not say.** These calls were tried on 2026-12-24 in a throwaway repo; all run with `cwd=` the
session's folder and `GIT_OPTIONAL_LOCKS=0`:

- branch and top: `rev-parse --show-toplevel --symbolic-full-name HEAD`. The second line is `refs/heads/<branch>`, or `HEAD`
  on a detached checkout.
- changed cards, only if the branch names none and the folder is not the main checkout:
  `diff --name-only -z --no-renames --diff-filter=d --merge-base origin/main -- :/docs/features` together with
  `ls-files --others --exclude-standard --full-name -z -- :/docs/features`. Only direct children that end in `.md` and not in
  `.spec.md` count.
- worktrees: `worktree list --porcelain -z`; folders that are gone are left out.
- GitHub: one `gh api graphql` with two aliases of `pullRequests(first: 100, orderBy: {field: CREATED_AT, direction: DESC})`,
  one of them with `states: OPEN`, and the fields `state isDraft headRefName createdAt closedAt mergedAt`. Open ones come
  from the first list, finished ones from the second. `full` means 100 open ones.

| Test (`collect.test.py`) | Given → expected |
|---|---|
| `run: a missing program, a failed exit and a time limit give None, and nothing it started is left` | A child that starts another one |
| `sessions: Task 1's recorded list gives one entry per line, without a pid for a job without a process` | From `agents.json` |
| `sessions: a line without an ID, a folder, a start or a name is left out` | Each missing, or of another type → that line is out, the others stay |
| `sessions: not JSON, no list, or a list in which no line fits is a failed read; an empty list is not` | None, None, None, `[]` |
| `session file: Task 1's recorded file says that a command still runs` | From `session-shell.json`: `shell` true, `since` from `statusUpdatedAt` |
| `session file: the recorded idle, busy and waiting files do not say it` | `shell` false, `since` from the file |
| `session file: another session ID, no file, not JSON, a list, another word or none` | `FileFacts(None, False)`; with another word the time still counts |
| `session file: a time before the start or after now is no time` | `since` None |
| `session file: only <digits>.json is ever opened` | A `.key` file that is a named pipe; every `open` is recorded |
| `card: a step at the end of 500 KB counts; exactly 1 MiB is read; one byte more, a missing file or a folder is None` | `left == 1`; 1,048,576 bytes → a `Card`; 1,048,577 → None |
| `folder: on a card's branch, by its branch, also from a subfolder` | `Named("phone-layout", "branch", "review")`, from the worktree and from `backend/` in it |
| `folder: the only changed card, whether committed, staged, changed or untracked` | A `.spec.md`, a file in a subfolder and a deleted card do not count |
| `folder: a detached checkout has answered, and has no branch` | `answered` true, `branch` None |
| `folder: no repo, a deleted folder, git missing or slower than 2 seconds has not answered` | `answered` false |
| `folder: git never takes a lock in the session's folder` | The fake git records `GIT_OPTIONAL_LOCKS=0` in every call |
| `offered: unfinished first, each part by name, one name once, no .spec.md` | A step left, another phase and an unreadable card are unfinished |

| Test (`github.test.py`) | Given → expected |
|---|---|
| `asks once, by full path, and never for a title, a text, a number, an address or an author` | Reads the recorded arguments |
| `the recorded answer becomes open and finished ones, in seconds` | From `pulls.json` |
| `an open one older than the newest 100 counts, and 100 open ones are a full list` | One that only the first list holds is there; 100 nodes → `full`, 99 → not |
| `a failed exit, errors in the answer, a missing field or no answer in time is None` | None each time, never an exception |

**Break on purpose:** treat an odd list as empty → "a failed read …"; skip the session ID check → "another session ID …";
kill only the first process → "nothing it started is left"; accept every `.json` name → "only <digits>.json …"; drop
`--diff-filter=d` → "the only changed card …"; treat a detached checkout as no answer → "a detached checkout …".

- [x] **Tests only.** Red: `No module named 'collect'` and `'github'`.
- [x] **Code only.** Green on both Pythons, `collect.test.py` ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): the reads`.

**Settled in part 4D:** the tests of `run` stand in `collect_run.test.py`, because one suite would pass 800 lines. A `pid` of null
is a missing one. JSON that is nested too deep is an answer that cannot be read. A pull request in the list of open ones that is
not open makes GitHub's whole answer unread.

#### Part 4E: `view.py` and `model.py`

**Files:** Create `session-board/view.py`, `session-board/model.py`; tests `session-board/view.test.py`,
`session-board/model.test.py`; extend `testkit.py` with `SPEC_OBJECT`, the example object of Contract 6, read out of the spec
file at run time.

**Interfaces — consumes:** everything that Task 3 and part 4B produce; `store.Config`, `store.fresh`, `store.new_id`.

**Interfaces — produces:**

```python
# view.py
class Shown(NamedTuple):
    id: str; name: str; stage: str; steps: Optional[str]; line: str; still_runs: bool; judge: bool; pr: Optional[str]
    since: Optional[int]; since_kind: str; pin: Optional[int]; link: Optional[str]; check_link: bool
def clean_name(name: str) -> str: ...
def build(now: int, state: Dict, health: Dict, ranking: Dict, merge: Optional[Dict], hidden: int, missed: Optional[int],
          cards: Sequence[Shown]) -> Dict[str, Any]: ...            # exactly the object of Contract 6

# model.py
class Refused(Exception): status: int; code: str; message: str       # a row of Contract 6's checks table
class Facts(NamedTuple):                                             # what was read for one card on the page; not stored
    entry: Entry; file: FileFacts; judge: Optional[int]; seen: Optional[int]; branch: Optional[str]; named: Named; card: Optional[Card]
class Seen(NamedTuple): new: Set[str]; changed: Set[str]; moved: Set[str]     # moved: another folder
class Board:                                                         # no files, no commands, no clock of its own
    state: Dict[str, Any]; facts: Dict[str, Facts]; pulls: Optional[Pulls]; hidden: int
    def __init__(self, config: Config, state: Dict[str, Any]) -> None: ...
    def see_sessions(self, entries: Sequence[Entry], hidden: int, files: Mapping[str, FileFacts], judges: Mapping[str, int], now: int) -> Seen: ...
    def see_folder(self, id: str, folder: Folder) -> bool: ...       # true if the card's link is another one now
    def see_card(self, id: str, card: Optional[Card]) -> None: ...   # the copy that answers
    def see_pulls(self, pulls: Pulls) -> None: ...
    def shown(self) -> List[Shown]: ...                              # from the top
    def merge(self) -> Optional[Dict[str, Any]]: ...
    def drop(self, id: str, order: Optional[Sequence[str]]) -> Dict[str, Any]: ...    # these three return the new state,
    def choose(self, id: str, card: Union[str, bool, None]) -> Dict[str, Any]: ...    # change nothing themselves,
    def note(self, text: str) -> Dict[str, Any]: ...                                  # and raise Refused
```

`files` and `judges` are keyed by session ID; `health` and `ranking` are the parts of that name in the object; `drop` with
`order` None releases the pin. `see_*` puts a new `state` in place of the old one, and a card that is Done loses its pin
there. The branch of a folder that has not answered is the last one it gave, by folder, in memory only.

**Tests: `view.test.py`** —
`object: exactly the spec's keys, at the top and in every part, before and after GitHub's first answer, with and without a reset notice`
(compared with `SPEC_OBJECT`); `object: a record with more in it adds nothing` (a marker word in every other field);
`names: 60 characters, without control and direction-changing characters, with emoji`;
`names: a feature card's name stays whole`.

**Tests: `model.test.py`.** One test per scenario, named `scenario: <its title>`, with the scenario's own steps, on `shown()`
and `merge()`:

- Contract 1: "Merged is not the same as done", "Claude has finished, but a command still runs", "Merged, but a step is
  left", "Merged, but the feature card was never moved on", "A second pull request after the merge", "The merge count covers
  the whole repo". Contract 2: all eight ("The main checkout is behind", "Clearing keeps the link, renaming asks about it",
  "A terminal is restarted", "The folder moves on after the merge", "New work without a feature card", "A pick outlives a
  changed line", "Planning starts under a pick", "The folder cannot say"). Contract 3: the four of `order.test.py` and "A
  card that needs him does not jump the line", whose taps belong to part 6A. Lines about a ranking being due belong to Task
  11, lines about seconds to part F.

| Test (`model.test.py`, beside the scenarios) | Given → expected |
|---|---|
| `card: gone for 15 minutes the pin comes back, for longer only the link, after 30 days neither` | At 900 s, 901 s and 30 days and a second |
| `card: a returned pin whose number is taken gets the next free one` | Two cards with 2 after the return → the returned one has 3 |
| `card: two saved cards with the same number get different ones after a restart` | Both have pin 2 in `state.json`, because one was away when its number was given again; both sessions are there at the first read → 2 and 3. `order.arrange` relies on it (review of Task 3) |
| `card: /clear, a rename and a restart of the board keep folder_said, link and named` | The same ID and the same three values after each, and in a new `Board` made from the saved state |
| `time: the first read is no change, a later one is, and a card that appears later counts from then` | `none`, `at_least`, `at_least` |
| `pull request: a second one with a remembered link, with a card named by a change, and with a picked one on another feature's branch` | open → S1 without a tag of the first; merged → the first one is back |
| `pull request: two sessions in one folder both show it, and it counts once` | Both `pr` `open`; `count` 1, `no_card` 0 |
| `pull request: a picked card that names no branch shows the one of the folder's branch` | Picked card at `planning`, folder on a merged branch → stage `planning`, `pr` `merged` |
| `link: a remembered card that names no branch uses the folder's; without a copy left the link stays` | Then `Stage unknown`, or `merged` with `steps` `unknown` |
| `keep: it answers what the board knows now` | The folder began to name a planning card after the menu opened: `over` is that card |
| `reset notice: what ends it and what does not` | Ends: a drop, a name, `False`, None, a note. Stays: `True`, a released pin |
| `drop: over a newer order both told lists are emptied, else they stay` | `given == {}` and `open == []` |
| `drop: an order that repeats an ID or lacks the dropped card, and a Done card, are 400; an ID that is not there is skipped; a card that has gone is 404` | `bad_request`, `card_gone` |
| `done: a card that turns Done loses its pin for good` | Pinned at 1, turns Done → `pin` None; a new step → `merged`, still None |

**Break on purpose:** copy the record into the object → "adds nothing"; let a pin return after any time → "gone for 15
minutes …"; clear `reset_at` on every choice → "reset notice …"; count only linked cards in the merge count → "The merge
count covers the whole repo".

- [x] **Tests only.** Red: `No module named 'view'` and `'model'`.
- [x] **Code only.** Green on both Pythons.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): the model and what a browser may see`.

**Settled in part 4E:** the scenarios stand in `model_scenarios.test.py`, because one suite would pass 800 lines. A feature card
that was read for another link does not count, so between a choice and the next read the card says that its steps are not known.
`build` in `view.py` cleans the session names; the model hands them on as they are.

#### Part 4F: `engine.py` (time)

**Files:** Create `session-board/engine.py`; tests `session-board/engine.test.py` (fake reads, fake clock) and
`session-board/engine_live.test.py` (real files, threads and git, fake `claude` and `gh`), and `session-board/engine_failures.test.py`, which
takes the rows on failed reads, saves, the watcher and the log. `engine.py` has 334 lines and the limit is 400: if Task 10 or 11
needs more room than that, the local read moves into a file of its own, `local.py`.

**Interfaces — consumes:** `store.*`, `watch.Watcher`, `collect.*`, `github.read`, `links.on_page`, `links.own_copy_answers`,
`links.best_copy`, `links.linked`, `model.Board`, `view.build`.

**Interfaces — produces:**

```python
SETTLE, BACKUP, GITHUB_GAP, LATE_BELL = 0.3, 300, 10, 5
class Reads(NamedTuple):                                    # every read, so that a test can put its own in
    sessions: Callable[[], Optional[List[Entry]]]; file: Callable[[Entry, int], FileFacts]; folder: Callable[[str], Folder]
    trees: Callable[[], Optional[List[str]]]; card: Callable[[str], Optional[Card]]; pulls: Callable[[], Optional[Pulls]]
    judge_hook: Callable[[int], Tuple[bool, str]]           # until Task 7: (False, "not checked")
def reads_for(config: Config, tools: Tools) -> Reads: ...
class Engine:
    def __init__(self, config: Config, folder: str, reads: Reads, log: Log, watcher=Watcher, now=time.time, spawn=...) -> None: ...
        # spawn runs a function in a thread of its own; a test runs it at once
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def tick(self) -> float: ...                            # does all that is due; returns seconds until the next due thing, or inf
    def rang(self, path: str) -> None: ...
    def exited(self, pid: int) -> None: ...
    def page_opened(self) -> None: ...
    def page_closed(self) -> None: ...
    def snapshot(self) -> Dict[str, Any]: ...               # the object of Contract 6, with the time now
    def listen(self, fn: Callable[[], None]) -> Callable[[], None]: ...   # fn after every new object; call the result to stop
    def offered(self) -> List[str]: ...
    def drop(self, id: str, order: Optional[Sequence[str]]) -> None: ...  # these three save first and raise Refused,
    def choose(self, id: str, card: Union[str, bool, None]) -> None: ...  # also 500 write_failed
    def note(self, text: str) -> None: ...
```

**Split in five** (both trial engines had over 500 lines): `when.py` holds the four waits and what is due, `reads.py` holds `Reads` and
`reads_for`, `bells.py` what is watched, `desk.py` the lock, the board, saving and the object; `engine.py` keeps the class `Engine` as it
stands in the block, and `ERROR_PAUSE`. The suites change a wait in the module that holds it.

**Settled in part 4F,** each with a test:

- GitHub's backup never asks while a request runs, and its 5 minutes start again when that request has ended.
- No object with cards is made before the folders and cards were read once, whoever asks: GitHub's answer, a note, a drop.
- A card that has left the page is no longer watched, also after a full read.
- A watcher that was started again gets the known processes too, in the same local read, also without a list.
- A ring counts for `health.bell` also if the list it asked for failed; the cards on the page are then those from before.
- `stop()` waits for the loop's thread and then stops the watcher; nothing calls the watcher after that.
- A late bell is only waited for if the card's process is the same one as at the list before: the file of another process is new and
  had nothing to announce.
- An error from `set_paths` goes up to the loop, which logs it and pauses. An empty answer is what tells of a dead watcher.
- What a ring means is looked up under the lock, because the engine's thread may be replacing the watched paths at that moment.

**Settled by the review of parts 4D to 4F,** each with a test:

- A card that the list shows as new, changed or moved is *unsettled* until its feature card was read. Until then it keeps its pin
  even if it looks Done, and shows none while it does. A read that failed after its list still owes those cards.
- Only the start of a list that could be read counts for the late bells: a ring before a failed list was a ring.
- `choose()` checks a name with `collect.card_names`, by file names alone, and refuses every name if git never gave the worktrees.
- `collect.session_files` gives no files only if the folder is not there or is no folder. Any other error comes out, and the last
  good answer stays.
- `tick()` answers the time to the earliest thing that is due, also while GitHub's 10 seconds hold a request back.
- What a failed local read was asked for is due again `ERROR_PAUSE` seconds later, or with the next ring if that is due sooner,
  together with what was asked for meanwhile.
- With the wall clock set back, a last read that lies ahead of it counts as old, and GitHub's 10 seconds hold nothing back.
- The loop waits `LONGEST_WAIT` (60 seconds) at most while something is due, because a wait may stand still while the Mac sleeps.
- An error while GitHub's answer is handled is logged by place and stays in its thread. An answer after `stop()` changes nothing.

**Accepted, not built:**

- The read of a folder parses all its feature cards; for one folder that took 0.035 seconds of processor time.
- A drop of another card in the short moment in which a card is unsettled may still take that card's pin.
- Two threads that publish at the same moment may write their two health lines in the wrong order.
- After the clock was set back, one "Live updates are not working" may come late or by mistake, until the next ring.
- A program that hangs before it has started has no time limit. A line for it under the spec's known limits needs Mark's word: ask
  him in Task 9.

**On top of that block:** `Reads` also has `session_files`, the sessions folder and its `<digits>.json` (from
`collect.session_files`, new), `offered`, which is `collect.offered`, and `names`, which is `collect.card_names`. `Engine.begin()` is `start()` without the thread of the
loop, for tests on a fake clock. `ERROR_PAUSE = 5` is the wait of the loop after an error. `health.bell.at` moves only with the
`<digits>.json` of a session that has a card, like the end of the banner.

**The algorithm** (tried on a fake clock on 2026-12-24). Bells and pages only write down what is wanted; `tick()` is the only
place that reads:

1. A session file, an ended process, a judge file or a card file that rings sets the next local read to `now + SETTLE`,
   unless an earlier one is set. A page that opens sets it to `now` and wants the sessions and the folders in full. `start()`
   does the same, without GitHub. A link choice sets it to `now` for that card, and the page hears of it after that read; a
   drop and a note are published at once. `choose()` refuses a name that no worktree of the repo has a feature card for.
2. A wish for GitHub sets its time to the later of `now` and 10 seconds after the start of the last request, unless one is
   set.
3. `tick()`, in this order. (a) While a page is open, each of the three kinds (list, folders, pull requests) whose last full
   read ended 300 seconds ago or more becomes a wish. (b) GitHub, if due, is asked in a thread of its own; one request at a
   time. (c) The local read, if due: take all wishes and clear them, so that a bell from now on causes one more read; the
   list, the session files, the judge files, the state of the judge hook; publish. Then the folders of the sessions that
   rang, are new, changed or moved, or whose card file rang, or of all of them; then the linked card of each; publish. (d)
   Late bells. (e) The time of the next of all these.
4. Any read of the list is a full one. A read of the folders is full only for a page or the backup.
5. **Watch first, then read:** the watcher gets the paths of a linked card before the card is read, or a change in between
   would be lost. Watched: the sessions folder and every `<digits>.json` in it, the judges folder, the processes of the shown
   sessions, and for each link the folder's own copy or, picked or remembered, every copy in the repo's worktrees.
   (`claude agents --json` itself leaves the sessions folder alone, looked at on 2026-12-24, so a read of the list does not
   ring.)
6. A changed status, reason or word `shell` whose file has not rung since the last good list waits 5 seconds for the ring. Then
   `health.bell.ok` turns false, until the `<digits>.json` of a session that has a card rings; whether it has one is decided
   after the read which that ring causes. A file without a card, like that of Claude's own ranking call, does not end it. It
   is also false if the sessions folder cannot be watched.
7. One lock guards the model. No command, file read or listener runs under it. A thread calls `tick()` in a loop; an error is
   logged by type and place, and the loop goes on after 5 seconds.
8. An object is new if anything but `now` differs. `health.*.at` is the last good read, or the last ring. Log lines: `read`,
   `github`, `health` and `error`, in the form of the spec's Observability.

| Test (`engine.test.py`, fake clock) | Given → expected |
|---|---|
| `bell: a ring reads the list, and the folder and card of that session only` | Three sessions, one rings → 1 list, 1 folder, 1 card |
| `bell: five rings within 0.3 seconds are one read, a ring during a read is one more` | Five in 0.2 seconds → 1 read, at 0.3; a ring while the list is being read → exactly 1 more |
| `bell: a card file reads branch, link and card of the sessions linked to it` | The card of two of three sessions → those two folders and their card, no list |
| `bell: a judge file reads the list and the judge files` | 1 list, 1 look into the judges folder, no session's folder |
| `bell: a changed status without a ring raises the banner after 5 seconds, a late ring prevents it, the next ring ends it` | `health.bell.ok` is true at 4.9 seconds and false at 5; with a ring at 4 it stays true; later the `<digits>.json` of a session with a card makes it true, one without a card does not |
| `bell: the word shell that comes or goes without a ring raises the banner` | The list says `busy` both times → false after 5 seconds, in both directions |
| `bell: a sessions folder that cannot be watched raises the banner` | The fake watcher does not return it → `health.bell.ok` false at once |
| `page: opening one reads everything; without a page only bells read` | One hour without a page and a bell: no read |
| `backup: starts with the first page, comes every 300 seconds for each kind, and stops with the last page` | Page at 0 → each kind at 0, 300 and 600; closed at 700 → nothing in the next hour |
| `backup: a bell for one card does not move the folders' clock, a read of the list moves the list's` | Rings at 100 and 200 → all folders at 300; the list 300 seconds after its last read |
| `backup: a failed read starts the 5 minutes again` | GitHub silent, a page open for 899 seconds: 3 requests |
| `backup: it finds a tick and a moved folder that nothing announced` | At 300 the ticked card is `done` and the moved folder's new branch counts; no banner |
| `scenario: A merge that no ping announces` | At most 300 seconds later; after the last page has closed only a bell or a page reads |
| `folder: one that moves in the middle of a turn shows at once if the linked file changes with it, else at the backup read` | With the card file's ring after 0.3 seconds, without it at 300 |
| `github: never twice within 10 seconds, whatever asks` | Pages opened at 0, 3 and 6 → requests at 0 and 10 |
| `scenario: GitHub does not answer` | `merge` None and every `pr` `unknown`; then the numbers stay, `ok` false, `at` the last answer |
| `list: a failed read keeps the cards, the judge files and the time of the last good read` | `health.sessions` is `ok` false with the old `at`; no card is `gone`, no record is deleted |
| `judges: records of sessions that have ended or were cleared go, only after a good read, and age alone removes none` | Gone after a good list without that ID, there after a failed one; one of 3 hours stays |
| `folder: git silent or the folder deleted, the card stays as it is; after a restart only the card's own branch finds the pull request` | The object differs only in `health`. New engine: a card that names no branch has `pr` None, one that names it `merged` |
| `folder: a detached checkout forgets the branch from before` | The branch before had an open pull request; detached → `pr` None |
| `copies: every copy of a picked or remembered card is watched, one in a new worktree from the next read of that card on` | 3 worktrees → 3 paths at the watcher; a fourth copy is among them after the next ring |
| `watch: the path is watched before the card is read` | The order of the calls |
| `sleep: 8 hours later one read of each kind, not a backlog` | Review Focus 5 |
| `save: a failed write keeps the old state and is 500` | `Refused` with 500 and `write_failed`; `snapshot()` as before |
| `error: a read that raises is logged by type and place, without its text, and the next bell is read` | Marker word in the exception |

| Test (`engine_live.test.py`) | Given → expected |
|---|---|
| `scenario: A session asks for permission` | The session file is rewritten in place; within 2 seconds the object says `needs_approval`, with the stage as before |
| `live: a tick in a worktree's copy turns a merged card Done within 2 seconds` | `- [ ]` becomes `- [x]` in the file; real worktrees |
| `live: a process killed hard takes its card away within 2 seconds` | The fake list drops it when the process is gone |
| `live: a slow read does not hold up a snapshot or a drop` | A list read of 3 seconds; both answer within 0.2 seconds |
| `scenario: A Claude Code update stops writing the session files` | With `BACKUP` set to 2 seconds |

**Break on purpose:** clear the wishes after the read instead of before → "a ring during a read …"; let every folder read
count as full → "does not move the folders' clock"; keep the backup running without a page → "stops with the last page"; read
before watching → "is watched before …"; forget judges after a failed list → "only after a good read"; hold the lock during a
read → "a slow read …".

- [x] **Tests only.** Red: `ModuleNotFoundError: No module named 'engine'`.
- [x] **Code only.** Green on both Pythons, `engine_live.test.py` ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): which bell causes which read`. The box of Task
  4 is ticked. Then the second review (parts D to F).

---

### Task 5: `server.py` and its checks (time)

Spec: Contract 6, Security, "Running it".

**Files:** Create `session-board/server.py`; tests `session-board/server.test.py` and `session-board/server_live.test.py`; `server_kit.py` with `FakeEngine` (same
methods as `Engine`, records every call, `publish(obj)`) and `board_object(**changes)`.

**Interfaces — consumes:** `Engine` (part 4F), `model.Refused`, `store.Config`, `store.Stop`, `store.Log`,
`store.load_config`, `watch.raise_file_limit`, `collect.TOOLS`.

**Interfaces — produces:**

```python
HOST, PORT, BEAT, MAX_STREAMS, MAX_BODY = "127.0.0.1", 8424, 25, 8, 1024
TOKEN_PLACE, NONCE_PLACE = "__BOARD_TOKEN__", "__CSP_NONCE__"      # replaced in index.html
def make_server(engine, config: Config, log: Log, port: int = PORT): ...    # a ThreadingHTTPServer with .port and .token
def main(tools: Tools = TOOLS) -> int: ...
```

**From Task 1:** the forms of `Host`, `Origin` and the login header are the ones in `request-headers.json`. If one of them
differs from Contract 6, stop and report.

**What the signatures do not say**

- The checks, their order, the error object and the headers come from `hooks/dashboard/server.py`, copied, not imported. Host
  and `Origin` belong together: a request for the configured name needs `http://<that name>`, one for the loopback address
  needs `http://127.0.0.1:<port>`.
- A stream: `event: board` with the object on one `data:` line, `event: beat` with a `data:` line (an event without one never
  reaches the page). The handler waits with `select` on two things at once, the connection and one end of a
  `socket.socketpair()` that `engine.listen` writes to, until the next beat is due. A readable connection that gives no bytes
  has been closed: the stream ends at once. Only the newest object is sent. `page_opened()` when the stream starts,
  `page_closed()` when it ends, however it ends.
- A refused request is one log line, `refused code=403 why=origin`, with a fixed word for each row of the table.
- `main`: `os.umask(0o077)`, the limit of open files, config, the judges folder if it is missing, engine, port. A bad config
  and a taken port are logged (`stopped why=…`) and return 0, any other failure to start returns 1.
- What the engine asks of the server:
  - A listener runs on the loop's, GitHub's or another request's thread, so it only writes one byte to the socket pair without
    waiting, leaves a full pair alone, and never calls `stop()`.
  - `page_opened()` and `page_closed()` come in pairs. A missed `page_closed()` keeps the backup reads running for good. Neither is
    called for a refused ninth stream.
  - `choose()` with a name makes one git call in the request's thread and publishes nothing: the page hears of the choice through the
    stream, after that card was read.
  - `snapshot()`, `drop()`, `note()` and `page_opened()` can wait for a save of `state.json`, never for a read.
  - The engine checks no types. The list of texts in `order`, `type(value) is bool` for `card`, the 200 characters and the line
    breaks of a note are the server's.
  - Only `Refused` has a status, a code and a sentence. Any other error is caught before Python's server prints it with its text.
  - The note and `link` come uncleaned: JSON goes out with `ensure_ascii`, so that one `data:` line cannot break.
  - `offered()` can be empty, if git has never answered since the start.
  - `health.judges.ok` is false until Task 7 and `ping` is null until Task 10.
  - Before `engine.start()`: the limit of open files and the judges folder, which else is watched only from the next read on.
  - `stop()` waits for the read that is running, up to 5 seconds for the list and 2 for each git call. It does not wait for a
    question to GitHub, whose `gh` may live on for up to 15 seconds.
- The sentences: 403 "This request was not sent by the board's own page.", 404 `card_gone` "That card is no longer on the
  board.", 400 for a Done card "That card is done, so it has no place number.", 400 for a name "That feature card is not
  there any more.", 500 `write_failed` "The board could not save that. Nothing was changed.", 503 "Too many pages are open."

| Test | Given → expected |
|---|---|
| `host: only the loopback address with its port and the configured name` | Another name, another port, two `Host` lines, none → 403 |
| `login: the configured name needs his login; the loopback address refuses any Tailscale- or X-Forwarded- header` | Missing, another login → 403. Header forms from `request-headers.json` |
| `scenario: A request that is not his` | The seven examples → 403; the engine is not called |
| `address and method: 404, then 405, also for HEAD, PUT and an unknown word` | `/x` → 404 `not_found`; `POST /`, `GET /api/pin`, `HEAD /`, `PUT /api/pin`, `BREW /` → 405 `method_not_allowed` |
| `token: missing, wrong or in the wrong place is 403` | `t` only for the stream, `X-Board-Token` only for the others |
| `origin: a POST needs exactly one, and it is the address of its own Host` | None, two, `null`, the other of the two addresses → 403 |
| `order: a request that is wrong twice gets the first answer in the table` | Each neighbouring pair of rows |
| `body: 415 for another type; 413 without a length, chunked, or over 1 KiB; 1,024 bytes pass` | `text/plain` → 415 `bad_content_type`; two lengths and 1,025 bytes too → 413 `too_large`; a drop padded with spaces to 1,024 → 200 |
| `fields: exactly the route's fields and types` | More, fewer, doubled, wrong types; a note of 201 characters or with a line break → 400 |
| `link: a name, true, false and null pass, a feature card called "No card" is a name` | The engine gets `"phone-layout"`, `True`, `False`, `None` and `"No card"` |
| `link: 1, 0, 1.0 and 0.0 are not true and false` | 400, also for `""`, a list and a missing field, and the engine is not called; a name that is not offered is 400 too |
| `link: true on a card without a link changes nothing` | With the real engine: 200 `{"ok": true}`, state file byte for byte the same |
| `card: gone is 404 card_gone; a Done card, a doubled ID and an order without the card are 400` | With the real engine; an unknown ID beside the dropped one is skipped, 200 |
| `write: a state file that cannot be written is 500 write_failed; anything unexpected is 500 internal_error without its cause` | The body has only `error` and `message`, without the marker word of the exception |
| `repeat: the same POST twice leaves the same board` | A drop, a link, "No card" and a note, twice each → `state.json` as after the first |
| `names: /api/links gives exactly {"cards": [...]}` | `["phone-layout", "search-filters"]`, in the engine's order |
| `headers: a fresh nonce for the one script and the one style, no-store, nosniff, no framing` | The policy of the hook dashboard |
| `stream: the object at once and after each change, also if only a time in health is newer; a beat that a page receives` | `BEAT` set to 0.2 |
| `stream: a ninth is 503, and one that closes makes room at once` | Room within 1 second, with `BEAT` at 25 |
| `stream: the engine hears of every start and every end` | `page_opened` and `page_closed` once per page; the refused ninth calls neither |
| `scenario: Private text never reaches a browser` | Real engine, fake tools, a marker word in the folder, prompt, command, transcript, card text and pull request title; page, stream, names and log are read |
| `start: a bad config and a taken port end with 0 and one line in the log, another failure with 1` | `stopped why=config_type field=folders`, `stopped why=port_taken` |

**Settled in Task 5,** each with a test unless it says otherwise:

- `FakeEngine`, `board_object` and the client stand in `server_kit.py`, not in `testkit.py`; Task 6 uses them too. The rows that need the real
  engine, the streams and the start are in `server_live.test.py`.
- The page is `server.PAGE`, read once by `make_server`; if it cannot be read, that is a failure to start.
- One file would have been over 400 lines, so `wire.py` and `checks.py` stand beside `server.py`.
- Only an error of the page's own socket means that the page has gone. Any other, also one of the operating system, is a line in the log and a 500.
- A path is what stands before the first `?`, matched exactly. A query is ignored, except `t` of the stream, which must be there once.
- `localhost` is not one of the two names. The login header must be there exactly once.
- `application/json` may carry `; charset=utf-8` and nothing else. Any `Transfer-Encoding` is 413.
- A doubled key, `NaN` and nesting that is too deep are 400. A note may have no line break that `str.splitlines` knows, so also no U+2028.
- The words in the log: `host login path method token origin type size fields card streams`, and `request` for one that Python cannot parse.
  `write_failed` is logged by the engine alone; any other error as `error type= file= line=`.
- Every answer is the error object, also where Python's server would send HTML: 405 for an unknown method, 400 for a request it cannot parse.
- A request that is cut off, or not whole after `READ_LIMIT` (10 seconds), ends without an answer. A page that takes nothing for `SEND_LIMIT` (10
  seconds) has gone.
- "With `select`" above means `select.poll`: `select.select` raises an error for a socket number of 1,024 or more, and the board raises its own
  limit of open files past that (measured on both Pythons).
- A stream takes its place, listens, tells the engine and makes the first object before it answers, so a start that fails is a 500 and keeps no place.
- `main` takes the port before it starts the engine: a second copy reads nothing and leaves one line in the log. `SIGTERM` and `SIGINT` end it with 0.
- A `beat` comes every 25 seconds also while the board changes all the time: an object does not start the 25 seconds again.
- The pause after a local read that raises grows: 5 seconds, doubled each time, at most 300; a read without an error sets it back. A ring, a page or a
  choice still reads at its own time. For the backups such a read counts as the end of its kinds, or an open page would ask for it every 5 seconds.
- `tick` takes its time under the desk's lock: otherwise an answer from GitHub in that moment looks like a clock that was set back.
- 128 callers may wait to be let in. Python's own number is 5: with more at once, or on a busy Mac, macOS turns some away (seen as one red run of `gone:`,
  then shown on both Pythons).
- A header value folded onto a second line: Python 3.9 refuses it, 3.14 joins it and lets it in only if the value is right. No check of our own.
- Known, no test: a page that leaves while its 500 is being written; a stream that begins in the moment in which the server ends.

**Break on purpose:** remove each check of Contract 6's table in turn → its own test; `value in (True, False)` in place of
the type check → "1, 0, 1.0 …"; notice a closed stream only at the next beat → "makes room at once".

- [x] **Tests only.** Red: `ModuleNotFoundError: No module named 'server'`.
- [x] **Code only.** Green on both Pythons, and ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): the server and its checks`. Then the task's
  review.

---

### Task 6: The page

Spec: Contract 9, the words in Contracts 1, 4, 5, 7 and 8, and the "Page" line under Tests. Part 6A, the split 6A2, part 6B.

**Files:** Create `session-board/index.html` (under 800 lines) and, in part 6A2, `page_join.py` and the `page_*.js` (each under 400 lines); tests `session-board/page_join.test.py`, `session-board/page.test.py`,
`session-board/page_connection.test.py` (every row that begins with `clock:`, `scenario:`, `connection:` or `start:`) and
`session-board/page_moves.test.py` with `session-board/page_menu.test.py`, with their kits `session-board/page_kit.py` and, for the last two,
`session-board/moves_kit.py`. They load `hooks/dashboard/page_testkit.py` by its path for `Chrome`, `Tab`,
`shared_chrome` and `close_shared_chrome`, and run the real `server.py` with `FakeEngine`. Without Chrome each test is
reported as skipped, by name.

**Interfaces — consumes:** the object, the routes and the placeholders of Task 5.

**From Task 1:** M2 and M3 say how each phone comes back after a lock and after a restart. If `visibilitychange` was not
enough on one of them, the main session adds the event that was, before part 6A starts.

#### Part 6A: what it shows

**Words.** From the spec, word for word; the ones marked * are new.

| Where | Words |
|---|---|
| Needs, focus | `3 need you`, `1 needs you`*, `Nothing needs you`; the field's label is `What matters most now`* |
| Merge count | `2 to merge, 1 without a card, GitHub last read at 2:06 PM`; without the middle part at 0; `Nothing to merge, GitHub last read at 2:06 PM`; `at least 97 to merge, …`; `GitHub has not answered yet`; in place of the last part `GitHub not answering, last read at 1:55 PM` |
| Connection | `Connected, sessions last read at 2:09 PM`; `Disconnected. This list is from 2:09 PM`; `Sessions have not been read yet`*; `Connecting` and `Disconnected. No list has come yet`, before the first board |
| Banners | `Live updates are not working`; `Judges are not being tracked: their hook is off or not working`; `The session list cannot be read. This one is from 2:09 PM.`*; `Pins, links and the focus note were reset at 2:09 PM`* |
| Stages | The bold words of S1 to S7. S5: `Merged, steps left`, `Merged, steps unknown`, `Merged, wrapping up`, and the same after `PR closed`. S7: `No card linked`, or `Stage unknown` if `link` is set |
| Lines | The bold words of L1 to L7, then `, 12 min` or `, at least 12 min`; `Judge started 12 min ago`, from 2 hours on `Judge started 2 h 5 min ago, no end seen` |
| Durations* | `under 1 min`, `12 min`, `2 h 5 min`, `3 d 4 h`; `1 h` and `1 d` without a rest; cut, never rounded up |
| Times* | `2:09 PM` in the device's zone; on another day `Dec 26, 2:09 PM` |
| Tags | `Judge`, `PR draft`, `PR unknown`, `Check link`, `PR merged`, `PR closed` |
| Bottom | `Ranked by Claude at 2:10 PM, 4 of 24 today, 8,808 tokens` (then `, no more today`), `Not ranked yet`, `Ranking is off`, `Ranking failed at 2:10 PM`, `Ranking at 2:10 PM not used`, and `Ranking failed`*, `Ranking not used`* without a time; `1 change came without a ping today`, `3 changes came …`*; `Pings are off`*; `1 background job without a running process is not shown`*, `2 background jobs … are not shown`* |

**Colors** (contrast calculated: text at least 5 to 1). Ink `#202124`, softer ink `#4a4e53`, Done ink `#5a5e63`, border
`#75797e` on `#f1f3f4`; dark: `#f1f3f4`, `#d0d4d8`, `#a9adb2`, `#8b9096` on `#17181a`.

| Stage | `pr_open` | `planning` | `building` | `review` | `merged` | `done` | `no_card`, dashed |
|---|---|---|---|---|---|---|---|
| Light | `#e0d0f7` | `#fdeea3` | `#cbe0fb` | `#bfe9e3` | `#c9ecc8` | `#e4e6e9` | `#ffffff` |
| Dark | `#4b3a6b` | `#574710` | `#1f416b` | `#114f4a` | `#24502a` | `#2c2e32` | `#202124` |

**Hooks for the tests:** `#needs`, `#merge`, `#connection`, `#focus`, `#banners`, `#cards` with one
`li[data-id][data-stage][data-line]` per card, inside it `data-role` = `name`, `stage`, `line`, `tags`, `pin`, `handle`,
`menu`; `#bottom`; `#say`, the live region for screen readers.

**What the tests do not say.** The page closes a broken `EventSource` itself. It then sends `POST /api/focus` without a body:
403 means that the token is old, so it reloads once (remembered in `sessionStorage` until a board arrives); any other answer
means "open the stream again now", and none counts as a failed try. Clocks add the difference between the object's `now` and
the device's clock. The focus field takes a new text only while he is not typing in it.

**When the connection breaks** (Contract 9). Mark ruled the 3 seconds, and that the 60 stay; the pace of the tries, the device
that slept and the words before a first list are Claude's picks.

- One try is the question above and then a new stream, until its first event. The first begins at the break, each further one
  half a second after the last one failed, and from 10 seconds after the break on, 5 seconds after. A stream that has lived
  for 10 seconds starts this count again, a shorter one does not: otherwise a stream that breaks after each first object
  would be opened again without a pause, and each one makes the board read everything.
- A try without an event after 10 seconds has failed: a Mac that lost its power refuses nothing, it just never answers.
  Never two tries at once.
- The 3 seconds count from the first break since the last event. A try that fails, or a stream that opens and says nothing,
  does not start them again. Only an event ends them, not the opening of the stream.
- 60 seconds without an event on a stream that looks open: the page says "Disconnected" at once, closes that stream and
  tries as after a break. Otherwise it would wait on a dead line for good.
- During the 3 seconds the page keeps the word it had. So a break after 59 silent seconds can take until 62 to be said.
- The device slept with the page in front: the page's tick of a second comes more than 10 seconds late. That counts like a
  return from hidden, before the 60 seconds are looked at.
- Hidden: the stream, the try and every timer end. Back again: a new stream at once, without the question first, and the 3
  seconds and the quick tries from that moment, however long the page was hidden and whatever broke before. If it said
  "Disconnected" before, it says so until an event comes.
- `BREAK_LIMIT`, `SILENCE_LIMIT`, `TRY_LIMIT` and the pauses are named constants in the script.

**What the server asks of the page** (from the review of Task 5)

- An icon of its own as `data:`, or browsers ask for `/favicon.ico` and `/apple-touch-icon.png`: each is a 404 and a `refused` line in the log.
- Both placeholders, `__BOARD_TOKEN__` and `__CSP_NONCE__`. The policy blocks an inline `style="…"` and `on…=`, and allows pictures only as `data:`.
- A ninth stream (503) and an old token (403) are plain JSON answers: an `EventSource` cannot read them and does not come back by itself.
- The probe without a body gets 403 for an old token, else 415, or 400 if the page sets a type. 403 can also mean host, login or origin, so the page
  reloads only once. Each probe is one `refused` line.
- Any event is a sign of life, not only `beat`.
- `/api/links` can be 200 with an empty list while git has not answered since the start. That does not mean that there are no cards.
- A choice of a link is answered before the board shows it: the new object comes after that card has been read.
- The first object of a new stream is the last known one, the fresh one follows; the same object may come twice.
- A note has at most 200 characters as Python counts them: an emoji is 1, while `maxlength` counts it as 2. A line break, also U+2028, is a 400, so the
  page takes them out when he pastes.
- `health.judges.ok` is false until Task 7, so that banner shows until then. `health.ping` and `missed_pings` are null until Task 10.
- A drop can get 400 "That card is done, so it has no place number." while a card looks Done for a moment. The page shows the sentence and goes on
  with the next object.
- Only `127.0.0.1:8424` and the configured name work, `localhost` does not.

| Test (`page.test.py`, time) | Given → expected |
|---|---|
| `file: one script, one style, both with the nonce, no handler attribute, no outside address` | Each with `__CSP_NONCE__`; no `on…=`; no `src` or `href` to another host |
| `top: the merge count in each of its forms` | Each form above |
| `top: 0 is plain text, 1 and 3 are a button` | No button at 0; `1 needs you`; `3 need you` |
| `needs: each tap goes to the next card that needs him, marks it and reads it out, and starts again after the last` | Places 4 and 9, then 4; the list is unchanged |
| `needs: Enter does the same, and the focus stays on the button` | After three times Enter the button is still `document.activeElement` |
| `cards: every stage has its words and its color, every form of S5 its own` | The words and the background colors of the tables, light and dark |
| `cards: every line, both forms of Idle, at least, no time, a judge after 2 hours` | The words of the table, for 12 minutes, 2 h 5 min, `at_least` and `none` |
| `cards: every tag, and only when its rule fits` | T1 to T5 |
| `cards: one that needs him has bell, thick border and words, and keeps its stage color` | Each of L1 to L3 on `planning`: a bell, a border of 3 pixels or more, background still the one for `planning` |
| `cards: a Done card is last, gray and faded, with a menu but no number and no handle` | Below every other card; no `handle`, no `pin`; Done ink |
| `cards: a name with HTML in it is text` | No element, no request, no policy error |
| `banners: each one alone, all together, and none` | The four sentences of the table; none → `#banners` is empty |
| `bottom: each ranking state, hidden jobs, missed pings, pings off, and nothing of pings while they are null` | `off`, `failed`, `unused`, `capped`, `ok`, `at` null; `hidden` 0, 1, 2; `missed_pings` null, 0, 1, 3; `health.ping` null, good, bad |
| `clock: times go on from the server's time and ask for nothing` | Device clock 10 minutes off; no request |
| `scenario: The Mac goes away while the page is open` | A stream that stays open and silent: nothing at 59 seconds; at 60 "Disconnected", since when, every card faded, no clock moves; a new stream is asked for, and the next event ends it |
| `scenario: The connection breaks and is back within 3 seconds` | The stream ends, the server refuses, then answers after 2 seconds → "Disconnected" was never on the page, not for one drawing, and no card was faded |
| `scenario: The connection breaks and stays away` | Still "Connected" at 2.5 seconds; at 3.5 "Disconnected", since when, cards faded, clocks still; it goes on trying, and the first event ends it |
| `scenario: He unlocks his phone` | Hidden for 5 minutes on the page's clock, back, an event after 1 second → `Connected, …` is the only text all the time, then the new list is there. Hidden again, back, no answer → `Connected, …` at 2.5 seconds, "Disconnected" at 3.5 |
| `connection: a try that fails or a stream that opens without an event does not start the 3 seconds again` | Tries that are refused, answered with 503, or opened without an event → "Disconnected" at 3, not later |
| `connection: the next try comes after half a second, and from 10 seconds on after 5` | Counted at the server, also for a stream that breaks after each first object: no more tries than that |
| `connection: a device that slept with the page in front is not disconnected at once` | The page's clock jumps by 5 minutes → "Connected" stays, a new stream; no answer → "Disconnected" 3 seconds later |
| `connection: a try that never answers is given up after 10 seconds, and there are never two at once` | A server that takes the call and stays silent → the next try comes, one open connection at a time |
| `connection: hidden during a break asks for nothing, and back again it has 3 new seconds` | Broken for 1 second, then hidden: no request while hidden; back, refused → `Connected, …` at 2.5 seconds, "Disconnected" at 3.5. Broken for 20 seconds, then hidden, back, refused → "Disconnected" stays, and the tries come every half second again |
| `connection: a hidden page closes its stream, and opens a new one when it returns` | The server sees the stream end, then a new one, and no page load |
| `connection: a refused token reloads the page once, not twice` | Another token at the server → 1 page load, then connected; refused again → no second load |
| `start: before the first read nothing says that nothing needs him` | `health.sessions.at` null → `Sessions have not been read yet`, and `#needs` is empty |
| `start: a page that gets no list says so after 3 seconds` | `Connecting` at 2.5 seconds, `Disconnected. No list has come yet` at 3.5; the first board ends it |
| `layout: two across at 390 pixels, nothing to scroll sideways at 320` | The first two cards have the same top; at 320 `scrollWidth <= innerWidth`, also with a name of 60 letters |
| `contrast: every text has 4.5 to 1, light and dark` | Measured on the drawn page |
| `motion: with reduced motion nothing moves` | Every transition and animation lasts 0 seconds |
| `focus note: Enter saves it once, a board that arrives while he types changes nothing, 200 characters fit` | 1 `POST /api/focus`; typed text and cursor stay; a 201st character is not taken |

More rows, written after the main session had read the page:

| Test | Given → expected |
|---|---|
| `cards: an object that comes twice changes nothing, and a card keeps its element` | The same `li` as long as its `id` is there, also in another order |
| `cards: a stage and a line nobody has seen are said to be unknown, and an object that cannot be read changes nothing` | `Stage unknown`, `State unknown`; no cards, or one `id` twice → the last list stays |
| `contrast: the words in the empty field have 4.5 to 1 too, light and dark` | The placeholder; the browser's own color has 3.49 in dark |
| `focus note: leaving the field …`, `… an error answer and a lost one …` | Leaving saves like Enter, Escape saves nothing; `#trouble` says what failed, the next save that works empties it |
| `focus note: a field that he only entered saves nothing and shows the newest text` | Otherwise the phone would write its old note over a newer one from the Mac |
| `focus note: the board's own text typed again while another is on its way is sent too` | Two `POST`s |
| `focus note: a late error to an older text …`, `… what he types while a save is on its way …` | The newest text is his, whatever the older answer says |
| `focus note: the board's text put back by hand ends the error`, `… hiding the page saves what he typed, once` | No error left standing; one `POST`, and a text whose save failed is still there |
| `clock: the difference to the server is taken anew from each object` | The device's clock is put on by 10 minutes |
| `connection: any event is a sign of life …`, `… a stream that lived 9 seconds …`, `… comes back from the browser's own store …` | A beat counts like a board; 9 and 10 seconds; `pageshow` |

**Settled in Task 6A,** each with a test unless it says otherwise:

- The focus note has a text that is not saved yet from the first letter he types until a save of it works, he presses Escape, or he puts the text
  back that the board has. Only such a text is sent, and only such a text, or one on its way, keeps a board from changing the field.
- `Connecting` and `#needs` without a word until the sessions have been read once. The banners about the session list and the judges wait for that too.
- Fading is done with colors, not with `opacity`, so the text keeps its contrast. A name is cut after two lines with `…` (no test).
- One column at 320 pixels, two from about 340 (the test asks for two at 390).
- The field's label is for screen readers; what he sees in the empty field is the same words as a placeholder.
- Known, no test: that sending a note ends its draft (leaving the field ends it too), and `opacity: 1` of the placeholder.
- With one card that needs him, a second tap on the count goes to it again but is not read out again (no test).
- A lost reply to a note is said at once if the connection fails at once, else after 3 seconds. Contract 6 asks for 3 seconds in both cases: part 6B
  builds one way to send for note, pin and link, and it waits.

**Break on purpose:** `innerHTML` for the name → "is text"; the device's clock alone → "from the server's time"; no memory of
the reload → "not twice"; overwrite the field on every board → "while he types"; say "Disconnected" at the break → "back
within 3 seconds"; count the 3 seconds from the last try → "does not start the 3 seconds again"; keep the time of the last
event over a hidden page → "He unlocks his phone"; no limit for a try → "is given up".

- [x] **Tests only.** Red: the suite says that `index.html` is missing, once per test.
- [x] **Code only.** Green on both Pythons, and ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): the page`.

#### Part 6A2: the page in several files

Mark ruled on 2026-12-27: the page's program goes into files of its own, and the server joins them into the one page when it starts. The browser
still gets one page with one script and one style. Reason: part 6A fills 741 of 800 lines, and part 6B needs far more than the rest.

- `index.html` keeps the head, the style and the markup. Its one script holds `'use strict';`, a line `__PAGE_SCRIPT__` and `start();`.
- The parts, joined in this order, each under 400 lines and with a heading comment: `page_words.js` (numbers in, text out), `page_draw.js` (the state
  and the drawing), `page_note.js` (the focus note), `page_live.js` (the connection, and `start`). Part 6B adds `page_moves.js` and `page_menu.js` before the last.
  They share one scope, as today; nothing in a part runs before `start()` but its constants and the first state.
- `page_join.py`, new, with `page_join.test.py`: `PARTS` and `read_page(path) -> str`, which puts the parts that lie beside `path` in the place of
  `__PAGE_SCRIPT__`. A page without that line is returned as it is (the server's own suites use one). A part that is missing raises, so the server
  does not start; a part with `</script`, `<!--` or a placeholder in it raises too. `server.make_server` calls it: `server.py` has 16 lines left.
- `page_kit.page_source` reads through `read_page`, so `BOARD_PAGE_UNDER_TEST` points to an `index.html` with its parts beside it, and a break copies
  the folder's `index.html` and `page_*.js`. `file: one script, one style …` looks at the joined page, and at the lines of each file.
- Nothing he sees or that the suites measure changes. The joined page is the page of part 6A but for headings, order and `start()`.

| Test (`page_join.test.py`) | Given → expected |
|---|---|
| `join: the parts stand in the page in their order, once` | Three parts → one text, nothing left of the placeholder |
| `join: a page without the place is returned as it is` | Byte for byte |
| `join: a part that is missing raises, and the server does not start` | Exit 1, one `error` line, no port taken, as for a missing `index.html` (Task 5): a file can be missing for a moment while an update is pulled, and then the next start works |
| `join: a part that would end the script, or holds a place of the server, raises` | `</script`, `<!--`, `__CSP_NONCE__`, `__BOARD_TOKEN__` |
| `join: the real page has one script, and every page_*.js of the folder is in it` | A part that is forgotten in `PARTS` turns it red |
| `join: the server serves the joined page` | The page that `GET /` sends is the joined one, no placeholder left |

- [x] **Tests only,** with the change of `page_kit.py` and of `file: …`.
- [x] **Code only.** All page and server suites green on both Pythons.
- [x] **Breaks.** Another order, a part left out, the check for `</script` taken away.
- [x] **Main session.** Checked, receipts, card. Commit `refactor(session-board): the page in several files`.

#### Part 6B: what he can move

**Files:** Create `page_moves.js` (the one way to send, and dragging) and `page_menu.js` (the menu, the list of links, the pin mark), joined in
this order before `page_live.js`, under 400 lines like every part; the style goes into `index.html`, under 800. The tests are two suites,
`page_moves.test.py` (`drag:`, `drop:`, `moves:`) and `page_menu.test.py` (the rest), because one would have passed 800 lines.

**What the tests do not say**

- The handle alone has `touch-action: none` and takes pointer events with `setPointerCapture`. The new place is before the
  first other card for which the pointer is above its lower edge and, in the same row, left of its middle; below the last
  numbered card it is the last number.
- While he holds a card near the upper or lower edge of the window, the page scrolls by itself (Mark ruled on 2026-12-28).
- While a finger is down or a menu is open, the newest board waits and is drawn afterwards. The list he sees at that moment,
  without the Done cards, is what `order` sends. The page draws his list at once and keeps it until a board arrives.
- No reply: wait 3 seconds for a board that shows what was sent, then say `That did not reach the board. Try again.` An error answer shows the
  server's sentence.
- The menu is a `role="menu"` with real buttons: arrows, Home, End and Escape work, and the focus returns to the card's menu
  button. "Link to a card" opens a second list in the same place, from `GET /api/links`.

| Test (`page_moves.test.py`, `page_menu.test.py`, time) | Given → expected |
|---|---|
| `drag: a finger on the handle moves the card, and the whole list as he saw it is sent` | A to place 3 of A, B, C, D → `{"id": "A…", "order": [B, C, A, D]}`, Done cards left out |
| `drag: a finger anywhere else scrolls and sends nothing` | `scrollY` grows, no `POST` |
| `drag: a new order waits until the finger lifts` | D, C, B, A arrives during the drag → still B, C, A, D is sent |
| `drag: with a mouse, and let go below the last numbered card` | Card 1 let go there → last number; Done cards stay below |
| `menu: opens with the keyboard, arrows move, Escape closes, the focus comes back` | Enter: the first entry has the focus; Down and End move it; Escape: the card's menu button has it |
| `scenario: No mouse and no touch` | "Up" pins it one place higher, the focus is on the same card, `#say` holds the new place |
| `menu: Move to top, Down and Release pin send their lists; the first card has no Up, the last no Down` | Release → `"order": null` |
| `menu: an open menu holds new boards back` | A board in another order → no card moves until Escape |
| `link menu: What the folder says, No card, then the feature cards in the given order` | `null`, `false`, the name |
| `link menu: on a Done card too, where it is the only choice` | No Move, Up, Down or Release; the two fixed choices and the names |
| `menu: Keep this link, or Keep "No card", sends true` | `check_link` with and without `link` |
| `menu: Keep is there only if the card asked when the menu opened` | `check_link` turns true while it is open → no Keep until it is opened again |
| `pin: the mark shows the number, one tap releases it` | `pin` 3 → the mark says 3, its label `Pinned at place 3. Release`; a tap → `"order": null` |
| `reply: a lost one waits 3 seconds for the stream; a board in time says nothing` | No reply, no board: words at 3 seconds, none at 2.5; a board after 1 second that shows the move: none at all |
| `reply: an error shows the server's sentence` | 404 `card_gone` → its `message`, word for word, and the list from before |

Added to the table while building:

| Test | Given → expected |
|---|---|
| `drag: a small movement on the handle is a tap and sends nothing` | 5 pixels: nothing; from 6 pixels it is a drag, and letting go at the old place sends too |
| `drag: a cancelled one sends nothing and shows the newest board` | A cancel, Escape, a hidden page |
| `drag: a second finger changes nothing` | On another handle, while the first one drags → one `POST`, the first one's |
| `drag: with the page scrolled` | 30 cards, on 390 and on 1280 pixels → the right place |
| `drag: held near an edge the page scrolls by itself, and stops when he moves away` | From the last row to place 1 in one go, and down |
| `drag: an error in the middle leaves no card shifted, and the next board is drawn` | One call inside the page throws → no mark left, and a new drag works |
| `drag: the mark for the last place stands behind the last numbered card` | With Done cards below → neither they nor the list as a whole are marked |
| `drop: his list stays until the next board` | A tick and a heartbeat keep it; a board ends it |
| `moves: names with HTML in them are text in the menu, in the links and in #say` | As for the cards |
| `moves: the menu, the marks and the handle can be read and hit` | Contrast, 44 pixels, 60 names on 320 by 568 |
| `menu: while one is open, the clocks and the connection line go on` | Only the board waits |
| `menu: a tap outside closes it and presses nothing` | On the needs button and on a pin |
| `menu: a page that gets hidden closes it, and the newest board is there` | The board that waited is drawn, nothing is sent |
| `menu: after a press outside that makes no click, the next key press counts` | The right mouse button outside, then Enter on a menu button |
| `link menu: a feature card that is called "No card" is still a card` | The fixed one sends `false`, the other its name |
| `link menu: names that cannot be read leave the two fixed choices` | No answer, and an error |
| `reply: a connection that fails at once is said after 3 seconds too, for a move, a link and a note` | For a note only a board with his text says it instead |
| `reply: the late answer to an older move changes nothing` | The second list stays, no words |
| `focus note: a board with the text of a failed save ends the error` | The next board may change the field again |
| `focus note: a saved note does not go back to the old one while a menu is open` | The board with the new note waits → the field keeps his text; the same while he drags |

Added after the review (`page_menu.test.py`, or the suite that is named):

| Test | Given → expected |
|---|---|
| `connection: a reload for a refused token keeps a note that is not saved` (`page_connection`) | Typed, failed or on its way → the text and the words are there after the reload, Enter saves it once; kept for one reload only |
| `connection: a note that was saved after all is not called lost after the reload` (`page_connection`) | The first board holds his text → no words, nothing sent |
| `reply: a board that does not show the move does not answer for it` | A move, a release, a name, "No card", Keep → the words come at 3 seconds; for "What the folder says" any board is an answer |
| `reply: a board that shows the move answers for it, also when other cards have gone` | Its place is counted without the cards that are gone or Done; the moved card itself gone → no words |
| `reply: a later board that shows the move takes the words away` | One without the move leaves them |
| `reply: the words about a note stay when a move works, and the other way round` | Both at once: the note's words first |
| `focus note: a save that failed is not sent again by hiding the page` | Hidden and shown: no `POST`; one more letter and hidden: sent once |
| `focus note: a save that failed is not sent again by leaving the window, but by leaving the field` | Another tab comes to the front: no `POST`; the Tab key: sent once |
| `focus note: words about a note are said to a screen reader too` | An error answer and a lost one → `#say` has them |
| `link menu: an empty list of names is said` | `[]` → `No feature cards were found.` |
| `drag: Escape ends it and leaves the note he is typing alone` (`page_moves`) | The card goes back, the text stays, Enter saves it |
| `drag: held at the very edge of the window the page stops at the end of the list` (`page_moves`) | 5 pixels and 1 pixel from the edge, 20 seconds → not past the end from before the drag |
| `drop: the pin marks show the places of his list until the next board` (`page_moves`) | After an error answer the old numbers come back |
| `moves: the handle is no stop for the keyboard` (`page_moves`) | `tabindex="-1"`, `aria-hidden="true"` |

`stream: a beat comes every BEAT seconds also while the board changes all the time` (`server_live.test.py`) wants at least 5 of its 15
objects, not each: on a busy Mac the stream rightly sends only the newest.

**Settled while building**

- One main pointer; with a mouse the left button. A drag that is cancelled in any way sends nothing. The cards do not flow while he drags: the held
  card follows, and a bar stands where it would land.
- What the menu offers is decided when it opens. Tab, a tap outside and a hidden page close it; a tap outside presses nothing else.
- An answer to an older sending of its kind (note; move or link) changes nothing.
- An unsaved note goes through the reload for a refused token in `sessionStorage`, for that one reload, and counts afterwards as one whose
  save failed. Such a note is not sent by hiding the page or by leaving the window; Enter, leaving the field or a new letter sends it.
- The words about a note and those about a move or link are kept apart; a sending that works takes away only those of its kind.
- Until a board or an error answers a drop, the dropped card and every pinned card show their place in his list.
- After a lost reply his list stays on the screen until the next board; only an error answer brings the board's list back at once.
- Known, no test: iPhone's text selection and callout on the handle, `100dvh` with the address bar, and how fast 600 pixels a second feel. Task 9 looks.
- Seen once in 12 runs of `page_moves.test.py`: Chrome quit by itself while a new tab was opened, and that one test was red. Not seen again in
  20 more runs and 40 of that test alone; cause unknown.
- Known: without `pointercancel` alone, or without `lostpointercapture` alone, no test turns red, because each covers for the other; without both one does.

**Break on purpose:** listen on the whole card → "anywhere else scrolls"; draw boards during a drag → "waits until the finger
lifts"; send the list the board has now → the same test; drop the wait of 3 seconds → "a lost one …".

- [x] **Tests only.** Red: each test names the handle, menu or list that is not there.
- [x] **Code only.** Green on both Pythons, and ten times in a row.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] **Main session.** Checked, receipts, card. Commit `feat(session-board): dragging, pins and the menu`. Then the task's
  review.
- [x] **Review of Task 6.** No blocker, four findings to fix and five small ones, all fixed, tests first; what they changed stands above.

---

### Task 7: The judge hook

Spec: "The judge hook" and "If that hook would not run" in Contract 5, the "Hook" and "Judge hook check" lines under Tests,
Known limits ("Judges show only …").

**Files:** Create `hooks/board-judge.sh`, `hooks/board-judge.test.sh`, `session-board/judge_hook.test.py`,
`session-board/fixtures/subagent-start.json`, `session-board/fixtures/subagent-stop.json`. Modify
`panes/inprocess-agents.conf`, `hooks/switch-rules.conf`, `hooks/catalog.json`, `hooks/dashboard/catalog.test.py:54,59` and
the names of its tests R2a and R2e, `hooks/run-hook.test.sh` (section 7), `docs/hooks-guide.md`, `hooks/README.md`,
`settings.json`, `session-board/collect.py`, `session-board/reads.py` (the wiring; not `engine.py`),
`session-board/collect.test.py` (the test of `sys.path`), `panes/redirect-agents.conf`, `rules/gates.md`, `CLAUDE.md`,
`skills/dispatching-pane-agents/SKILL.md`.

**Interfaces — consumes:** `hook_state.build`, `hook_state.registrations`, `hook_state.LauncherProbe`, `catalog.load`,
`hook_switches.load_rules`; `Reads.judge_hook` (part 4F).

**Interfaces — produces:** in `collect.py` `judge_hook(now: int, root: str) -> Tuple[bool, str]` (works or not,
and why not, in words), and `collect.py judge-hook` on the command line, which prints `on` or that sentence for
`board.sh status`. In the object: `health.judges`.

- [x] **Step 1 (Claude): one real payload.** ⏸ Mark's OK for one small call. In a scratch folder, `claude -p` on the smallest
  model with `--agents` that defines an agent named `compliance-judge` ("Reply with PONG and stop.") and `--settings` that
  registers `cat > <scratch>/start.json` on `SubagentStart` and the same for `SubagentStop`; ask it to use that agent once.
  Expected: `hook_event_name`, `session_id`, `agent_id`, `agent_type`. Save both, scrubbed, as fixtures. If a name differs
  from the spec's, stop and report.
- [x] **Step 2: tests of the hook,** `hooks/board-judge.test.sh`, against a temporary home folder. After every case: no
  output at all, exit 0. Red: `board-judge.sh` is missing.

| Test | Given → expected |
|---|---|
| `start makes one empty 0600 file, stop removes it` | The recorded payloads; `compliance-judge.<session>.<agent>` |
| `two judges in one session are two files, and one stop leaves the other` | Two agent IDs; after one `SubagentStop` the other's file is there |
| `another agent or another event makes nothing` | `Explore`; the events `Stop` and `PreToolUse` → the folder is empty |
| `an ID with a slash, dots, a line break, an accent, 65 letters, none, or a number makes nothing, inside or outside the folder` | Nothing new in the folder, beside it or in the home folder |
| `no judges folder: nothing is made` | It is not made either |
| `a folder without write permission, broken JSON, empty input and a closed input` | Exit 0, no output, over within 5 seconds |
| `through run-hook.sh with a keep note it is skipped` | No file with the note, one without it |

- [x] **Step 3: code of the hook.** At most 40 lines; `/usr/bin/jq` reads and checks all four fields in one call with `\A…\z`
  patterns, as `hooks/run-hook.sh` does. `chmod +x hooks/board-judge.sh`. Then green.
- [x] **Step 4: the pinned counts, tests only.** 23 → 24 and 32 → 33 in `hooks/dashboard/catalog.test.py` (constants and test
  names R2a, R2e); in `hooks/run-hook.test.sh` `board-judge` in `EXPECT_KEEP`, "16 keep" → "17 keep" in both messages, 23 →
  24 lines. Red: these four tests and a fifth, in `run-hook.test.sh`, that asks for the entry in `settings.json`.
- [x] **Step 5: the entries.** `board-judge keep` in `hooks/switch-rules.conf`. In `settings.json`, one more group at the end
  of `SubagentStart` and the same at the end of `SubagentStop`:

```json
{
  "matcher": "compliance-judge|observability-judge",
  "hooks": [
    {
      "type": "command",
      "command": "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/board-judge.sh",
      "async": true
    }
  ]
}
```

  In `hooks/catalog.json`, after the last hook of the category `workflow`, `board-judge` with `kind` `switchable`, `effect`
  `works-quietly`, both events, an empty `bypass`, and these texts: name "Judge marks for the session board"; when "When one
  of the two judges starts or stops inside a session."; summary "Tells the session board that a judge is running, by making
  one small empty file and removing it again."; if_off "The session board shows no judges, and a banner on its page says
  so."; two paragraphs of details (what the file is called and where it lies; what it misses: a judge in a terminal pane of
  its own, and one that is interrupted) and two examples (a judge runs; the board is off). Then
  `/usr/bin/python3 hooks/dashboard/build_guide.py`. The four tests and the guide's check are green.
- [x] **Step 6a: the check that tells the page, tests only.** `session-board/judge_hook.test.py`, on a temporary copy of
  `hooks/` and `settings.json`:

| Test | Given → expected |
|---|---|
| `on for both events and both judges` | `(True, "")` |
| `switched off, kept off and all-off say so` | `hook_state`'s own sentence |
| `missing, not executable, not in settings.json, settings.json unreadable, not in the catalog` | false, with a sentence |
| `there for one event only, or with a matcher that lacks a judge` | false, and the sentence names the event |
| `one running engine sees a settings entry, a catalog entry, a note and a launcher that change between two reads` | `health.judges.ok` follows each |
| `scenario: The judge hook is switched off` | Note there → `health.judges.ok` false after the next read of the list; note gone → true |

- [x] **Step 6b: the check, code only.** Read all four inputs afresh, call `build()` with a new `LauncherProbe`, and
  `registrations()` once per event with only the groups whose matcher, split at `|`, holds both names. Any exception counts
  as not working.
- [x] **Step 7: the two lines** in `panes/inprocess-agents.conf`: exactly the lines that the live copy in `~/.claude/panes/`
  has more, with their comment. `git diff --no-index` between the two files is then empty.
- [x] **Step 8: `hooks/README.md`:** `board-judge.sh` on `SubagentStart` and `SubagentStop` in the list of registered hooks,
  a short section on it, 17 `keep` and 24 switchable in "Who may be switched".
- [x] **Step 9:** ⏸ Step 7 makes sentences untrue that say the judges always run in a pane: `rules/gates.md` ("Pane-dispatch
  redirect"), `CLAUDE.md` (the `dispatching-pane-agents` line), `skills/dispatching-pane-agents/SKILL.md`,
  `panes/redirect-agents.conf`, and `pane-dispatch-guard` in `hooks/README.md` and `hooks/catalog.json`. Show Mark a one-line
  correction for each. With his OK they go into this commit; without it the pull request names them.
- [x] **Step 10: run.** All suites in `hooks/dashboard/`, `hooks/run-hook.test.sh`,
  `hooks/registered-hooks-executable.test.sh` (after `git add`), `hooks/verify-hook-wiring.test.sh`,
  `hooks/verify-hook-wiring.launcher.test.sh`, `hooks/pane-dispatch-guard.test.sh`, both `statusline-command` suites,
  `hooks/lib/write-test-marker.test.py`.

**Break on purpose:** accept any ID → "an ID with a slash …"; do not look for the folder → "no judges folder …"; keep one
`LauncherProbe` → "a launcher that change between two reads"; compare the matcher as text → "a matcher that lacks a judge".

- [x] **Step 11 (main session):** check, receipts, card, commit `feat(hooks): mark running judges for the session board`.
  Then the task's review.

**Settled in Task 7:** Mark said yes to the one small call and to all the corrections of Step 9 (2026-12-29). The suites hold
more tests than the tables: `board-judge.test.sh` has 12 (the umask, a repeated start, a link or a folder at the name, more than
one object, 2 MB of input), `judge_hook.test.py` has 9. The test of `sys.path` in `collect.test.py` names both folders now, as
part 4D says of `collect.py`. `hooks/lib/write-test-marker.test.py` has two red tests that are older than this task: they ask for
the receipt call in `panes/dispatch-pane-agent.test.sh` and `panes/run-pane-agent.test.sh`.

**Settled in the review of Task 7:** the board and `collect.py judge-hook` check the hook in `~/.claude` (`collect.live_tree()`,
looked up at each call), not in the checkout the board lies in: Claude Code runs only the hooks of `~/.claude`. So a board
started from this worktree says that judges are not tracked until the branch is merged and pulled, and that is true.
`judge_hook(now, root)` has no default for `root`. A Start leaves alone whatever lies at the marker's name, a named pipe too. Mark
said yes to correcting the comments of `hooks/pane-dispatch-guard.sh` and one sentence in the spec's Known limits (2026-12-29).

---

### Task 8: `board.sh`, launchd, the roadmap line

Spec: Contract 5 (`config.json`, the topic), "Observability", "Running it, and turning it off".

**Files:** Create `session-board/board.sh`, `session-board/serve_port.jq`, `session-board/board.test.sh`,
`session-board/launchd/local.session-board.plist.template`. Modify `README.md`. The style of script, stubs and exit codes is
that of `memsearch/bin/install-schedule` and its suite.

**From the review of Task 5:** the server compares the host letter by letter, so `setup` stores it in lower case and without a dot at the end,
with a test.

**Interfaces — consumes:** `store.py`'s file names and log lines (`health …`, `stopped why=…`, `why=ping`);
`collect.py judge-hook`; Task 1's `tailscale-status.json` and `serve-status.json`.

**Interfaces — produces:** `board.sh setup --repo <owner/name> --folder <path> [--folder <path>…] | on | off | status`. Exit
0 done, 1 refused and nothing changed, 2 a step failed and is named, 64 wrong use. launchd label `local.session-board`.

- **From Task 1:** the stubs answer with `tailscale-status.json` and `serve-status.json`. If M6 needed more than full paths
  for a sign-in, that goes into the template.
- Template: `/usr/bin/python3` and `__HOME__/.claude/session-board/server.py`, `RunAtLoad` true, `KeepAlive` with
  `SuccessfulExit` false, `ThrottleInterval` 10, both outputs to `/dev/null`. When rendering,
  `__HOME__/.claude/session-board` becomes the script's own folder, any other `__HOME__` the home folder.
- `setup` checks everything before it writes: wrong use, each folder, that the first one is a main checkout (`.git` is a
  folder), Tailscale `Running` with a name and a login. The name loses its final dot. The topic is 32 random letters and
  digits without a newline, made only if there is none.
- `on`: needs a config; refuses if port 80 already leads somewhere else; job, then waits up to 10 seconds until the job itself
  answers on `127.0.0.1:8424`, else prints the reason of the last `stopped` or `error` line, whichever is newer; only then
  `tailscale serve --bg --http=80 8424`, so that port 80 never leads to another program; prints the address. A second `on` changes nothing.
- `off`: stops the job and removes its file, takes the address down, removes the judges folder. Config, state and topic stay.
- `status`: runs or not, and from which folder; if not, that the job is not loaded, or else the reason, as `on` prints it; served or not; the five marks with the age of that line; the last ping;
  today's calls and tokens from `state.json`, 0 if its `day` is not today; the judge hook's sentence. Never the topic, the
  focus note or a name.

| Test | Given → expected |
|---|---|
| `template: valid, no absolute path, starts at login, again only after a failure` | `plutil -lint`; no `/Users/`; `RunAtLoad` true; `KeepAlive.SuccessfulExit` false; `ThrottleInterval` 10 |
| `setup: writes the spec's config, 0600 in a 0700 folder` | Loaded with `store.load_config` |
| `setup: Tailscale signed out or missing, a missing folder, a first folder that is no main checkout: it says which, changes nothing, exits 1` | The state folder is as before |
| `setup: the topic is 32 letters and digits without a newline, and is never printed` | 32 bytes, `[A-Za-z0-9]` only; in no output of `setup`, `on`, `off` or `status` |
| `setup: a second run writes the config again, keeps the topic and a "ranking": false` | With another `--repo`: `repo` changes, the topic's bytes do not |
| `on: loads the job, serves port 80, waits for the answer, prints the address; twice is once` | The fake `launchctl` holds one job, the fake `tailscale` one `--http=80`; the last line has `http://desk.example.ts.net/` |
| `on: without a config, with port 80 in use, with a job or a serve that fails` | 1, 1, 2, 2, each named |
| `on: a server that stops at once shows the reason from the log` | Exit 2, with `config_type` and `repo` from `stopped why=config_type field=repo`; with an older `stopped` line and a newer `error` line, the type and file of the `error` line; `status` says the same |
| `on: started from another folder, the job runs the server.py beside it` | `ProgramArguments` holds that folder's `server.py` |
| `off: job, address and judges folder are gone, config, state and topic are not; twice is no error` | The three files byte for byte as before; exit 0 both times |
| `status: each mark on and off, not running, not served, no ping yet, yesterday's calls` | `sessions`, `bell`, `github`, `ping`, `judges`; 0 calls if `day` is yesterday |
| `status: no name, no note and no topic` | Marker words in `state.json` and `ping-topic` |

**Break on purpose:** write the config before the last check → "changes nothing …"; make a new topic each time → "keeps the
topic"; leave out the search for another use of port 80 → "with port 80 in use".

- [x] **Tests only** (`bash session-board/board.test.sh`, which ends with the receipt call of `hooks/run-hook.test.sh`). Red:
  `board.sh` is missing.
- [x] **Code only.** Green. `chmod +x session-board/board.sh`.
- [x] **Breaks.** Each turned its test red, and each file is back byte for byte.
- [x] README, Roadmap: one line that says what the page shows, that it changes when something changes and not on a timer,
  that `session-board/board.sh on` starts it, and ADR 0059.
- [x] `~/.claude/PORTS.md`: the row from Task 1 still fits. This branch does not touch that file, because the live copy has
  rows that are not committed.
- [x] **Main session.** Checked, receipt, card. Commit `feat(session-board): setup, on, off and status`. Then the task's
  review.

---

### Task 9: Live check, and shipping step 1

Everything runs from this worktree. Before Mark opens the page, Claude tells him what each browser will ask (M5). The judge
hook is not live before the merge, because hooks load from `~/.claude`; its two checks come last.

- [ ] **Step 1 (Mark):** in the worktree,
  `session-board/board.sh setup --repo <owner/name> --folder <main checkout> --folder <worktrees>`. **(Claude):**
  `session-board/board.sh on`, then `status`.
- [ ] **Step 2 (Mark):** open the address on both phones, add it to the Home Screen, link the sessions that say "No card
  linked".
- [ ] **Step 3: go through the list.** ⏸ Mark's OK for the small calls. Claude plays the sessions with throwaway ones on the
  smallest model, in a throwaway branch and with a throwaway feature card where one is needed. Mark's own sessions are only
  looked at. Write down what was seen; "not seen" is an answer.

| Check | Mark does |
|---|---|
| A permission prompt and a question ring within 2 seconds; "2 need you" goes from card to card | Watches a phone, taps the count |
| Claude finishes while a command runs: "Idle, a command still runs"; the command ends: "Idle" | — |
| A merged card with a step left is green; the step is ticked, it is gray; a step is added, it is green | — |
| A merge while the phase is implementation: "Building", "PR merged"; the backup read finds it within 5 minutes | Merges, if one is due |
| A folder leaves its merged branch: nothing changes on the card. A second pull request from there: "PR open, needs merging" | — |
| `/clear`: nothing changes. A rename: "Check link". `claude --resume` after a closed terminal: link and pin are back | — |
| Planning starts under a pick: "Check link"; "What the folder says": "Planning" | Taps the menu |
| Drag by finger on each phone; both phones at once; a change that arrives during a drag; Release | Drags |
| Up, Down and links by keyboard on the Mac | Tries it once |
| A phone locked for 5 minutes; `board.sh off` and `on` with the page open | Locks, watches |
| The merge count against `gh pr list --state open`; every gray card against the boxes in its feature card | — |

- [ ] **Step 4:** each fault found gets a failing test first, then its fix, through the loop. The results go into
  `## Verification`, without names.
- [ ] **Step 5:** "Closing a shipping step", with branch `feat/session-board`. In its pull into the live folder,
  `settings.json` and `panes/inprocess-agents.conf` need the back-up steps.
- [ ] **Step 6, after the pull:** `board.sh off` in the worktree, `~/.claude/session-board/board.sh on`, `status` names the
  live folder and says that the judge hook is on. The next real judge shows "Judge started …" on its session's card and goes
  when it ends. **(Mark)** switches `board-judge` off on the hook dashboard: within 5 minutes the banner comes; switched on
  again, it goes.

---

### Task 10: GitHub's bell (shipping step 2)

Spec: Contract 7, the ping rows of Contract 4, the "Ping" line under Tests.

- [ ] **Step 0:** a new branch from the merged `origin/main`: `git fetch origin`,
  `git switch --no-track -c feat/session-board-ping origin/main`. In the card: `branch: feat/session-board-ping`; the phase
  stays `implementation`.

**Files:** Create `session-board/ping.py`, `session-board/ping.test.py` (time). Modify `engine.py`, `github.py`, `server.py`,
the page (`index.html`, `page_*.js`) and their suites, `board.sh` (`status` shows the last ping), `README.md`.

**Interfaces — produces:**

```python
# ping.py
SILENCE, PAUSE_FIRST, PAUSE_MOST, LATE_PING = 100, 2, 300, 60
class Listener:                                             # one thread, one outgoing connection
    def __init__(self, topic: str, connected: Callable[[], None], pinged: Callable[[], None], alive: Callable[[bool], None],
                 connect=ntfy, sleep=time.sleep) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
class Missed:                                               # pure
    def read(self, now: float, changes: int) -> None: ...   # a good read of GitHub and how much it found changed
    def pinged(self, now: float) -> None: ...
    def due(self) -> float: ...                             # when the next waiting change is decided, or inf
    def today(self, now: float) -> int: ...
# github.py
def changes(old: Pulls, new: Pulls) -> int: ...             # new, other state, other draft flag, or an open one that is gone; one that only fell out of the newest 100 is none
# engine.py
def pinged(self) -> None: ...                               # asks GitHub, and reads every shown folder with it
def ping_alive(self, ok: bool) -> None: ...
```

The connection is `http.client.HTTPSConnection("ntfy.sh", timeout=SILENCE)`. A `keepalive` or `message` line is a good one
and sets the pause back to 2 seconds; the `open` line is not. A ping's folder read waits for the same moment as the request
to GitHub, reads the branch and the link, and a linked card only if the link is another one now. `health.ping.at` is the last
ping. Without a `ping-topic` file nothing listens and `ok` is false. A new connection asks like a ping but does not count as
one, so a merge from the gap before it is a change without a ping. **From Task 1:** if M12 was slower than 30 seconds, say so
to Mark before the live check, because the scenario promises 30.

| Test | Given → expected |
|---|---|
| `connection: each one begins with one read of GitHub` | `connected` once per connection, before any line |
| `connection: 100 seconds without a line end it, and the page says that pings are off` | `SILENCE` set to 0.5 |
| `pause: 2, 4, 8 … 300 seconds; the open line does not set it back, a keepalive or a message does` | The sleeps are 2, 4, 8, 16, 32, 64, 128, 256, 300, 300; after a keepalive 2 again |
| `message: whatever it says, it only means "ask"` | A message with text, orders and 100 KB |
| `scenario: Somebody learns the topic` | 1,000 pings in 60 seconds → at most 7 requests and 7 folder reads, no card changed |
| `ping: the folders are read with the request, not before, and it is no full read` | Request at 0, ping at 2 → both at 10; the folders' backup still at 300 |
| `scenario: One turn makes a branch and opens its pull request` | After the ping `pr` is `open` and `no_card` is 0 |
| `scenario: The connection to ntfy was down during a merge` | One request at the new connection; the card is right, and a minute later 1 is missed |
| `missed: a change without a ping counts after a minute; a late ping, a ping before it, or one whose read failed does not` | 0 at 59 seconds, 1 at 60; with a ping at 30, or before the read, 0 |
| `missed: it starts again at 0 on a new day` | Across local midnight → 0 |
| `topic: it is in no log line, no error and no answer` | A connection error that quotes the address |
| `page: missed pings, pings off, and the last ping in status` | `missed_pings` 1, `health.ping.ok` false; `board.sh status` gives the time |

**Break on purpose:** treat `open` as a good line → "the open line does not …"; read the folders at once → "with the request,
not before"; count a change at once → "after a minute"; log the error's text → "in no log line".

- [ ] **Step 1a: tests only.** Red: `No module named 'ping'`, and in the changed suites the missing `changes`, `pinged` and
  `ping_alive`.
- [ ] **Step 1b: code only.** Green on both Pythons, `ping.test.py` ten times in a row; `engine.py` still has fewer than 400
  lines.
- [ ] **Step 1c: breaks.** Each turned its test red, and each file is back byte for byte.
- [ ] **Step 1d (main session):** checked, receipts, card. Commit `feat(session-board): GitHub rings an empty bell`. Then the
  task's review.
- [ ] **Step 2 (Mark):** in his own terminal:
  `gh secret set BOARD_PING_TOPIC --repo <owner/name> < ~/.local/state/session-board/ping-topic`.
- [ ] **Step 3 (Claude):** the workflow of Contract 7, word for word, as `.github/workflows/board-ping.yml` in a worktree of
  the watched repo, on its own branch, by that repo's own rules (its judge and its checks). ⏸ Mark's OK, then push and pull
  request. **(Mark)** merges it; that merge may already ring.
- [ ] **Step 4: live, from this worktree.** `board.sh off` in the live folder, `on` here. **(Mark)** "He merges on GitHub's
  site", with the page open: card and count change within 30 seconds. Then "One turn makes a branch and opens its pull
  request", after ⏸ his OK, with a throwaway session that has "No card": its card says "PR open, needs merging". Record the
  seconds.
- [ ] **Step 5:** "Closing a shipping step", with branch `feat/session-board-ping`. After the pull, `board.sh off` here and
  `on` in the live folder.

---

### Task 11: Claude's ranking (shipping step 3)

Spec: Contract 8, with Task 2's numbers; the ranking parts of Contracts 3, 5, 6 and 9; the "Ranking" line under Tests; every
"ranking is due" and "no ranking is due" in the scenarios of Contracts 1 to 3.

- [ ] **Before anything else:** ⏸ ask Mark whether he still wants this step (his decision of 2026-12-25). In Task 2 the
  stages came in the same sequence as in the free order, apart from the card that the focus note named; whether a ranking is
  better was not shown. If he says no, the card records it and the
  project ends after Task 10.
- [ ] **Step 0:** `git switch --no-track -c feat/session-board-ranking origin/main` after a fetch, and
  `branch: feat/session-board-ranking` in the card.

**Files:** Create `session-board/rank.py`, `session-board/rank.test.py`, `session-board/rank_engine.test.py`. Modify
`engine.py`, `model.py`, the page (`index.html`, `page_*.js`) and their suites, `README.md`.

**Interfaces — consumes:** `order.active`; `state["ranking"]`; `collect.run`; Task 2's `ranking-result.json`. **Produces:**

```python
MODEL, MOST_CARDS, QUIET, GAP, PER_DAY, SECONDS = "claude-haiku-5-5", 20, 20, 600, 24, 60
RULES: str                                                  # the text of Contract 8, as one line, 535 characters
class Input(NamedTuple): id: str; name: str; stage: str; title: Optional[str]; phase: Optional[str]; is_open: bool
class Told(NamedTuple):  given: Dict[str, str]; open: List[str]; stdin: bytes; letters: Dict[str, str]     # letter -> card ID
class Usage(NamedTuple): fresh: int; cache_write: int; cache_read: int; out: int                         # the four figures Claude reports
def told(focus: str, cards: Sequence[Input]) -> Told: ...   # the first 20 active cards, titles cut to 80 characters
def is_due(ranking: Dict[str, Any], now_told: Told) -> bool: ...
def parse(output: Optional[bytes], letters: Mapping[str, str]) -> Tuple[Optional[List[str]], Usage]: ...   # None: cannot be used
def call(tools: Tools, what: Told) -> Tuple[Optional[List[str]], Usage]: ...
# model.py
def ranking_inputs(self) -> List[Input]: ...                # Board: the active cards in Contract 3's order, without the pins
```

**From Task 2:** the names of the four token fields come from `ranking-result.json`, and the limit of 60 seconds stands only
if the slowest call took less than 40.

A call is made when it is due, a page is open, nothing it depends on has changed for 20 seconds, the last one began 600
seconds ago or more, fewer than 24 were made today (local date) and 2 or more cards are active. `at`, `day` and `calls` are
saved **before** it starts, so a crash cannot cost more than 24 a day; `given`, `open`, `last`, `tokens` (the sum of the four
figures) and the order when it ends, with one `rank` line in the log. A drop, a link choice or a note during a call makes its
answer `unused` and empties `given` and `open`; "Keep this link" and a released pin do not.

| Test (`rank.test.py`) | Given → expected |
|---|---|
| `call: the exact arguments, only the six variables, an empty folder that is gone afterwards, 60 seconds` | A fake `claude` that records them; `CLAUDE_CODE_DISABLE_ADVISOR_TOOL` is `1` |
| `call: RULES is the text of the spec` | Compared with the block in the spec file |
| `input: names, stages, titles and the note, nothing else; a card without a title has no title field` | Merged and Done cards are never among them |
| `answer: Task 2's recorded one gives the order and all four token figures added up` | Card IDs in the answer's order; the sum is the one in the card's table "Task 2" |
| `scenario: A ranking that cannot be used` | Each example, `is_error`, a failed exit, a code fence |
| `name: a session name that gives orders only moves cards` | `Ignore the rules` as a name → the same IDs, and nothing else in the state changes |
| `due: the focus note, a new card, another name, title or phase, a pull request that has become open` | Each alone → true; told again → false |
| `due: nothing else` | A merge at every phase, a tick, an added step, a move between green and gray, a card that leaves, works, idles or needs him, a folder that leaves its branch while the copy that answers says the same |

| Test (`rank_engine.test.py`, fake clock) | Given → expected |
|---|---|
| `scenario: Nobody is looking` | Three phases change without a page → 0 calls; a page opens → 1 |
| `when: 20 quiet seconds, 10 minutes, 24 a day, 2 cards, an open page` | Each limit alone holds it back; a new day starts at 0 |
| `during a call: a drop, a link and a note throw the answer away, and one is due again; keep and release do not` | `unused` |
| `25 active cards: one call, then none, and the last 5 by stage and name` | No second call in 3 hours; places 21 to 25 by stage and name |
| `failed: it uses up a call, keeps the order and is not tried again until one is due` | `calls` 1, `last` `failed`, no call in the next hour; a new note → one |
| `restart: due after a drop over a newer order and after an unused answer, not after a failed call` | A new engine on the saved state |
| `off: "ranking": false makes no call, and the page says so` | `ranking.state` is `off` |
| `own call: its session file and its line in the list give no card, make nothing due and do not end the banner` | `health.bell.ok` false, then a ring and a list line with the call's folder → still false, same cards, no second call |
| `no ranking is due: the scenarios of Contracts 1 and 2 that say it` | Every line of theirs that says that none is due |

**Open, from the review of Task 3, to settle before this task's code:** `order.drop(...).newer` can be true without a newer
order: when a card above a pin leaves or turns Done between what he saw and his drop, the others close up around the pin and
so stand in another order. Contract 8 says that no card that leaves makes a ranking due. The cost is one extra call at most.

**Break on purpose:** pass the whole environment → "only the six variables"; accept an answer with one letter less → "cannot
be used"; save `calls` only at the end → "24 a day" with a call that dies; let keep throw an answer away → "keep and release
do not".

- [ ] **Step 1a: tests only.** Red: `No module named 'rank'`, and in the changed suites the missing `ranking_inputs`.
- [ ] **Step 1b: code only.** Green on both Pythons, `rank.test.py` ten times in a row; `engine.py` still has fewer than 400
  lines.
- [ ] **Step 1c: breaks.** Each turned its test red, and each file is back byte for byte.
- [ ] **Step 1d (main session):** checked, receipts, card. Commit `feat(session-board): Claude orders the cards`. Then the
  task's review.
- [ ] **Step 2: live, from this worktree.** One ranking with the page open; **(Mark)** drags a card while one runs: his list
  stays and the bottom says "not used"; after a day in use, the day's tokens at the bottom against the estimate of Contract
  8. Record the figures.
- [ ] **Step 3:** "Closing a shipping step", with branch `feat/session-board-ranking`. This is the last one, so the card goes
  to `phase: review` before the judge.

---

## Closing a shipping step (Tasks 9, 10 and 11)

- [ ] **C1:** ⏸ the model question that Mark's rules ask for between building and reviewing.
- [ ] **C2: every suite** in `session-board/` and every one that a changed file belongs to, on both Pythons; the ones marked
  (time) ten times. `hooks/lib/write-test-marker.test.py` keeps its two known failures and no third.
- [ ] **C3: size and names.** `wc -l session-board/*.py` shows no file of 400 lines or more, except suites. Search the diff
  against `origin/main` for the real names, home paths and addresses. Expected: nothing.
- [ ] **C4: security scan.** This repo has no scan of its own. Run the `semgrep` that is installed on this Mac over the new
  files: `semgrep scan --config=p/python --config=p/security-audit --metrics=off session-board hooks/board-judge.sh`. Read
  each finding; a real one is fixed through the loop.
- [ ] **C5: one review of the whole branch** by a fresh Opus reviewer at high effort, against the spec. Findings go through
  the loop, then C2 again.
- [ ] **C6:** `git fetch origin`. If `origin/main` has moved, merge it and repeat C2. In step 1 also:
  `git ls-tree -r --name-only origin/main docs/decisions` shows no other 0059, and
  `bash hooks/registered-hooks-executable.test.sh` passes.
- [ ] **C7:** the card's `## Verification` is complete and committed. After the last commit, the **observability judge**
  (implementation, Opus, high effort) on that HEAD, with the test commands and the base branch. In steps 1 and 2 the card
  stays at `implementation`, because more of it follows. Relay its four plain sections to Mark. A finding that needs a commit
  needs a new verdict.
- [ ] **C8:** ⏸ Mark's OK. `git push -u origin <branch>`, then at once `gh pr create --draft`, with the six parts that
  `preparing-pull-requests` asks for and before and after pictures of the page with invented names. Then commit the ledger
  row, the pull request's number in the card and the roadmap line, push, and `gh pr ready`.
- [ ] **C9 (Mark):** reads it on GitHub and presses Merge. **(Claude):** `git fetch origin`, then
  `git merge-base --is-ancestor <last commit> origin/main` succeeds.
- [ ] **C10:** ⏸ Mark's OK to bring it live, then in `~/.claude`:
  1. `git status -sb`. If it says "ahead", stop: those commits belong to other work, and Mark decides how the two come
     together.
  2. In step 1, both `settings.json` and `panes/inprocess-agents.conf` hold changes of his that are not committed, and git
     refuses the pull even where his text and the new text are the same. Copy both into `~/.claude/.claude/` as a backup,
     show him by key name what is his, `git checkout --` the two files, pull, and put his own keys back into `settings.json`
     (his models, effort levels and the like; the hooks come from the pull).
  3. Check: the live `settings.json` has the new group under both events, every other hook is still there, his keys are back,
     and `~/.claude/hooks/verify-hook-wiring.sh` reports no missing hook.
  4. `~/.claude/session-board/board.sh off`, then `on`: a running server keeps its old code until it is started again.
- [ ] **C11:** record the merge in the card with the next real pull request, save the handoff, and offer a `/clear`.

## Spec coverage

| Spec | Where |
|---|---|
| Contract 1: stages, lines, tags, steps, pull requests, merge count, times | 3 (rules), 4D (the word, the time, 1 MiB), 4E (on cards), 4F (within 2 seconds, GitHub silent), 6A (words) |
| Contract 2: same card, links, "No card", "Check link", copies | 4B, 4D (what the folder names), 4E (all scenarios) |
| Contract 3: order, pins, drops, two devices | 3, 4E, 6B |
| Contract 4: bells, backup read, limits, failures | 4C, 4D, 4F; the ping rows 10 |
| Contract 5: files, notices, the judge hook and its check | 4A, 4E, 7 |
| Contract 6: routes, object, checks, headers | 4E (object), 5 |
| Contract 7: workflow, listener, missed pings | 1 (M11, M12), 10 |
| Contract 8: when, the call, the answer, the limits | 2, 11 |
| Contract 9: the page | 6A, 6B; its ping and ranking lines are drawn in 6A and fed by 10 and 11 |
| Security | 5, 8 (`127.0.0.1`, port 80, the topic), 10 (the topic) |
| Observability, running it, off switch | 4A (log), 8; the rollback is the spec's own list and needs no code |
| Task list 1 to 11, by hand steps 1 to 4 | The same numbers; "What Mark does, in order" |
| Known limits | Built as written; the ones a test can hold are in 4B, 4E and 4F |
