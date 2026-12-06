---
phase: implementation
model_tier: low
branch: feat/treko-ledger
---

# Treko: the Ledger — a home page, a real analysis queue, and directory scanning (card 2)

Brainstormed 2026-11-01/02 with the user, on Opus 5.5 at xhigh (model-switch checkpoint 1, entering
planning: asked and answered, his standing routing). Branch `feat/treko-ledger` was created at
planning time from `origin/main` @ `3f2a939`, following the `chore/treko-chrome-156-repin` precedent,
because the standing worktree rule needs a branch for the worktree to hold.

**State of this file.** The brainstorm is finished and recorded below. Still to do, in this order: the
builder check (a fresh reader looking for gaps), the `writing-specs` pass (Gherkin, contracts, pinned
versions), the compliance judge, the user's review, and then the task checklist. **Nothing under
§Spec or §Tasks has been written yet.** They are placeholders, not omissions to infer from.
**Update 2026-11-02:** the builder check is done (see §Builder check results); D8 is still his to
answer, and the (my call) items listed there still need playing back to him.
**Update 2026-11-03:** D8 and the playback are done. The spec is now written, in
`treko-ledger.spec.md` (the user accepted its going over ADR 0017's 800-line cap), and its
open questions are answered in that file. **§Tasks is still unwritten.** Next: the compliance judge,
then his review, then the checklist.
**Update 2026-11-03 (compliance round 2: fail, 3):** two ids repeated and went to him. His answers
are D13-D15. The spec is being revised for round 3.
**Update 2026-11-03 (compliance rounds 3 and 4):** round 3 failed with 2 new ids, answered by D16-D18;
round 4 failed with 1 new id, answered by D19, alongside D20-D21 from the observability read. Per D22,
round 5 is the last automatic round: its findings go to him as one list. §Tasks is still unwritten.
**Update 2026-11-05:** rounds 5 and 6, D27's waiver, his spec review (D28, D29) and his
confirmations (D30) are done, and the checklist is written: one line per task under §Tasks, with
the detail in the spec's closing section "Tasks, in detail (2026-11-05)". His answers from the
checklist review are D31–D34. Next: `gate confirmed`, then task 1.

Every decision below is tagged **(user)** when he decided it in the brainstorm, or **(my call)** when
the planning session settled it and he has not yet seen it written down. A builder must not promote a
(my call) to (user).

## Why

The user's own statement of what Treko is for (2026-11-02, verbatim):

> The purpose of treko is mostly for seeing the works done in a particular directory given, and it's
> relation to other cards/tasks / repos / stories. To help me determine what works are done and are
> left as well as the order of works needed to be done and what is a dependency and blockers.

Today none of that starts from a place he can point at. Treko opens straight onto one repo's board,
surveyed from wherever it was launched. The prototype he designed has a **Ledger** in front of the
board: a page where he types a directory, queues an analysis, watches it run, and opens any finished
run. It was always meant to exist (`treko-rename.md:746-751` names it "card 2 … the Ledger list and
its persistent queue", and records that no Ledger file exists in this repo). This card builds it.

## The three-card split (user, 2026-11-02)

The brainstorm covered more than one card. Agreed order:

1. **This card: the Ledger.** It works with today's analyzer and is built so the next two cards add
   data to a run without reworking the page.
2. **Card 5, already planned:** `docs/features/treko-branch-graph-traversal.md` (phase `planning`):
   branch ancestry, card-to-card `## Depends on`, and PR data.
3. **A new "relations" card, not yet written.** Its decisions are recorded in §Decisions carried to
   the relations card so they are not lost. It builds on card 5's `## Depends on`, which is why it
   comes last.

## Source of truth for the look

The user's latest prototype, `~/Other Docs/AI/AI_Projx/Prototypes/Treko/` (as of 2026-11-01 19:44):

- `Ledger.dc.html`: the page. A header with "Run ledger" and "Open the board"; the **Queue a new
  analysis** card (Directory path, Repo, Branch, Worktree, then Artifacts path with Save); a
  **Queued** list with a progress bar and step label on the running item; a **Runs on disk** list
  (name, analyzed-at, dir, counts for repos/branches/worktrees/features, a tasks-merged bar, Open,
  Delete with a confirm dialog).
- `Task Tracker.dc.html:55` and `:75`: both Treko icons on the board are wrapped in
  `<a href="Ledger.dc.html" title="Back to Ledger">`.

**Where the prototype is not the spec.** Its queue lives in browser `localStorage`, its progress is a
320 ms timer cycling six invented step names, and a finished run is a fake object reading
"snapshot pending — simulated run". All three are replaced (D5, D6). It also makes each queued item
wait for its own Analyze click; the user does not want that (D4).

## Goals

- Launching Treko lands on the Ledger. The board's Treko icon goes back to it (D1).
- He types a directory and gets an analysis of every repo in and around it (D2, D3).
- An analysis runs on the server, so leaving the page, opening other runs, refreshing or closing the
  browser never stops it (D5).
- The progress bar shows only real progress (D6).
- Finished runs are listed and each opens its own board (D7).

## Non-goals

- PR data, branch ancestry, `## Depends on`: card 5.
- Sub-tasks, `parent:`, spec/ADR links, `blocked-by:`, cross-repo dependencies: the relations card.
- An LLM agent doing the analysis. **(user):** "It doesnt have to be an agent. As long as the script
  can do that analysis." The analysis stays a script.
- The Configuration drawer: card 3 of the numbered set (`treko-store-location.md:88-92`).

## Anti-goals: failures even if it technically works

- **A progress bar that moves when nothing happened.** That is a number the data cannot source (the
  core-conduct rule), and it is exactly what the prototype does.
- **An analysis that dies because the page went away.** He named this one directly (D5).
- **A guessed relationship.** Treko's analyzer refuses to infer from prose (`analyze.py` docstring:
  "guessing produces a confident wrong merge order, which is worse than an admitted gap"). Nothing in
  this card weakens that.
- **The same repo counted twice** because it was reached once directly and once through a worktree.

## Decisions

**D1 — The Ledger is the landing page.** (user) It is the first page Treko shows on launch, and
clicking the Treko icon on any board returns to it. (my call) Both board icons get the link, as the
prototype has them. "Open the board" in the Ledger header opens the most recent run.

**D2 — The directory does not have to be a repo; Treko scans around it.** (user, revised mid-brainstorm;
this supersedes his earlier "only analyze directories that are repositories")

- **Down:** (user) scan the directory's child folders for repositories. (my call) Stop descending into
  a folder once it is a repo; skip hidden folders and `node_modules`; cap the depth at **5** levels so
  typing `~` cannot crawl the disk.
- **Up:** (user) scan upward up to **5** parent directories. (my call, his reading unconfirmed) Its
  purpose is to find the repo the directory sits inside, so `~/dev/memsearch/docs` analyzes
  `memsearch`.
- **Worktrees:** (user) "If it's a work tree, it should look at the related repos and other worktree."
  A worktree directory pulls in its main repo and every other worktree of that repo. (my call) A
  worktree is grouped under its main repo by git's common directory, so the same repo is never
  counted twice (anti-goal 4).
- **Nothing found:** (user) a **pop-up**, not inline text, and nothing is queued. (my call) Wording:
  "No git repository found in or around that directory." His first wording ("that directory is not a
  git repository") stopped being accurate once D2 widened the search.

**D3 — The other three boxes narrow the scan.** (my call, unconfirmed: he was asked what the Repo box
is for and answered by redefining D2 instead) **Repo** picks one of the discovered repos by folder
name. **Branch** and **Worktree** narrow within it, matching the prototype's subtitle "directory is
required — repo, branch and worktree narrow the scan". The builder check should confirm this reading
with him.
**Confirmed (user, builder check 2026-11-02):** Repo picks which found repos to analyze, by folder
name. Branch and Worktree show only the matching cards **plus every card those depend on**, so the
merge order stays true.

**D4 — Analyze starts now or queues.** (user) Clicking Analyze starts the analysis if nothing is
running, or adds it to the queue if something is. There is no per-item Analyze button. (my call) The
queue runs one at a time, oldest first; a waiting item can be removed (the prototype's ✕), a running
one cannot.

**D5 — The analysis runs on the server and outlives the page.** (user) "while an analysis is currently
active, the user should be able to go to the dashboard/ other runs, and when it goes back to the ledger
page, that analysis should still be going … a refresh doesnt stop the analysis". So the server owns
the queue and runs the job; the page only asks it for status and draws the answer. (my call) The queue
is stored on disk beside the runs, so waiting items survive a server restart. A job that was running
when the server stopped is shown as **interrupted** and is not silently restarted. ⚠️ The server
already exits after an idle period (`idle=1800s` in its banner); a running analysis must count as
activity, or the server can exit mid-job.

**D6 — Progress is real steps, never a timer.** (my call, from the anti-goal) The bar advances only
when the analyzer finishes a real stage, and the label names that stage. It may move in uneven jumps.
The stage list comes from what the analyzer actually does, never the prototype's invented one, which
includes "linking Rally stories" (there is no Rally, see below).

**D7 — The runs list.** (user) A finished analysis joins the list, and **Open** takes him to that run's
board. (my call) Each row shows what the prototype shows (name, analyzed-at, directory; counts of
repos, branches, worktrees and features; a tasks-done bar), computed from the run's own data only.
Delete keeps the prototype's confirm dialog and wording: the run leaves the Ledger and the board, and
"the analysis files on disk are not touched".

**D8 — The Artifacts path box.** (inherited) `treko-store-location.md:84-86` deferred "an `Artifacts
path · where snapshots are written` field, placeholder `~/.treko/runs` — placeholder text, not the
default" to this card. It is built as specified there.
**Decided (user, 2026-11-02):** the box shows the real store directory as read-only text, with no
Save. A working Save needs its own safety design first (`treko-store-location.md:104-107`) and is
not in this card.

**D9 — The run page has room for what comes next.** (my call) Card 5's fact 1 records that the board is
already wired for PR fields and only the producer is missing. This card adds no new board fields; it
makes sure a run that spans several repos (D2) renders correctly, since `branches[].repo` already
exists in the schema.

**D10 — Loosening the server's safety rule is this card's first task.** (user, builder check
2026-11-02) Today the page may send only one of three fixed command names and never any text
(`tracking-feature-state.spec.md:406-411` and `:689-693`; enforced at `server.py:592-598`). The
Ledger must send a directory plus the optional narrowing boxes, and ids to remove, delete or retry.
That rule says loosening it is a spec change plus a judge round, so task 1 writes an ADR for the new
commands and their arguments and gets it judged **before any Ledger screen is built**. The agreed
card order is unchanged. (my call) Defaults the ADR starts from: accept only a directory that
exists; status polling must not reset the idle timer (`server.py:650-652` resets it on every request
today, so a polling tab would keep the server alive indefinitely); git runs in scanned repos with
`core.fsmonitor` switched off, since a scanned repo's own config can name a program for git to run.
*Correction (2026-11-05, my call):* `server.py:650-652` resets the idle timer once per accepted
**connection**, not on every request; the spec corrected this at round 3 (its §2, default 2). The
default itself is unchanged.

**D11 — Which copy of a card counts.** (user, builder check 2026-11-02) Each worktree holds its own
copy of every card, with its own phase and ticks, and today cards are read only from the folder the
analyzer was pointed at (`analyze.py:192-198`). Instead, cards are read from every worktree of the
repo. When a card names a `branch:` and that branch has a worktree, that worktree's copy wins;
otherwise the primary checkout's copy wins. Each card appears once.

**D12 — A run is refreshed in place; Delete hides it.** (user, builder check 2026-11-02) One run per
directory plus narrowing; analyzing it again replaces it. Today the store already replaces by id
(`store.py:127-143`), but the id is only the repo's folder name (`analyze.py:504`), so `~/dev/foo`
and `~/work/foo` would overwrite each other. (my call) The id is built from the full directory plus
any narrowing. Delete puts the run on a hide list the server keeps; analyzing it again takes it off.
Nothing on disk is erased, so the prototype's dialog wording ("the analysis files on disk are not
touched") stays true.

**D13 — The board keeps its address; the Ledger gets its own, and launch opens it.** (user,
compliance round 2, 2026-11-03) The first spec draft served the Ledger at `/` and moved the board to
`/board`. That was a (spec call), not his. Compliance round 2 cited `core-conduct/file-size` for the
second time, because the move forces edits to tests that load the board at `/`, one of them
`treko/test_nontext_contrast.py` (1,054 lines). He chose to keep the board at `/` unchanged, serve
the Ledger at its own address, and have launch open the Ledger. D1 still holds.

**D14 — A job can never stay "running" for ever.** (user, compliance round 2, 2026-11-03)
`core-conduct/explicit-error-handling` was cited twice in a row: a crash while combining per-repo
results, or an analyzer that cannot start (`server.py:330-331`), had no defined outcome. He chose
two specific failure messages, plus a catch-all that marks any crashed job failed and frees the
queue and the idle exit.

**D15 — Task 1 tests switching file filters off on a real LFS repo, then he decides.** (user,
compliance round 2, 2026-11-03) His earlier acceptance of the file-filter risk stands for now. The
observability read found that blanking a filter driver stopped it in a toy repo. Task 1 tries that on
a real Git LFS repo and shows him the result. If LFS-backed scanning still works, filters go off;
otherwise the accepted risk stays.
*Superseded by D20 (2026-11-03): filters stay on, decided without the test.*

**D16 — Close the two measured program routes; say plainly what is untested.** (user, compliance
round 3, 2026-11-03) Both judges measured a scanned repo's own config running a program with every
§2 protection on: `gpg.program` under `log.showSignature`, and a promisor lazy fetch. He chose to
close both (one setting each, each with a test) and to have the spec state that git's other config
keys have not been checked one by one.

**D17 — Git LFS is vetted and pinned as a test-only tool.** (user, compliance round 3, 2026-11-03)
Task 1's D15 test needs a real Git LFS repo, and `git-lfs` is not installed here. Vetted 2026-11-03:
Homebrew `git-lfs` 3.8.1, 0 stop / 0 caution, every check `not_run` for Homebrew (report:
`~/.claude/hooks/state/vetting/homebrew/git-lfs/3.8.1.md`). It is installed only in task 1, only
with his approval at the prompt.
*Superseded by D20 (2026-11-03): no LFS test, so git-lfs is not installed.*

**D18 — A repo whose `git status` fails shows "unknown", not "no changes".** (user, compliance round
3, 2026-11-03) Today the analyzer reports such a repo as clean. He chose "unknown" with a short note,
with the rest of that repo still shown.

**D19 — A box value that cannot be written as UTF-8 is refused like any other bad value.** (user,
compliance round 4, 2026-11-03) The round-4 compliance judge found that a request holding a lone
surrogate (for example `"/tmp/\ud800x"`) passes every field check and then crashes the byte-length
check, so the server hangs up with no code and no audit line. Re-measured here on `/usr/bin/python3`
3.9.6: `json.loads` accepts it and `.encode("utf-8")` raises `UnicodeEncodeError`. He chose the fix:
such a value answers `422 invalid_input` (`400 malformed` for `run`), with a §10 row and a criterion.

**D20 — File filters stay on, decided now; no Git LFS test, no git-lfs install.** (user, compliance
round 4, 2026-11-03) **Supersedes D15 and D17.** The round-4 observability read measured, with a
fake LFS-shaped driver, that switching filters off makes a stat-dirty LFS file read as modified, so
D15's test had a predictable answer ("keep them on"), and its falsifier wrapped `.clean`, which git
ignores when `.process` is set. He chose to decide now: filters stay on and remain the accepted risk
(his own `git status` in a terminal runs the same filters), and task 1 drops the LFS test and the
git-lfs install, so no tool whose vetting checks did not run gets installed.

**D21 — Two more "cannot check" cases get honest labels.** (user, compliance round 4, 2026-11-03)
Extends D18. A partial clone whose diff cannot be computed shows "unknown" with a short note instead
of an empty diff, and a worktree whose folder was deleted by hand shows "folder missing" instead of
"clean".

**D22 — One more judge round, then he picks.** (user, compliance round 4, 2026-11-03) After the
round-4 fixes, both judges run once more (round 5). Whatever they find goes to him as one list, and
only what he chooses gets fixed, with no further automatic rounds.

**D23 — A safety net for any request that crashes, plus two named refusals.** (user, round-5 list,
2026-11-03) The round-5 compliance judge measured two more inputs that make the server drop the
connection with no answer and no audit line, on code the Ledger reuses from `/command`: a token header
holding a non-ASCII byte (`hmac.compare_digest` raises `TypeError`; no valid token needed) and a body of
1024 `[` (`RecursionError`, which `server.py:589`'s `except (ValueError, UnicodeDecodeError)` does not
catch). Both re-measured here on `/usr/bin/python3` 3.9.6. He chose a request-thread catch-all that
answers `500` with one audit line, plus a refusal for each case (the token one stays inside the
collapsed `403 forbidden`; the bracket one is `400 malformed`). Because the code is shared, `/command`
gets the same protection.

**D24 — The shutdown put-back stays, written fully into the job lifecycle.** (user, round-5 list,
2026-11-03) Against my recommendation to drop it. A job whose first launch (its scan) is refused by
the closed registry puts its item back to `waiting`. Both round-5 reads found this exit missing from
§5.2's diagram, the "three exits" sentence, the `last_job_end` list and §5.6's write table, and D6's
falsifier unable to fire. He chose to keep the rule and write it in everywhere, with a failure rule for
the put-back write and a test that can tell the check from the put-back.

**D25 — "diff unknown" asks a question only for a branch a card names.** (user, round-5 list,
2026-11-03) Refines D21. The label stays wherever a diff cannot be measured, but a question is added
only when a card names that branch, since a diff is shown only on a card's tasks. The round-5
observability read measured a 12-branch blobless clone going from 2 questions to 14 without this.

**D26 — A narrow final check.** (user, round-5 list, 2026-11-03) After the round-5 fixes, the
compliance judge checks only whether those fixes were made correctly (round 6), not the whole spec
again. Whatever it finds goes to him; no loop.

**D27 — Fix round 6's five findings, then his review; further judge passes waived.** (user, round-6
list, 2026-11-03) The narrow round-6 check failed with five new ids, all inside the round-5 fixes:
`core-conduct/audit-sent-unsourced` (the catch-all logs `sent=no` on `/command` even when keystrokes
landed; fix: `sent=unknown` there, plus a hang-up test), `writing-specs/two-way-command-unchanged`
(§3.5 still says `/command` is unchanged), `writing-specs/a2-falsifier-outcome` (A2's sample value
lacks a trailing newline), `writing-specs/two-way-poll-banner` (the new banner has no clearing rule)
and `writing-specs/card-needs-a-task` (the new scenario and E7 need a card with a task). He chose to
have all five fixed and to **waive any further compliance or observability pass on the spec**: he
reviews it himself next, and the spec's own criteria catch what is left at build time. This waiver is
his explicit decision, recorded here as the spec-compliance gate requires.

**D28 — His spec review.** (user, 2026-11-04, sixteen questions, each with a recommendation; all
answered as recommended except the one in D29) Confirmed: `sent=unknown` for `/command`'s request
catch-all, widening the old spec's `unknown`; a request target such as `http://[` stays with the
catch-all's generic `500 internal_error`, with no code of its own; a status line `send_response` has
only buffered is dropped before the catch-all answers; the status-poll `internal_error` banner clears
at the next poll answered `200`; one `internal_error` code for a failed job and a failed request; the
catch-all logs `status=500` even after a client hang-up, with the hang-up in `errno`; the two new
`internal_error` messages as worded; the four (my call) answers OQ-1, OQ-3, OQ-7 and OQ-8's
tightening half; the spec's "Until round N" notes stay. Changed: the board's leftover
`reanalyze_failed` error entry, which `/command` can no longer return, is deleted with the Re-analyze
change; the "diff unknown" question is asked only when a card **with at least one task** names the
branch (refines D25); §15's two Python 3.9.6 rows become one; §8.3's row cache is dropped and rows
are computed on every request, added back only if measured slow (YAGNI); task 1 gains a bounded
check of git's config keys that can name a program, against the commands the scan and analyzer run.

**D29 — A tidy shutdown on SIGTERM and SIGHUP, in this card.** (user, 2026-11-04) Against my
recommendation to park it. A plain stop request (`kill`, logout) or a closed terminal runs the same
shutdown path as `Ctrl-C` (§5.3): registry closed, subprocess groups killed, the running item marked
`interrupted`. Until now both were a hard kill, which can leave a running analyzer behind as an
orphan in its own process group. He chose both signals over SIGTERM alone. D29 is new design added
after D27's waiver; asked, he chose no extra judge pass on it (user, 2026-11-04): D27's waiver covers
it, and its own criteria test it at build.

**D30 — The six calls made while folding D28 and D29, confirmed.** (user, 2026-11-04, each as
recommended) SIGTERM and SIGHUP get `signal.default_int_handler`, so they raise exactly what `Ctrl-C`
raises (measured 0.01 s to a tidy exit; the `httpd.shutdown()` thread route took 0.26 s, 1.8 s
before `serve_forever`). A second signal during shutdown, `Ctrl-C` included, is ignored, so a double
`Ctrl-C` no longer force-quits (measured: without it the item stays `running`). An inherited ignore
is respected, so under `nohup` SIGHUP does nothing and the parent-death check ends the server. C12
stays strict: it fails when git leaves its pin, until task 1's check is re-run, like the Chrome pin.
The board's `analysis_failed` message and tone go with the `reanalyze_failed` entry
(`Treko.dc.html:428`, `:535`; nothing else reaches them). The "two new messages" of D28 are §9.2's
request-answer row and §9.4's Re-analyze string, and OQ-1's confirmation covers its per-copy reading.

**D31 — The gate holds back only what a browser can reach.** (user, 2026-11-05) Against my
recommendation that every later task wait for task 1d's passing verdict, he chose "only the
screens wait". My reading, flagged to him: everything a browser can reach waits for that verdict,
meaning the new routes (`POST /ledger`, `GET /ledger`, `GET /ledger/status`), `/command`'s
changes, the Ledger page and the board's changes. The three splits, the analyzer's options, the
scan, the merge, the state module and the job runner may start right after `gate confirmed`,
before or alongside task 1. Task 1c's outcome can still change the protective-settings table
(D34), so the task that closes criterion C8 also waits for 1c.

**D32 — The task-1 ADR gets one judge round, then his list.** (user, 2026-11-05) One compliance
round, with the observability judge's architecting read alongside; the fixes it asks for; then
anything still open goes to him as one list, with no further automatic round.

**D33 — With git older than 2.45 the Ledger starts no analysis and says so.** (user, 2026-11-05)
The Ledger refuses to start an analysis and shows a clear message ("git 2.45 or newer needed"); the
board works exactly as today. The spec designs it in full: where and when the check runs, its
code, its rows and its criterion (spec §2 default 3, §3.5, §9.2, criterion A9).

**D34 — A task-1 finding that needs a spec change comes to him first.** (user, 2026-11-05) If task
1c finds a config key that fires, or task 1d's judge asks for a spec change, the builder stops and
brings it to him; the spec changes only with his OK.

**D35 — Split 1 edits `treko/test_analyze_options.py`, once.** (user, 2026-11-05, asked during task 3)
The spec said split 1 needs no test edit. That was wrong: E2's falsifier reads the `"docs" / "features"`
literal from `analyze.py`, and the move put it in `cards.py`, so two falsifier tests failed. He chose to
edit that one test (it now reads the literal from `cards.py` and writes a mutant `cards.py` beside the
real `analyze.py`). Task 3 and Z3 are amended in the spec by a dated note; no other test changed.

**D36 — `filter.<driver>.process` is covered by the accepted risk D20.** (user, 2026-11-05, asked
during task 1c) Task 1c measured that this key still runs a program from a scanned repository under
every section 9 setting (the analyzer ran it once per checkout; the scan's three commands did not).
He accepted it as the same class as `filter.<driver>.clean`, which D20 already accepts. No new
protective setting. ADR 0056's row for the key records this.

**D37 — ADR 0056 may exceed the 800-line cap.** (user, 2026-11-05, asked after task 1b) The 265-row
config-key table makes it 813 lines. Task 41's budget test must name this one file as an exception.
**Update 2026-11-06:** after task 1d's corrections the ADR is 843 lines (a new paragraph on branch
names in section 10 and wording corrections); task 41's exception names the file, not a size.

**D38 — Branch names from a scanned repository are never read as git options.** (user, 2026-11-06,
asked after task 1d) Both judges found that `analyze.py` passed branch names to git as bare
arguments, so a branch named `--output=<file>` overwrote that file (reproduced by hand). He chose to
fix it now: `--end-of-options` before every repository-sourced ref in the analyzer's four such
calls (commit `de5d087`, test `treko/test_analyze_refs.py` red at `25fbe00`), ADR 0056 section 10
records it, and the spec gains criterion C13.

**D39 — File filters stay on (D20 re-confirmed).** (user, 2026-11-06, asked after task 1d) The
observability judge reported that the filter does run for a repository unpacked from an archive
(0 runs in the original checkout, 1 after a `tar` round trip; not re-run by the builder). He kept the
risk accepted. ADR 0056 section 11 records it. This was the last item on task 1d's list, so task 1d
is closed on his answers and browser-reachable work (D31) may proceed.

**D40 — E7 lives in a new file.** (user, 2026-11-06, asked before task 8) `treko/test_analyze_options.py`
is 750 lines after task 7 (cap 800) and E7 needs about 150. He chose a new file,
`treko/test_analyze_diff_unknown.py`, reusing the old file's helpers by import, instead of the file
name the spec's task 8 gives (`test_analyze_options.py`). Criterion E7 and task 8 are otherwise as written.

**D41 — Task 9 names its public functions.** (user, 2026-11-08, asked before task 9) The spec named
`ledger_state.py` and the shapes it holds but no function a test could call. He approved:
`run_id(directory, repo, branch, worktree)` (the §8.1 recipe), `run_name`, `run_dir`, `queue_label`
and `run_rows(runs, hidden)`; a figure whose key a run lacks is the string `"—"`, never `None`
or `0`; `canDelete` is true when more than one run is visible, hidden runs excluded first; ties and a
missing `analyzedAt` sort as §8.3 already says. Directory canonicalising (`expanduser`, then
`realpath`, §3.4) stays with the caller. Criteria G1, G4 and task 9 are otherwise as written.

**D42 — Task 10 fixes what the merge is handed, and five small readings of §7.** (user,
2026-11-09, asked before task 10; recorded on Opus 5.5 max) §7 said only that a part is "one
family's analyzer run and root, or that family's failure". He approved, as recommended:
1. **A part** is `{"root", "label", "questions", "run"}` for a family the analyzer finished, and
   `{"root", "label", "questions", "failure": {"exit", "timedOut", "stderr"}}` for one it did not.
   `root` is the family's canonical primary checkout, `label` its folder name (§4.4's family label),
   `questions` §4.4's per-family scan questions as `{"q", "ctx"}`, `run` the analyzer's run, `exit`
   the exit status or `null`, `timedOut` a boolean, `stderr` the analyzer's last stderr line.
   `request` is §5.1's `{"directory", "repo", "branch", "worktree"}`; `scan_questions` is §4.4's
   list of `{"q", "ctx"}`, already worded by the scan.
2. **Graph spacing.** A family's top row sits one empty row below the previous family's bottom
   row: its first `y` is the previous family's largest `y` plus `2 * analyze.GRAPH_DY`. A family
   with no nodes, a failed one included, takes no space.
3. **The overlap check** (F2) pins that no two nodes share an `(x, y)` and the spacing in item 2.
   It pins no box size, since §7.4 says 188 and the board's CSS says 180.
4. **Colliding folder names** (OQ-3) change only the three places §7.1 lists, `tasks[].repo`,
   `branches[].repo` and the kanban `m` prefix, plus the `<label>` in §7.2's failed-family question.
   Question text the analyzer wrote keeps the folder name.
5. **The merged cycle wave** is numbered one past the longest family's layered waves, or `"1"`
   when no family has a layered wave.
6. **Question order** is §7.1's, with each family's `questions` placed just before that family's
   analyzer questions; then all are renumbered `q1…qN`.
Criteria F1-F3 and task 10 are otherwise as written.

**D43 — Task 13 names its public functions; tasks 11-13 keep their tests in new files.** (user,
2026-11-11, asked after task 13's red tests were written, b4e4b82, which is later than D41 and D42 were
asked) The spec fixed what `ledger_jobs.py` does but no name a test could call. He approved the names
the tests use, as the test file's header and calls record them: `REAP_WAIT_SECS = 5`;
`build_child_env(base)` (a new dict, never touching `base`); the exception `RegistryClosed`, raised by a
refused launch; `ChildRegistry(base_env, build_env=build_child_env, reap_wait=None, log=None)` with
`.lock`, `.closed`, `.launch(argv, **popen_kwargs)`, `.children()`, `.close()`, `.kill_all()` and
`.kill_and_reap(proc, label)` (the reap-timeout line is `server: <label> reap timeout <pid>`, `label`
being `"scan"` or `"job <item>"`); `kill_process_group(proc)`; and
`run_scan(registry, request, scan_secs, *, label="scan", program=None)` returning an object with
`.code` (`"ok"` or `"scan_timeout"`) and `.stdout`. He also confirmed that the tests of tasks 11, 12
and 13 stay in `test_ledger_scan_more.py`, `test_ledger_scan_narrow.py` and `test_ledger_jobs.py`, not in
the 375-line `test_ledger_scan.py` the spec names, and that the Chrome re-pin (installed build ...50,
pinned ...79, which fails 51 browser tests) is its own task after task 13. Criterion C7, C8's unit row
and task 13 are otherwise as written.

**D44 — Build order 15, 19, 14; task 15 names its public functions.** (user, 2026-11-12, asked before
task 15's red tests were written, which D43's lateness called for.) Two things. First, the order: task 14's
"Depends on" names task 19 (the status route reads the runner's in-memory stage record), and task 19's names
task 15 (the saved queue), so the order those lines allow is 15, then 19, then 14, not the checklist's
numbering. He chose "go straight to task 14" over the Chrome re-pin, then approved this order once the
dependency was shown. No task text is edited; only the build order differs from the numbers. Second, the
names the task 15 tests use, all in `treko/ledger_state.py`: `load_ledger(store_dir)` (an absent file is an
empty ledger; an unparseable, unreadable, wrong-version or rule-breaking file raises `LedgerStartupError`
naming the file); `write_ledger(store_dir, state)` (temp file, `fsync`, `os.replace`, mode `0o600`; a failed
write leaves the old file whole, removes its temp file, writes `server: ledger write failed: <errno name>`
and raises `LedgerWriteError`); `acquire_store_lock(store_dir)` (the `flock` of section 5.1, returns the open
lock file for the server to hold; a held lock or an unopenable lock file raises `LedgerStartupError`);
the exceptions `LedgerStartupError` and `LedgerWriteError`; and `Ledger(state=None, store_dir=None)`, which with
a `store_dir` writes the new state before replacing the in-memory one (section 5.6's request-side rule), and
without one behaves as task 9 left it. Its tests live in a new `treko/test_ledger_store.py`, not
`test_ledger_jobs.py`, which task 13 created and which holds 589 lines. Task 15 is otherwise as written.

**D45 — Task 19 names its public functions; its tests go in a new file.** (user, 2026-11-12, asked before
task 19's red tests were written.) The spec fixes what the runner does (section 5.4 steps 1 to 6, section
6.2's stage list) but no name a test could call. He approved, all in `treko/ledger_jobs.py`:
`JobRunner(ledger, registry, store_path, analyze_secs, scan_secs, report=None, scan_program=None,
analyze_program=None)`, where `ledger` is a `Ledger`, `registry` a `ChildRegistry`, `store_path` the file
`store.emit_run` writes, and the two `*_program` arguments swap in a fake scan or fake analyzer for tests;
`.run_next()`, which runs the oldest waiting item on the calling thread from step 1 to its end and returns
the item's id, or `None` when nothing is waiting or the registry is closed; `.start()`, which starts the
runner thread, and `.wake()`, which tells it an item was queued (the thread leaves its loop once the registry
is closed and it is woken); `.progress()`, the in-memory stage record the status route reads, `None` when
nothing runs, else `{"done": int, "total": int or None, "label": str}` as section 3.3 shows it, with `total`
`None` until the scan has ended and then `4N + 3`; `.last_job_end`, the time the last job ended, `None`
before any; and `report`, the one handler that receives each `treko-progress <stage>` line as `report(stage)`
and by default records it. Task 19's tests cover step 1's write and order, the success path, E4, and D7
(a two-repo job whose second analyzer fails, and a job whose analyzers all fail, `analysis_failed`); the
other failure codes are task 20's and the stop and restart cases are tasks 22 and 23, as the checklist has
them. The tests live in a new `treko/test_ledger_runner.py`, not in `test_ledger_jobs.py` (589 lines).
Task 19 is otherwise as written.

**D46 — Task 14 names its public functions; its tests go in a new file.** (user, 2026-11-13, asked before
task 14's red tests were written.) The spec fixes what the routes answer (section 3.1, section 3.3) but no name a
test could call. He approved: in a new `treko/ledger_routes.py`, `build_status(ledger, runner, store_dir)`, which
returns section 3.3's payload as a plain dict (`ok`, the home-collapsed `storeDir`, `queue` with `stage` on the
running item only, `runs` rows, `runsError`) and needs no server; and `check_status_request(headers, config)`,
which returns `None` when `Host`, then `Origin` and `Sec-Fetch-Site` when present, then the token all pass, and
otherwise the audit reason (`host_mismatch`, `origin_mismatch`, `bad_token`) while the wire answer stays the
one collapsed `403 forbidden`. In `treko/server.py`, `ControlHandler._serve_page(file_name)` becomes the one
function that serves both pages (both metas, the CSP, `no-store`, `nosniff`), `_serve_index` calls it so the
board is served exactly as today, `check_index_injectable` checks both page files, and `build_config` gains
`ledger` and `runner` entries that default to `None` so no existing board test changes. Its tests live in a new
`treko/test_ledger_routes.py`. `server.py` is 764 lines against the card's 780 cap, so the edit has to fit in
about 16 net lines; the proof line `wc -l treko/server.py` stays the check. Task 14 is otherwise as written.

**D47 — Task 16 names its public functions, puts the shared checks in `ledger_routes.py`, and its tests go in a
new file.** (user, 2026-11-13, asked before task 16's red tests were written.) Spec section 3.8 says the shared
token check and body reader are each "one function in `server.py`". He approved putting them in
`treko/ledger_routes.py` instead, because `server.py` stands at its 780-line cap after task 14 and this way it
shrinks. The names: `token_ok(presented, expected)` returns true or false and refuses a token that is not all
ASCII without calling `hmac.compare_digest`; the command route, the status poll and `POST /ledger` all call it
(task 14's `check_status_request` stops carrying its own copy). `read_json_body(headers, rfile, cap)` returns
the parsed object, or a refusal `(status, error, reason)`; it carries `Transfer-Encoding`, `Content-Length`, the
cap, the strict UTF-8 decode and `json.loads`, and catches `RecursionError` beside `ValueError` and
`UnicodeDecodeError`; the cap is `MAX_BODY_BYTES = 1024` for `/command` and `LEDGER_MAX_BODY_BYTES = 4096` for
`/ledger`. `check_ledger_post(headers, rfile, config)` runs section 3.4 steps 1 to 7 and returns
`(op, fields, None)` or `(None, None, refusal)`, the refusal being `(status, error, reason, audit_id)` with
`audit_id` `-` until step 5 accepts the op and then the op's name. In `server.py`, `ControlHandler._handle_ledger()`
calls them and ends in a stub that task 17 replaces, and `_read_body` becomes a thin call to `read_json_body`
that keeps `/command`'s exactly-one-key `id` check. The tests live in a new `treko/test_ledger_post.py`, not
in `test_ledger_routes.py`, which holds 399 of its 400 lines. Task 16 is otherwise as written.

**D48 — Task 16 edits one existing check in `treko/test_server.py`.** (user, 2026-11-13, asked after the code was
written and one old test failed.) The task's "§12 edits: none" assumed the body reader stays in `server.py`.
Moving it (D47) took the `_fail(413, "too_large", ...)` literal out of that file, and
`reasons_emitted_in_source`, which reads `server.py` as text to list every reason the board can give, then reported
"only in the spec ['too_large']". He chose to edit that check so it also counts the 400 and 413 reasons the shared
reader writes in `ledger_routes.py`, in its own commit before the code, over keeping a second copy of those two
refusals in `server.py`. No assertion is loosened: the check still compares the source's reasons with the spec's
table in both directions. The behaviour of the 413 refusal on `/command` is covered by the real-request rows of
`test_ledger_post.py`.

**D49 — Task 17 names its public functions, and its tests go in a new file.** (user, 2026-11-14, asked before
task 17's red tests were written.) Four functions. `enqueue(ledger, request)` in `treko/ledger_state.py` is the
"get in line" step: under the ledger lock it refuses with `already_queued` (the same run is waiting or running) or
`queue_full` (`MAX_QUEUE_ITEMS = 20`, any state), and otherwise adds the item and `requests[run]` in one
all-or-nothing write, returning the new item's id and whether it can start at once (`started`); a failed write is
the existing `LedgerWriteError`, which the route turns into `500 ledger_write_failed`.
`accept_analysis(ledger, registry, scan_secs, request)` in `treko/ledger_routes.py` is the whole `analyze` path: the
submit-time scan through task 13's launcher first, before the lock, a non-`ok` outcome answering its `422` or
`500` code and queueing nothing, then `enqueue`; it returns the success body `{"ok", "op", "item", "started"}` or a
refusal `(status, error, reason)`. `reanalyze_request(ledger, run)` in `treko/ledger_routes.py` reads the request
recorded for a run and sends it through `accept_analysis`; a run with no recorded request stays task 28's.
`handle_op(op, fields, config)` in `treko/ledger_routes.py` is what `ControlHandler._handle_ledger()` calls for an
accepted request in place of the `OP_STUB_REFUSAL` stub, and wakes the runner after a successful enqueue; it takes
the op dispatch out of `server.py`, which stands at 760 of its 780-line cap. The ops other than `analyze` and
`reanalyze` keep the stub until task 18. The tests go in a new `treko/test_ledger_accept.py`, since
`test_ledger_routes.py` holds 399 of 400 lines and `test_ledger_post.py` 395 of 400. The spec's line that `main()`
reads the base environment once and `TREKO_SCAN_SECS` through `read_timeout` and passes both to `ledger_jobs`
describes what `main()` already does (it builds `ChildRegistry(dict(os.environ))` and passes `scan_secs` to
`JobRunner`), so task 17 adds nothing there; the `test_server.py` and `server_harness.py` edits listed under its
"§12 edits" are still due. Task 17 is otherwise as written.

*D49 addendum (2026-11-14, recorded with the red tests; none of it changes a name above).* `enqueue` returns
`(item_id, started, None)` on success and `(None, None, code)` on a refusal, the shape `check_ledger_post` already
uses, so no new exception class is added. `accept_analysis` takes one trailing keyword, `program=None`, the scan
script to run, as `JobRunner` takes `scan_program`. `handle_op` reads `config["ledger"]`, `config["registry"]`,
`config["scan_secs"]`, `config["runner"]` and, optionally, `config["scan_program"]`, so `main()` must put
`scan_secs` into `config` beside `registry`; and it fills the optional fields the form left out (`repo`, `branch`,
`worktree`) with `""`, so the stored request and the run id match the form's. A closed registry (the server
stopping) answers `500 internal_error`: the spec names no code for it, and a new code would be a spec change, which
the implementation phase does not allow (my call, not asked of the user; the red test pins it). Where two refusals
could both apply, a scan refusal wins over an enqueue refusal (spec 5.6: the scan is first), and `already_queued`
wins over `queue_full`. `503 git_too_old` is task 29a's and is not tested here. The A5 check covers only the new
test files, since the existing `/ledger` tests are not edited in this task.

**D50 — Task 17 edits one existing check in `treko/test_ledger_post.py`.** (user, 2026-11-14, asked after the code was
written and nine old rows failed.) Task 17's "§12 edits" list did not include it. Task 16's
`test_a_request_that_clears_steps_1_to_7_is_not_refused_and_is_audited_with_its_op` sends `analyze` for a folder that
is not a git repository and counted every 422 as a step 1 to 7 refusal (`STEP_STATUSES` held 422). Task 17 made
`analyze` really scan, so the nine `analyze-*` rows now get the scan's `422 no_repository`, which is what spec 3.5
says. He chose to take 422 out of `STEP_STATUSES` (one line, with a comment) over giving the nine rows a real
repository (that needs a new file, since the file holds 395 of 400 lines, and a request that queues really starts the
analyzer in the background). The check keeps what it caught: it still refuses every name in `STEP_ERRORS`, which holds
all three 422 codes steps 1 to 7 can give (`invalid_input`, `relative_path`, `no_such_directory`), and
`STEP_STATUSES` is read in one place only. The test's own note that the `delete` and `reanalyze` rows must move to a
fake store is left as it is: those rows still pass after task 17's code.

**D51 — Task 18 names its public functions, and its tests go in a new file.** (user, 2026-11-20, asked before task
18's red tests were written; he approved the names and the placement.) Three functions in `treko/ledger_state.py`,
each a change made under the ledger lock with one all-or-nothing save (a failed save is the existing
`LedgerWriteError`, which the route turns into `500 ledger_write_failed`; a refusal writes nothing).
`remove_item(ledger, item_id)` takes a waiting, failed or interrupted item out of the queue; it refuses with
`no_such_item` (no item with that id) or `item_running`. `retry_item(ledger, item_id)` puts a failed or interrupted
item back to `waiting` where it already stands in the queue (so it runs next, D1) and clears its `error` and
`detail`; it refuses with `no_such_item`, `not_retryable` (it is waiting or running) or `already_queued` (another
item for the same run is waiting or running). `hide_run(ledger, run, run_ids)` adds the run to `hidden`, where
`run_ids` are the ids of every run in the store; it refuses with `last_run` when no run would stay visible. Each
returns `None` on success or the refusal code, the shape `enqueue` already uses for its refusals. `handle_op` in
`treko/ledger_routes.py` calls them in place of the `OP_STUB_REFUSAL` stub for `remove`, `retry` and `delete`,
answers `{"ok": true, "op": "<op>"}` (spec 3.5), reads the store's run ids for `delete` (a store that does not parse
answers `500 store_unreadable`), and wakes the runner after a successful `retry` only. `reanalyze` of a run with no
recorded request keeps the stub until task 28. The tests go in a new `treko/test_ledger_edits.py`, since
`test_ledger_routes.py` holds 399 of 400 lines. `ledger_state.py` stands at 336 of its 400-line cap and the three
functions add about 60 lines: if they would pass 400, the helper stops and the user is asked before anything is moved.
Task 18 is otherwise as written. `503 git_too_old` for `retry` is task 29a's and is not tested here.

*D51 addendum (2026-11-20, recorded with the red tests; none of it changes a name above).* `handle_op` reads
`config["store_dir"]` (a `Path`; `server.py`'s config already has it) for `delete`'s run ids, from
`<store_dir>/tracker-data.js`. The refusals answer 404 for `no_such_item` and 409 for `item_running`,
`not_retryable`, `already_queued` and `last_run`, each as `(status, code, code)`; a success answers
`{"ok": True, "op": <op>}`. `hide_run` appends the run after the entries already in `hidden`. The red tests are 46 in
`treko/test_ledger_edits.py` (385 lines): 39 in process and 7 over real HTTP. All 46 fail today, 24 on the missing
helper and 22 on the stub's `500 internal_error`. The 39 in-process ones were run against a throwaway reference kept
outside the repo and all passed; the 7 HTTP rows were not run against any implementation, since they need the real
server. `store_unreadable` for `delete` has no HTTP row here: step 7 of 3.4 (`_run_refusal`) already answers it before
the op runs, so it is green today, and it is covered in process through `handle_op`. The spec is silent on, and the
tests leave open: which code wins when an item is both not retryable and has a live twin, hiding a run that is
already hidden, and a run id passed to `hide_run` that is not in `run_ids`. Task 22's title says it starts the waiting
items on restart: two HTTP rows here (`not_retryable`, `already_queued`) seed a waiting item and rely on nothing waking
the runner at boot, so task 22 must give those two rows a different seed.

**D52 — Task 18 deletes one old check in `treko/test_ledger_accept_server.py`.** (user, 2026-11-20, asked before the
red tests were written.) Task 18's "§12 edits" list says none, but
`test_remove_retry_and_delete_still_answer_the_stub_until_task_18` (lines 93-100) was written to pin the
`OP_STUB_REFUSAL` answer for `remove`, `retry` and `delete` only until this task, and fails by design once they work.
He chose to delete that one check, in its own commit before the green commit, over rewriting it (the new
`test_ledger_edits.py` drives the same three ops with their real answers, and the old file stands near its size
limit). Its neighbour for `reanalyze` of a run with no recorded request is not touched: that stub stays until task 28.

**D53 — Task 20 names its public functions, puts the failure vocabulary in a new file, and its tests go in a new
file.** (user, 2026-11-22, asked before task 20's red tests were written; he approved the names and the placement.)
The spec fixes each code, stage and log rule (section 5.4 steps 3 to 5, the section 3.5 table, section 3.6) but no
name a test could call. In a new `treko/ledger_failures.py`: `JobFailure(code, stage, repo=None, exit=None,
timed_out=False, errno=None, cause=None)`, an exception, the one thing the job raises when it fails, where `cause`
is the exception class name or the errno name the log line carries; `detail_of(failure)`, which returns the item's
`detail` as section 5.1 shows it (`stage`, `repo`, `exit`, `timedOut`, `errno`); `job_failure_line(item_id, failure)`,
which returns `server: job <item> <code> <cause> at <stage>` (the cause left out when there is none, as for a scan
outcome), never an exception's message; and `errno_name(error)`, the symbolic name of an `OSError` (`ENOENT`), or
`None`. `JobRunner` in `treko/ledger_jobs.py` gains two optional keyword arguments, `merge=None` and
`emit_run=None`, which default to `ledger_merge.merge` (still imported late, so the server starts without the
analyzer) and `store.emit_run`; tests pass a function that raises. A spawn failure is tested with a stand-in registry
whose `launch` raises `OSError`, so it needs no new name. Task 20 fails the whole job on the first analyzer that
cannot start (no second family is launched), and every failed item carries a `detail`, `analysis_failed` and the
job-time scan outcomes included. The submit-time `500 launch_failed` is already green from task 17
(`test_ledger_accept.py:313`), so task 20 adds no row for it there. The tests live in a new
`treko/test_ledger_failures.py`, since `test_ledger_jobs.py` (589 lines) and `test_ledger_routes.py` (399) are at or
over their caps. `ledger_jobs.py` stands at 390 of its 400-line cap and this keeps the new code out of it: if the
edit to `ledger_jobs.py` alone would pass 400, the helper stops and the user is asked before anything is moved.
Task 20 is otherwise as written.

*D53 addendum (2026-11-22, recorded with the red tests; none of it changes a name above).* The red tests are 16 in
`treko/test_ledger_failures.py` (315 lines, commit e57d9e2): 12 drive `JobRunner.run_next()` in process (merge,
store write, scan exit 1, scan past its bound, the five scan outcomes against the real `ledger_scan.py`, an analyzer
that cannot start, a scan that cannot start, and `analysis_failed` carrying a `detail`) and 4 call the new functions
directly. All 16 fail today: 2 on the missing `merge=` and `emit_run=` arguments, 8 on a `detail` that is still
`None`, 2 on a spawn `OSError` that escapes `run_next`, and 4 on the missing module. The 36 tests already in
`test_ledger_runner.py` and `test_ledger_jobs.py` still pass beside them. The tests import `world` and their fakes from
`test_ledger_runner.py` instead of copying them. The test helper reports it ran the in-process tests against a
throwaway reference kept outside the repo and they passed, and that making every scan outcome `internal_error`, or
putting the exception message in the log line, each failed the right rows; I did not re-run that reference. The spec
is silent on, and the tests leave open: the `stage`, `repo` and `exit` of an `analysis_failed` item (the table says
"the first failure's stage"); `repo` and `exit` for a scan outcome; `stage` and `exit` for `scan_timeout` (only
`timedOut` is checked); an errno number with no symbolic name. Two readings the tests take: the attributes of
`JobFailure` are named after its constructor arguments (`.code`, `.stage`, `.repo`, `.exit`, `.timed_out`, `.errno`,
`.cause`), and `run_next()` returns the failed item's id, as it does today for a failed scan.

*D53 addendum 2 (2026-11-22, recorded with the green code, commit 41bc54b).* `treko/ledger_failures.py` (67 lines)
holds the four approved names, plus three small helpers and the code and stage constants. `run_next` claims the
item and calls a new `_run_job`, which raises a `JobFailure` at each failure point and catches nothing else; `run_next`
settles the item once and writes the log line. **`ledger_jobs.py` ends at 419 lines, over the 400 guideline.** He chose
to commit it as it stands and to split it in its own step before task 21: the child-process plumbing
(`ChildRegistry`, `build_child_env`, `kill_process_group`, `run_scan`, `RegistryClosed`, `REAP_WAIT_SECS`, roughly 160
lines) moves into a new `treko/ledger_children.py`, and `ledger_jobs.py` imports them back under the same names, so no
test or route changes. Decided by the helper and NOT asked, on the card for him to overrule: an `analysis_failed`
item's stage is the analyzer stage that was running when the first failed family ended (`worktrees`, `branches`,
`cards` or `order`, counted from the `treko-progress` lines it sent, capped at `order`; none sent reads
`worktrees`), and its `repo` is that family's label; each failed part's `failure` dict gains a `stage` key
(`ledger_merge.py` reads only `exit`, `timedOut` and `stderr`, so it is unaffected); any `OSError` that `run_scan`
raises at job time is read as a scan launch failure; an `OSError` with no symbolic errno name leaves `errno` `None`
and uses the exception's class name as the log line's cause, as does a non-`OSError` from the save. The constant
`ANALYSIS_FAILED` moved from `ledger_jobs.py` to `ledger_failures.py` (nothing else referenced it).
**The split is done (commit 7d2dead):** `ledger_jobs.py` is 273 lines and `ledger_children.py` 172. It was proven by a
sorted comparison of every non-blank line of the old file against the two new ones (nothing missing; the only new
lines are the imports and docstring text), by importing `ledger_jobs` alone (it does not import the analyzer or
`ledger_merge`), and by a whole-suite run with the same counts as before the move (1046 pass; the 51 Chrome-pin
tests of D44 the only red). One thing for task 21 onward: the moved code reads its own module's names, so a test
that patched `ledger_jobs.REAP_WAIT_SECS` (or any moved name) on the `ledger_jobs` module would no longer reach it.
None does today (the one `setattr` near it targets `subprocess.Popen`), and D14 and D15 pass the reap wait in code.

**D54 — Task 21 names its public functions and does not build the spec's sweep of leftover helper programs.** (user,
2026-11-27, asked before task 21's red tests were written; he chose "skip the sweep" over building it as written.)
Section 5.4's catch-all, step 1, kills every process the job has in the child registry and waits for each. Each place
that starts a job's helper already does that on any exception, bounded by `REAP_WAIT_SECS`: `run_scan`
(`ledger_children.py`: its time-limit path and its `except BaseException`) and `_analyze` (`ledger_jobs.py`: its
`except BaseException`). By the time the catch-all runs, each job process has had its one kill and one bounded reap, so
a second sweep would find nothing, and for a process stuck past the bound it would log the reap-timeout line a second
time (D14 wants exactly one). **Not built:** an owner tag on `ChildRegistry` (`launch(..., owner=)`,
`kill_owned(owner, label)`). This is a deliberate difference from the spec's wording; a later task that adds a launch
site which does not clean up after itself brings the sweep back. **New names:** in `treko/ledger_failures.py`,
`INTERNAL_ERROR = "internal_error"` and `internal_failure(error, stage)`, which returns a `JobFailure` with that code,
that `stage` (or `None`) and, as `cause`, the exception's class name, never its message; in `treko/ledger_jobs.py`,
`JobRunner.paused()`, True once an exception in the runner loop outside any item has paused the runner (§5.4). Nothing
resumes a paused runner until task 26 (§5.6 write 1) adds the way back. The catch-all is an `except Exception` in
`run_next`, after the existing `except JobFailure`, and it covers steps 1 to 6, so the stage-record setup that follows
the claim moves inside it. The tests go in a NEW file, `treko/test_ledger_catchall.py`: `test_ledger_jobs.py` is 589
lines and `test_ledger_failures.py` 315 of 400, and task 21's own Files line names the first.
**Decided by me and NOT asked, on the card for him to overrule:** (1) when the job had reached no stage, `detail.stage`
is `None` and the log line reads `at none` (the spec says `null` for the detail and is silent on the line); (2) the
stage an `internal_error` records is the job's last reached one: `scan` once the scan is launched, the stage a
`treko-progress` report names once one arrives (so a report handler that raises on the `cards` report records `cards`,
D14), `merge` before the merge and `write` before the write, and `None` before the scan is launched; (3) an
analyzer's reap-timeout line reads `server: job <item> reap timeout <pid>` (it reads `job analyzer` today,
`ledger_jobs.py:260` and `:263`), and the wait after an analyzer's time-limit kill goes through the registry's reap
wait, so D15 can pass one in code (today `_analyze` calls `proc.wait` directly at that point); (4) a loop exception
writes `server: runner error <ExceptionClass>`, the line the loop already writes, and then pauses.

*D54 addendum (2026-11-27, recorded with the green code, commits ce12df0 red and a17174b green; none of it changes a
name above).* `treko/test_ledger_catchall.py` (383 lines) holds 13 tests. On arrival 11 failed for the intended
reasons (an exception escaping `run_next`, `JobRunner.paused` missing, the analyzer's stuck reap writing no line, the
three new names missing, a `None` stage crashing the log line) and 2 passed: D15 at submit time and at job time, which
guard `run_scan`'s bounded reap that already existed. I re-ran the falsifier for those two on a throwaway copy with the
reap wait handed no limit: both then fail at the test's 20-second hard limit. The helper reports it ran ten more wrong
shortcuts on its own copy (a second sweep, a loop that logs but never pauses, a stage always `scan`, and so on); I did
not re-run those. Green: `ledger_jobs.py` 295 lines, `ledger_failures.py` 74. Whole `treko` directory: 1059 passed, 37
failed and 14 errors, all in the five Chrome-pin files of D44 (test_sidebar 8, test_theme 12, test_drawer 6,
test_drawer_sections 11, test_nontext_contrast 14), counted per file from the run's output. Decided by the helper and
NOT asked, on the card for him to overrule: a report with an empty stage name records `""`, not `None`, as the last
stage; `_last_stage` has no lock (only the job thread touches it); `item["request"]` is read inside the new `try`, so a
malformed claimed item is caught too. **Left for later tasks, on purpose:** if the failed item's own `_settle` raises,
the exception leaves `run_next` and the loop pauses the runner (task 26 decides what a failed ledger write does); D14's
clauses "the idle predicate turns true once the idle period passes" (task 22) and "the failure's own write is made to
fail as well" (task 26) are not tested here; a paused runner has no way back until task 26.

**D55 — Task 22 names three public functions, and its tests go in a new file.** (user, 2026-11-28, asked before task
22's red tests were written; he approved the names and the placement. The question said "four names" and listed three;
the three listed are the whole set.) In `treko/ledger_jobs.py`: `recover_interrupted(ledger)`, which at startup, after
the lock, turns every `running` item into `interrupted` with `detail.stage` and `detail.repo` `None`, persists it (write
4, section 5.6) and returns the ids it changed; and `is_idle(queue, paused, last_request, last_job_end, now,
idle_secs)`, section 5.5's pure predicate, where `queue` is the list `ledger.snapshot()["queue"]` and every clock is
passed in. In `treko/ledger_routes.py`: `is_status_poll(path)`, true only for `/ledger/status`. The tests go in the NEW
`treko/test_ledger_lifetime.py` (B1, B2, the restart rows of D3 and D4, and `is_status_poll`), since `test_ledger_jobs.py`
is 589 lines; spec section 1.1 holds that file to 800 lines and task 24's B3 will join it. `server.py` stands at 764 of
its 780-line cap and task 22's own proof line requires it to stay at or under 780: if the edit would pass 780 the helper
stops and the user is asked before anything is moved.
**Decided by me and NOT asked, on the card for him to overrule:** (1) `is_idle` reads `busy` as an item `running`, or an
item `waiting` while `paused` is false (a paused runner's waiting items do not count), and counts the idle period from
the later of `last_request` and `last_job_end`, where a `last_job_end` of `None` (no job has ended yet) is ignored;
idle is `not busy and now - that >= idle_secs`; (2) `is_status_poll` compares the part of the path before any `?`, so
`/ledger/status?x=1` is still a status poll and `/ledger/status/` and `/ledger/statusx` are not; (3) startup calls
`recover_interrupted`, starts the runner and wakes it, so waiting items start by themselves; (4) a failing write 4 is
task 26's (startup exits 2 naming the file and the errno): until then `recover_interrupted` lets the error out, and the
watchdog keeps the `paused` input at `runner.paused()`, a runner never started because git is too old (D33) being a later
task's.

*D55 addendum (2026-11-28, recorded with the green code, commits d4b92f8 red and 9fc4629 green; none of it changes a name
above).* `treko/test_ledger_lifetime.py` (589 lines) collects 54 cases: 52 fast and the 2 slow B2 tests. On arrival, by my
runs: the fast run was 51 failed and 1 passed, the slow run 2 failed. The failures said `is_idle` missing (29), `is_status_poll`
missing (14), `recover_interrupted` missing (6), the two server restart tests never seeing the waiting item start within 20 s,
and both B2 tests "still alive 66 s after the last real request, with /ledger/status polled throughout". The one pass is D4:
a job running with no client connected was already built, so that test is a guard against a regression, not a red test. The
helper reports that all 54 passed against a throwaway implementation and that 12 deliberately wrong ones (a recovery that
sets `running` to `waiting`, `min` instead of `max`, `>` instead of `>=`, a prefix match in `is_status_poll`, no wake at
startup, and so on) each failed at least one test; I did not re-run those. Green: `ledger_jobs.py` 328 lines,
`ledger_routes.py` 320, `server.py` 771 of its 780 cap (`wc -l`). Whole `treko` directory on the green tree: 1113 passed,
37 failed and 14 errors, all in the five Chrome-pin files of D44 (test_sidebar 8, test_theme 12, test_drawer 6,
test_drawer_sections 11, test_nontext_contrast 14), counted per file from the run's output; four older HTTP rows needed
D56 first.
**Decided by the red helper and NOT asked, on the card for him to overrule:** (1) in the end-to-end D3 and D4 tests the
"done" item ends `failed` with `no_repository`, since a real success needs the real analyzer, so they prove the runner
started and finished the job, not that a run was stored; (2) the interrupted item's `detail` is asserted as all five keys
(`stage` and `repo` `None`, `exit` `None`, `timedOut` `False`, `errno` `None`), not only the two D55 names; (3)
`recover_interrupted` writes nothing when no item is running (a test pins it: an unwritable store must not stop a startup
with nothing to record); (4) the order of the returned ids is asserted only in the single-item cases; (5) no `slow` marker is
registered in the repo, so pytest prints one unknown-mark warning per run; I left it; (6) B2's bounds are an exit within the
idle period + the poll + 5 s of the last real request, a loose lower bound of 55 s, and a control test with a `GET /` at 40 s
that must keep the server alive at 62 s and end it by about 106 s (about 2 min 50 s for the two); (7) the put-back and the
shutdown interruption are pure table rows only, driving them through the runner being task 23's; (8) `is_status_poll` takes
the raw request path, so an encoded spelling of the status path counts as activity (the safe direction), untested.
**Decided by the green helper and NOT asked:** `INTERRUPTED` is passed to `JobFailure` as its code only so `detail_of` can be
reused (an interrupted item's `error` stays `None`); `recover_interrupted` takes a snapshot first and decides again inside
`update`; the watchdog reads `httpd.config["ledger"]` and `["runner"]` directly; `server.py` keeps its three
`"/ledger/status"` literals and only `ledger_routes.py` got the new constant. **A consequence, mine:** the idle clock now
moves on a parsed request line, so a connection that sends no request line no longer counts as activity (before, any
connection did).

**D56 — Task 22's startup wake breaks four old HTTP rows, and they are re-seeded behind a held-up first job.** (user,
2026-11-28, asked at the green step; he chose to edit the four tests over dropping the startup wake.) D55 call 3 makes
startup start the runner and wake it, so a `waiting` item seeded in `ledger.json` now runs. Four rows seeded one and relied on
nothing waking the runner at boot: in `treko/test_ledger_edits.py`,
`test_http_retry_of_a_waiting_item_is_409_not_retryable` and
`test_http_retry_of_a_failed_item_whose_run_is_waiting_is_409_already_queued`; in `treko/test_ledger_accept_server.py`,
`test_http_started_is_false_when_another_item_is_already_waiting` and `test_http_a_run_already_waiting_is_409_already_queued`.
Measured by me with the task 22 green code applied and nothing committed: those four fail (4 failed in 1.21 s). Two
answer `200` where `409 already_queued` was expected (so no live twin was left by then), one answers `started: True`
where `False` was expected, and the retry of a waiting item answers its `409` but finds `ledger.json` changed on disk (the
seeded item had run). The green helper reported that removing only the `wake()` line makes
the two files pass (70 of 70); I did not re-run that. The card had predicted the two rows in `test_ledger_edits.py` (task 18's
tick and the D51 addendum) and not the two in `test_ledger_accept_server.py`; the spec's task 22 entry says `§12 edits: none`
and names neither pair, which is why this was asked rather than done.
**The fix, and what it is not:** each of the four seeds a first `waiting` item whose request names a new `hold` mode of the
fake scan (`HTTP_SCAN` in `test_ledger_accept_server.py`: it sleeps about 10 seconds, then answers as the default mode does),
so at boot that item becomes `running` and the item the test is about stays `waiting` behind it, and the test's expected
queue gains that first item. No test's meaning changes and no production code changes. **Cost, on the card for him to
overrule:** until the clean-shutdown tasks (23, 24) land, `Server.stop()`'s `SIGTERM` is a hard kill, so each of the four leaves
one fake-scan process alive for the rest of its ten seconds.

**D57 — Task 23 names two new things, adds two test files, and touches `ledger_routes.py`.** (user, 2026-11-28, asked
before task 23's red tests were written; he approved all three questions as proposed: the names and the two test files, the
change to `treko/ledger_routes.py`, which is not on the task's own Files line, and fitting the writer plug into
`ledger_state.py` without growing it (400 of 400) rather than moving code out first.) The proposal came from a read-only
Opus planner and is a claim: I re-opened only three of its citations, and they hold: the closed-registry check in
`ledger_jobs.py` (the loop at line 137 and `run_next` at about 152), `Ledger.update` calling the module's `write_ledger` at
`ledger_state.py:292-299`, and the bare `finally: stop.set(); httpd.server_close()` at `server.py:764-766`. Its line
estimates below are not measured.
**New.** (1) `ledger_state.Ledger(state=None, store_dir=None, write_ledger=None)`: the function that saves `ledger.json`,
called as `write_ledger(store_dir, state)` on every change. Left out, the module's own `write_ledger` is looked up at each
save, not bound in the signature, because tests patch `ledger_state.write_ledger` (the planner lists
`test_ledger_store.py:391`, `test_ledger_edits.py:67` and `:313`, `test_ledger_accept.py:85`, `:228` and `:389`; I did not
re-check them) and a default bound in the signature would make those patches see nothing. Tests pass one that counts saves or
closes the registry during a chosen save; task 26 passes one that fails. Three lines change and one docstring is reflowed, so
the file stays at 400. (2) `ledger_jobs.shut_down(registry, runner)` and `SHUTDOWN_WAIT_SECS = 0.4`: close the registry, kill
and reap every registered process group (the job's and any submit-time scan's), then wait at most 0.4 s for the runner to
save how its job ended; safe when the runner never started.
**Changed.** `JobRunner.run_next()`: a job whose first launch (its scan) is refused goes back to `waiting`, a job stopped
later ends `interrupted`, and a scan or analyzer that ends after the close is never read as a failure (and a check before
each family). `ledger_routes.accept_analysis` and `handle_op` return `None` when the registry closed while the request's scan
ran, and `server.py`'s `_handle_ledger` then sends nothing. `main()`'s `finally` calls `shut_down` before `server_close()`.
**Tests** go in the NEW `treko/test_ledger_shutdown.py` (in process) and `treko/test_ledger_shutdown_server.py` (end to
end), not in the spec's `test_ledger_jobs.py` (589 lines; it would pass the 800 cap).
**Not task 23's (planner's reading of the spec):** the `SIGTERM` and `SIGHUP` handlers, the ignore of a second signal and
`Server.stop()` becoming tidy (24); failed writes 1 to 6, exit 2 on write 4 and resuming a paused runner (26); the B1 and D11
rows over the new endings (25); D2's put-back transition (27); the legacy `run_reanalyze` child outside the registry (29, 38).
**Decided by the planner or me and NOT asked, on the card for him to overrule:** (1) a killed scan's `detail` is stage
`scan`, repo `null`; a killed analyzer's is the stage it reached and its family's label; a family stopped by the check or by
a refused launch is `worktrees` and its family's label; in every case `error`, `exit` and `errno` are `null` and `timedOut`
is `false`; (2) after the close any scan or analyzer that ends, whatever its exit status, ends the job `interrupted`, and
no merge or write is tried; (3) the put-back changes only `state`, keeps the item's place in the queue and sets
`last_job_end`; (4) the log lines are `server: job <item> interrupted at <stage>` and `server: job <item> waiting at start`;
(5) a request whose scan shutdown killed writes no audit line and queues nothing, and D49's `500 internal_error` for a launch
refused by an already-closed registry stays; (6) `main()`'s `try` starts just before the runner starts, so the `--open` block,
the watchdog and the banner move inside it with no line added; (7) 0.4 s, because `serve_forever` can take its full 0.5 s
poll to notice a stop, leaving about half a second inside the poll + 1 s exit bound, and a job not saved by then is
recovered at the next start without detail, as after a hard kill; (8) failing writes 5 and 6 stay task 26's, and until then
the loop logs and pauses and the bounded wait still lets the server exit; (9) task 24 can call `registry.close()` and its
ignore step just before `shut_down`, whose own close is then a no-op.
**Budget, the planner's estimate, to be measured at green:** `ledger_jobs.py` about 363 of 400, `server.py` about 774 of
780 (the cap still binds: spec line 4000), `ledger_routes.py` about 324 of 400. Task 24 will need about 10 lines of
`server.py` and have about 6, so it will probably need §1.1's planned extraction of `read_timeout` through `probe_listener`
(`server.py:161-266`) into `server_startup.py`.
**What the red tests must pin, so a wrong shortcut fails:** count saves through the writer, not only end states (without the
check before step 1 the end state and the file bytes are identical); start markers for anything that must never start; the
exact endings (`interrupted` with `error` `null`; the put-back `waiting` with `last_job_end` set; never `scan_failed`,
`scan_timeout`, `analysis_failed` or `internal_error`); "gone" is `os.killpg(<pid the fake wrote>, 0)` raising
`ProcessLookupError`; the server exits 0 within the poll + 1 s bound plus slack; a hung request gets no status line at all;
and if pytest runs with SIGINT ignored the server inherits it, so the helper sets `signal.default_int_handler` around the
launch.

*D57 addendum (2026-11-29, recorded with the green code, commits d713de4 red and 9c66c36 green; none of it changes a name
above).* Two NEW files: `treko/test_ledger_shutdown.py` (586 lines, 36 cases) and `treko/test_ledger_shutdown_server.py`
(285 lines, 5 cases). On arrival, by my run: 38 failed and 3 passed. The 3 passes (read off the failure list) are a control
(the D6 two-family case against a registry with no `closed` flag, which must fail its own assertions), a guard on call 5 (a
launch refused by an already-closed registry still answers `500 internal_error`), and a guard that a patched
`ledger_state.write_ledger` is still seen. The red helper built a reference version in scratch and I re-ran both files
against it: 41 passed. It reports that 20 deliberately wrong versions of it each failed at least one test except one (below);
I did not re-run those. Green, by `wc -l`: `ledger_state.py` 400 of 400, `ledger_jobs.py` 392, `ledger_routes.py` 327,
`server.py` 774 of 780 (task 24 has 6 lines left there). Whole `treko` directory at 9c66c36: 1154 passed, 37 failed and 14
errors, all in the five Chrome-pin files of D44 (test_sidebar 8, test_theme 12, test_drawer 6, test_drawer_sections 11,
test_nontext_contrast 14 errors), counted per file from the output. The green helper's own runs (the new files three times
at 41 each, 716 across 15 neighbouring files) I did not repeat on their own; my whole run covers them.
**Not testable, and why:** the check before each family (in `_run_job`'s loop) changes nothing a test can see, because the
window between it and the refused-launch handling is microseconds; the helper's version without it passed 41 of 41. It is in
the code as the spec asks and nothing pins it. The check before step 1 already existed in `run_next`, so that test is red
today only because `Ledger` takes no writer: it guards, it does not discriminate further. The end-to-end rows cannot tell
"the handler sends nothing" from "the handler crashed" (the client sees a closed connection either way), so that half is
pinned by an in-process handler test.
**Decided by the red helper and NOT asked, on the card for him to overrule:** (1) a killed analyzer's `detail.stage` is
`ledger_failures.stage_reached(<stages it reported>)`: `worktrees` at no report, `cards` at two; (2) a put-back also clears
`runner.progress()`; (3) the put-back test compares the whole item, so only `state` may change; (4) the log lines are
compared exactly; (5) a scan that finishes cleanly after the close also gets no answer (call 5 named killed scans only);
(6) `reanalyze` is covered like `analyze`; (7) a hung request is a fake scan sleeping 120 s, and the client must see a closed
connection with no status line; (8) bounds: exit within poll + 1 + 2 s of SIGINT, 0.6 s extra in process, a group counts as
gone within a 1.0 s grace; (9) `shut_down` must work on an already-closed registry, with or without a started runner; (10)
"waits for the runner's save" is observed through a 0.15 s writer, "wedged" through a writer blocked on the `interrupted`
save; (11) the end-to-end jobs are seeded into `ledger.json`; (12) parent death checks that the server's pid vanishes and
the port frees, not an exit status; (13) the handler test uses a stand-in `self`.
**Decided by the green helper and NOT asked:** `JobRunner.wait_idle(secs)`, backed by an event, is how `shut_down` learns the
runner has saved (D57 did not say how); a new `Stopped` exception (stage, repo, at_start) carries the stop to a new `_stop`
method that does the save and the log line; the close check after the scan runs before `_scan_error`, and the one after an
analyzer runs after its `finally`; a launch refused after the first ends `interrupted` at `worktrees` with that family's
label; `stop = threading.Event()` now sits just above the new `try:` so the `finally` can always set it; `shut_down` runs
after `stop.set()` and before `server_close()`; a close during the merge or write step is NOT handled (the spec covers scans
and analyzers only). **A consequence, mine:** `shut_down` ignores whether `wait_idle` timed out, so a runner still busy after
0.4 s is left, as D57 call 7 says.

**D58 — Task 24 names two functions in `server.py`, moves the two port/timeout readers into a NEW `server_startup.py`, and puts
its tests in a NEW `treko/test_ledger_shutdown_signals.py`.** (user, 2026-11-29, asked before task 24's red tests were
written; he approved all three questions as proposed: make room by moving `read_timeout` and `read_port` with their two settings;
a new test file plus one extra test; and two edits outside the task's Files line, below.) The proposal came from a read-only Opus
planner at max effort and is a claim. **I re-opened and they hold:** `server.py` is 774 lines; `DEFAULT_PORT`/`PORT_ENV` at
`server.py:54-55`; `read_timeout` starts at `:161`; `main()`'s `try:` then `config["runner"].start()` at `:731-732`; the
`finally` at `:766-769` and `return 0` after it; `ledger_children.py`'s `close()` only sets `closed = True` under the lock, so a
second call is a no-op; `test_server_lifetime.py:65-73` rewrites `STATIC_MANIFEST = (` inside `server.py`;
`test_ledger_scan_more.py:420` requires `^GIT_TIMEOUT_SECS = ` in `server.py`; `test_rename.py`'s retired-name check reads only
`server.py` and `channel.py`; `server.read_port`, `server.read_timeout` and `server.DEFAULT_PORT` are used by `test_rename.py`
(`:54`, `:63`, `:76`); the harness's `stop()` is `terminate()` then a 10 s wait then `kill()` (`server_harness.py:140-147`; the
spec's 139-146 is a line off). **Not re-opened, still the planner's:** the line estimates below, the 19 `.stop()` call sites,
the statement that no assertion reads a stop's exit status, `signal.signal` raising off the main thread in
`test_ledger_shutdown.py:199-200` and `:424-480`, and the possible watchdog bug at the end.
**New.** (1) `server.install_stop_handlers()` (returns None): for SIGTERM and SIGHUP, install `signal.default_int_handler` only
when `signal.getsignal(sig) == signal.SIG_DFL`; SIGINT is not touched. It is the first statement of `main()`'s `try`, before
`config["runner"].start()`. (2) `server.ignore_stop_signals()` (returns None): set SIGINT, SIGTERM and SIGHUP to `SIG_IGN`.
`main()`'s `finally` calls `config["registry"].close()` then `ignore_stop_signals()`, then `stop.set()`, `shut_down(...)`,
`server_close()`; `shut_down`'s own close is then a no-op (D57 call 9). It is not inside `shut_down`, because tests call
`shut_down` on pytest's own thread (that would leave pytest ignoring all three signals) and from worker threads (where
`signal.signal` raises). Exit status 0 needs no new code. (3) `treko/server_startup.py` (about 40 lines): `DEFAULT_PORT`,
`PORT_ENV`, `read_timeout(spec, environ=None)`, `read_port(environ=None)`, moved verbatim (`server.py:54-55` and `:161-190`,
re-read: `PORT_ENV` is used only inside `read_port`, and both functions raise `StartupAbort`, which lives in
`store_location.py`, so the new file imports it from there with no loop). `server.py` imports `DEFAULT_PORT`, `read_port` and
`read_timeout` back, which keeps the `server.` names the tests use; `PORT_ENV` need not come back.
**Why not the spec's planned extraction (§1.1, `read_timeout` through `probe_listener`, `server.py:161-266`).** Four of its six
functions use constants the server still uses (`STATIC_MANIFEST`, `EXTENSION_TYPES`, `SERVE_ROOT`, `INDEX_FILE`, `LEDGER_PAGE`,
`GIT_TIMEOUT_SECS`, `HOST`), two tests pin two of them in `server.py`'s own text, and a new module cannot import them back
because `server.py` runs as `__main__`, so the import would load a second copy and loop. §1.1 is not edited (the spec cannot
change inside a task); this entry is the record that only the two readers move.
**Budget, estimates except the 774 and the moved spans:** `server.py` 774 now, about 742 after the move (33 lines out, 1 import
in), about 759-761 after task 24 (17-19 new lines; the spec's "about 10" was low), so about 19-21 lines of room for tasks 26, 28
and 29. The new test file is about 200-230 lines; `test_ledger_lifetime.py` stays at 589.
**Tests** go in the NEW `treko/test_ledger_shutdown_signals.py`, not the spec's `test_ledger_lifetime.py`: it could not reuse
task 23's helpers without an import loop (`test_ledger_shutdown.py:40` imports `Bounded` from it) and task 25 adds to it too.
Rows: (1) SIGINT as the reference, SIGTERM, SIGHUP, each sent to the server alone while a one-family job runs: exit exactly 0
within `EXIT_BOUND_SECS`, item `interrupted` with `error` null, stage `worktrees`, the `interrupted at worktrees` line, the
analyzer's group gone, no `Traceback`; (2) the falsifier tree copy whose `server.py` has `install_stop_handlers` as a no-op:
SIGTERM gives -15 and SIGHUP -1 exactly, the item stays `running`, SIGINT still passes; (3) an inherited ignore: SIGHUP set to
`SIG_IGN` around the launch, the server survives a SIGHUP and still answers, then a SIGTERM meets row 1; falsifier: an
installer without the `SIG_DFL` check; (4) the second-signal case in a child interpreter: install, assert
`default_int_handler` is set, call the ignore step, send itself SIGTERM, exit 0, no `KeyboardInterrupt`, all three read
`SIG_IGN`; falsifier: without the ignore call, non-zero exit and `KeyboardInterrupt` in stderr; (5) **the extra one he approved:**
the shutdown held open (the copy wraps `ignore_stop_signals` to do the real ignore, write a marker and sleep 1 s), a second
signal arrives 0.3 s in, exit 0, item `interrupted`, marker present; falsifier: wrapped without the real ignore, non-zero exit
and the item still `running`. Without row 5 a `main()` that defines the ignore step and never calls it passes every row the spec
lists. Every launch sets SIGTERM and SIGHUP to default around it, so no row depends on how pytest was started.
**Two edits outside the Files line, approved:** (a) `test_rename.py`'s retired-name check also reads `server_startup.py`,
otherwise it goes blind to the moved code; (b) three stale comments: `test_ledger_shutdown_server.py:5-7` ("SIGTERM and SIGHUP
stay hard kills until task 24"), `test_ledger_lifetime.py:17-21` (lists `Server.stop()` as the tidy path as not built), and
`store_location.py:51` (cites `server.py` for `read_port`/`read_timeout`, which will live in `server_startup.py`). Only the
first two are about the stop route; the third is a file citation, which I did not make clear when asking.
**Order, mine, not asked:** the guard widening in (a) goes first as its own commit and is red alone (it reads a file that does
not exist yet); then the move commit makes it green and changes nothing else (the whole suite before and after is its proof);
then the red tests for B3; then the green code (`install_stop_handlers`, `ignore_stop_signals`, the three lines in `main()`)
together with the comment edits in (b); then the whole suite; then the tick. The spec's Proof line names
`test_ledger_lifetime.py`; the proof here runs the new file instead, and `wc -l treko/server.py` stays at or under 780.
**Decided by the planner or me and NOT asked, on the card for him to overrule:** (1) the `finally` order above, close and ignore
ahead of `stop.set()`, which shortens the window for a second signal; (2) exact pins: exit 0 exactly, -15 and -1 exactly in the
falsifier rows, and row 4's falsifier as non-zero plus `KeyboardInterrupt` rather than -2 exactly; (3) two more child rows
beyond the spec: an inherited SIGTERM ignore is kept, and SIGINT is left untouched; (4) no check on the order of statements in
`main()`; (5) the falsifier rows are committed, as task 23's control rows were.
**Not testable, and why:** that `install_stop_handlers` is the `try`'s first statement and that the close comes before the
ignore (a window of milliseconds, visible only to a syntax-tree check, which row 5 does not replace); a second signal landing
during `registry.close()`, which waits on the registry lock while a launch is in flight (it escapes the `finally`: traceback,
exit -2, no kill, no save; the next start recovers the job; the spec accepts this); a real terminal hangup with a dead stderr;
children started after the ignore inherit `SIG_IGN`, for example the legacy `run_reanalyze` at `server.py:281` still running on a
request thread (reasoned, unlikely, outside this task).
**Possible bug outside task 24, the planner's reading, unverified:** the watchdog writes its "parent ended" line
(`server.py:626`) before starting the shutdown (`:634`); if stderr is dead that write could kill the thread and the shutdown
would never start. It needs its own look before anyone relies on it.
**Whole-suite baseline to compare against:** 1154 passed, 37 failed and 14 errors, all in the five Chrome-pin files of D44
(from the D57 addendum; not re-run this session).

*D58 addendum (2026-11-30, recorded with the green code; none of it changes a name above).* Commits: D58 104ad0e; guard widening
be67d52 (red alone: 4 failed, 15 passed in `test_rename.py`, by my run); the move b4b12c9 (`server.py` 774 to 742,
`server_startup.py` 46; the helper's diff of the moved text against HEAD printed nothing; `test_rename.py` and
`test_store_location.py` 40 passed by my run); red 5a7b35b; green aaa92b4.
**Red.** The NEW `treko/test_ledger_shutdown_signals.py`, 321 lines, 18 cases. On arrival, by my run: 14 failed and 4 passed. The
4 passes are the SIGINT reference row and the three cases of the no-op-installer falsifier, which pass vacuously because HEAD
has no installer to disable. The red helper's reference build passed 18 of 18 (Python 3.9.6 three times, the pinned 3.11.15
once); it reports six wrong versions of the reference, each failing at least one test: installer on SIGTERM only (5), no
`SIG_DFL` check (2), ignore step defined but never called (6), ignore step for SIGTERM only (3), installer also resets SIGINT
(1), exit status 1 after a tidy stop (10). I did not re-run any of that. Two thin spots it names: the SIGINT-reset variant is
caught only by `test_g` (a reset to the identical default is invisible to any server-level row), and the SIGTERM-only ignore
step is caught only because `test_h` varies the second signal over all three.
**Green.** `server.py` 762 of 780 (the planner's 17-19 lines became 20: the `import signal` line, two docstrings and the three
lines in `main()`); the diff is exactly D58's names and order (read in full). Whole `treko` directory on the pinned
interpreter (Python 3.11.15, pytest 9.1.1, `TREKO_CHROME_DENY_BIRD=1`), by my run, 8 min 47 s: **1172 passed, 37 failed, 14
errors**; counted per file from the output, the 37 failures are test_sidebar 8, test_theme 12, test_drawer 6 and
test_drawer_sections 11, and the 14 errors are test_nontext_contrast, the five Chrome-pin files of D44 and nothing else. That is
the D57 baseline's failures unchanged and 18 more passes, the 18 new cases. The comment edits (b) are in the green commit.
**Found, not fixed, and not task 24's:** `test_ledger_lifetime.py::test_b1_the_runner_records_the_end_of_every_job_and_the_server_is_not_idle_just_after_it`
(task 22's B1 test) fails at random in this environment, and did in the green helper's neighbour run (2 of 142). Its last line asks
`is_idle(..., ended + IDLE_SECS, IDLE_SECS) is True`, which computes `(ended + 60.0) - ended`; for `ended = 5.194314333` that is
`59.99999999999999`, below 60.0. By a random-value measurement the rounding bites when `ended` (a `time.monotonic()` value)
is between about 4 and 1000: about 20% of values from 4 to 64, 12% from 64 to 128, 6% from 128 to 256, 2% from 256 to 1000, none
from 0 to 4 or at 100000 and above. A fresh `python3` here reports `time.monotonic()` about 0.005, so the clock is near zero
and a test that runs a few seconds in lands in the range. **Not caused by task 24:** a clean copy of 5a7b35b (no
`install_stop_handlers` in it; unpacked by `git archive`) failed 3 of 10 runs when the same python process slept 5, 6, 7, 9, 11,
13, 17, 19, 23 or 29 s before running `-k test_b1` (the 5 s, 6 s and 17 s runs failed, five failing cases in all; I read two of
the failure messages, and both are that `is_idle(..., ended + 60.0, 60.0)` returned False for `ended` 5.185 and 17.178), and passed
12 of 12 runs and 3 of 3 whole-file runs when the test ran in the first seconds. Why the whole-suite runs of D55 to D57 passed is
not known to me: the clock there may have been large or I may have been lucky. The fix is in the test (compare with a small
margin, or build `now` from a value that adds exactly), not in `is_idle`; it is a separate change, not made here. **Question for
the user, asked in the reply that follows this commit:** fold it into task 25 (B1 and D11 sit on the same idle-clock tests), or
make it its own small change first.
**Decided by the red helper and NOT asked, on the card for him to overrule:** (1) the new file imports `seed`,
`wait_for_lines`, `assert_interrupted_at`, `EXIT_BOUND_SECS` and the fake scan and analyzer from `test_ledger_shutdown_server.py`
and `group_is_gone` from `test_ledger_shutdown.py`; (2) it has its own `lab` fixture because task 23's sets only SIGINT, and
its teardown is SIGKILL rather than `Server.stop()`, so a server that ignores SIGTERM costs no 10 s; (3) every launch sets
SIGINT to `default_int_handler` and SIGTERM and SIGHUP to `SIG_DFL`, and the inherited-ignore rows override one with `SIG_IGN`;
(4) bounds: `SLACK_SECS` 5 beyond `EXIT_BOUND_SECS`, `SURVIVE_SECS` 1.0 to wrongly die, the hold 1.0 s, the second signal 0.3 s
after the marker, "at least 0.9 s" measured from the first signal; (5) row 5 uses SIGTERM first and varies the second signal
over all three; (6) row 4's child resets SIGINT to `default_int_handler` itself and sleeps 0.3 s after the self-signal;
(7) child rows run with `PYTHONDONTWRITEBYTECODE=1`; (8) the falsifiers are separate committed tests, and `test_d` waits only
`EXIT_BOUND_SECS` + 1 so it fails fast on a wrong server; (9) row 2's SIGINT case asserts the full tidy stop; (10) falsifier
copy B uses a local `import signal as _signal`, and the copies rely on `time` already being imported in `server.py`.
**Decided by the green helper and NOT asked:** `import signal` sits between `import secrets` and `import subprocess`; the
`test_ledger_lifetime.py` paragraph now ends "(...task 23...) and a failing startup write exiting 2 (task 26)", and the sentence
after it ("never with `Server.stop()`'s SIGTERM, which would take the shutdown path and hide the recovery") was left as it was;
no thread guard on `signal.signal`, per D58.
**Not testable, beyond D58's list:** that `install_stop_handlers()` is the `try`'s first statement; that the registry closes
before the ignore step; whether the real ignore step runs before or after `shut_down` (row 5 shows only that it is called and in
force during the held window).

**D59 — Task 25 adds no public name; B1 grows inside `test_ledger_lifetime.py` on a made-up clock, D11 goes in a NEW
`treko/test_ledger_detail.py`, and the proof line changes.** (user, 2026-11-30, asked before task 25's red tests were written;
he approved both questions as proposed: "B1 stays, D11 gets a new file", and "fix the flaky test inside task 25's B1 rewrite".)
The plan came from a read-only Opus planner at max effort and is a claim. **I re-opened and they hold:** `last_job_end` is set
at `ledger_jobs.py:272` (`_settle`) and `:289` (`_stop`), each after `self._ledger.update(change)`; `test_ledger_lifetime.py` and
`test_ledger_jobs.py` are each 589 lines; a fresh `uv run --python 3.11.15 python` reads `time.monotonic()` 2760116.69 and the
plain `python3` (3.9.6) 0.0048. **Not re-opened, still the planner's:** every other file:line in the coverage map below, the
falsifier line numbers, the line estimates, and its reading that no source change is needed.
**Corrects the D58 addendum.** It said I did not know why the whole-suite runs passed. The answer is the interpreter: the pinned
3.11.15 counts from machine uptime, where `ended + 60.0` is exact, and the plain 3.9.6 counts from process start, where it is
not. So the pinned `SUITE` does not flake today (the planner reasons it could in roughly the first 15 minutes after a reboot),
plain `python3` does (19% of cases for `ended` 4 to 64, 11% for 64 to 128, 6% for 128 to 256, 2% for 256 to 1000, 0.07% for
1000 to 100000, 0 above, 20,000 samples per band, the planner's measurement), and task 31 runs everything on 3.9.6.
**Placement.** B1: the existing `test_b1_the_runner_records_the_end_of_every_job_and_the_server_is_not_idle_just_after_it`
(about `:323`) keeps its name, which the card cites, and grows to six rows: success, `launch_failed`, `scan_failed`,
`internal_error`, plus an interruption and the put-back (the two endings no runner row reaches today). It runs on an injected
clock: a fixture patches `ledger_jobs.time` with a stand-in whose only attribute is `monotonic()`, returning a fixed
`END = 10_000.0`, and each row asserts `is_idle(...)` is False at `END + 1` and `END + 59.5`, True at `END + 60`, and that
`runner.last_job_end == END`; the put-back row is checked with `paused=True`. That removes the flake, with no source change and
no new `clock=` parameter. The flake fix is part of task 25's red commit and the message names it. The interruption row closes
the registry from the report handler on the first stage line; the put-back row rebuilds the ledger with D57's writer, which
closes the registry during write 1, so the scan launch is refused. Neither imports from `test_ledger_shutdown.py`
(`test_ledger_shutdown.py:40` imports `Bounded` from this file). The file goes from 589 to about 640.
D11: a NEW `treko/test_ledger_detail.py` (about 220 to 280 lines; `test_ledger_jobs.py` would pass the 800-line cap with D11's
about 230, and tasks 26 and 27 name it too). The spec's Proof line names `test_ledger_jobs.py`; the proof here is
`SUITE treko/test_ledger_lifetime.py treko/test_ledger_detail.py`, then `SUITE treko`.
**D11's tests.** (1) A failed item keeps exactly its `detail`, three rows: `analysis_failed` exit 5 gives stage `worktrees`,
repo `alpha`, exit 5, `timedOut` false, `errno` null; a scan that prints to stderr and exits 1 gives `scan`, null, 1, false,
null; `FailingLaunch(fail_on=2)` gives `worktrees`, `alpha`, null, false, `ENOENT`. (2) An interrupted item keeps its detail
(an analyzer that prints stderr and exits 7 after the report handler closed the registry gives `branches`, `alpha`). (3) A
narrowed request: `detail.repo` equals the request's repo only as the found label. (4) The detail survives a restart: both
items written, then the server's startup sequence run in process (`Ledger(state=load_ledger(dir), store_dir=dir)` and
`recover_interrupted`, which must return `[]`), then a fresh save from an `enqueue`; both details unchanged in memory and on
disk. One shared check `assert_reason_on_disk`: the detail equals its expected dictionary; the raw file text holds none of the
fixture's stderr lines; no string outside `queue[].request` and `requests` holds a request value (chosen so they cannot occur in
ids, timestamps, error codes or stage words: the directory path, branch `zz-d11-branch`, worktree `zz-d11-worktree`); every
`detail.repo` is None or a found label. The fakes log what they print so each test first asserts it really was printed, and never
use the fake's default last line `failed`, which is also a state word in `ledger.json`.
**Falsifiers.** B1's is the spec's: a runner that records the end only on success (`RecordsOnlySuccess` wraps the real runner and
restores `last_job_end` when the item is still in the queue); the success row passes, the other five must fail with "idle at
once". §11 names none for D11, so the two-stub rule applies: one committed test where the check must reject a ledger that keeps
everything (a stderr line in `error`, a request value as `detail.repo`, a repo the scan did not find) and one where it must
reject a ledger that keeps nothing (a null detail, before and after a reload). Then, once after the red commit, four one-line
changes in a scratch copy made with `git archive` and run against the new files, results recorded on the card:
`ledger_failures.py:73` `repo=first["label"]` to `repo=failed["stderr"]`; `ledger_jobs.py:284` `repo=stop.repo` to a request
value; `ledger_jobs.py:375` `== RUNNING` to `!= WAITING`; and `:272` and `:289` recording the time only when `error is None`.
**Source change predicted: none** (the planner's reading: both end paths set `last_job_end`, every detail comes from `detail_of`,
every repo is a family label, `_scan_error`, `analysis_failure` and `internal_failure` drop stderr, and `load_ledger` returns the
file unchanged). If a test fails on arrival it is a finding, and the source fix has little room: `ledger_state.py` is 400 of 400,
`ledger_jobs.py` 392 of 400.
**What is already pinned, so the new rows are not duplicates (planner's map, unverified):** the idle predicate's rules and
boundary at `test_ledger_lifetime.py:240-299`; B1's success, failure and `internal_error` rows through the runner at `:324-343`;
the interrupted item's detail at `test_ledger_shutdown.py:203-217` and end to end at `test_ledger_shutdown_server.py:160-166`,
`:263` and `:284` (also across a restart). Not pinned today: an interruption's effect on `last_job_end` through the runner
(a runner that never records it still passes `:282`), the put-back's value, no stderr line and no stray request value in
`ledger.json`, the narrowed case, and a failed item's detail across a restart.
**Decided by the planner or me and NOT asked, on the card for him to overrule:** (1) the interruption and put-back rows use the
public hooks (the report handler, D57's writer), not `ClosesAtLaunch` (an import loop) or `shut_down` (threads and timing);
(2) the clock is made up by patching `ledger_jobs.time`, so a refactor to `from time import monotonic` would make the rows fail
loudly rather than silently; (3) the put-back row is checked with `paused=True`, otherwise it is never idle and only the
`== END` assertion catches the falsifier; (4) falsifiers are committed as tests, as D57 and D58 did, plus the four one-off runs;
(5) the restart in D11 runs in process; (6) D11 adds a `launch_failed` row (for `errno`) and leaves out the timeout rows, which
`test_ledger_failures.py:204` and `test_ledger_catchall.py:340` already pin; (7) the order: this entry, red, the four falsifier
runs, green only if something fails, then the `SUITE` runs, then the tick.
**Open, not task 25's:** for task 26, the planner found that both end paths set `last_job_end` after the save (`:270-272`,
`:287-289`, which I read), so a failing write skips it and the exception pauses the runner; §5.6 says write 3's failure is still
recorded in memory, so task 26 should set the time on that path too. A fixed clock cannot tell the end's time from the claim's
time, and neither can today's bracket. The message a user reads is built by the page (§9.2, task 33), so D11 here pins the
detail, and `test_ledger_routes.py:352-368` already checks the status payload carries it. The lifetime proof takes about 3
minutes, because of B2's two slow tests.

*D59 addendum (2026-12-01, recorded with the red commit 18b9732; none of it changes a name or a placement above).* **There is
no green commit: no source changed.** Both sets of checks passed on arrival, as the spec expects of checks over code that exists,
so each counts only through its falsifier. Sizes by `wc -l`: `test_ledger_lifetime.py` 696 (estimated about 640; under the 800
cap) and the new `test_ledger_detail.py` 297 (estimated 220 to 280; 17 over, because of the restart step below).
**By my run:** `test_ledger_lifetime.py -k test_b1` 37 passed on plain `python3`; `test_ledger_detail.py` 8 passed; the whole
`treko` directory on the pinned interpreter (Python 3.11.15, pytest 9.1.1, `TREKO_CHROME_DENY_BIRD=1`), 9 min 1 s: **1188
passed, 37 failed, 14 errors**, the same 51 Chrome-pin tests of D44 and nothing else (counted per file from the output:
test_sidebar 8, test_theme 12, test_drawer 6, test_drawer_sections 11 failed; test_nontext_contrast 14 errors). That is 16
more passes than after task 24 (1172): the 8 new D11 tests, two more B1 rows, and the 6 falsifier cases.
**Helpers' results, NOT re-run by me.** B1 (helper A): on the pinned interpreter `-k test_b1` passed 37 with no change to the
source; with `_settle` recording the end only when `error is None` and `_stop` never recording, the `launch_failed`,
`scan_failed`, `internal_error`, interruption and put-back rows failed (5 failed, 32 passed) and the success row passed; with
only `_stop` never recording, the interruption and put-back rows failed (2 failed, 35 passed); every failure was the "was not
recorded" assertion. The start-up-delay loop (the process sleeps 5 to 29 s, then runs `-k test_b1`) failed 4 of 10 on the old
file and 0 of 10 on the new one; the old file failed at delays 7, 9, 11 and 19, not at the 5, 6 and 17 I saw, so which delays
fail varies between runs and only the 0 of 10 is the claim. The whole file on plain `python3`: 62 passed in 166.9 s.
D11 (helper B), each one-line change in a scratch copy made from `git archive HEAD` of `treko` and `hooks/lib` (the second is
needed because `cards.py` imports `feature_tasks` from it), with the new test file copied in: `ledger_failures.py:73`
`repo=first["label"]` to `repo=failed["stderr"]` fails the `analysis_failed` row, the narrowed test and the restart test;
`ledger_jobs.py:284` `repo=stop.repo` to a request value fails the interrupted and restart tests; `:375` `== RUNNING` to
`!= WAITING` failed nothing on the first draft (**a hole**: the restart test had no `running` item, so `recover_interrupted`
never entered the changed code), so the helper extended the restart test to add a `running` item and assert
`recover_interrupted` returns exactly that id, and it then fails; and `write_ledger` dropping the `detail` key fails all 8,
including both stubs, because their good-ledger control relies on `write_ledger` keeping it.
**Decided by helper A and NOT asked, on the card for him to overrule:** the `ending_*` helpers return
`(runner, item, expect_end, paused)`; `ENDINGS`, `ENDING_IDS`, `run_row` and `assert_awake_after_the_end` are new; the falsifier
is parametrized over the six rows; `RecordsOnlySuccess(real, ledger)` forwards other attributes through `__getattr__`; `STAGES` is
imported from `test_ledger_runner`; the falsifier's `pytest.raises` uses `match="was not recorded"` so another AssertionError
cannot satisfy it; `END` is a new constant, not `NOW`; and the interruption row checks its stage only as a member of `STAGES`,
because the default fake analyzer finishes all four stage lines before the runner reads the close (D11's interrupted test pins
`branches`).
**Decided by helper B and NOT asked:** it reuses `FailingLaunch`, `SECRET`, `failed_detail`, `runner_with`, `seed_waiting` and
`write_program` from `test_ledger_failures` (no import loop) and builds the logging analyzer as `FAKE_ANALYZER.replace(...)`
with an assert that the replace changed it; the three failed rows are one parametrized test; the "keeps everything" stub has four
leaks (a stderr line in `error`, a request value in `error`, a request value as `detail.repo`, an unfound repo `gamma`), each
matched to its own clause by message; `assert_reason_on_disk` takes `(store_dir, expected_by_item, printed_texts,
request_dicts, found_labels)`; and "the narrowed case" is read as `detail.repo == request.repo == "alpha"` with `alpha` among the
labels the fake scan printed, `alpha` still being forbidden in every other string outside `request` and `requests`.
**What these checks cannot see:** that `last_job_end` is set after the save, so a failing write skips it (task 26's, above); a
request value that is also a found label, or sits inside `detail.repo` when it happens to be one; a request value shorter than
the strings it sits in (the values were chosen to avoid this, the check does not prove it); the timeout rows (left out as
decided); the real clock in the server watchdog, which these tests never exercise; a fixed clock cannot tell the end's time from
the claim's time; the `launch_failed` D11 row has no program stderr, so there it proves only that `SECRET` is absent; the
restart runs in process and takes no store lock; and the falsifier runs used `HEAD`'s source, not the working tree.

**D60 — Task 26 moves two sections into NEW `ledger_rows.py` and `ledger_lifetime.py` first, adds `open_ledger` and a resume
hook, and its tests go in a NEW `treko/test_ledger_write_failures.py`.** (user, 2026-12-02, asked before task 26's red tests
were written. He approved all four questions as proposed: "Yes, move both", "Any later good save" un-pauses, "Accept all" of the
spec readings below, and "Fix comments, skip extra test".)
The plan came from a read-only Opus planner at xhigh effort and is a claim. **I re-opened these and they hold:**
`Ledger.update` saves before it replaces the state (`ledger_state.py:292-299`), so a failed save leaves memory unchanged; the claim
at `ledger_jobs.py:178` sits outside the job's `try` (`:183`); `_settle` and `_stop` set `last_job_end` after the save
(`:270-272`, `:287-289`); `main()` calls `recover_interrupted` at `server.py:714`, outside the `try` at `:705-710` that turns
`LedgerStartupError` into exit 2; `test_ledger_edits.py:229-235` forbids a wake after `remove`; sizes by `wc -l` at a03d2c8:
`ledger_state.py` 400, `ledger_jobs.py` 392, `server.py` 762, `test_ledger_jobs.py` 589, `ledger_failures.py` 74. **Not re-opened,
still the planner's:** every other file:line, the line estimates and its finding that no old test breaks.
**Moves (each its own commit, no behaviour change, before the red tests).** M1: §8.3's rows section of `ledger_state.py` goes to
NEW `treko/ledger_rows.py`; `ledger_state` re-exports `run_rows`. M2: the lifetime section of `ledger_jobs.py` (`shut_down`,
`recover_interrupted`, `is_idle`, `SHUTDOWN_WAIT_SECS`) goes to NEW `treko/ledger_lifetime.py`; `ledger_jobs` re-exports every name
the tests read.
**Names.** Changed: `Ledger.update(change, on_failure=None)` (on a failed save, memory takes `on_failure(new state, error)` and the
error is still raised; the default keeps today's all-or-nothing); `JobRunner.run_next()` returns `None` while paused; `paused()` can
go back to `False`. New: `Ledger.on_saved` (attribute, default `None`, called inside the lock after every kept change), wired in
`JobRunner.__init__` to a private `_resume`; private `_ended(change=None)`, the one place every job end goes through;
`ledger_failures.LEDGER_WRITE_FAILED`, `START_STAGE` and `start_not_recorded(error)`; `ledger_lifetime.open_ledger(store_dir,
write_ledger=None)`, which locks, loads, runs write 4 and turns a failed save into `LedgerStartupError` naming the file and the
errno, so `main()`'s existing handler exits 2.
**Spec readings (accepted as a set; each is his to overrule).** Write 1's failure is a job end: it sets `last_job_end` and writes
the §3.6 job line; `detail.errno` is `null` when the message is `UNEXPECTED`; writes 5 and 6 also record their state in memory;
only write 1 pauses; a D54 loop pause also ends on the next successful save; any successful save un-pauses, so a `remove` or
`delete` while paused starts the waiting items, while `handle_op` keeps waking after `retry` only (D51).
**D59's open item.** `last_job_end` is set in `_ended` after the save attempt, whether or not it worked.
**Placement and proof.** Red: about 12 tests in NEW `treko/test_ledger_write_failures.py`, each failing one numbered save through
the injected writer of D57. Proof becomes `SUITE treko/test_ledger_write_failures.py`; `SUITE treko`. `ledger_failures.py` and the
two new modules are outside the spec's Files line. The green commit fixes the stale comments at `test_ledger_catchall.py:7-8`,
`:17` and `test_ledger_lifetime.py:18`. The optional end-to-end test of write 5 is not written: an in-process test covers it.

*D60 addendum (2026-12-02, recorded with the green code; none of it changes a name or a placement above).* Commits: D60
754e705; move M1 8b9a771 (`ledger_state.py` 400 to 330, `ledger_rows.py` 77); move M2 723a824 (`ledger_jobs.py` 392 to 353,
`ledger_lifetime.py` 48); red 2fb40f9; green b7e1dc3. I checked both moves line by line: every removed line reappears verbatim
except each section's divider comment and the rewritten module docstrings; the only other new lines are imports. Whole suite after both moves: 1183 passed. After green: 1198 passed
(1183 plus the 15 new cases); the 15 failed before green, rerun by me. Sizes after green: `ledger_jobs.py` 387, `ledger_state.py` 344,
`ledger_lifetime.py` 69, `ledger_failures.py` 85, `server.py` 761.
**New red, not ours, parked by the user (2026-12-02).** This Mac's git is now 2.54.0, and `treko/test_ledger_scan.py` pins 2.50.1
(`PINNED_GIT`, line 28) and the settings list measured on it, so 5 of its tests fail. The user chose to park it like D44 and fix it
later as its own job.
**Calls the green helper made that D60 did not spell out, for the user to overrule:** `on_saved` also fires for a change kept on
a ledger with no `store_dir`, where no file is written (harmless: such a ledger never fails a save, so it is never paused); a failed
claim save where a `remove` had already taken the item claims nothing and does not pause; `open_ledger` also releases the lock
when the load itself fails; `server.py` dropped its now-unused imports of `Ledger`, `acquire_store_lock` and `load_ledger`.
**Not checked by me:** the red helper's claim that its tests pass against a throwaway prototype and that three mutations of it
turn the right rows red; the green code passing them is the evidence I have that they can pass. One process note: the first M2 helper
hung for about three hours with no edit and no process; I stopped it and a second helper did the move in four minutes.

**D61 — Task 27's tests go in a NEW `treko/test_ledger_queue.py`; no source change is planned, no guard is added to `_claim`,
"oldest" stays by `queuedAt`.** (user, 2026-12-03, asked before task 27's tests were written; he approved all four questions as
proposed: "Yes, new file", "No guard, test it", "Keep timestamp", "Accept both".)
The plan came from a read-only Opus planner at max effort and is a claim. **I re-opened these and they hold:** `_claim` picks
`min(waiting, key=queuedAt)` inside the change and checks nothing about a `running` item (`ledger_jobs.py:258-270`); `main()`
starts one runner thread (`server.py:717`); §5.2 says "'Oldest' means queue order, which is enqueue order" (spec:1230-1231);
`enqueue` stamps `queuedAt` to the second (`ledger_state.py:270`, `store.TIMESTAMP_FORMAT`); `test_ledger_runner.py:364`
pins `queuedAt` over list order; the plain-`retry`-with-a-live-twin row is already tested at `test_ledger_edits.py:146`,
`:264-265` and `:356`; `test_ledger_accept.py:234` races identical submits through `enqueue` for 40 rounds. **Not re-opened,
still the planner's:** its coverage table of the other §5.2 edges, its line estimates, and its prediction that every proposed test
passes on arrival (the locking holds), so red may be empty apart from a falsifier that proves the race checks can fail.
**Answers.** (1) File: NEW `treko/test_ledger_queue.py` (~305 lines), not the spec's `treko/test_ledger_jobs.py` (589 of 800, room
for ~210); Proof becomes `SUITE treko/test_ledger_queue.py`, then `SUITE treko`. (2) No "nothing running" check in `_claim`: one
thread is the guarantee, and a check would let a leftover `running` row stop the queue for good; a D1 test proves one job at a
time with the real runner thread instead. (3) "Oldest" stays `queuedAt`: it equals enqueue order unless the wall clock steps
backwards between two submits (equal stamps fall back to list order, since `min` returns the first); switching would mean editing
`test_ledger_runner.py:364`, which task 27 does not allow. (4) D9's plain `retry` cites the three existing tests above instead of
adding a fourth; the race tests drive `ledger_routes.handle_op` and hold both sides at an inner barrier wrapped around
`ledger_routes.enqueue`, `retry_item` and `remove_item`, so every one of the 50 rounds is a real collision.
**Planned tests (planner's names, the helper may adjust):** D1 start-or-queue with the real runner thread; D1 first in, first out
with a retried item running next; D2 one item walked through every §5.2 change from states reached by real jobs, including the
put-back as D6 drives it; D9 identical `analyze` pair, `remove` against the runner's start, `retry` against `analyze`, 50 rounds
each, never asserting which side wins; a falsifier that patches in a check-outside-the-lock and must make the round checks fail.
**D61 addendum (2026-12-03, after the tests).** Commit 1b4d690: `treko/test_ledger_queue.py`, 448 lines (the planner estimated
~305), 10 cases. **All 10 passed on arrival**, so task 27 found no bug: no source change and no green commit. **Rerun by me:** the
file green in three runs (about 0.7 s each); the whole `treko` directory 1208 passed (1198 plus these 10) in 8m25s, the only red the
51 Chrome-pin tests of D44 and the 5 git-pin tests of `test_ledger_scan.py`; and each of the three falsifier cases, run outside
pytest so the message shows, fails on the race check itself, not on a shape error: "2 live items for one run" for identical analyzes
and for retry against analyze, and an item both started by `run_next` and removed with 200 for remove against start.
**Calls the helper made that D61 did not spell out, for the user to overrule:** the inner barrier also wraps `JobRunner._claim`,
the runner's side of the remove race (without it the remove side waits on a barrier nobody else reaches); the D9 rounds use
registry stand-ins (`InstantScan`, `HeldThenRefused`) instead of real scan processes, so `run_scan` runs unchanged against a fake
child; the falsifier is parametrized over all three races instead of one; and one extra D2 test removes a `failed` and an
`interrupted` item, the two §5.2 edges the planned walk did not reach. **Not checked by me:** the helper's mutation runs of the real
source (each lock check moved outside the lock, and a retry that restamps `queuedAt`) and its 200-round tally; the in-file
falsifiers are the evidence I re-ran.

**D62 — Task 28 filters the bytes `GET /tracker-data.js` already read, treats an old run's folder exactly like a typed one,
edits one old test row first, and deletes `OP_STUB_REFUSAL`.** (user, 2026-12-03, asked before task 28's tests were written; he
approved all four questions as proposed: "Use bytes already read", "Same as a typed folder", "Yes, one-line fix", "Delete it".)
The plan came from a read-only Opus planner at max effort and is a claim (a first planner on the same brief hung for about three
hours without reporting and was stopped; a second, time-boxed one reported in six minutes). **I re-opened these and they hold:**
`_serve_static` reads the file (`server.py:451-460`) after the containment check (`:440-449`) and serves the bytes unchanged
(`:465-468`), so nothing consults the hide list; `_settle` on success only drops the item and never touches `hidden`
(`ledger_jobs.py:302-312`); `_reanalyze` answers `OP_STUB_REFUSAL` when no request is recorded (`ledger_routes.py:269-272`) and
runs the folder check before `_submit` for a recorded one (`:273-275`); a typed folder is `realpath(expanduser(...))`
(`ledger_routes.py:189-190`); `store.read_store` returns an empty store for a missing file and catches only `OSError`
(`store.py:105-116`); `store.loads`/`store.dumps` exist (`store.py:83`, `:72`); `STORE_UNREADABLE` exists (`ledger_routes.py:21`;
spec table at spec:797); the `("reanalyze", REAN, None)` row is in `PASSING` (`test_ledger_post.py:298`), and its test asserts
only "not a step 1-7 refusal" (`:303-315`). **Not re-opened, still the planner's:** that the row's sample run has dir
`~/dev/.claude` under a fake HOME and would answer `422 no_such_directory`, the line estimates (`server.py` about 765 of 780,
`ledger_routes.py` about 346, `ledger_jobs.py` 389, `test_ledger_state.py` about 590), and which tests fail today.
**Answers.** (1) §3.7 departs from the spec's `store.read_store`: the hidden runs are filtered out of the bytes already read, with
`store.loads` and `store.dumps`, so the one read is the one the containment check approved; an empty hide list serves those bytes
unchanged; a parse or UTF-8 failure answers `500 asset_unreadable`. (2) OQ-7's folder is handled exactly like a typed folder:
`realpath(expanduser(dir))`, the same "folder exists" check G7 applies to a recorded request, and a run with no `dir` (allowed by
§8.3) or a folder that is gone answers `422 no_such_directory`; the queued request carries all four keys (`directory` plus empty
`repo`, `branch`, `worktree`), as every request in the code does; a store that does not parse answers `500 store_unreadable`.
(3) Drill step 4: `test_ledger_post.py`'s reanalyze row gets one line creating the sample run's folder under the fake HOME, and
its stale NOTE is fixed, in its own commit BEFORE the red tests. (4) `OP_STUB_REFUSAL`, its comment and the stub sentence in the
`handle_op` docstring (`ledger_routes.py:305`) are deleted.
**Names (planner's, the helper may adjust private ones).** New public: `ledger_routes.visible_tracker_data(body, hidden)`,
returning the bytes to serve, or `None` when they do not parse. Private: `ledger_routes._pre_ledger_request(store_dir, run)`.
Changed: `_reanalyze` reads `config["store_dir"]` only on the no-recorded-request path (two existing test configs have no
`store_dir`); `_settle` takes the item's `run` off `hidden`, every copy, on success only (§5.4 step 6). Red tests go in the spec's
`treko/test_ledger_state.py`; no move is needed.
**D62 addendum (2026-12-03, after green).** Commits: old-test edit ecfb7b9 (the reanalyze row of `test_ledger_post.py` makes
`~/dev/.claude` under its fake HOME, the dir of the sample store's first run, `guard-memsearch`, which I read from
`tracker-data.sample.js`; that file's 267 cases passed before green), red 5cce0bd (18 new cases in 14 functions; 14 failed for the
intended reasons and 4 guards passed, rerun by me), green be7dd6a. **Rerun by me:** the whole `treko` directory 1226 passed (1208
plus the 18) in 8m22s, the only red the 51 Chrome-pin tests of D44 and the 5 git-pin tests of `test_ledger_scan.py`. Sizes:
`server.py` 766 of 780, `ledger_routes.py` 351, `ledger_jobs.py` 389. I fixed one thing in the green helper's diff myself: it had
joined two lines of the `handle_op` docstring.
**Calls the green helper made that D62 did not spell out, for the user to overrule:** `_reanalyze` now takes `config` and reads
`registry`, `scan_secs` and `scan_program` from it; a run id not found in the store answers `422 no_such_directory`, like a run
with no `dir` (the route's own `no_such_run` check normally refuses it first); the store is read with `store.read_store`, as the
other three reads in `ledger_routes.py` already do. **Left open, not tested:** `store.loads` checks only that `runs` is a list, so a
non-object entry in it would raise `AttributeError` in `visible_tracker_data` and in `_pre_ledger_request` instead of answering
cleanly; and `treko/test_ledger_accept.py:9`'s docstring still names the deleted `OP_STUB_REFUSAL` (a test file, so not edited
in the green step).

**D63 — Task 29 queues the launch repo through a new `ledger_routes.queue_first_launch`, skips it quietly when it is already
waiting or running, and prints one line only on a refusal.** (user, 2026-12-06, asked before task 29's tests were written; he
approved all three questions as proposed: "ledger_routes.py", "Skip it quietly", "Note on failure only".) The plan came from a
read-only Opus planner at xhigh effort, time-boxed, and is a claim. **I re-opened these and they hold:** `if args.open_browser:`
is `server.py:728`, after `runner.start()`/`wake()` (`:722-723`); the empty-store check is `:734` and `run_reanalyze(...)` `:735`;
`webbrowser.open(config["origin"])` is `:740`; `ledger_routes.py` imports from `ledger_state` at `:16`, and `_field_refusal`
(`:137`) and `handle_op` (`:323`) are in that file; `LIVE_STATES = ("waiting", "running")` is `ledger_state.py:33` and `run_id`
`:51`. **Not re-opened, still the planner's:** the line estimates (`ledger_routes.py` about 366 of 400, `server.py` about 765-767
of 780, `test_autolaunch.py` about 540 of 800), the cited lines in `ledger_merge.py`, `ledger_scan.py` and
`test_ledger_lifetime.py`, and that no old test outside §12's three names breaks.
**Answers.** (1) The submit lives in `treko/ledger_routes.py`, outside task 29's Files line (user-approved): it reuses that file's
`_field_refusal` and `handle_op("analyze", ...)`, so the scan, `enqueue`, decision D12's id and `runner.wake()` are the page's own.
(2) Before any scan, the launch repo is skipped, with no output, when any queue item in `LIVE_STATES` carries
`run_id(<realpath of the launch repo>, "", "", "")`; an `interrupted` or `failed` item does not block (spec: only waiting or running).
(3) A refusal prints `server: first launch not queued: <error code>` to stderr and the server keeps serving; a successful submit
prints nothing; the banner is unchanged.
**Names (planner's, the helper may adjust private ones).** New public: `ledger_routes.queue_first_launch(directory, config)`,
returning `None` when queued, skipped, or cut short by shutdown, else the refusal's error code. `server.py` replaces
`run_reanalyze(...)` at `:735` with a call to it and opens `config["origin"] + "/ledger"`; `run_reanalyze` then has one caller,
`_run_local`. **My calls, not asked, for the user to overrule:** D8's tests go in `treko/test_autolaunch.py` as the spec says;
its `FAKE_BROWSER` fixture also copies `$TREKO_STORE_DIR/ledger.json` to a side file so a test can see the queue at the moment the
browser opens, and its `launch()` helper gains a `repo=None` keyword. Neither changes an existing test's assertion, so neither is a
§12 edit.
**D63 addendum (2026-12-06, after green).** Commits: red cc718ec (five cases failed for the intended reasons and the nine untouched
tests passed, rerun by me), green bdf8258. A first green helper hung for about an hour on a file edit made through a shell command,
before any file changed; it was stopped and a second one, told to edit only with the editor tool, finished in about 95 seconds.
**Rerun by me:** the whole `treko` directory, 1230 passed (1226 plus the 4 new cases) in 8m27s; the only red is the 51 Chrome-pin
tests of D44 and the 5 git-pin tests of `test_ledger_scan.py`. Sizes: `server.py` 765 of 780, `ledger_routes.py` 368 of 400,
`test_autolaunch.py` 568 of 800. Checked by me in the diff: `_field_refusal` answers `(status, error, reason)` (`ledger_routes.py:137-153`),
so `queue_first_launch` returns the error code; the queue is read with `config["ledger"].snapshot()["queue"]`; `run_reanalyze`'s
one remaining caller is `_run_local` (`server.py:540`).
**Calls the helpers made that D63 did not spell out, for the user to overrule:** a closed registry (the server stopping) answers
`internal_error`, so a launch that races shutdown prints `server: first launch not queued: internal_error`; the red helper asserts
"no run has the folder's name as its id" rather than "no run is named after the folder", because D12 names a plain-directory run
after its folder. **Not tested:** an `interrupted` or `failed` item for the launch repo does not block the first launch (by
design, D63 answer 2).

## Decisions carried to the relations card (user, 2026-11-02)

Recorded here so the relations card inherits them. **Not in this card's scope.**

- **No Rally.** "There is no rally stories. Only repo cards." A "story" is a repo card.
- **Spec and ADR links.** A card links to its split `.spec.md`, if any, and (my call) to each ADR it
  names by number ("ADR 0055" → `docs/decisions/0055-*.md`).
- **Parents, children, siblings mean both levels.** (user: "both")
  - Inside a card, from task numbering: 9 is the parent of 9a/9b/9c, and those three are siblings. No
    change to how cards are written.
  - Between cards, from a new optional frontmatter line `parent: <card-name>`. Children and siblings
    are derived. Cards without it show no family. The obvious existing pairs get backfilled, and the
    card template gains the optional line. (played back in full; he answered "Nope" to "anything
    wrong or missing?")
- **Blockers are task-level.** (user: "a test needs to be done or a fix has to be done before a test")
  A task line carries `blocked-by: <card>`, `<card>#<task>` or `<repo>:<card>#<task>`. Treko shows it
  **Blocked**, naming what it waits on, until that target is ticked or its card merged, then clears
  it by itself. `## Depends on` stays the card-level input to merge order. Neither is ever read from
  prose. (played back in full; he answered "Looks good")
- **Cross-repo dependencies.** (my guess, played back, not contradicted) `## Depends on` may name a
  card in another repo.

## Open for the builder check

- D2-up: confirm "up to 5 parents" means find the enclosing repo, not also scan the parents' other
  children.
- D3: confirm what the Repo box does.
- How one run covers several repos: run the analyzer per repo and merge, or teach it a directory. The
  emitted schema is "not ours to change" (`analyze.py` docstring), so either way the result has to
  fit the existing `run` object.
- What the Ledger shows when opened as `file://` (no server, so it cannot queue).
- The exact stage list for D6, read off the analyzer.

## Builder check results (2026-11-02)

A fresh Opus reader with no access to the brainstorm read this card and the code and returned seven
ranked questions. The planning session re-opened the citations below before writing them here. The
user answered four (D10, D11, D12, and D3's confirmation). **Still his: D8**, the Artifacts path box
(the builder found that its source, `treko-store-location.md:104-107`, keeps it display-only or
absent until its own design exists). Settled as (my call), not yet played back to him:

- **Several repos in one run.** Run `analyze.py` once per repo, unchanged, and merge in a new module
  that renumbers ids so they cannot collide: node ids (`analyze.py:333-338`), question ids
  (`:306-310`) and constraint ids (`:697-705`) all restart for each analysis. Leaving `analyze.py`
  untouched also keeps card 5's line citations valid.
- **`file://`.** The Ledger says there is no server and shows the launch command. It never lists the
  bundled sample as runs on disk. The board already treats `file://` as a supported copy-only mode
  (`Treko.dc.html:543-545`).
- **D6 stages.** The analyzer's real steps (`analyze()` at `analyze.py:463`), plus the Ledger's own
  directory scan, the per-repo loop and the store write. The analyzer prints nothing until it
  finishes and the server captures its output whole (`server.py:322-327`), so it has to learn to
  report each stage as it completes.
- **D2-up.** Finding the repo a directory sits inside is `git rev-parse --show-toplevel`, which the
  server already uses (`server.py:212-235`). The card's reading stands unless he says otherwise.
- **The board's Re-analyze button** re-queues the run on screen with its original request, instead
  of re-surveying the repo Treko was launched from (`server.py:601-603`).
- **After a server restart**, waiting items start on their own, since D4 removed the per-item
  Analyze click. An item that was interrupted mid-run waits for a Retry.

**Played back 2026-11-02:** the user accepted all six as written ("All six are fine"), and answered
D8 (read-only, above). ⚠️ **Correction, found after his answer (my call, to be told to him):** the
first bullet says `analyze.py` stays unchanged, but the D6 bullet needs the analyzer to report each
stage as it finishes, which it cannot do unchanged. Resolution: `analyze.py` gains one small optional
progress report and nothing else. Its emitted `run` object and its behaviour without that option stay
exactly as today. Card 5 cites `analyze.py` by line number and is still in planning, so those
citations must be re-checked when card 5 resumes.
**Update 2026-11-03 (after compliance round 1):** "nothing else" no longer holds. `analyze.py` also
gains `--card PATH` (OQ-1), and its card layer moves to a new `cards.py` to keep the file under 800
lines (a pure move). Both are covered by the byte-for-byte test. The spec also adds a fourth D10
default: status polls write no audit line. Details are in the spec, §1.1 and §2.

## Spec

Split into [`treko-ledger.spec.md`](treko-ledger.spec.md): design, wire contract, scenarios, acceptance criteria and open questions.

## Tasks

One line per task. The detail of each (files, the criteria it owns, the existing-test edits it
carries, its proof and what it waits for) is in the spec's closing section, "Tasks, in detail
(2026-11-05)". The text before each em dash is the task's identity and must match the spec's list
(`hooks/lib/feature_tasks.py`). In both lists a bare "D1"–"D15" or "F1"–"F3" is a criterion of
spec §11; a card decision is written "decision D10", and a round-2 fix "fix F4".

- [x] 1 — Write the decision record (ADR) that lets the page send the server a directory (decision D10's gate) (done, 055f367)
- [x] 1a — Write the test that checks the ADR's config-key table covers git's documented list (C12, red) (done, a331275)
- [x] 1b — Read every candidate config key once and sort it (done, 11ce571)
- [x] 1c — Measure each remaining key in a scratch repository; stop and ask on any that fires (C12 green) (done, b96ffa0)
- [x] 1d — Have the ADR judged: one round, its fixes, then his list (decisions D32, D34) (done, his answers D38 and D39)
- [x] 2 — Prove the analyzer unchanged with a byte-for-byte comparison, before anything moves (E2) (done, 9fcc4c4)
- [x] 3 — Move the analyzer's card-reading code into `cards.py`, changing nothing (split 1) (done, 4df4a97)
- [x] 4 — Move the server's keystroke-sending code into `channel.py`, changing nothing (split 2) (done, ec50497)
- [x] 5 — Move the board's button logic into `board-commands.js`, changing nothing (split 3; Z3) (done, b36c4fd)
- [x] 6 — Teach the analyzer to report each finished stage and to read a given list of cards (E1, E5) (done, cff838d)
- [x] 7 — Make the analyzer say "changes unknown" and "folder missing" instead of a false "clean" (E6, E8) (done, red 3e1b0db, green dd6607e)
- [x] 8 — Make the analyzer say "diff unknown", and ask why only where the value shows (E7) (done, red cc87e18, green 12fafb9)
- [x] 9 — Give each run a stable id, a name and a list row computed from its own data (G1, G4) (done, red 780f7ad and e9e3f3c, green 24f3a1b, Ledger tests a8241d3)
- [x] 10 — Combine several repositories' results into one run (F1, F2, F3) (done, red a1bdcab, green f657f5e)
- [x] 11 — Find every repository in and around a typed directory, each counted once (C1, C2, C3, C6) (done, red 5d78199, green e44336c; tests in treko/test_ledger_scan_more.py)
- [x] 12 — Narrow the scan by repo, branch or worktree, and pick each card's live copy (C4, C5) (done, red 4c773c1, green 5eca0a6; tests in treko/test_ledger_scan_narrow.py)
- [x] 13 — Start every scan and analyzer one safe way: protected, in its own group, time-limited, stoppable (C7) (done, red b4e4b82, green 2016075; names D43; tests in treko/test_ledger_jobs.py)
- [x] 14 — Serve the Ledger page and its status answer beside the unchanged board (A1, A7) (done, red 9136105, green 8c627a6; built after 15 and 19 per D44; names D46; tests in treko/test_ledger_routes.py; server.py is 780 of its 780-line cap, so tasks that add to it must move code out first; whole treko directory 653 passed and 51 stopped at the Chrome version check, pinned 156.0.8078.79 against installed 157.0.8103.78, so the browser tests did not run)
- [x] 15 — Keep the queue in a file that survives restarts, with one server per store folder (D5) (done, red e205adf, green d4e5ca3; built before 14 per D44; names D44; tests in treko/test_ledger_store.py)
- [x] 16 — Refuse every bad request to POST /ledger before it touches the disk or git (A3) (done, red d0660cc, green a67fe82; names D47; one existing check edited, D48, 8c4e2c0; tests in treko/test_ledger_post.py; server.py is 760 of its 780-line cap and ledger_routes.py 207 of 400; a request that clears step 7 reaches a stub answering 500 internal_error that task 17 replaces; whole treko directory run before D48's edit: 919 passed and 51 stopped at the Chrome version check)
- [x] 17 — Accept an analysis: scan at once, then queue it, or refuse it with a reason (A5, G7) (done, red 8dacc85, green f9eb67e; names D49, one old check edited, D50, 3f38b17; tests in treko/test_ledger_accept.py and treko/test_ledger_accept_server.py, plus the two section 12 edits in test_server.py and server_harness.py; server.py is 764 of its 780-line cap, ledger_routes.py 286 of 400, ledger_state.py 336 of 400; whole treko directory: 987 passed and 51 stopped at the Chrome version check; `remove`, `retry` and `delete`, and a `reanalyze` of a run with no recorded request, still answer the 500 internal_error stub until tasks 18 and 28; a closed registry answers 500 internal_error, my call, D49 addendum)
- [x] 18 — Remove a waiting item, retry a failed one, hide a run (G5) (done, red da5c7fa, green 6302a2f; names D51, one old check deleted, D52, 1268d03; tests in treko/test_ledger_edits.py, not the spec's two named files, which were full; ledger_state.py is 400 of its 400-line cap, ledger_routes.py 313 of 400, server.py unchanged; whole treko directory on the second and third full runs: 1030 passed and 51 stopped at the Chrome version check, the same 51 as D44; the first of the three full runs had one extra failure that was not identified, since only its last lines were kept, and it did not come back; `reanalyze` of a run with no recorded request still answers the 500 internal_error stub until task 28; the `not_retryable` and `already_queued` HTTP rows seed a waiting item, so task 22 must re-seed them)
- [x] 19 — Run queued analyses one at a time, with progress that moves only on real stages (E4, D7) (done, red 804d849, green b1d3fa9; built before 14 per D44; names D45; tests in treko/test_ledger_runner.py; ledger_jobs.py is 390 of its 400-line cap)
- [x] 20 — Give each way a job can fail its own code and reason (D12, D13) (done, red e57d9e2, green 41bc54b; names D53 and its two addenda; tests in treko/test_ledger_failures.py, not the spec's two named test files, which are full; ledger_jobs.py is 419 lines, over its 400 cap, and he chose to split it in its own step before task 21 (done, 7d2dead: ledger_jobs.py 273 lines, ledger_children.py 172); whole treko directory: 1046 pass, the only red the 51 Chrome-pin tests of D44)
- [x] 21 — Make sure no job can stay "running" for ever (D14, D15) (done, red ce12df0, green a17174b; names D54 and its addendum; tests in treko/test_ledger_catchall.py, not the spec's test_ledger_jobs.py, which is full; no sweep of the child registry, he chose to skip it; whole treko directory: 1059 pass, the only red the 51 Chrome-pin tests of D44)
- [x] 22 — After a restart, mark the interrupted job and start the waiting ones; polling alone never keeps the server awake (D3, D4, B2) (done, red d4b92f8, green 9fc4629; names D55 and its addendum; D56 a3b11ea and its test edit 069e0bb re-seeded four old HTTP rows the startup wake broke; tests in the new treko/test_ledger_lifetime.py, 54 cases, the 2 slow ones about 3 minutes; server.py 771 of 780; whole treko directory: 1113 pass, the only red the 51 Chrome-pin tests of D44)
- [x] 23 — Stop cleanly: no new work, every process killed, the job marked interrupted (D6) (done, red d713de4, green 9c66c36; names D57 and its addendum; tests in the new treko/test_ledger_shutdown.py (36 cases) and treko/test_ledger_shutdown_server.py (5), not the spec's test_ledger_jobs.py, which is full; ledger_jobs.py 392, server.py 774 of 780; the check before each family is unpinned by any test; whole treko directory: 1154 pass, the only red the 51 Chrome-pin tests of D44)
- [x] 24 — Shut down as tidily on a stop request or a closed terminal as on Ctrl-C (B3) (done, guard widening be67d52, move b4b12c9, red 5a7b35b, green aaa92b4; names D58 and its addendum; tests in the new treko/test_ledger_shutdown_signals.py (18 cases), not the spec's test_ledger_lifetime.py; `read_port` and `read_timeout` moved to the new server_startup.py (46 lines), server.py 762 of 780; whole treko directory: 1172 pass, the only red the 51 Chrome-pin tests of D44; found and not fixed: test_b1 in test_ledger_lifetime.py fails at random when the clock is small, see the D58 addendum)
- [x] 25 — Check that every way a job ends restarts the idle clock and keeps its reason (B1, D11) (done, tests 18b9732, no source change and so no green commit; names D59 and its addendum; B1 grown to six rows on a made-up clock in test_ledger_lifetime.py (696 lines), which also fixes the flaky test_b1; D11 in the new treko/test_ledger_detail.py (297 lines, 8 tests), not the spec's test_ledger_jobs.py; whole treko directory: 1188 pass, the only red the 51 Chrome-pin tests of D44; open for task 26: `last_job_end` is set after the save)
- [x] 26 — Decide, case by case, what happens when the queue file cannot be written (D10) (done; names D60 and its addendum; moves 8b9a771 (ledger_rows.py) and 723a824 (ledger_lifetime.py), red 2fb40f9 (NEW treko/test_ledger_write_failures.py, 427 lines, 15 cases), green b7e1dc3; whole treko directory: 1198 pass, the only red the 51 Chrome-pin tests of D44 and the 5 git-pin tests of test_ledger_scan.py, parked by the user 2026-12-02; D59's open item closed: `last_job_end` is set even when the save fails)
- [x] 27 — Check the queue's order, its state changes, and two tabs racing (D1, D2, D9) (done; names D61 and its addendum; tests 1b4d690 (NEW treko/test_ledger_queue.py, 448 lines, 10 cases), all passing on arrival, so no source change and no green commit; whole treko directory: 1208 pass, the only red the 51 Chrome-pin tests of D44 and the 5 git-pin tests of test_ledger_scan.py, parked by the user 2026-12-02)
- [x] 28 — Hidden runs leave both pages and come back on re-analysis; old-style runs re-analyze (G2, G3, G6) (done; names D62 and its addendum; old-test edit ecfb7b9 (test_ledger_post.py), red 5cce0bd (treko/test_ledger_state.py, 575 lines, 18 new cases), green be7dd6a; server.py 766 of 780; whole treko directory: 1226 pass, the only red the 51 Chrome-pin tests of D44 and the 5 git-pin tests of test_ledger_scan.py, parked by the user 2026-12-02)
- [x] 29 — First launch queues the launch repository, and launching opens the Ledger (D8) (done; names D63 and its addendum; red cc718ec (treko/test_autolaunch.py, 568 lines, 4 new cases and the §12 edit), green bdf8258; server.py 765 of 780, ledger_routes.py 368 of 400; whole treko directory: 1230 pass, the only red the 51 Chrome-pin tests of D44 and the 5 git-pin tests of test_ledger_scan.py, parked by the user 2026-12-02)
- [ ] 29a — With git older than 2.45, start no analysis and say so (A9; decision D33)
- [ ] 30 — Prove the protected environment cannot be bypassed (C8)
- [ ] 31 — Prove the token never leaks, and that everything runs on Python 3.9.6 (A6, Z1)
- [ ] 32 — Prove a scanned repository cannot make git run its programs or write into it (C9, C10, C11)
- [ ] 33 — Write the Ledger page's messages and progress logic as small testable pieces (H1, H9, H11, E3)
- [ ] 34 — Show the queue and the finished runs on the Ledger (H5, H8)
- [ ] 35 — Let the user type a directory and press Analyze, with pop-ups and the no-server notice (H2, H3)
- [ ] 36 — Link the board's Treko icons back to the Ledger, and size its graph to fit (H4, H7)
- [ ] 37 — Move the board's Re-analyze onto the Ledger queue, then re-pin the fence (H6, H10)
- [ ] 38 — Take Re-analyze off the command route (A4)
- [ ] 39 — Answer and log any request that crashes, and check every refusal both ways (A8, A2)
- [ ] 40 — Update the Treko skill to describe the Ledger as built (I)
- [ ] 41 — Turn the file-size budgets into a test (Z2)
- [ ] 42 — Run the whole suite once on the finished branch and record it
- [ ] 43 — Have the finished change judged before the pull request

## Verification

Appended during review.
