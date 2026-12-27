# 0059 — The session board wakes when something changes, keeps its data on this Mac, and lets GitHub ring an empty bell

- **Status:** Accepted (2026-12-25, when Mark confirmed the design and its build plan).
- **Context:** a new folder `session-board/`, a new hook `hooks/board-judge.sh`, and one workflow file in the watched repo.
  The full design, contracts, measurements and task list are in `docs/features/session-board.md`. This record keeps the
  reasoning that has to outlive that card.
- **Note on the number:** `0059` was checked free on 2026-12-23 with `git log --all --name-only --pretty=format: --
  'docs/decisions/0059*'`, which printed nothing. Check again at merge time.

## Context

Mark wants a private list of his Claude Code sessions on his phone that changes when a session changes, not on a timer, and
costs almost no tokens. Four things pull against each other:

- The documented way to read session state is a command that has to be asked. What changes at the right moment is a set of
  undocumented files.
- The Mac has no public address, so GitHub cannot call it. Anything that can be called from outside is either a third party
  or a door into the Mac.
- The repo that holds this tool is public. The names of the sessions, his address and the repo being watched are not.
- Ranking the cards takes a model. Knowing what state they are in does not.

## Decision

1. **Files ring, the documented command answers.** A change in Claude Code's session files only means "look again". What is
   shown comes from `claude agents --json`; the files give only two details, each with a fallback. One is the exact time of
   the last change, and without it the card says "at least". The other is the word `shell`: Claude has finished its turn, and
   only a background command still runs. `claude agents --json` still calls that session `busy`, so the card says "Idle, a
   command still runs" and counts as Idle; without the word it says "Working". If the files change shape, the rest of the
   list is still right each time he opens the page, and a page that stays open finds out at the next backup read (point 2).
2. **Events start the reads, and one slow clock backs them up.** A read follows a file, a judge, a ping, or a page being
   opened. The one exception, which Mark allowed on 2026-12-23, is a backup read of the session list and the pull requests
   every 5 minutes, only while a page is open. It finds what no bell announced, and until GitHub's bell exists it is how a
   page that stays open notices a merge. It reads the sessions' folders and their linked feature cards again too, which are
   on this Mac. The waits that remain (letting a burst settle, spacing out calls, reconnecting) each follow an event too.
3. **Rules decide what a card says; Claude only decides the order.** Stage and status come from one table in code, fed by the
   session, the pull request, and the phase and the boxes of the feature card. Which feature card that is, the session's
   folder says, or Mark by hand, and his pick wins. A card keeps the last feature card its folder named, until the folder
   names a different one: a session often moves its folder off a merged branch within minutes, and the card would otherwise
   lose its steps and its pull request and count as active again. Because such a link can outlive the work, a rename of the
   session asks about it, as it does about his picks, and one of his picks can be "No card": the card then shows the work on
   the folder's current branch. A pick ends only when the folder's branch belongs to a different feature card, or when he
   changes it; a changed line in another feature card ends none. A feature that is being planned usually has no branch yet,
   so it cannot end a pick either: the card keeps his pick and asks about it, as after a rename, until he keeps it or
   chooses again. The feature card's own branch finds the pull request, but an open one on the folder's current branch that
   is not a draft goes first, because merged work is sometimes followed by a second one. The model sees names, stages, titles
   and his focus note, has no tools (the built-in ones and the advisor are both switched off), and can only return the same
   cards in another order. A bad answer keeps the last order.
   Calls have a gap, a daily limit, and need an open page. The last two groups of point 4 are never sent.
4. **A dragged card is pinned to a place number.** Only he, or the end of its work, releases it. A drop carries the list he was
   looking at, and that list wins over whatever the board had meanwhile. An active card's session can work, go idle or need
   him, and nothing moves; a bell and a count at the top show who needs him. Below the active cards stand two groups, merged
   and Done, and a merged card moves between them as its session works or idles. But while its feature card has a step left
   it is never Done: it stays green, says "Merged, steps left" and can be pinned, because merged work often still has a
   dated step to do, and gray would hide it. The same holds while its feature card cannot be read; it then says "steps
   unknown". Work whose feature card is still at planning or implementation is in neither group: it stays active after the
   merge, with a tag that says so. When a card turns Done it loses its pin, turns gray and goes to the bottom. Then, as when
   a session ends, the others close up around the remaining pins, which keep their numbers.
5. **The page stays inside his private network.** The server listens on the loopback address and `tailscale serve` passes it on
   over plain HTTP, already encrypted by Tailscale. The login header proves whose device is asking; a token and an origin
   check prove that it is this page asking.
6. **GitHub rings an empty bell.** A one-step workflow sends a message with no content to a random topic on ntfy.sh. The Mac
   listens on an outgoing connection and then asks GitHub itself, and reads each session's branch and link again, because one
   turn can make a branch and open its pull request. A lost ping is made good at the next connection, at the next backup
   read, or the next time he opens the page.
7. **Private data lives outside the repo,** in `~/.local/state/session-board/`, and what may reach a browser is a fixed list of
   fields that a test guards.
8. **An old page must look old.** A lost connection shows within the limits of Contract 9, a failed read at once. On
   a page that just stays open, a session bell that dies silently, or a ping that never comes, goes unnoticed until the
   backup read, up to about 5 minutes later.
   So the times of the last reads, of the sessions and of GitHub, are always at the top, and the next opening puts the page
   right. And when the judge hook would not run, the page says that judges are not being tracked.

## Who decided what

- **Mark, 2026-12-23:** the board itself and what a card shows; updates on change, not on a timer; served by the Mac through
  Tailscale; what needs to get done first at the top; Claude ranks and his drag overrides; a pinned card that finishes moves
  down ("Move it down"); from a question put to him, a card is Done only when its pull request is merged or closed, its
  session is idle and its feature card has no unticked step, and with steps left, once that feature card's phase is
  `review`, it stays green and can be pinned; from another question ("Remember the last feature"), a card keeps the last
  feature card its folder named, until the folder names a different one; from a further one ("Remind me + No card"), a
  rename also asks about such a remembered link, and the menu gets "No card" for new work without a feature card; GitHub
  pushes; few tokens; nothing built before he approves.
- **Mark, 2026-12-23, taking Claude's pick on each question put to him:** the backup read; a merge count that covers every open
  pull request in the project and says how many have no card; ntfy.sh as the go-between, and about 50 cents a month for the
  pings; plain HTTP; no jumping the line for cards that need him; what a pin means; a draft shown only by a tag; the limits
  on ranking calls; and, for the first version, a plain-text question that looks Idle. The card gives the reasons.
- **Mark, 2026-12-24, taking Claude's pick on each question put to him:** an open pull request on the folder's current branch
  that is ready shows on the card, also when the feature card names another branch whose pull request is merged ("Yes, show
  it"); his pick, "No card" too, ends only when the folder's branch belongs to a different feature card, or when he changes
  it ("Only a new branch"); a merged or closed pull request while the feature card is still at planning or implementation
  leaves the card active, with a tag ("Keep it active"); a session in which Claude has finished but a background command still
  runs counts as Idle, and its card says so ("Idle, still running"); his pick, "No card" too, also stays when the session
  plans a different feature, but the card then says "Check link" ("Keep mine, remind me").
- **Claude:** everything else above, such as what ends that reminder and what brings it back.

## Alternatives considered

The card has the full tables. The ones that shaped the decision:

| Alternative | Why not |
|---|---|
| Ask `claude agents --json` every few seconds | A timer, which Mark ruled out; he allowed only the slow backup read |
| Read the session files as data | Undocumented; an update could make the board wrong instead of merely late. Only a time and one word come from them, and each has a fallback |
| Say "Working" whenever `claude agents --json` says `busy` | A forgotten background command would hold a finished session at "Working", and its merged work out of Done, for as long as it runs |
| Report state from hooks in every session | No documented hook says that a prompt was approved, so a card would look stuck; one process per event in every session |
| Send GitHub's webhook straight to ntfy.sh | Titles, texts and branches of a private repo would pass through a third party |
| Open a public address on the Mac for GitHub | A door from the internet, and the Mac's name in a public certificate log |
| Join GitHub's runner to the private network | Nothing leaves, but the watched repo would hold a key to his network. The runner-up if pings prove unreliable |
| Host the page in the cloud | His session names would live with a third party, for a page that is useless while the Mac is off |
| Let cards that need him jump to the top | A side session that has waited for hours would sit above urgent work |
| Call merged work Done as soon as its session is idle | A step that is still to do, often on a set date, would sit gray at the bottom, where he cannot pin it |
| Link a card only to the feature card its folder names at that moment | The folder often leaves a merged branch within minutes, and the card would then say "No card linked" and count as active, with a step left or not |
| Let a new feature card at planning end his pick | A small change in some other feature card at planning looks the same, and would undo a choice he made by hand |
| Let Claude write each card's status | Tokens on every change, and a model's word where a fact is available |
| Count only the pull requests that a card shows | It looks like a total and is not one: a pull request whose session has ended would be missing |

## Consequences

- **This repo gets its first server that never stops by itself.** Treko and the hook dashboard end with a session or after an
  idle spell. This one starts at login, so it needs an off switch that lasts through a reboot, and has one.
- **Every session on the machine gains one hook,** for the two judges only. It is async, prints nothing and always exits 0.
  It sees a judge only if the judge runs inside the session, so the pane list that keeps both there becomes something this
  board depends on. Task 7 commits it.
- **Done depends on ticked boxes.** A step that is done but not ticked keeps a merged card green, and so does a linked
  feature card that cannot be read: the card then says "steps unknown", because gray would be a guess. Merged work with no
  linked feature card, or with one that has no boxes, turns Done without that check.
- **A remembered link can outlive the work.** A folder that moves on to a branch that no feature card names keeps the old
  feature on its card, until Mark picks another or "No card", or the folder names one. A rename reminds him; other work that
  starts under the old name does not. Until then, if the old feature is finished, that card can be gray although its session
  has new work, unless that has an open pull request that is not a draft. Once the folder has left, only the feature card's
  own `branch:` finds the feature's pull request, and a second one shows only while the folder is on its branch. Work without
  a feature card then counts as active again, because nothing else finds its pull request.
- **A pick can outlive the work too.** While it holds, a feature that is being planned shows only as "Check link", and not
  even that where the folder cannot name it, as in the main checkout.
- **One undocumented word tells Idle from Working when a command still runs.** It was measured in two live cases. A forgotten
  command and a long test look the same, and both count as Idle. If Claude Code drops the word, both say "Working" again, and
  no banner comes.
- **Four outside things can break it:** the undocumented files, the session list command, Tailscale and ntfy.sh. A failing
  command and a lost connection show on an open page by themselves. Session files that stop changing, and a ping that ntfy.sh
  refuses, show there only at the next backup read; until then there are only the two "last read" times. None of the four can
  stop a Claude session.
- **The workflow uses `pull_request_target`,** which GitHub runs even when a pull request has a conflict. That trigger is safe
  only while the job checks out nothing. Nobody should ever add a checkout step to it.
- **It costs** one Actions minute per pull request event and about 1,700 tokens per ranking of 11 cards, measured on
  2026-12-25. The most a day can take is about 102,000, calculated for 24 calls with 20 cards each. The backup read costs no
  tokens, and at most 12 of GitHub's 5,000 points an hour.
- **It is no wall against programs on the same Mac.** Anything running as Mark can read what the board reads.
- **Tested before anything was built,** on 2026-12-25: live updates through `tailscale serve` to both phones, the sign-ins under
  launchd, and the ranking numbers. The figures are in the card, under Verification. **Still unproven,** among
  others: the judge hook, the workflow with its real trigger and secret, the Mac losing power or its network while a page is
  open, and a ranking of 20 cards or one started by launchd with these exact flags.
- **It ships in three steps,** each useful alone: the board with links and pins, GitHub's bell, Claude's ranking. In the six
  measured calls the stages came in the same sequence as in the free order, apart from the card that the focus note named.
  They show what a ranking costs, not that it is better, so Mark is asked again before the third step is built.
- **Look at this again** if Claude Code documents a way to be told about state changes, if pings are often refused, or when
  `--bare`, which cannot use his plan's sign-in, becomes the default for `claude -p`, as its docs announce.
