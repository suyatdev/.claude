#!/usr/bin/env bash
#
# git-guard.sh — PreToolUse hook (matcher: Bash).
#
# Two deterministic guards an instruction alone cannot hold under momentum:
#   1. Default-branch commit guard: blocks `git commit` on main/master unless
#      every staged file is a MARKDOWN file under docs/ (the documentation
#      exception).  CODING_MEMORY.md and coding-memory/ were permitted here until
#      that tree was retired -- docs/features/rule-surface-trim.md.
#      The docs/ exception is deliberately by file type, not by directory: an
#      executable dropped under docs/ must not inherit a free ride onto main.
#      doc-guard.sh deliberately uses the BROADER `docs/*` for the same directory.
#      The two are not meant to agree: doc-guard asks "did documentation ride along
#      with this commit?", where a diagram or screenshot counts; this guard asks
#      "may this file reach main unreviewed?", where it must not. Do not align them.
#   2. Force-push guard: blocks a bare `git push --force`/`-f` on any branch;
#      allows `--force-with-lease` except when the current branch is main/master.
#      Scope note: Guard 2 itself matches `--force`/`-f`/`--force-with-lease`.
#      The `+refspec` form (`git push origin +main`) and `--force` beside a lease
#      are refused by lib/git_folder_check.py below, which also judges a commit in
#      the folder of an opening `cd` or of `-C`. A momentum guardrail, not a
#      security boundary.
#
# Which git command is being run is decided by lib/classify-git-command.py, which
# lexes the command into shell segments. Both guards previously matched a regex
# ANCHORED to the start of the command string, so anything chained — `git add -- x
# && git commit -m y`, the shape this repo uses constantly — never matched and the
# guard body never ran. The hook exited 0 without having evaluated anything, and
# commits reached main that the allowlist forbids. Flags are now judged within the
# segment that owns them: `git push --force && echo --force-with-lease` used to read
# as a leased push and go unblocked, and `git push && echo --force` used to be
# blocked. Shapes still deliberately open are documented in lib/shell_segments.py.
#
# That classifier also absorbs the `rtk git ...` form: the RTK PreToolUse hook
# (registered ahead of this one in settings.json) rewrites plain git commands before
# this guard runs, so the command it sees may already carry an `rtk ` prefix.
#
# Exit 0 = allow (silent). Exit 2 = blocked, reason on stderr.
#
# Fails CLOSED (exit 2) when it cannot inspect the command at all — no python3, or
# an unrunnable classifier. These guards protect against a destructive or
# unreviewable action, so "cannot tell" must not mean "allow"; contrast doc-guard.sh,
# which fails open because a missing note is not worth blocking work over.

set -u

CLASSIFIER="$(cd "$(dirname "$0")" && pwd)/lib/classify-git-command.py"

payload=""
if [ ! -t 0 ]; then
  payload=$(cat)
fi

[ -n "$payload" ] || exit 0

# Every "$py" call is -I: otherwise a json.py or re.py in the session folder is imported and switches this off.
py=$(command -v python3 || command -v python) || py=""
if [ -z "$py" ]; then
  printf 'git-guard: python3 not on PATH; cannot inspect the command -- failing closed.\n' >&2
  exit 2
fi

command_line=$(printf '%s' "$payload" | "$py" -I -c '
import json, sys
try:
    payload = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
tool_input = payload.get("tool_input")
if isinstance(tool_input, dict):
    value = tool_input.get("command")
    if isinstance(value, str):
        sys.stdout.write(value)
' 2>/dev/null) || {
  printf 'git-guard: cannot read the command out of the payload; failing closed.\n' >&2
  exit 2
}

[ -n "$command_line" ] || exit 0

if ! facts=$(printf '%s' "$command_line" | "$py" -I "$CLASSIFIER" 2>/dev/null); then
  printf 'git-guard: cannot run %s; failing closed.\n' "$CLASSIFIER" >&2
  printf 'Restore it (it lives beside this hook) to unblock Bash calls.\n' >&2
  exit 2
fi

# One fact per LINE, and compared as a whole line. An unquoted `for f in $facts`
# splits on bash's default IFS, which includes the TAB that carries a path in
# `COMMIT_PATH<tab><path>` -- so committing a file named PUSH_FORCE produced the
# token PUSH_FORCE and blocked the push in the very same command line.
has_fact() {
  local f
  while IFS= read -r f; do
    [ "$f" = "$1" ] && return 0
  done <<< "$facts"
  return 1
}

# --- Guard 0: the lexer could not read this command at all ---
# SEG_UNPARSED (lib/classify-git-command.py) means segments() returned [] for a
# non-empty command -- the classifier could not lex it into anything, usually an
# unbalanced quote. This is the SAME "cannot inspect the command" condition the
# file header above already commits to failing closed on (no python3 on PATH, an
# unrunnable classifier) -- reached by a third route. An empty fact set reads as
# "no COMMIT here, no PUSH_FORCE here", but an absent fact is not safety: it is
# exactly what let a plain typo (`git commit -m 'unbalanced -- foo.sh`) reach
# Guard 1 and Guard 2 below with nothing to trip, and sail through unblocked.
# worktree-guard.sh has always refused on this fact (lib/worktree_guard_bash_arms.sh,
# the `has_fact SEG_UNPARSED` arm); this guard now agrees with it.
#
# Checked first, before any per-fact guard and before current_branch() below is
# even called: a command the guard cannot read cannot be shown safe on any
# branch, so which branch is checked out is not a question worth asking yet.
#
# Scoped to commands that MENTION git: this guard's whole subject is `git`
# (Guard 1 commits, Guard 2 force-pushes), so refusing a git-free command that
# merely fails to lex is overreach, not caution -- measured, not hypothetical:
# `echo $'a\'b'` is valid bash (`bash -n` exit 0) and was refused before this
# scoping existed. The match is a case-pattern SUBSTRING on the raw command
# line on purpose -- not a word match -- so `curl https://github.com/x#'...`
# still blocks; wider is the fail-closed direction here. `gh` is deliberately
# NOT matched: this guard never keys on gh at all, so a real `gh pr create` or
# a `highlight` substring must not trip it.
if has_fact SEG_UNPARSED; then
  case "$command_line" in
    *git*)
      printf 'git-guard: this command cannot be lexed -- the lexer returned no segments for a non-empty command, usually from an unbalanced quote. Refusing rather than guessing what it runs.\n' >&2
      printf 'Rewrite the command so it lexes (check for an unbalanced quote) and try again.\n' >&2
      exit 2
      ;;
  esac
fi

current_branch() {
  git symbolic-ref --short HEAD 2>/dev/null || echo ""
}

# Git is replaying or completing work that already exists and is waiting on a
# command to finish it. Refusing here strands the operator mid-operation with
# advice they cannot follow -- `git switch -c` refuses while a sequencer runs.
#
# EXCEPT a rebase whose head-name is the default branch. That rebase MOVES that
# branch onto the replayed commits when it finishes, so a commit made during it
# really is reaching main, and the guard must stay on. Measured: without this
# clause a source file committed during a rebase started from main IS on main
# after --continue. Both backends write head-name (merge and apply alike).
sequencer_in_progress() {
  local marker dir
  for marker in rebase-merge rebase-apply; do
    dir="$(git rev-parse --git-path "$marker" 2>/dev/null)"
    [ -e "$dir" ] || continue
    case "$(cat "$dir/head-name" 2>/dev/null)" in
      refs/heads/main|refs/heads/master) return 1 ;;
    esac
    return 0
  done
  # Cherry-pick, revert and merge move no branch: finishing one leaves the
  # commit on the detached HEAD it was already on.
  #
  # `git am` stopped on a conflict from a DETACHED HEAD does reach this arm --
  # it writes rebase-apply with no head-name, so the case above falls through to
  # `return 0` and the guard stands down. That is safe for the cherry-pick
  # reason, not the reason an earlier draft gave: an `am` replaying onto a
  # detached HEAD updates no branch, so nothing it commits reaches main. An `am`
  # on a NAMED branch never gets here, because symbolic-ref answers.
  for marker in CHERRY_PICK_HEAD REVERT_HEAD MERGE_HEAD; do
    [ -e "$(git rev-parse --git-path "$marker" 2>/dev/null)" ] && return 0
  done
  return 1
}

on_main() {
  local b
  b="$(current_branch)"
  case "$b" in
    main|master) return 0 ;;
    # Empty means HEAD names no branch: a detached checkout, or not a repository
    # at all. Cannot-tell, and this guard fails CLOSED (see the file header) --
    # except while git has an operation in progress, which it is waiting on the
    # operator to finish. See the carve-out above.
    "")          sequencer_in_progress && return 1; return 0 ;;
    *)           return 1 ;;
  esac
}

# Describes the observed checkout for a refusal message. Distinguishing "detached"
# from "not a repository" is what lets the reader tell a true block from a false one.
#
# Safe to add ahead of the symbolic-ref/on_main rewrite: on_main() today only ever
# returns true for a literally-named main/master checkout, so the only argument
# this is ever called with while that holds is "main" or "master" -- the other
# arms become reachable once current_branch() starts returning "" for a detached
# HEAD instead of the literal string "HEAD".
checkout_desc() {
  local hn
  case "$1" in
    "")
      git rev-parse --git-dir >/dev/null 2>&1 ||
        { printf 'a directory that is not a git repository'; return; }
      # Bound 1 refuses here while a plain detached HEAD also refuses -- without
      # this case both render identically and the operator cannot see which rule
      # caught them.
      hn=$(rebase_head_name)
      case "$hn" in
        refs/heads/*) printf "a detached HEAD mid-rebase that will update '%s'" "${hn#refs/heads/}" ;;
        *)            printf 'a detached HEAD (no branch checked out)' ;;
      esac ;;
    *) printf "branch '%s'" "$1" ;;
  esac
}

# The head-name of an in-progress rebase, or nothing.
#
# NOT a substitute for sequencer_in_progress's own loop: empty here is ambiguous
# (no rebase at all, vs. a `git am` whose rebase-apply carries no head-name), and
# those two need opposite answers. The two must agree on the ONE thing they share
# -- which marker directories exist and what head-name each holds -- so the fence
# and the message can never describe different states. If one gains a marker, so
# does the other.
rebase_head_name() {
  local marker dir
  for marker in rebase-merge rebase-apply; do
    dir="$(git rev-parse --git-path "$marker" 2>/dev/null)"
    [ -e "$dir" ] && { cat "$dir/head-name" 2>/dev/null; return; }
  done
}

# Any of the five sequencer/operation markers present, regardless of head-name.
# Message-selection only -- never used to gate. Deliberately separate from
# sequencer_in_progress() (added with the on_main() rewrite): that function's
# head-name special case exists to answer a GATING question ("does finishing
# this operation move main?"), which is irrelevant here -- a checkout that is
# already a NAMED main/master needs only to know an operation is running, not
# where it will land.
operation_in_progress() {
  local marker
  for marker in rebase-merge rebase-apply CHERRY_PICK_HEAD REVERT_HEAD MERGE_HEAD; do
    [ -e "$(git rev-parse --git-path "$marker" 2>/dev/null)" ] && return 0
  done
  return 1
}

# The remedy line appended after a refusal, keyed on what the guard observed.
# $1 is "commit" or "push"; $2 is current_branch()'s raw value. Every branch
# below is exact text from the message contract -- see the feature file.
remedy_line() {
  local kind="$1" b="$2" hn
  case "$b" in
    "")
      git rev-parse --git-dir >/dev/null 2>&1 || {
        printf 'git-guard cannot judge this command from here. Run it from inside the target repository.'
        return
      }
      hn=$(rebase_head_name)
      case "$hn" in
        refs/heads/main|refs/heads/master)
          case "$kind" in
            commit) printf "Let the rebase make this commit: git rebase --continue. Committing by hand here puts unreviewed work on %s." "${hn#refs/heads/}" ;;
            push)   printf 'Finish the rebase first: git rebase --continue.' ;;
          esac ;;
        *)
          case "$kind" in
            commit) printf 'Create a feature branch first: git switch -c <name>. Commits made here belong to no branch.' ;;
            push)   printf 'Create a feature branch first: git switch -c <name>, then push it.' ;;
          esac ;;
      esac ;;
    *)
      if operation_in_progress; then
        case "$kind" in
          commit) printf 'Finish the operation first (git rebase --continue, or git merge --continue); do not switch branches -- git will refuse.' ;;
          push)   printf 'Finish the operation first; do not switch branches -- git will refuse.' ;;
        esac
      else
        case "$kind" in
          commit) printf 'Create a feature branch instead (git switch -c <name>), or stage only docs/*.md or a judge ledger.' ;;
          push)   printf 'Push from a feature branch instead (git switch -c <name>).' ;;
        esac
      fi ;;
  esac
}

# The paths this commit names for ITSELF, or nothing at all.
#
# PreToolUse runs BEFORE the command, so `git add -- x && git commit -m msg -- x`
# -- the form this repo mandates on every commit -- arrives here with NOTHING
# staged. An empty index means "the index cannot answer", not "nothing is
# allowed", so the command is asked instead. It is asked exactly ONE question:
# which paths does the `commit` name after a `--`? Printing nothing means the
# question had no answer, and the caller treats that as block.
#
# What this deliberately does NOT do is work out what the rest of the command
# line will have staged by the time git looks. Two review rounds tried; each
# enumeration was measured short (first the chain's own `git add`, then nine
# further commands that fill the index), and short in the ALLOW direction is a
# fail-open. Reading the commit's own pathspec is a much narrower question, and
# every path it grants is one the hook has read off the command line -- but
# "read" is not "resolved": a path with a `..` component names a file other than
# the one the pattern matched, so the allowlist below refuses those outright.
#
# A pathspec is EXCLUSIVE -- git commits those paths and leaves whatever else is
# staged sitting in the index -- but only while nothing else on the LINE widens
# it. The classifier withholds COMMIT_PATHSPEC unless every commit segment names
# its own paths and none of them carries -i/--include (unrecognised on purpose),
# -a or --amend. The three checks below are belt and braces over that: they bind
# across the whole line rather than per segment, so they can only ever refuse
# more, and they keep a classifier regression from becoming a fail-open here.
# See ADR 0014.
commit_pathspec_files() {
  local tab
  tab=$(printf '\t')
  if has_fact COMMIT_PATHSPEC \
     && ! has_fact COMMIT_ALL \
     && ! has_fact COMMIT_AMEND \
     && ! has_fact COMMIT_BARE_ARGS; then
    printf '%s\n' "$facts" | grep "^COMMIT_PATH${tab}" | cut -f2-
  fi
}

# --- Guard 2: force-push ---
# PUSH_FORCE already means "bare force, with no --force-with-lease in that same
# segment", so the two cases below cannot both fire for one push.
if has_fact PUSH_FORCE; then
  printf 'git-guard: bare "git push --force"/"-f" is blocked on every branch. Use --force-with-lease instead (still blocked while main/master is checked out).\n' >&2
  exit 2
fi
if has_fact PUSH_LEASE && on_main; then
  checkout_branch="$(current_branch)"
  printf 'git-guard: refusing --force-with-lease -- the checkout is %s.\n' "$(checkout_desc "$checkout_branch")" >&2
  printf '%s\n' "$(remedy_line push "$checkout_branch")" >&2
  exit 2
fi

# PRINTS_AND_EXITS -- message selection ONLY, never a decision input. Some
# bucket-1 global options make git print something and exit WITHOUT ever
# reaching the subcommand (measured, git 2.50.1: -v/--version, -h/--help,
# --html-path, --man-path, --info-path always print and exit; bare
# --exec-path prints the exec path and stops; bare --list-cmds errors
# "unknown option" and also never reaches a subcommand -- --list-cmds=<group>
# prints the list and stops. Neither --list-cmds spelling reaches the
# subcommand, which is the set's actual invariant, not literally "prints").
# classify() still correctly resolves these to a COMMIT fact -- bucket 1
# means "skip it, read the subcommand normally" -- so Guard 1 below is still
# right to refuse, but saying it "blocked a commit to main" would be a LIE:
# no commit was ever going to happen. Deliberately kept OUT of
# classify-git-command.py (see the feature's "Where the code lives") and
# resolved here via resolve_subcommand() -- already tested, never
# reimplemented -- purely to ask which bucket-1 options a COMMIT segment
# skipped over; classify()'s own fact stream carries no such record.
prints_and_exits_option() {
  printf '%s' "$command_line" | "$py" -I -c '
import importlib.util, sys

spec = importlib.util.spec_from_file_location("classify_git_command", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

PRINTS_AND_EXITS = {
    "-v", "--version", "-h", "--help",
    "--html-path", "--man-path", "--info-path",
    "--exec-path", "--list-cmds",
}

for _assigns, argv in mod.segments(sys.stdin.read()):
    if len(argv) < 2 or mod.program(argv[0]) != "git":
        continue
    subcommand, rest, blocking = mod.resolve_subcommand(argv)
    if subcommand != "commit":
        continue
    # Every token between argv[1] and the resolved subcommand was a bucket-1
    # skip (blocking is None whenever subcommand is not None) -- re-derive
    # that same prefix from the tuple resolve_subcommand already returned,
    # rather than re-walking argv a second time with a second copy of the
    # walk logic.
    prefix_len = len(argv) - 2 - len(rest)
    prefix = argv[1:1 + prefix_len]
    hit = next((tok.split("=", 1)[0] for tok in prefix
                if tok.split("=", 1)[0] in PRINTS_AND_EXITS), None)
    if hit:
        sys.stdout.write(hit)
        break
' "$CLASSIFIER" 2>/dev/null
}

# --- Guard 1: default-branch commit ---
if has_fact COMMIT && on_main; then
  checkout_branch="$(current_branch)"

  prints_and_exits="$(prints_and_exits_option)"
  if [ -n "$prints_and_exits" ]; then
    printf 'git-guard: this command carries %s, which prints and exits -- git never reaches the subcommand, so nothing would have been committed here.\n' "$prints_and_exits" >&2
    exit 2
  fi

  files=$(git diff --cached --name-only 2>/dev/null || echo "")
  label="Staged files"

  if [ -z "$files" ]; then
    files=$(commit_pathspec_files)
    label="Files this commit would contain"
    if [ -z "$files" ]; then
      # Nothing staged AND the commit names nothing checkable. Everything this
      # branch relaxed is above; this is main's behaviour, unchanged, and it is
      # what keeps the ten commands that fill an index blocked without the hook
      # having to know a single one of them.
      printf 'git-guard: the checkout is %s, and nothing is staged -- so this commit is judged by the paths it names, and it names none that can be checked.\n' "$(checkout_desc "$checkout_branch")" >&2
      printf 'Name them after a separator: git commit -m msg -- <path>\n' >&2
      printf '(-a, --amend, -i/--include and an unseparated path all commit more than the paths given, so none of them can stand in for one.)\n' >&2
      exit 2
    fi
  fi

  allowed=1
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    case "$f" in
      # A `..` COMPONENT means the string matched here and the file git will
      # actually commit are two different things: `docs/../notes.md` and
      # `docs/../src/app.md` both satisfy `docs/*.md` from anywhere in the repo.
      # The hook may only judge what it has read, so a
      # traversing path is refused rather than resolved — resolving it would mean
      # answering "relative to which directory?", which is Defect C's question and
      # is not settled here. A `..` inside a file NAME (`docs/v1..v2.md`) traverses
      # nothing and is untouched by these four patterns.
      ..|../*|*/../*|*/..) allowed=0 ;;
      # `*` spans `/` in a case pattern, so `docs/*.md` covers any depth while
      # still rejecting `docs/tool.sh` — and `docs/notes.md.sh`.
      docs/*.md) ;;
      # The two judge verdict ledgers, spelled as EXACT literals rather than
      # `coding-memory/*/verdicts.jsonl`. ADR 0031 kept precisely these two files
      # tracked under the otherwise-retired coding-memory/ tree -- they are the
      # accumulated cross-repo judge record, and untracking them would fragment it
      # per worktree -- while the same change narrowed this allowlist to docs/*.md
      # alone. That left them tracked but un-committable here, a combination whose
      # only possible outcome is accumulated uncommitted drift
      # (docs/features/judge-ledger-commitability.md).
      #
      # Literals, not a pattern, for two reasons: a third judge is hypothetical, so
      # the guard should be exactly as wide as the rule it enforces; and `*` spans
      # `/` here (see above), so `coding-memory/*/verdicts.jsonl` would admit any
      # depth. An exact literal also cannot be satisfied by a traversing string at
      # all, which is the hazard the `..` arm above exists for.
      coding-memory/observability-judge/verdicts.jsonl) ;;
      coding-memory/compliance-judge/verdicts.jsonl) ;;
      *) allowed=0 ;;
    esac
  done <<< "$files"
  if [ "$allowed" -ne 1 ]; then
    printf 'git-guard: refusing this commit -- the checkout is %s, where commits are restricted to documentation (docs/*.md) and the two judge verdict ledgers.\n' "$(checkout_desc "$checkout_branch")" >&2
    printf 'The ledgers are these two paths and nothing else under coding-memory/:\n  coding-memory/observability-judge/verdicts.jsonl\n  coding-memory/compliance-judge/verdicts.jsonl\n' >&2
    printf '%s:\n%s\n' "$label" "$files" | sed 's/^/  /' >&2
    printf '%s\n' "$(remedy_line commit "$checkout_branch")" >&2
    exit 2
  fi
fi

# --- Guard 3: cannot tell which repository or branch this line targets ---
# SCOPE_UNKNOWN (lib/classify-git-command.py) is a global option ahead of the
# subcommand this file cannot account for -- it may redirect the repository,
# change what a pathspec means, or simply be unrecognised. Runs on EVERY
# branch: the guard cannot tell WHICH branch a redirecting option targets, so
# on_main() is not even a meaningful question here. Checked LAST, after both
# guards above: those are proven protections and win outright if they also
# fire on this line (an existing hard block is never downgraded to a
# prompt) -- this is strictly additive over what used to be a silent,
# unexamined allow, which is the whole defect this feature fixes.
#
# Unverified whether stderr from an exit-0 hook is surfaced anywhere -- the
# embedded hooks reference (this binary, 2.1.234) documents `systemMessage`
# and `suppressOutput` for stdout, and says nothing about stderr for any exit
# code. A live check would need an actual ask decision to fire, which is
# task 9's blocking manual acceptance test, not something to trigger here.
# Conservative assumption either way: permissionDecisionReason is the
# guaranteed-visible record, so the SAME text also goes to stderr for free --
# the house convention (merge-guard.sh, judge-guard.sh, feature-sync-guard.sh
# all `printf ... >&2`), and correct whether or not it turns out redundant.
scope_tab=$(printf '\t')
scope_option=$(printf '%s\n' "$facts" | grep "^SCOPE_UNKNOWN${scope_tab}" | head -1 | cut -f2-)

# --- Guard 3, quiet: `git-guard quiet` (docs/features/git-guard-quiet.md) ---
# With a quiet flag for THIS session, a line made only of the shapes the card allows (read-only
# lookups, `git add`, a plain feature-branch commit or `push <remote> HEAD`) passes without the
# prompt below. This is the ONLY place quiet acts, it runs after every deny above, and it can only
# turn the ask into an allow -- never into a deny, and never touching a decision made above.
#
# The decision is a CHILD PROCESS (lib/git_guard_quiet.py), not a sourced function: round 6
# measured a sourced function aborting under `set -u` ending THIS hook at rc=1 with no decision,
# which Claude Code treats as a non-blocking failure -- the command runs. Here a crashed, missing,
# unreadable, slow or lying child is one more way to answer "no", and "no" is today's ask.
# Allow means exit 0 with NOTHING on stdout: a `permissionDecision: allow` would also skip Claude
# Code's own permission check for every non-git command on the line.
#
# The request is JSON built by "$py", never by string concatenation here, so a multi-line command
# cannot pose as a fact line. Without a valid session_id and a flag file for it, none of this
# runs and Guard 3 below is byte-for-byte what it was.
QUIET_LIB="$(cd "$(dirname "$0")" && pwd)/lib/git_guard_quiet.py"
QUIET_STATE_SUBPATH=".claude/hooks/state/git-guard-quiet"

quiet_session_id() {
  printf '%s' "$payload" | "$py" -I -c '
import json, re, sys
try:
    session_id = json.load(sys.stdin).get("session_id")
except (ValueError, AttributeError):
    sys.exit(0)
if isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9-]{1,128}", session_id):
    sys.stdout.write(session_id)
' 2>/dev/null
}

quiet_request() {
  printf '%s' "$payload" | "$py" -I -c '
import json, sys
payload = json.load(sys.stdin)
print(json.dumps({
    "command": payload["tool_input"]["command"],
    "cwd": payload.get("cwd"),
    "session_id": payload["session_id"],
    "facts": [line for line in sys.argv[1].split("\n") if line],
}))
' "$facts" 2>/dev/null
}

# Returns 0 only when the quiet child exited 0 AND its whole stdout is exactly `allow`.
quiet_allows() {
  local session_id request answer
  [ -n "${HOME:-}" ] || return 1
  session_id=$(quiet_session_id) || return 1
  [ -n "$session_id" ] || return 1
  [ -f "$HOME/$QUIET_STATE_SUBPATH/$session_id" ] || return 1
  [ -r "$QUIET_LIB" ] || return 1
  request=$(quiet_request) || return 1
  answer=$(printf '%s' "$request" | "$py" -I "$QUIET_LIB" 2>/dev/null) || return 1
  [ "$answer" = "allow" ]
}

# Puts the question to the user. The caller exits 0 behind it.
ask() {
  printf 'git-guard: %s\n' "$1" >&2
  "$py" -I -c '
import json, sys
sys.stdout.write(json.dumps({
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": sys.argv[1],
    }
}, separators=(",", ":")) + "\n")
' "$1"
}

# --- The folder check (lib/git_folder_check.py; card: git-guard-folder-checks-and-secret-reads.md) ---
# Runs behind every deny above and ahead of quiet mode, so it undoes neither. A child process for the
# reason quiet mode is one: a crash, a missing file, no answer or too long is "broken", which on a line
# without the `-C` question asks, and never lets the check allow anything by itself.
FOLDER_CHECK="$(cd "$(dirname "$0")" && pwd)/lib/git_folder_check.py"
if [ -n "$scope_option" ] || has_fact COMMIT || has_fact PUSH; then
  answer=$(printf '%s' "$command_line" | "$py" -I "$FOLDER_CHECK" 2>/dev/null) || answer=broken
  case "$answer" in
    $'refuse\t'*) printf 'git-guard: %s\n' "${answer#refuse?}" >&2; exit 2 ;;
    pass) exit 0 ;;
    same) ;;
    *) [ -n "$scope_option" ] || { ask "The folder check (lib/git_folder_check.py) is broken, so a forced push, or a commit or push on main in another folder, may go unseen. Confirm this is intended."; exit 0; } ;;
  esac
fi

if [ -n "$scope_option" ]; then
  quiet_allows && exit 0
  ask "This command carries $scope_option ahead of the subcommand, which git-guard cannot account for -- it may point git at a different repository or change how a pathspec is read. Confirm this is intended."
fi

exit 0
