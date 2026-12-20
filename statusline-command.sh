#!/bin/bash
# Approximates the oh-my-zsh "robbyrussell" prompt theme for the Claude Code statusline.
# No PS1 was found in the user's shell config, so this reconstructs the look using
# data Claude Code provides via stdin JSON.
#
# Target look: "➜  <user>@<host> <dir> git:(<branch>) ✗ wt:(<worktree>)  │
# <model> (<effort>) │ <bar> <used> │ Σ <cumulative>"
# (<effort>) is omitted when the model has no reasoning-effort field.
# wt:(<worktree>) appears only in a LINKED git worktree -- in the main checkout
# the <dir> segment already names it. Parallel agents run in worktrees by
# design, and the directory name alone does not say which checkout is which.
# wt:(?) means detection itself failed while genuinely inside a work tree --
# deliberately distinct from no wt:() segment at all, which means "confirmed
# main checkout". The two must never look the same; see the git_dir check
# below for why.
# The line is packed to the terminal width and may occupy more than one row;
# see the packing section at the foot of this file.
# Σ is cumulative input+output tokens for this session (cache traffic excluded
# -- see the call_tokens comment below for why).
# The ✗ dirty marker only appears when the working tree has uncommitted changes;
# clean repos show no marker, matching robbyrussell's ZSH_THEME_GIT_PROMPT_CLEAN.
# The trailing segments are secondary to the git prompt and sourced from the
# statusline JSON plus per-session state this script maintains under
# ~/.claude/statusline-state/ (see the "Claude-specific segments" section
# below for what each one means and why). Each segment -- and its separator
# -- is silently omitted when its field/state is absent (e.g. before the
# first API response of a session).
#
# No cost/spend segment by design: this account is on a subscription plan, not
# metered per-token billing, so any dollar figure here would be a locally
# computed estimate rather than a real charge. Displaying one would invite
# reading it as a bill. Token pressure is the thing worth watching, and that is
# what the bar and Σ show.

# Every value below originates outside this script, so each is stripped of C0
# control bytes and DEL before it reaches the terminal. Two distinct routes get
# closed here; the first alone is not enough:
#   1. printf '%b' would expand the literal seven-character text \x1b into a real
#      escape. Addressed by the $'...' colours plus printf '%s' below.
#   2. JSON can carry a *real* control byte directly, written as a unicode
#      escape. jq -r decodes that into an actual byte, which printf '%s' then
#      passes through untouched -- enough to set a blink attribute, rewrite the
#      terminal title with an OSC sequence, or split the status line with a
#      newline. Only stripping closes this second route.
# ${v//[[:cntrl:]]/} is pure bash (works on macOS's bash 3.2), so each strip is
# an inline expansion rather than another fork, in a script that re-renders on
# every status line update.

input=$(cat)
# Both candidate sources are external -- the JSON payload, and the name of
# whatever directory the shell happens to be in -- so each is stripped AT ITS
# SOURCE rather than once after the fallback. Ordering a strip around a fallback
# is what went wrong twice: put the strip first and the fallback reintroduces an
# unstripped value; put it last and a value that strips to empty falls through to
# a second, unstripped assignment. Stripping each source removes the trap
# entirely -- there is no later assignment that can reintroduce a raw value.
#
# $PWD cannot strip to empty: it is always absolute, so it always retains its
# slashes. That is what guarantees $cwd is non-empty below, which in turn keeps
# `git -C "$cwd"` from silently resolving to the process's own directory.
cwd=$(echo "$input" | jq -r '.workspace.current_dir // .cwd // empty')
cwd="${cwd//[[:cntrl:]]/}"
[ -z "$cwd" ] && cwd="${PWD//[[:cntrl:]]/}"

# $'...' embeds real ESC bytes at assignment time, so the final render can use
# printf '%s' rather than '%b'. With '%b', printf expands backslash escapes
# anywhere in the string -- including inside *data* -- so a directory or model
# name containing a literal \x1b or \n would inject a live terminal escape or
# split the status line across two lines. Git forbids backslashes in ref names,
# but directory names have no such restriction.
#
# The status line DOES now span multiple rows, but every one of those newlines
# is emitted by the packing loop at the foot of this file, at a separator it
# chose. That distinction is the whole point: a structural break is decided by
# this script, a data-borne one is decided by whoever controls a directory name.
# The stripping below is what keeps the second category empty, so "data cannot
# split the line" remains exactly as true as it was before wrapping existed --
# which is why the injection tests still assert zero newlines, pinned to a wide
# terminal so no structural break can mask a missing strip.
GREEN=$'\033[0;32m'
CYAN=$'\033[0;36m'
BLUE=$'\033[0;34m'
RED=$'\033[0;31m'
WHITE=$'\033[0;37m'
DIM=$'\033[2m'
RESET=$'\033[0m'
ARROW=$'\xe2\x9e\x9c'
ORANGE=$'\033[38;5;208m'
YELLOW=$'\033[0;33m'
PURPLE=$'\033[38;5;141m'
SIGMA=$'\xce\xa3'
CLOCK_ICON=$'\xe2\x8f\xb1'
BAR_FILL=$'\xe2\x96\x88'
BAR_EMPTY=$'\xe2\x96\x91'

# --- Context-window progress bar ----------------------------------------
# The bar measures context against the model's CLEAR-THRESHOLD reference, not
# against its raw window. The point at which a session is worth clearing is the
# number that matters -- a 1M-context model gets unwieldy long before it is
# technically full -- and scaling fill and colour to that one reference is what
# keeps the two halves of the widget consistent. Measured against raw window
# size instead, a 143k session rendered as a nearly-empty bar coloured red,
# which read as a bug.
#
# That reference used to be a fixed 100k. It is now derived per model, and the
# real window size is consulted for exactly one purpose: capping the anchor so
# the red tier cannot sit past the wall. See the derivation below the model
# parse.
#
# Consequence: at or past the red threshold the bar is full and red and stays
# there. That is deliberate -- past the clear threshold, how far past stops
# mattering, and the exact count is still shown numerically beside the bar.
BAR_WIDTH=10
# BAR_REFERENCE_TOKENS and the three colour thresholds are derived together from
# the model's orange threshold, once the model name is known -- see the
# derivation below the model parse. They must move as a set: raising orange on
# its own leaves red at 100k, which puts orange above red and makes the orange
# tier unreachable while the bar sits full-but-yellow for 100k of headroom.

# Formats a raw token count as "1234" (<1000) or "12.3k" (>=1000).
format_k() {
  awk -v n="$1" 'BEGIN { n += 0; if (n >= 1000) printf "%.1fk", n / 1000; else printf "%d", n }' 2>/dev/null
}

# Timestamp -> epoch seconds, or empty if it cannot be read.
# `resets_at` is documented as Unix epoch SECONDS (an integer), so the
# all-digits case below is the real one and is handled first, without
# shelling out to date at all. The ISO-8601 branch after it is defensive
# only: an earlier version of this script assumed ISO and silently rendered
# no countdown at all, because a failed parse is indistinguishable from an
# absent field at the call site. Accepting both shapes means a format change
# in either direction degrades to a working countdown rather than a missing
# one. BSD date (macOS) is tried before GNU date; fractional seconds and a
# trailing Z/offset are trimmed first, as BSD's -f matching is strict enough
# to reject the whole string over either.
to_epoch() {
  local raw="$1"
  case "$raw" in
    '') return 0 ;;
    *[!0-9]*) ;;
    *) printf '%s' "$raw"; return 0 ;;
  esac
  local ts="${raw%%.*}"
  ts="${ts%Z}"
  ts="${ts%%+*}"
  [ -z "$ts" ] && return 0
  date -u -j -f '%Y-%m-%dT%H:%M:%S' "$ts" '+%s' 2>/dev/null && return 0
  date -u -d "$ts" '+%s' 2>/dev/null
}

# Seconds -> compact "2d 4h" / "4h 12m" / "18m". Only the two largest units
# are shown; past the reset (or under a minute) this yields "0m", which the
# caller treats as "no useful countdown" rather than printing it.
format_duration() {
  awk -v s="$1" 'BEGIN {
    s = int(s); if (s < 0) s = 0
    d = int(s / 86400); s -= d * 86400
    h = int(s / 3600);  s -= h * 3600
    m = int(s / 60)
    if (d > 0)      printf "%dd %dh", d, h
    else if (h > 0) printf "%dh %dm", h, m
    else            printf "%dm", m
  }' 2>/dev/null
}

dir=$(basename "$cwd")
# whoami/hostname are far less exposed than the JSON -- reaching them means
# controlling the hostname or PATH, at which point the terminal is the least of
# it. Stripped anyway so the claim above holds for *every* value without a
# carve-out a future reader has to re-derive.
user=$(whoami)
user="${user//[[:cntrl:]]/}"
host=$(hostname -s)
host="${host//[[:cntrl:]]/}"

branch=""
dirty=""
dirty_width=0
worktree=""
# --no-optional-locks avoids contending with other concurrent git operations
# (e.g. parallel agents in worktrees).
if git -C "$cwd" --no-optional-locks rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  branch=$(git -C "$cwd" --no-optional-locks symbolic-ref --short HEAD 2>/dev/null)
  [ -z "$branch" ] && branch=$(git -C "$cwd" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
  # git rejects control characters in ref names, so this is belt-and-braces --
  # but it costs one inline expansion and removes the need to trust that.
  branch="${branch//[[:cntrl:]]/}"
  if [ -n "$(git -C "$cwd" --no-optional-locks status --porcelain 2>/dev/null)" ]; then
    dirty=" ${RED}✗${RESET}"
    dirty_width=2
  fi
  # Which checkout this session is in, shown because parallel agents run in
  # worktrees by design and the directory name alone does not say which.
  #
  # A LINKED worktree's git-dir contains a `gitdir` file pointing back at the
  # checkout; a main worktree's .git never does. Two tests that look equivalent
  # are not, and both were tried first:
  #   - comparing --git-dir against --git-common-dir reports a worktree from any
  #     SUBDIRECTORY of the main tree, where they read /abs/.git and ../../.git --
  #     different strings, same tree.
  #   - matching the git-dir path against */worktrees/* fires on any ordinary
  #     repo that merely lives under a directory of that name.
  # The file test is a fact about git's own layout and survives both.
  git_dir=$(git -C "$cwd" --no-optional-locks rev-parse --absolute-git-dir 2>/dev/null)
  if [ -z "$git_dir" ]; then
    # We are confirmed inside a work tree (the outer check passed), but this
    # specific lookup failed anyway. Absence of wt:() is defined as "this is
    # the main checkout" -- rendering nothing here would make that reading
    # indistinguishable from a detection failure, which is the one direction
    # this feature must not fail in.
    worktree="?"
  elif [ -f "$git_dir/gitdir" ]; then
    worktree=$(basename "$(git -C "$cwd" --no-optional-locks rev-parse --show-toplevel 2>/dev/null)")
    # A directory name is externally sourced, exactly like $cwd above, and is
    # stripped at its source for the same reason.
    worktree="${worktree//[[:cntrl:]]/}"
  fi
fi

# --- Segments -----------------------------------------------------------------
# Everything on the status line is a segment: the git prompt's parts as much as
# the Claude ones. They differ only in the separator that precedes them (a space
# within the git prompt, a divider before the Claude segments), so carrying the
# separator ON the segment lets one packing loop handle both.
#
# The git prompt was originally one indivisible string. That made it the one
# thing that could not wrap, and it is the longest part of the line -- in a
# worktree it carries user@host, the directory, the branch AND the worktree name,
# which measured 120 cells against a 60-cell terminal. Splitting it here is what
# makes "no line exceeds the terminal width" true rather than nearly true.
#
# Visible width travels with the text rather than being measured afterwards --
# see the packing section at the foot of this file for why. push_segment takes
# both in one call precisely so a segment cannot be added without its width.
seg_text=()
seg_width=()
seg_sep=()
seg_sep_width=()

push_segment() { # $1 text  $2 visible width  $3 preceding separator  $4 its width
  seg_text+=("$1")
  seg_width+=("$2")
  seg_sep+=("$3")
  seg_sep_width+=("$4")
}

# ARROW plus the two spaces robbyrussell puts after it is 3 cells.
push_segment "${GREEN}${ARROW}${RESET}  ${WHITE}${user}@${host}${RESET}" \
             $((3 + ${#user} + 1 + ${#host})) "" 0
push_segment "${CYAN}${dir}${RESET}" "${#dir}" " " 1
if [ -n "$branch" ]; then
  # "git:(" + ")" is 6 cells; the leading space now lives in the separator.
  push_segment "${BLUE}git:(${RESET}${RED}${branch}${RESET}${BLUE})${RESET}${dirty}" \
               $((6 + ${#branch} + dirty_width)) " " 1
fi
if [ -n "$worktree" ]; then
  # "wt:(" + ")" is 5 cells.
  push_segment "${BLUE}wt:(${RESET}${YELLOW}${worktree}${RESET}${BLUE})${RESET}" \
               $((5 + ${#worktree})) " " 1
fi

# The Claude segments are separated from the git prompt by the wider divider and
# from each other by the narrower one (see the "Target look" comment at the top).
claude_segment_count=0
push_claude_segment() { # $1 text  $2 visible width
  if [ "$claude_segment_count" -eq 0 ]; then
    push_segment "$1" "$2" "  ${DIM}│ ${RESET}" 4
  else
    push_segment "$1" "$2" "${DIM} │ ${RESET}" 3
  fi
  claude_segment_count=$((claude_segment_count + 1))
}

# --- Claude-specific segments (secondary to the git prompt) -------------
# Model name, context-window progress bar, and session-cumulative tokens.
# Each segment is independently omitted when its JSON field is absent/null or
# its state file is missing, so a partial payload never breaks the line -- it
# just renders fewer segments. (The switch segment below is the exception: when
# its state cannot be read it says so.)
model_name=$(echo "$input" | jq -r '.model.display_name // empty')
model_name="${model_name//[[:cntrl:]]/}"

# Orange -- the checkpoint mark, matching hooks/context-handoff-watch.sh -- is
# model-dependent: 100k Sonnet, 130k Opus/Fable, 75k for anything unrecognised.
#
# These are budgets for where answer quality decays, NOT fractions of the window.
# Context rot does not scale with window size -- a 1M-context model holds more
# tokens, not more attention -- so the anchors deliberately do not grow with it.
case "$model_name" in
  *[Ss]onnet*) THRESHOLD_TOKENS_ORANGE=100000 ;;
  *[Oo]pus*|*[Ff]able*) THRESHOLD_TOKENS_ORANGE=130000 ;;
  *) THRESHOLD_TOKENS_ORANGE=75000 ;;
esac
# The family anchor above is a fixed number; the model's real window is not. On a
# model whose window is no larger than its anchor, red would sit at or beyond the
# wall, so the bar could never redden and the checkpoint would never be
# signalled: the warning silently off precisely when it matters. Where the
# payload reports the window, cap the anchor so red (4/3 x orange) lands AT or
# inside the wall rather than past it. With a binding cap red is the window
# exactly, give or take the 1-2 tokens the two integer divisions truncate.
#
# At these anchors the cap binds only below a ~133k (Sonnet) / ~173k (Opus)
# window, which no current model has -- it is defence-in-depth, not load-bearing.
# It WAS load-bearing under the previous 200k Opus anchor, which sat exactly at a
# non-1M Opus's wall; lowering the anchor removed that case rather than the cap.
context_window_size=$(echo "$input" | jq -r '.context_window.context_window_size // empty')
context_window_size="${context_window_size//[[:cntrl:]]/}"
case "$context_window_size" in ''|*[!0-9]*) context_window_size=0 ;; esac
if [ "$context_window_size" -gt 0 ]; then
  window_cap=$(( context_window_size * 3 / 4 ))
  if [ "$window_cap" -gt 0 ] && [ "$window_cap" -lt "$THRESHOLD_TOKENS_ORANGE" ]; then
    THRESHOLD_TOKENS_ORANGE=$window_cap
  fi
fi

# Yellow, red and the bar reference hold their original ratios to orange (2/3,
# 4/3, and reference == red), so the 75k fallback reproduces the previous
# 50k/75k/100k ladder exactly and every other tier stays ordered.
THRESHOLD_TOKENS_YELLOW=$(( THRESHOLD_TOKENS_ORANGE * 2 / 3 ))
THRESHOLD_TOKENS_RED=$(( THRESHOLD_TOKENS_ORANGE * 4 / 3 ))
BAR_REFERENCE_TOKENS=$THRESHOLD_TOKENS_RED

# Reasoning effort ("low"/"medium"/"high"/"xhigh"/"max") is only present on
# models that support it, so it renders next to the model name only when the
# field exists -- absent on a non-reasoning model, it silently disappears
# rather than showing a stale or blank level.
effort_level=$(echo "$input" | jq -r '.effort.level // empty')
effort_level="${effort_level//[[:cntrl:]]/}"

tokens_used=$(echo "$input" | jq -r '.context_window.total_input_tokens // empty')
tokens_used="${tokens_used//[[:cntrl:]]/}"

# --- Weekly rate-limit window --------------------------------------------
# Deliberately a PERCENTAGE, not a token count. Claude Code exposes weekly
# quota consumption as `used_percentage` only -- there is no field giving a
# token allowance or a remaining-token figure -- so a "tokens left" number
# could only be produced by inventing a denominator and would look
# authoritative while being made up. The percentage is the real measurement;
# it answers the same question ("how much of the week is left") honestly.
week_used_pct=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
week_used_pct="${week_used_pct//[[:cntrl:]]/}"
week_resets_at=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')
week_resets_at="${week_resets_at//[[:cntrl:]]/}"

session_id=$(echo "$input" | jq -r '.session_id // empty')
session_id="${session_id//[[:cntrl:]]/}"
# Restricted to a filesystem-safe charset before it ever touches a path --
# this value comes straight from the JSON payload, so an unsanitized
# session_id containing e.g. "../" could otherwise escape statusline-state/.
session_id_safe=$(printf '%s' "$session_id" | tr -cd 'A-Za-z0-9_-')

# --- git-guard quiet indicator --------------------------------------------
# Mirrors git-guard's own test (hooks/git-guard.sh, quiet_allows): quiet only
# when $HOME is set, the session_id fullmatches [A-Za-z0-9-]{1,128}, and the
# flag is a regular file. The id is validated on the RAW payload value, not the
# stripped ones above -- stripping turns an id git-guard rejects into one whose
# flag may exist, and the segment would then claim a quiet git-guard ignores.
QUIET_STATE_SUBPATH=".claude/hooks/state/git-guard-quiet"
quiet_session_id=$(echo "$input" | jq -r '.session_id | select(type == "string" and test("\\A[A-Za-z0-9-]{1,128}\\z"))')
is_git_guard_quiet=0
if [ -n "${HOME:-}" ] && [ -n "$quiet_session_id" ] &&
   [ -f "$HOME/$QUIET_STATE_SUBPATH/$quiet_session_id" ]; then
  is_git_guard_quiet=1
fi

cu_input=$(echo "$input" | jq -r '.context_window.current_usage.input_tokens // empty')
cu_input="${cu_input//[[:cntrl:]]/}"
cu_output=$(echo "$input" | jq -r '.context_window.current_usage.output_tokens // empty')
cu_output="${cu_output//[[:cntrl:]]/}"
cu_cache_write=$(echo "$input" | jq -r '.context_window.current_usage.cache_creation_input_tokens // empty')
cu_cache_write="${cu_cache_write//[[:cntrl:]]/}"
cu_cache_read=$(echo "$input" | jq -r '.context_window.current_usage.cache_read_input_tokens // empty')
cu_cache_read="${cu_cache_read//[[:cntrl:]]/}"

# --- Per-session running token total -------------------------------------
# Keyed by session_id so concurrent Claude Code sessions each keep their own
# counter (see the Parallel-Agent Invariants in CLAUDE.md -- multiple
# sessions can genuinely run at once from different worktrees). "New API
# call" is detected by diffing the four current_usage numbers against the
# last-seen set rather than prompt_id: a single prompt can trigger several
# internal API calls (tool-use loops), all sharing one prompt_id, and keying
# on that would silently drop every call but the last one from the total.
STATE_DIR="$HOME/.claude/statusline-state"
mkdir -p "$STATE_DIR" 2>/dev/null

# --- State file format ----------------------------------------------------
# Two lines: the usage signature, then the running total. Plain text rather
# than JSON specifically so it can be read with the `read` BUILTIN. The JSON
# form cost two jq forks (~8ms measured) on every render, and that is what made
# a prompt-safe lock unworkable below: a critical section long enough to fork
# jq cannot serialise several waiting renders inside any delay a prompt can
# absorb. Reading fork-free brings the whole locked section to roughly one mv.
#
# Anything not matching the shape written here is treated as absent rather than
# trusted, which also handles the one-time migration from the old .json file:
# its single line fails the signature charset test, so the counter restarts
# from the current call. Legacy session-*.json files are inert leftovers.
read_session_state() { # $1 state file -> sets $state_sig / $state_cum
  state_sig=""
  state_cum=0
  [ -f "$1" ] || return 0
  local f_sig="" f_cum=""
  # No `|| f_var=""` fallbacks: `read` returns non-zero at EOF on a final line
  # with no trailing newline even though it assigned the value, so treating that
  # status as failure would discard a total this script had written correctly.
  # Both values are charset-validated below, which is the real guard.
  { read -r f_sig; read -r f_cum; } <"$1" 2>/dev/null
  case "$f_sig" in ''|*[!0-9:]*) f_sig="" ;; esac
  case "$f_cum" in ''|*[!0-9]*) f_cum=0 ;; esac
  state_sig="$f_sig"
  state_cum="$f_cum"
}

# --- Serialising the read-modify-write ------------------------------------
# The total is read, incremented, and written back. Two renders that overlap
# both read the same starting value and the later write erases the earlier: a
# LOST UPDATE. The atomic mv below does not prevent this and never did -- that
# guards a torn READ, which is a different failure. Conflating the two is what
# left this open. Measured before fixing: 20 concurrent renders against a
# seeded 200 stored 1213, the seed plus exactly one writer.
#
# mkdir is the lock primitive. It is atomic on every POSIX filesystem and needs
# no flock, which macOS does not ship. The holder's PID is recorded inside so a
# lock orphaned by a killed render can be cleared instead of wedging the
# counter for the rest of the session.
#
# Failing to acquire is NOT an error. This is a cosmetic counter on a line that
# re-renders constantly, so no total is worth a stalled prompt. On timeout the
# update is skipped -- and skipping is usually deferral rather than loss: the
# signature is not stored either, so the next render sees the same unrecorded
# usage and tries again. It is only a real loss when usage moves on before any
# retry wins the lock, which needs sustained contention to happen at all.
# Sized against measurement, not arithmetic. Worst case is ATTEMPTS *
# (LOCK_SLEEP + one fork of /bin/sleep), and the FORK dominates: at ~9ms it
# makes each attempt cost ~19ms, so the interval is nearly irrelevant.
# Change ATTEMPTS, not LOCK_SLEEP.
#
# 20 gives a ~390ms ceiling, deliberately above the ~314ms measured for 20
# concurrent renders of one session to drain. A budget below the drain time does
# not degrade gracefully -- it structurally guarantees the last waiters give up.
# Tried and rejected: 10 attempts (~190ms) looked like the safer prompt-latency
# choice and made the concurrency test fail every run, at 387-495 of 510.
#
# The ceiling is only ever paid in full by a render that never acquires, and
# that render skips its update rather than blocking anything downstream. An
# uncontended render is ~65-78ms and takes the lock on the first attempt.
LOCK_ATTEMPTS=20
LOCK_SLEEP=0.01
LOCK_STALE_MINUTES=1

# Clears a lock whose owner is provably gone. Called ONCE before the spin, not
# per attempt: the age branch forks `find`, and doing that on every iteration
# stretched the give-up ceiling from ~200ms to a measured 455ms -- a stall a
# prompt cannot absorb, to re-answer a question whose answer cannot change
# while we hold still. A holder that dies mid-spin is simply cleared by the
# next render, which is soon and costs nothing.
# Breaking a stale lock must be ATOMIC with respect to whoever takes it next.
# `rm -rf "$lock"` is not, and that is a lost update in its own right: several
# renders can each judge the same lock stale, and a removal that lands after
# another render has legitimately acquired the lock deletes a LIVE lock. The
# mechanism built to prevent lost updates then causes them. Reproduced at 20
# concurrent renders against a planted stale lock.
#
# The lock is renamed away instead. rename() is atomic, so exactly one breaker
# wins and the losers get ENOENT and carry on. Crucially the winner only ever
# deletes the directory it captured, never the live path. It then confirms the
# capture is the lock it judged -- a fresh holder may have taken the lock
# between the judgement and the rename -- and puts it back on a mismatch rather
# than destroying a live lock.
#
# Residual window, deliberately accepted: if the restore fails because a newer
# lock already exists at the path, the captured directory is dropped. That
# needs two breakers and a new holder to interleave within two syscalls, and
# the cost is one wrong cosmetic total that self-heals next render. Closing it
# properly needs a compare-and-swap the filesystem does not offer.
# The verification must test WHATEVER JUSTIFIED THE BREAK, not merely something
# about the capture. An earlier version justified a break by AGE and then
# verified by PID: a lock released and re-taken in between passed the PID check
# and a live lock was deleted. `mv` preserves mtime, so the age of a captured
# directory is still the age that was judged -- which is what makes verifying on
# the capture sound for both modes.
# CAREFUL: `mv dirA dirB` is not "rename or fail" when dirB exists -- the mv
# utility moves dirA *inside* dirB and reports success. Every use of mv on a
# directory here has to account for that, and an earlier version did not: its
# restore could never fail, so its `|| rm -rf` was dead code, and a leftover
# grave could end up buried inside a live lock, putting the grave's pid file at
# the live lock's path and making the true owner fail its own ownership check.
break_lock_verified() { # $1 dir, $2 mode: "age" | "pid:<expected>"
  local lock="$1" mode="$2" grave="$1.dead.$$" captured="" verified=1
  # Fail closed on a leftover grave rather than nesting the capture inside it.
  [ -e "$grave" ] && return 0
  mv "$lock" "$grave" 2>/dev/null || return 0
  case "$mode" in
    age)
      [ -n "$(find "$grave" -maxdepth 0 -mmin "+$LOCK_STALE_MINUTES" 2>/dev/null)" ] && verified=0
      ;;
    pid:*)
      [ -r "$grave/pid" ] && read -r captured <"$grave/pid" 2>/dev/null
      [ "$captured" = "${mode#pid:}" ] && verified=0
      ;;
  esac
  if [ "$verified" -eq 0 ]; then
    rm -rf "$grave" 2>/dev/null
    return 0
  fi
  # Not what we judged: a fresh holder took it in between, so put it back.
  # Restored with mkdir, NOT `mv "$grave" "$lock"`. mkdir is atomic and fails
  # when the path is taken, which is precisely the test wanted here -- whereas
  # mv would nest the capture inside whatever now holds the path. Recreating
  # rather than renaming resets the lock's mtime; that only delays a future
  # age-based break, which is the safe direction.
  if mkdir "$lock" 2>/dev/null; then
    [ -r "$grave/pid" ] && cp "$grave/pid" "$lock/pid" 2>/dev/null
  fi
  rm -rf "$grave" 2>/dev/null
  return 0
}

acquire_break_lock() { # $1 breaker dir -> 0 acquired, 1 someone else is breaking
  mkdir "$1" 2>/dev/null || return 1
  printf '%s\n' "$$" >"$1/pid" 2>/dev/null
  return 0
}

# Releases only a lock this process still owns -- used for BOTH the state lock
# and the breaker lock. If ours was broken and re-taken while we held it,
# removing it would evict a live holder: the same eviction bug, at the other end
# of the lock's life. The breaker lock originally released unconditionally,
# which let two renders hold it at once and defeated the serialisation that is
# the entire point of it.
release_lock_if_owned() { # $1 lock dir
  local holder=""
  [ -r "$1/pid" ] && read -r holder <"$1/pid" 2>/dev/null
  [ "$holder" = "$$" ] && rm -rf "$1" 2>/dev/null
  return 0
}

# Clears a breaker lock orphaned by a killed render. There is no third lock to
# serialise this with, so the atomic capture IS the protection -- and it is
# verified by age, the same property that justified it.
break_aged_breaker() { # $1 breaker dir
  [ -d "$1" ] || return 0
  [ -n "$(find "$1" -maxdepth 0 -mmin "+$LOCK_STALE_MINUTES" 2>/dev/null)" ] || return 0
  break_lock_verified "$1" "age"
}

# Last-resort backstop for a lock whose PID looks alive but is not its owner:
# PIDs are reused after wraparound, and kill -0 cannot tell a reused PID from
# the original holder, so without this a stale lock would wedge that session's
# counter permanently and silently. Run only after the spin is exhausted, never
# per attempt -- it forks `find`, and the contended path is exactly where that
# cost is least affordable. The counter self-heals on the following render.
force_break_aged_lock() { # $1 lock dir
  local lock="$1" breaker="$1.break"
  # Clear a breaker orphaned by a killed render first -- while one stands, no
  # render can break anything, so this is what keeps a wedge recoverable.
  break_aged_breaker "$breaker"
  [ -d "$lock" ] || return 0
  acquire_break_lock "$breaker" || return 0
  # Judge age INSIDE the breaker lock, and break on that same property. The
  # first version judged age out here and then verified the capture by PID, so
  # a lock released and re-taken in between passed the check and a LIVE lock was
  # deleted. Age is the justification, so age is what must be re-checked.
  [ -n "$(find "$lock" -maxdepth 0 -mmin "+$LOCK_STALE_MINUTES" 2>/dev/null)" ] &&
    break_lock_verified "$lock" "age"
  release_lock_if_owned "$breaker"
  return 0
}

# Only ONE render may attempt a break, serialised by a second mkdir lock.
# Atomic renaming alone is not enough: twenty renders each judge the same lock
# stale, and each then acts on a judgement that is already out of date, so one
# captures a lock a different render legitimately acquired microseconds earlier.
# Measured with renaming but no serialisation: 4 runs in 10 still lost updates.
# Serialising removes the stampede entirely. The single breaker's own
# judge-then-rename window remains, and is what break_lock_verified's
# verification covers.
#
# A breaker lock orphaned by a killed render would disable breaking for that
# session; force_break_aged_lock clears it on age, off the contended path.
clear_stale_lock() { # $1 lock dir
  local lock="$1" holder="" breaker="$1.break"
  [ -d "$lock" ] || return 0
  acquire_break_lock "$breaker" || return 0
  # Re-read INSIDE the breaker lock: a judgement made before serialising is
  # exactly the out-of-date judgement this function exists to avoid acting on.
  #
  # No `|| holder=""` on failure: `read` returns non-zero at EOF on a file with
  # no trailing newline while still having assigned the value, so treating its
  # exit status as "nothing was read" discards a perfectly good PID. That is
  # exactly the bug this line replaces -- it made the whole PID check dead code
  # and sent every stale lock down the slow age path instead.
  [ -r "$lock/pid" ] && read -r holder <"$lock/pid" 2>/dev/null
  case "$holder" in
    ''|*[!0-9]*)
      # No usable PID: the holder either died between mkdir and the pid write,
      # or the file is corrupt. Neither can be tested with kill -0, so fall back
      # to age -- a lock older than a minute cannot belong to a live render,
      # which finishes in milliseconds. Deliberately NOT cleared when it is
      # merely young and pid-less: that is the normal, microseconds-long window
      # of a healthy holder, and breaking it would reintroduce the lost update.
      [ -n "$(find "$lock" -maxdepth 0 -mmin "+$LOCK_STALE_MINUTES" 2>/dev/null)" ] &&
        break_lock_verified "$lock" "age"
      ;;
    *)
      # kill -0 tests for existence only; it sends no signal. A PID that looks
      # alive is left alone here; force_break_aged_lock covers PID reuse after
      # the spin, where the extra fork is affordable.
      kill -0 "$holder" 2>/dev/null || break_lock_verified "$lock" "pid:$holder"
      ;;
  esac
  release_lock_if_owned "$breaker"
  return 0
}

acquire_state_lock() { # $1 lock dir -> 0 acquired, 1 gave up
  local lock="$1" attempt=0
  clear_stale_lock "$lock"
  while [ "$attempt" -lt "$LOCK_ATTEMPTS" ]; do
    # Trailing newline matters: it is what lets a reader's `read` succeed
    # rather than report EOF on the last line.
    if mkdir "$lock" 2>/dev/null; then
      printf '%s\n' "$$" >"$lock/pid" 2>/dev/null
      return 0
    fi
    attempt=$((attempt + 1))
    sleep "$LOCK_SLEEP" 2>/dev/null
  done
  # A lock this persistent may be held by a reused PID that kill -0 cannot
  # distinguish from its original owner. Break it on age here, off the
  # contended path, so the next render acquires normally.
  force_break_aged_lock "$lock"
  return 1
}

cum_tokens=0

if [ -n "$session_id_safe" ] && [ -d "$STATE_DIR" ]; then
  session_state_file="$STATE_DIR/session-${session_id_safe}.state"
  read_session_state "$session_state_file"
  prev_sig="$state_sig"
  cum_tokens="$state_cum"

  have_usage=false
  if [ -n "$cu_input" ] || [ -n "$cu_output" ] || [ -n "$cu_cache_write" ] || [ -n "$cu_cache_read" ]; then
    have_usage=true
  fi

  if [ "$have_usage" = "true" ]; then
    sig="${cu_input:-0}:${cu_output:-0}:${cu_cache_write:-0}:${cu_cache_read:-0}"
    if [ "$sig" != "$prev_sig" ]; then
      # Σ counts input + output ONLY. Cache reads/writes are deliberately
      # excluded: they dominate raw token flow by two orders of magnitude
      # (this account's own stats show ~2.7B cache-read against ~13M output
      # on a single model), so folding them in would swamp the figure and
      # stop it tracking actual conversation volume. Note this differs from
      # $sig above, which still fingerprints all four fields -- that is for
      # detecting a new API call, not for measuring one.
      #
      # Computed BEFORE the lock: it depends only on the payload, and every
      # instruction inside the critical section is one every other render is
      # waiting through.
      call_tokens=$(awk -v a="${cu_input:-0}" -v b="${cu_output:-0}" 'BEGIN { printf "%d", a + b }')
      case "$call_tokens" in ''|*[!0-9]*) call_tokens=0 ;; esac

      lock_dir="$STATE_DIR/.session-${session_id_safe}.lock"
      if acquire_state_lock "$lock_dir"; then
        # Re-read INSIDE the lock. Holding the lock while adding to a value
        # read outside it leaves the race exactly as it was -- the read and the
        # write have to be one indivisible step, and the earlier read was only
        # ever for display.
        read_session_state "$session_state_file"
        cum_tokens="$state_cum"
        # A concurrent render may have recorded this very call while we waited.
        if [ "$sig" != "$state_sig" ]; then
          cum_tokens=$((state_cum + call_tokens))
          # Atomic write: a reader must never see a half-written file. Writing
          # to a per-process temp name then `mv`-ing into place guarantees that
          # -- rename within a directory is a single filesystem operation,
          # never a partial one. This is separate from the lock above: the lock
          # is what makes the update not get lost, the rename is what makes it
          # not get read torn.
          session_tmp="$STATE_DIR/.session-${session_id_safe}.$$.tmp"
          if printf '%s\n%s\n' "$sig" "$cum_tokens" >"$session_tmp" 2>/dev/null; then
            mv -f "$session_tmp" "$session_state_file" 2>/dev/null
          else
            rm -f "$session_tmp" 2>/dev/null
          fi
        fi
        release_lock_if_owned "$lock_dir"
      fi
    fi
  fi
fi

if [ -n "$model_name" ]; then
  if [ -n "$effort_level" ]; then
    # " (" + ")" is 3 cells.
    push_claude_segment "${ORANGE}${model_name}${RESET}${DIM} (${effort_level})${RESET}" \
                        $((${#model_name} + 3 + ${#effort_level}))
  else
    push_claude_segment "${ORANGE}${model_name}${RESET}" "${#model_name}"
  fi
fi

if [ -n "$tokens_used" ]; then
  # Colour tier and fill fraction share the same derived reference (see the
  # bar constants above), so a full bar and a red bar mean the same thing.
  bar_tier=$(awk -v n="$tokens_used" -v y="$THRESHOLD_TOKENS_YELLOW" -v o="$THRESHOLD_TOKENS_ORANGE" -v r="$THRESHOLD_TOKENS_RED" \
    'BEGIN { n += 0; if (n < y) print "green"; else if (n < o) print "yellow"; else if (n < r) print "orange"; else print "red" }')
  case "$bar_tier" in
    green)  bar_color="$GREEN" ;;
    yellow) bar_color="$YELLOW" ;;
    orange) bar_color="$ORANGE" ;;
    *)      bar_color="$RED" ;;
  esac
  bar_filled=$(awk -v n="$tokens_used" -v d="$BAR_REFERENCE_TOKENS" -v w="$BAR_WIDTH" \
    'BEGIN { if (d <= 0) { print 0; exit } f = (n / d) * w; if (f < 0) f = 0; if (f > w) f = w; printf "%d", f + 0.5 }')
  # Guards the bash arithmetic just below: an unexpected (non-integer) awk
  # result must degrade to "no bar" rather than throw a syntax error that
  # would abort the script and blank the whole status line.
  case "$bar_filled" in ''|*[!0-9]*) bar_filled=0 ;; esac
  bar_empty=$((BAR_WIDTH - bar_filled))
  # Built with a loop, not `printf '%*s' | tr`: BSD tr (macOS) does not
  # reliably map a single-byte space onto a multi-byte UTF-8 replacement
  # character, so that trick would risk corrupting the bar glyphs here.
  bar=""
  i=0
  while [ $i -lt "$bar_filled" ]; do
    bar="${bar}${BAR_FILL}"
    i=$((i + 1))
  done
  i=0
  while [ $i -lt "$bar_empty" ]; do
    bar="${bar}${BAR_EMPTY}"
    i=$((i + 1))
  done
  tokens_fmt=$(format_k "$tokens_used")
  # The bar is exactly BAR_WIDTH glyphs regardless of fill, plus a space.
  push_claude_segment "${bar_color}${bar} ${tokens_fmt}${RESET}" \
                      $((BAR_WIDTH + 1 + ${#tokens_fmt}))
fi

if [ -n "$session_id_safe" ]; then
  cum_fmt=$(format_k "$cum_tokens")
  push_claude_segment "${CYAN}${SIGMA} ${cum_fmt}${RESET}" $((2 + ${#cum_fmt}))
fi

# Weekly quota: "⏱ 63% used · resets 2d 4h". The countdown is appended only
# when resets_at parses to a future instant -- a missing, malformed, or
# already-elapsed timestamp degrades to the bare percentage rather than
# showing a stale or negative duration.
if [ -n "$week_used_pct" ]; then
  week_pct_fmt=$(awk -v p="$week_used_pct" 'BEGIN { printf "%d", p + 0.5 }' 2>/dev/null)
  case "$week_pct_fmt" in ''|*[!0-9]*) week_pct_fmt="" ;; esac
  if [ -n "$week_pct_fmt" ]; then
    week_text="${CLOCK_ICON} ${week_pct_fmt}% used"
    # CLOCK_ICON + space + "% used" is 8 cells around the percentage itself.
    week_width=$((8 + ${#week_pct_fmt}))
    if [ -n "$week_resets_at" ]; then
      reset_epoch=$(to_epoch "$week_resets_at")
      case "$reset_epoch" in ''|*[!0-9]*) reset_epoch="" ;; esac
      if [ -n "$reset_epoch" ]; then
        now_epoch=$(date -u '+%s' 2>/dev/null)
        case "$now_epoch" in ''|*[!0-9]*) now_epoch="" ;; esac
        if [ -n "$now_epoch" ] && [ "$reset_epoch" -gt "$now_epoch" ]; then
          # Bound to a variable rather than inlined so its width can be counted;
          # format_duration is not re-run, which would risk a different answer.
          week_duration=$(format_duration $((reset_epoch - now_epoch)))
          week_text="${week_text} · resets ${week_duration}"
          # " · resets " is 10 cells.
          week_width=$((week_width + 10 + ${#week_duration}))
        fi
      fi
    fi
    push_claude_segment "${PURPLE}${week_text}${RESET}" "$week_width"
  fi
fi

# Which hooks are switched off, from the dashboard's own check (hooks/dashboard/switch_status.py): its first
# line is git-guard's state, its second the segment text. git-guard: on / quiet appear only when that check
# finds git-guard on, in both quiet states so "off" is visibly off rather than indistinguishable from a
# missing segment; they are omitted when there is no session to look up. Any other answer is "unknown".
hooks_dir="${BASH_SOURCE[0]}"
case "$hooks_dir" in */*) hooks_dir="${hooks_dir%/*}/hooks" ;; *) hooks_dir="hooks" ;; esac
switch_out=$(/usr/bin/python3 -I -X pycache_prefix="$hooks_dir/state/pycache" \
  "$hooks_dir/dashboard/switch_status.py" </dev/null) || switch_out=""
git_guard_state="${switch_out%%$'\n'*}"
switch_text="${switch_out#"$git_guard_state"}"
switch_text="${switch_text//[[:cntrl:]]/}"
case "$git_guard_state" in
  running|switched-off|not-running|blocking) ;;
  *) git_guard_state=unknown; switch_text="hook switches: unknown" ;;
esac
[ -n "$switch_text" ] && push_claude_segment "${YELLOW}${switch_text}${RESET}" "${#switch_text}"
[ "$git_guard_state" = not-running ] && push_claude_segment "${YELLOW}git-guard: may not be running${RESET}" 29
if [ -n "$session_id" ] && [ "$git_guard_state" = running ]; then
  if [ "$is_git_guard_quiet" -eq 1 ]; then
    push_claude_segment "${YELLOW}git-guard: quiet${RESET}" 16
  else
    push_claude_segment "${DIM}git-guard: on${RESET}" 13
  fi
fi

# --- Packing the segments onto lines ------------------------------------------
# Segments are packed greedily up to the terminal width, and a break is only
# ever taken AT a separator. That is what keeps a line from ending in the middle
# of an escape sequence: the loop never inspects or splits a segment's interior,
# so there is no index at which it could cut one.
#
# Width is TRACKED as each segment is built rather than measured here. Measuring
# would mean stripping the colour codes back out and then deciding how many
# cells a glyph like the stopwatch or the box-drawing bar occupies -- a question
# with no correct answer without a character-width table, in a script that
# re-renders on every message. Every glyph is instead counted as one cell; a
# terminal that draws one wider overflows by exactly that much, which is the
# accepted cost. WRAP_SAFETY_MARGIN absorbs the interface's own padding.
#
# COLUMNS is the only usable width signal: Claude Code captures stdout, so tput
# and every language-level probe read a pipe rather than a terminal. It is not
# trustworthy on its own either -- a non-interactive shell reports 0 -- so
# anything that is not a positive integer disables wrapping and restores the
# previous single-line behaviour. A bad width costs the feature, never the line.
WRAP_SAFETY_MARGIN=2
# Below this there is no width worth packing into, and wrapping is skipped.
WRAP_MIN_WIDTH=12

# There is deliberately no maximum line count. An earlier version capped it at 4
# and that cap was the only thing reintroducing overflow: once the git prompt was
# split into its own segments, six segments could not fit in four rows, and every
# width from 24 to 52 cells overflowed by sharing the remainder onto the last
# row. The count needs no cap because it is already bounded -- a segment starts a
# new row only when it does not fit on the current one, so the row count can
# never exceed the number of segments, which is at most ten.

wrap_at=0
case "${COLUMNS:-}" in
  ''|*[!0-9]*) ;;
  # More than 15 digits is already an absurd terminal width and, unfiltered,
  # reaches bash's signed 64-bit arithmetic below -- which prints "integer
  # expression expected" or "number truncated" to stderr instead of quietly
  # declining to wrap like every other degenerate value does.
  ????????????????*) ;;
  *) [ "$COLUMNS" -gt 0 ] && wrap_at=$((COLUMNS - WRAP_SAFETY_MARGIN)) ;;
esac
[ "$wrap_at" -lt "$WRAP_MIN_WIDTH" ] && wrap_at=0

# Each segment already carries its own colour + reset, so a separator gets its
# own dim colour rather than wrapping the whole line -- nesting DIM outside a
# segment's own RESET would just get cancelled by that inner RESET and stop
# applying to anything after the first segment.
#
# Segment 0 has no separator and always opens the first line, so the loop can
# start with an empty line and treat every segment identically.
line=""
line_width=0
i=0
while [ $i -lt ${#seg_text[@]} ]; do
  if [ $i -gt 0 ] && [ "$wrap_at" -gt 0 ] &&
     [ $((line_width + seg_sep_width[i] + seg_width[i])) -gt "$wrap_at" ]; then
    # A segment wider than the whole terminal still starts its own line and is
    # emitted intact -- breaking it is what the escape-sequence guarantee forbids.
    printf '%s\n' "$line"
    line="${seg_text[$i]}"
    line_width=${seg_width[$i]}
  else
    line="${line}${seg_sep[$i]}${seg_text[$i]}"
    line_width=$((line_width + seg_sep_width[i] + seg_width[i]))
  fi
  i=$((i + 1))
done

printf '%s' "$line"
