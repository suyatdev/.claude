#!/bin/bash
# run-hook.sh <absolute path to hook> [args...] -- the launcher every switchable hook is registered through.
#
# What it does: if the hook is listed in switch-rules.conf and a valid switch note says it is off, it
# reads and discards stdin and exits 0, printing nothing. In every other case it execs the hook, so
# stdin, stdout, stderr and the exit code are the hook's own. Spec: docs/features/hook-dashboard.md,
# "Contract 1 -- the switch".
#
# It FAILS OPEN by design. A guard that is switched off by mistake is recoverable; a guard that cannot
# run because its own switch was misread is not. So anything doubtful (no rules file, unlisted ID, a
# note that is a link, folder, unreadable, malformed, expired, too far ahead, or a clock that cannot be
# read) runs the hook. No `set -e`: the skip is reached only by an explicit success, and
# `exec "$HOOK" "$@"` is the last line, so any error falls through to running the hook.
#
# The run path (no note at all) uses builtins only and starts no extra process.
#
# RECOVERY. A syntax error in this file makes bash exit 2, which Claude Code reads as "block", so every
# command, edit and prompt is refused, and so are custom slash commands (built-in ones such as /help
# still work). In your own terminal:
#   1. cd ~/.claude && git checkout -- hooks/run-hook.sh
#   2. If the committed copy is the broken one, start one session with no hooks and repair it there:
#        claude --settings '{"disableAllHooks": true}'

MAX_AHEAD=28860   # 8 hours + 60 seconds: the furthest an "until" time may lie in the future
MAX_NOTE_BYTES=19 # a valid note is at most 18 bytes ("until " + 11 digits + newline); one more means too long
MAX_DIGITS=11
DIGITS=0123456789 # explicit list, never a [0-9] range: under UTF-8 collation a range admits non-ASCII

if [ "$#" -eq 0 ]; then
  printf 'run-hook.sh: usage: run-hook.sh <absolute path to hook> [args...]\n' >&2
  exit 1
fi

HOOK=$1
shift # what is left is the hook's own arguments
ID=${HOOK##*/}
ID=${ID%.sh}
case $0 in */*) DIR=${0%/*};; *) DIR=.;; esac
SW="$DIR/state/switches"
RULES="$DIR/switch-rules.conf"
OWN="$SW/$ID"
ALL="$SW/all"

# Sets RULE to timer or keep when the ID is listed on exactly one line and that line is valid, else "".
load_rule() {
  local line seen=0 rule="" IFS=$' \t'
  RULE=""
  set -f
  { while read -r line || [ -n "$line" ]; do
      set -- $line
      [ "$#" -eq 0 ] && continue
      case $1 in '#'*) continue;; esac
      [ "$1" = "$ID" ] || continue
      seen=$((seen + 1))
      rule=""
      if [ "$#" -eq 2 ]; then
        case $2 in timer|keep) rule=$2;; esac
      fi
    done; } 2>/dev/null <"$RULES"
  set +f
  [ "$seen" -eq 1 ] && RULE=$rule
  return 0
}

# Sets NOW; fails unless `date` succeeded and printed 1 to 11 ASCII digits.
read_clock() {
  local out
  out=$(date +%s 2>/dev/null) || return 1
  case $out in ''|*[!$DIGITS]*) return 1;; esac
  [ "${#out}" -le "$MAX_DIGITS" ] || return 1
  NOW=$((10#$out))
}

# note_counts <path> <rule>: success only when the note is format-valid and counts for that rule.
note_counts() {
  local path=$1 rule=$2 content="" rc=99 body digits until
  [ -L "$path" ] && return 1
  [ -f "$path" ] || return 1
  # -d '' stops at a NUL byte (rc 0); a note this size is already too long (rc 0); only EOF (rc 1) is clean.
  { IFS= read -r -d '' -n "$MAX_NOTE_BYTES" content; rc=$?; } 2>/dev/null <"$path"
  [ "$rc" -eq 1 ] || return 1
  body=${content%$'\n'}
  if [ "$body" = keep ]; then
    [ "$rule" = keep ] && return 0
    return 1
  fi
  case $body in 'until '*) ;; *) return 1;; esac
  digits=${body#until }
  case $digits in ''|*[!$DIGITS]*) return 1;; esac
  [ "${#digits}" -le "$MAX_DIGITS" ] || return 1
  until=$((10#$digits))
  [ "$NOW" -lt "$until" ] && [ "$until" -le $((NOW + MAX_AHEAD)) ] && return 0
  return 1
}

should_skip() {
  load_rule
  case $RULE in timer|keep) ;; *) return 1;; esac
  read_clock || return 1
  note_counts "$OWN" "$RULE" && return 0
  note_counts "$ALL" timer && return 0 # the all note counts only as a valid "until"
  return 1
}

if [ -e "$OWN" ] || [ -L "$OWN" ] || [ -e "$ALL" ] || [ -L "$ALL" ]; then
  if should_skip; then
    cat >/dev/null
    exit 0
  fi
fi

exec "$HOOK" "$@"
