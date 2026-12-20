#!/usr/bin/env bash
# statusline-command.switches.test.sh -- what the status line says about switched-off hooks.
#
# Spec: docs/features/hook-switch-visibility.md, "Contract 3 -- the status line". The status line asks
# hooks/dashboard/switch_status.py (the dashboard's own check) and shows one amber segment about switched-off
# hooks, and shows "git-guard: on" / "git-guard: quiet" only when that check finds git-guard on.
#
# Every case runs a COPY of the script from a throwaway folder, beside copies of settings.json and of hooks/
# without state/, so the helper judges only that copy and never a real note under any hooks/state/. It runs
# the real script on every case; the scenarios that need a fault build it in the copy (a launcher that is not
# executable, a settings.json that is not JSON, a stub helper) and never in the checkout.
#
# Each scenario that says "once with quiet mode on and once with it off" is run for both: quiet mode on is a
# session whose flag was written by the real git-quiet-toggle.sh, off is a session with no flag.
#
# What the suite never does: touch ~/.claude, write a real note, or leave a process behind. Process-group
# cases run the script in its own group and clean up on every path (the EXIT trap), and the suite ends by
# asking ps whether anything of its own is still running.
#
# Run: bash statusline-command.switches.test.sh
# This suite has no script of the same name, so the commit guard does not run it: run it by hand before a
# commit that touches the status line, its helper or hooks/dashboard/hook_state.py.
set -u
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
PY=/usr/bin/python3

pass=0; fail=0
ok()  { printf 'ok   - %s\n' "$1"; pass=$((pass+1)); }
bad() { printf 'FAIL - %s\n' "$1"; fail=$((fail+1)); }

WORK="$(mktemp -d)"
PGIDS="" # process groups to kill on the way out, whatever happened
cleanup() {
  local group
  for group in $PGIDS; do kill -KILL -- "-$group" 2>/dev/null; done
  rm -rf "$WORK"
}
trap cleanup EXIT

# --- the copy every case runs from -----------------------------------------------------------------------
BASE="$WORK/base"
mkdir -p "$BASE/hooks"
cp "$SRC_DIR/statusline-command.sh" "$SRC_DIR/settings.json" "$BASE/"
(cd "$SRC_DIR/hooks" && tar -cf - --exclude ./state --exclude __pycache__ .) | (cd "$BASE/hooks" && tar -xf -)
# SWITCH_STATUS_UNDER_TEST=<path to a switch_status.py> and STATUSLINE_UNDER_TEST=<path to a
# statusline-command.sh> run a different helper or script, to falsify this suite against a broken copy.
if [ -n "${SWITCH_STATUS_UNDER_TEST:-}" ]; then cp "$SWITCH_STATUS_UNDER_TEST" "$BASE/hooks/dashboard/switch_status.py"; fi
if [ -n "${STATUSLINE_UNDER_TEST:-}" ]; then cp "$STATUSLINE_UNDER_TEST" "$BASE/statusline-command.sh"; fi

TREE_COUNT=0
T=""
fresh() { # sets T to a new copy of the base
  TREE_COUNT=$((TREE_COUNT + 1))
  T="$WORK/t$TREE_COUNT"
  cp -R "$BASE" "$T"
}

QH="$WORK/home"  # stands in for $HOME: the quiet flags live under it
mkdir -p "$QH"
QSESS=sess-quiet
PSESS=sess-plain
printf '{"prompt":"git-guard quiet","session_id":"%s"}' "$QSESS" | HOME="$QH" bash "$BASE/hooks/git-quiet-toggle.sh" >/dev/null
if [ -f "$QH/.claude/hooks/state/git-guard-quiet/$QSESS" ]; then
  ok "the real toggle hook wrote the quiet flag the quiet-on cases read"
else
  bad "the toggle hook did not write the quiet flag -- every quiet-on case below is void"
fi

C_YELLOW=$'\033[0;33m'
C_DIM=$'\033[2m'
C_RESET=$'\033[0m'

# --- rendering and reading --------------------------------------------------------------------------------
RENDER_TZ=UTC
RENDER_COLUMNS=400
OUT=""; ERR=""; RC=0
payload_with() { printf '{"cwd":"/tmp","session_id":"%s"}' "$1"; }
PAYLOAD_NOSESS='{"cwd":"/tmp"}'

render_tree() { # $1 tree  $2 payload -> OUT ERR RC
  printf '%s' "$2" | HOME="$QH" TZ="$RENDER_TZ" COLUMNS="$RENDER_COLUMNS" bash "$1/statusline-command.sh" \
    >"$WORK/out" 2>"$WORK/err"
  RC=$?
  OUT="$(cat "$WORK/out")"
  ERR="$(cat "$WORK/err")"
}

plain() { printf '%s' "$1" | sed $'s/\033\\[[0-9;]*[A-Za-z]//g'; }

# True when the text is one whole segment of the bar (the segments are joined by " | " drawn as the box glyph).
SEP=" $(printf '\xe2\x94\x82') "
has_segment() { # $1 plain bar  $2 segment text
  case "$1${SEP}" in *"${SEP}$2${SEP}"*) return 0 ;; esac
  return 1
}

# True when the bar carries any switch segment (every text the contract can give except the git-guard warning).
has_switch_segment() {
  case "$1" in
    *"hooks off"*|*"kept off"*|*"off until"*|*"all switchable hooks"*|*"hook launcher"*|*"hook switches"*) return 0 ;;
  esac
  return 1
}

git_segment() { # prints which git-guard segment the bar carries: on, quiet, warn, none, or several
  local found="" word
  case "$1" in *"git-guard: quiet"*) found="$found quiet" ;; esac
  case "$1" in *"git-guard: on"*) found="$found on" ;; esac
  case "$1" in *"git-guard: may not be running"*) found="$found warn" ;; esac
  found="${found# }"
  case "$found" in
    "") word=none ;;
    *" "*) word="several($found)" ;;
    *) word="$found" ;;
  esac
  printf '%s' "$word"
}

# Checks one render: the switch segment ("NONE" or its exact text) and the git-guard segment
# (running = on or quiet by mode, warn, or none).
check_bar() { # $1 label  $2 raw bar  $3 want switch  $4 want git  $5 mode (quiet|plain)
  local p g want
  p="$(plain "$2")"
  if [ "$3" = NONE ]; then
    if has_switch_segment "$p"; then bad "$1: expected no switch segment: $p"; return; fi
  elif ! has_segment "$p" "$3"; then
    bad "$1: expected the segment '$3' in: $p"; return
  fi
  g="$(git_segment "$p")"
  case "$4:$5" in
    running:quiet) want=quiet ;;
    running:plain) want=on ;;
    *) want="$4" ;;
  esac
  if [ "$g" != "$want" ]; then bad "$1: expected git-guard segment '$want', saw '$g' in: $p"; return; fi
  ok "$1"
}

# Runs the bar for a session with quiet mode on and for one with it off, checking both.
both_modes() { # $1 label  $2 tree  $3 want switch  $4 want git
  local sess mode
  for mode in quiet plain; do
    if [ "$mode" = quiet ]; then sess=$QSESS; else sess=$PSESS; fi
    render_tree "$2" "$(payload_with "$sess")"
    check_bar "$1 [quiet mode $([ "$mode" = quiet ] && echo on || echo off)]" "$OUT" "$3" "$4" "$mode"
  done
}

# --- building faults --------------------------------------------------------------------------------------
NOW=$(date +%s)
E_ALL=$(( NOW / 60 * 60 + 7200 )) # a whole minute, two hours ahead
tz_for() { # $1 epoch (a whole minute)  $2 hour  $3 minute -> a POSIX TZ under which the epoch reads so
  local s=$(( $1 % 86400 )) want=$(( $2 * 3600 + $3 * 60 )) d sign a
  d=$(( (want - s + 86400) % 86400 ))
  [ "$d" -gt 43200 ] && d=$(( d - 86400 ))
  if [ "$d" -ge 0 ]; then sign=-; a=$d; else sign=+; a=$(( -d )); fi
  printf 'XXX%s%d:%02d' "$sign" $(( a / 3600 )) $(( a % 3600 / 60 ))
}
TZ_ALL="$(tz_for "$E_ALL" 16 10)"
shown="$(TZ="$TZ_ALL" date -r "$E_ALL" +%H:%M)"
[ "$shown" = "16:10" ] || { bad "fixture check: TZ $TZ_ALL shows $shown, not 16:10"; }

note() { # $1 tree  $2 name  $3 text
  mkdir -p "$1/hooks/state/switches"
  printf '%s\n' "$3" > "$1/hooks/state/switches/$2"
  chmod 600 "$1/hooks/state/switches/$2"
}
until_note() { note "$1" "$2" "until $3"; } # $3 is an epoch
mins() { printf '%s' $(( E_ALL + $1 * 60 )); } # an epoch this many minutes from the all-off time

jq_settings() { # $1 tree  $2 jq filter
  /usr/bin/jq "$2" "$1/settings.json" > "$1/settings.new" && mv "$1/settings.new" "$1/settings.json"
}
DROP_GIT_GUARD='.hooks |= with_entries(.value |= map(.hooks |= map(select((.command // "") | contains("git-guard.sh") | not))))'
RUN_DOC_GUARD_DIRECT='(.hooks[][].hooks[] | select((.command // "") | contains("doc-guard.sh")) | .command) = "$HOME/.claude/hooks/doc-guard.sh"'

write_launcher() { # $1 tree  $2 text
  printf '%s' "$2" > "$1/hooks/run-hook.sh"
  chmod 755 "$1/hooks/run-hook.sh"
}
LAUNCHER_HANGS='#!/bin/bash
echo $$ > "${0%/*}/launcher.pid"
exec sleep 3138
'
LAUNCHER_IGNORES_TERM='#!/bin/bash
echo $$ > "${0%/*}/launcher.pid"
trap "" TERM
while :; do sleep 1; done
'
LAUNCHER_SYNTAX_ERROR='#!/bin/bash
if then
'

stub_helper() { # $1 tree  $2.. python source lines
  local tree="$1"
  shift
  printf '%s\n' "$@" > "$tree/hooks/dashboard/switch_status.py"
}

TEXT_ALL_BROKEN="all switchable hooks: may not be running"
TEXT_BLOCKING="hook launcher: blocking all commands"
TEXT_UNKNOWN="hook switches: unknown"
WARN="git-guard: may not be running"

# ==================================================================== a healthy copy

fresh
both_modes "healthy: no switch segment, git-guard is on" "$T" NONE running
render_tree "$T" "$(payload_with "$PSESS")"
if [ -z "$ERR" ] && [ "$RC" -eq 0 ]; then ok "healthy: exit 0 and nothing on stderr"; else bad "healthy: rc=$RC stderr=$ERR"; fi
render_tree "$T" "$(payload_with "$QSESS")"
case "$OUT" in
  *"${C_YELLOW}git-guard: quiet"*) ok "healthy, quiet on: the quiet segment keeps its amber" ;;
  *) bad "healthy, quiet on: no amber quiet segment: $OUT" ;;
esac
render_tree "$T" "$(payload_with "$PSESS")"
case "$OUT" in
  *"${C_DIM}git-guard: on${C_RESET}"*) ok "healthy, quiet off: 'git-guard: on' keeps its dim colour" ;;
  *) bad "healthy, quiet off: no dim 'git-guard: on': $OUT" ;;
esac
if [ -d "$T/hooks/state/pycache" ]; then ok "compiled copies went to hooks/state/pycache"; else bad "no hooks/state/pycache after a render"; fi
strays="$(find "$T" -name __pycache__ | head -3)"
if [ -z "$strays" ]; then ok "no __pycache__ folder beside any source in the copy"; else bad "a __pycache__ appeared: $strays"; fi

# ==================================================================== git-guard switched off

fresh
until_note "$T" git-guard "$E_ALL"
RENDER_TZ="$TZ_ALL"
both_modes "git-guard's note is valid until 4:10 PM: 'git-guard: off until 4:10 PM', no on or quiet" "$T" \
  "git-guard: off until 4:10 PM" none
RENDER_TZ=UTC

fresh
until_note "$T" git-guard "$(( NOW - 100 ))"
both_modes "an expired note: no switch segment and 'git-guard: on'" "$T" NONE running

# ==================================================================== the state cannot be read

fresh
rm "$T/hooks/dashboard/switch_status.py"
both_modes "unknown: the helper file is missing" "$T" "$TEXT_UNKNOWN" none
render_tree "$T" "$(payload_with "$PSESS")"
case "$(plain "$OUT")" in
  *"tmp"*) [ "$RC" -eq 0 ] && ok "unknown: the rest of the bar is still drawn and the script exits 0" || bad "unknown: rc=$RC" ;;
  *) bad "unknown: the rest of the bar is gone: $OUT" ;;
esac

fresh
printf '%s' '{"CANARY-9": ' > "$T/settings.json"
both_modes "unknown: settings.json is not valid JSON" "$T" "$TEXT_UNKNOWN" none

fresh
stub_helper "$T" 'import sys' 'sys.stdout.write("maybe\n")'
both_modes "unknown: a helper that exits 0 and prints 'maybe'" "$T" "$TEXT_UNKNOWN" none

fresh
printf '%s' '{"CANARY-9": ' > "$T/settings.json"
render_tree "$T" "$(payload_with "$PSESS")"
if [ "$ERR" = "switch_status.py: cannot read settings.json" ]; then
  ok "the reason can be found: stderr is exactly 'switch_status.py: cannot read settings.json'"
else
  bad "stderr was: $ERR"
fi
case "$OUT$ERR" in *CANARY*) bad "the file's content was quoted" ;; *) ok "the file's content is not quoted anywhere" ;; esac

# ==================================================================== what the shell does with each answer

fresh
stub_helper "$T" 'import sys' 'sys.stdout.write("running\nsome switch text\n")'
both_modes "table: 'running' with text shows the text and git-guard by mode" "$T" "some switch text" running
stub_helper "$T" 'import sys' 'sys.stdout.write("switched-off\nsome switch text\n")'
both_modes "table: 'switched-off' shows the text and no git-guard segment" "$T" "some switch text" none
stub_helper "$T" 'import sys' 'sys.stdout.write("blocking\nsome switch text\n")'
both_modes "table: 'blocking' shows the text and no git-guard segment" "$T" "some switch text" none
stub_helper "$T" 'import sys' 'sys.stdout.write("not-running\nsome switch text\n")'
both_modes "table: 'not-running' shows the text and the warning" "$T" "some switch text" warn
stub_helper "$T" 'import sys' 'sys.stdout.write("not-running\n\n")'
both_modes "table: 'not-running' with no text shows only the warning" "$T" NONE warn
stub_helper "$T" 'import sys' 'sys.stdout.write("running\n\n")'
both_modes "table: 'running' with no text shows no switch segment" "$T" NONE running
stub_helper "$T" 'import sys' 'sys.stdout.write("switched-off\n\n")'
both_modes "table: 'switched-off' with no text shows nothing at all about git-guard" "$T" NONE none

stub_helper "$T" 'import sys' 'sys.stdout.write("running\nsome switch text\n")' 'sys.exit(1)'
both_modes "table: exit 1 with a plausible answer is 'unknown'" "$T" "$TEXT_UNKNOWN" none
stub_helper "$T" 'import sys' 'sys.stdout.write("running\nsome switch text\n")' 'sys.exit(3)'
both_modes "table: any other exit code is 'unknown'" "$T" "$TEXT_UNKNOWN" none
stub_helper "$T" 'import sys' 'sys.stdout.write("Running\nsome switch text\n")'
both_modes "table: a first line that is not one of the four words is 'unknown'" "$T" "$TEXT_UNKNOWN" none
stub_helper "$T" 'import sys' 'sys.stdout.write("running \nsome switch text\n")'
both_modes "table: a first line with a trailing space is 'unknown'" "$T" "$TEXT_UNKNOWN" none
stub_helper "$T" 'import sys' 'sys.stdout.write("")'
both_modes "table: empty output is 'unknown'" "$T" "$TEXT_UNKNOWN" none

stub_helper "$T" 'import sys' 'sys.stdout.write("running\nA\x1b[31mB\x07\x08\tC\r\n")'
render_tree "$T" "$(payload_with "$PSESS")"
case "$OUT" in
  *"${C_YELLOW}A[31mBC${C_RESET}"*) ok "control characters in line 2 are stripped, and the segment stays amber" ;;
  *) bad "control characters were not stripped: $(printf '%s' "$OUT" | od -c | head -5)" ;;
esac
stub_helper "$T" 'import sys' 'sys.stdout.write("running\n%s%d%n %x \\\\ %% $HOME `id`\n")'
render_tree "$T" "$(payload_with "$PSESS")"
case "$(plain "$OUT")" in
  *'%s%d%n %x \\ %% $HOME `id`'*) ok "text is never a format string: %s, %d, %n, backslashes and \$ come out as written" ;;
  *) bad "text was altered: $(plain "$OUT")" ;;
esac
stub_helper "$T" 'import sys' 'sys.stderr.write("CANARY-STUB\n")' 'sys.stdout.write("running\n\n")'
render_tree "$T" "$(payload_with "$PSESS")"
if [ "$ERR" = "CANARY-STUB" ]; then ok "the helper's stderr line is let through"; else bad "stderr was: $ERR"; fi

fresh
stub_helper "$T" 'import sys' 'sys.stdout.write("not-running\nA\n")'
render_tree "$T" "$(payload_with "$PSESS")"
case "$OUT" in
  *"${C_YELLOW}A${C_RESET}"*"${C_YELLOW}git-guard: may not be running${C_RESET}"*) ok "the switch segment and the warning are both amber, switch first" ;;
  *) bad "colours or order wrong: $(plain "$OUT")" ;;
esac

# ==================================================================== a broken git-guard

# The switch segment is not what is asked here (a broken launcher also shows the all-broken text), so only the
# git-guard segment is checked: it must be the warning, in both quiet modes.
broken_git_guard_check() { # $1 label  $2 raw bar
  local p g
  p="$(plain "$2")"
  g="$(git_segment "$p")"
  if [ "$g" = warn ]; then ok "$1"; else bad "$1: git-guard segment was '$g', wanted the warning: $p"; fi
}
for fault in "run-hook.sh is not executable" "run-hook.sh is empty" "git-guard.sh is missing" \
             "git-guard is not in settings.json" "settings.json has disableAllHooks true"; do
  fresh
  case "$fault" in
    "run-hook.sh is not executable") chmod 644 "$T/hooks/run-hook.sh" ;;
    "run-hook.sh is empty") : > "$T/hooks/run-hook.sh" ;;
    "git-guard.sh is missing") rm "$T/hooks/git-guard.sh" ;;
    "git-guard is not in settings.json") jq_settings "$T" "$DROP_GIT_GUARD" ;;
    "settings.json has disableAllHooks true") jq_settings "$T" '.disableAllHooks = true' ;;
  esac
  for mode in quiet plain; do
    if [ "$mode" = quiet ]; then sess=$QSESS; else sess=$PSESS; fi
    render_tree "$T" "$(payload_with "$sess")"
    broken_git_guard_check "broken git-guard, no note, $fault [quiet mode $([ "$mode" = quiet ] && echo on || echo off)]" "$OUT"
  done
done

# ==================================================================== a broken launcher is not only git-guard's problem

fresh
note "$T" doc-guard keep
chmod 644 "$T/hooks/run-hook.sh"
both_modes "doc-guard kept off and run-hook.sh is not executable" "$T" "$TEXT_ALL_BROKEN" warn

fresh
note "$T" doc-guard keep
write_launcher "$T" "$LAUNCHER_HANGS"
both_modes "doc-guard kept off and run-hook.sh hangs" "$T" "$TEXT_ALL_BROKEN" warn
hung_pid="$(cat "$T/hooks/launcher.pid" 2>/dev/null)"
if [ -n "$hung_pid" ] && ! kill -0 "$hung_pid" 2>/dev/null; then ok "the hung launcher is not left running"; else bad "the hung launcher ($hung_pid) is still running"; fi

fresh
note "$T" doc-guard keep
write_launcher "$T" "$LAUNCHER_SYNTAX_ERROR"
both_modes "doc-guard kept off and run-hook.sh has a syntax error" "$T" "$TEXT_BLOCKING" none

fresh
note "$T" doc-guard keep
rm "$T/hooks/git-guard.sh"
both_modes "doc-guard kept off and only git-guard.sh is missing" "$T" "doc-guard: kept off" warn

# ==================================================================== the rules file cannot be read

fresh
until_note "$T" git-guard "$E_ALL"
rm "$T/hooks/switch-rules.conf"
both_modes "the rules file is missing and git-guard has a valid note: no switch segment, 'git-guard: on'" "$T" NONE running

fresh
rm "$T/hooks/switch-rules.conf"
chmod 644 "$T/hooks/run-hook.sh"
both_modes "the rules file is missing and the launcher cannot start: only the warning" "$T" NONE warn

fresh
rm "$T/hooks/switch-rules.conf"
write_launcher "$T" "$LAUNCHER_SYNTAX_ERROR"
both_modes "the rules file is missing and the launcher's self-check exits 2: the blocking text" "$T" "$TEXT_BLOCKING" none

# ==================================================================== all-off does not hide a hook that stays off

RENDER_TZ="$TZ_ALL"
fresh
until_note "$T" all "$E_ALL"
both_modes "all-off valid until 4:10 PM, no other note" "$T" "all switchable hooks off until 4:10 PM" none

fresh
until_note "$T" all "$E_ALL"
note "$T" doc-guard keep
until_note "$T" git-guard "$(mins -70)"
both_modes "all-off, doc-guard kept off, git-guard's own timer ends at 3:00 PM" "$T" \
  "all switchable hooks off until 4:10 PM, then 1 stays off" none

fresh
until_note "$T" all "$E_ALL"
until_note "$T" doc-guard "$(mins 50)"
both_modes "all-off, doc-guard's own timer ends at 5:00 PM" "$T" \
  "all switchable hooks off until 4:10 PM, then 1 stays off" none

fresh
until_note "$T" all "$E_ALL"
note "$T" doc-guard keep
until_note "$T" git-guard "$(mins 50)"
both_modes "all-off, doc-guard kept off, git-guard's own timer ends at 5:00 PM" "$T" \
  "all switchable hooks off until 4:10 PM, then 2 stay off" none

# ==================================================================== one or several hooks off

fresh
note "$T" doc-guard keep
both_modes "doc-guard kept off" "$T" "doc-guard: kept off" running

fresh
note "$T" doc-guard keep
until_note "$T" git-guard "$E_ALL"
until_note "$T" judge-guard "$(mins 50)"
both_modes "doc-guard kept off, git-guard until 4:10 PM, judge-guard until 5 PM" "$T" \
  "3 hooks off, next back 4:10 PM" none

fresh
note "$T" doc-guard keep
note "$T" judge-guard keep
both_modes "doc-guard and judge-guard kept off" "$T" "2 hooks kept off" running

fresh
until_note "$T" doc-guard "$E_ALL"
both_modes "doc-guard off until 4:10 PM, git-guard on" "$T" "doc-guard: off until 4:10 PM" running
RENDER_TZ=UTC

# ==================================================================== a note that does nothing

fresh
note "$T" doc-guard keep
jq_settings "$T" "$RUN_DOC_GUARD_DIRECT"
both_modes "doc-guard has a keep note but settings.json runs it without the launcher" "$T" NONE running

# ==================================================================== no session_id

fresh
render_tree "$T" "$PAYLOAD_NOSESS"
case "$(git_segment "$(plain "$OUT")")" in
  none) ok "no session_id, healthy: no 'git-guard: on' or 'quiet'" ;;
  *) bad "no session_id, healthy: $(plain "$OUT")" ;;
esac
rm "$T/hooks/git-guard.sh"
render_tree "$T" "$PAYLOAD_NOSESS"
case "$(git_segment "$(plain "$OUT")")" in
  warn) ok "no session_id, git-guard broken: the warning still shows" ;;
  *) bad "no session_id, git-guard broken: $(plain "$OUT")" ;;
esac
fresh
RENDER_TZ="$TZ_ALL"
until_note "$T" git-guard "$E_ALL"
render_tree "$T" "$PAYLOAD_NOSESS"
check_bar "no session_id, git-guard switched off: its note is still shown" "$OUT" "git-guard: off until 4:10 PM" none plain
RENDER_TZ=UTC
fresh
write_launcher "$T" "$LAUNCHER_SYNTAX_ERROR"
render_tree "$T" "$PAYLOAD_NOSESS"
check_bar "no session_id, launcher blocking: the blocking text shows" "$OUT" "$TEXT_BLOCKING" none plain

# ==================================================================== colour of the segments

fresh
chmod 644 "$T/hooks/run-hook.sh"
render_tree "$T" "$(payload_with "$PSESS")"
case "$OUT" in
  *"${C_YELLOW}${TEXT_ALL_BROKEN}${C_RESET}"*"${C_YELLOW}${WARN}${C_RESET}"*) ok "both warnings are amber" ;;
  *) bad "warning colours wrong: $OUT" ;;
esac

# ==================================================================== the declared width matches the text

widest_chars() { printf '%s' "$1" | $PY -c 'import sys; print(len(sys.stdin.read()))'; }
line_count() { printf '%s' "$1" | tr -cd '\n' | wc -c | tr -d ' '; }

width_case() { # $1 label  $2 tree  $3 expected tail text
  local w one two lines_one lines_two
  RENDER_COLUMNS=400
  render_tree "$2" "$PAYLOAD_NOSESS"
  local p; p="$(plain "$OUT")"
  case "$p" in *"$3") ;; *) bad "$1: the bar does not end with '$3': $p"; return ;; esac
  w="$(widest_chars "$p")"
  RENDER_COLUMNS=$(( w + 2 )); render_tree "$2" "$PAYLOAD_NOSESS"; lines_one=$(( $(line_count "$OUT") + 1 ))
  RENDER_COLUMNS=$(( w + 1 )); render_tree "$2" "$PAYLOAD_NOSESS"; lines_two=$(( $(line_count "$OUT") + 1 ))
  RENDER_COLUMNS=400
  if [ "$lines_one" -eq 1 ] && [ "$lines_two" -eq 2 ]; then
    ok "$1: one line at W+2 and two at W+1 (W=$w)"
  else
    bad "$1: W=$w gave $lines_one line(s) at W+2 and $lines_two at W+1 -- the declared width is not the text's width"
  fi
}

fresh
until_note "$T" all "$E_ALL"
note "$T" doc-guard keep
RENDER_TZ="$TZ_ALL"
width_case "width, all-off with one that stays off" "$T" "all switchable hooks off until 4:10 PM, then 1 stays off"
RENDER_TZ=UTC
fresh
printf '%s' '{"CANARY-9": ' > "$T/settings.json"
width_case "width, unknown" "$T" "$TEXT_UNKNOWN"
fresh
write_launcher "$T" "$LAUNCHER_SYNTAX_ERROR"
width_case "width, launcher blocking" "$T" "$TEXT_BLOCKING"
fresh
rm "$T/hooks/git-guard.sh"
width_case "width, git-guard may not be running" "$T" "$WARN"
fresh
stub_helper "$T" 'import sys' 'sys.stdout.write("running\nA\x1b[31mB\x07\tC\n")'
width_case "width, a text whose control characters are stripped before it is counted" "$T" "A[31mBC"

# ==================================================================== a cancelled redraw leaves nothing running

proc_alive() { # $1 pid
  local st
  st="$(ps -o stat= -p "$1" 2>/dev/null | tr -d ' ')"
  [ -n "$st" ] && [ "${st#Z}" = "$st" ]
}
group_members() { ps -A -o pgid= 2>/dev/null | tr -d ' ' | grep -c "^$1\$"; }

cancel_case() { # $1 label  $2 launcher text  $3 expectation: dies-at-once | stopped-by-helper
  local t spid lpid i step_alive_after_term
  fresh
  t="$T"
  write_launcher "$t" "$2"
  payload_with "$PSESS" > "$t/payload.json"
  set -m
  HOME="$QH" COLUMNS=400 bash "$t/statusline-command.sh" < "$t/payload.json" > "$t/out" 2> "$t/err" &
  spid=$!
  set +m
  PGIDS="$PGIDS $spid"
  i=0
  while [ ! -s "$t/hooks/launcher.pid" ] && [ "$i" -lt 200 ]; do sleep 0.05; i=$((i + 1)); done
  if [ ! -s "$t/hooks/launcher.pid" ]; then
    bad "$1: the launcher never started"
    kill -KILL -- "-$spid" 2>/dev/null
    return
  fi
  lpid="$(cat "$t/hooks/launcher.pid")"
  PGIDS="$PGIDS $lpid"
  sleep 0.1
  kill -TERM -- "-$spid" 2>/dev/null
  kill -TERM "$lpid" 2>/dev/null # Claude Code also reaches what the script started
  step_alive_after_term=no
  case "$3" in
    dies-at-once)
      # An ordinary launcher must die from the SIGTERM itself, well inside the helper's own 1-second limit:
      # a helper that ignored SIGTERM would hand that to the launcher, which would then still be running
      # when this looks, half a second later (the helper only stops it a full second after it started).
      # One look after a fixed wait, not a polling loop: each poll is a slow ps, and a loop that runs past
      # the helper's limit would see the launcher gone for that reason and prove nothing.
      sleep 0.5
      proc_alive "$lpid" && step_alive_after_term=yes
      if [ "$step_alive_after_term" = no ]; then ok "$1: the launcher died from the SIGTERM itself"; else bad "$1: the launcher was still running half a second after SIGTERM"; fi
      sleep 0.9
      ;;
    stopped-by-helper)
      sleep 1.4
      ;;
  esac
  kill -KILL -- "-$spid" 2>/dev/null
  sleep 1
  wait "$spid" 2>/dev/null
  local left_helper left_launcher left_group
  left_helper="$(ps -A -o command= 2>/dev/null | grep -F "$t/hooks/dashboard/switch_status.py" | grep -vc 'grep -F')"
  proc_alive "$lpid" && left_launcher=1 || left_launcher=0
  left_group="$(group_members "$lpid")"
  if [ "$left_helper" -eq 0 ] && [ "$left_launcher" -eq 0 ] && [ "$left_group" -eq 0 ]; then
    ok "$1: 1 second after the SIGKILL neither the helper nor the launcher is running"
  else
    bad "$1: left running -- helper:$left_helper launcher:$left_launcher group:$left_group"
  fi
  kill -KILL -- "-$lpid" 2>/dev/null
}
{
  cancel_case "cancelled redraw, launcher hangs and ignores SIGTERM" "$LAUNCHER_IGNORES_TERM" stopped-by-helper
  cancel_case "cancelled redraw, ordinary hung launcher" "$LAUNCHER_HANGS" dies-at-once
} 2>/dev/null

# ==================================================================== the files around it

if /usr/bin/jq -e '.statusLine.refreshInterval == 60' "$SRC_DIR/settings.json" >/dev/null 2>&1; then
  ok "settings.json: statusLine.refreshInterval is 60"
else
  bad "settings.json: statusLine.refreshInterval is not 60"
fi
if /usr/bin/jq -e '.statusLine.type == "command" and (.statusLine.command | contains("statusline-command.sh"))' \
     "$SRC_DIR/settings.json" >/dev/null 2>&1; then
  ok "settings.json: the statusLine command is unchanged"
else
  bad "settings.json: the statusLine command changed"
fi
for stale in "Shown in both states" "at most nine" "its state can't be read"; do
  if grep -qF "$stale" "$SRC_DIR/statusline-command.sh"; then
    bad "statusline-command.sh still carries the comment '$stale', which is now wrong"
  else
    ok "statusline-command.sh no longer says '$stale'"
  fi
done
if grep -qF "at most ten" "$SRC_DIR/statusline-command.sh"; then ok "the segment-count comment says ten"; else bad "the segment-count comment does not say ten"; fi

# ==================================================================== nothing of ours is still running

leftover="$(ps -A -o command= 2>/dev/null | grep -F "$WORK" | grep -v 'grep -F' | head -3)"
if [ -z "$leftover" ]; then ok "no process of this suite is still running"; else bad "still running: $leftover"; fi

printf '%d/%d passed\n' "$pass" "$((pass+fail))"
[ "$fail" -eq 0 ]
