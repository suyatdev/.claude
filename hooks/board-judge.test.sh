#!/bin/bash
# board-judge.test.sh -- tests for hooks/board-judge.sh, the SubagentStart/SubagentStop hook that tells the
# session board a judge is running, by making one empty file and removing it again.
# Spec: docs/features/session-board.md, "The judge hook" in Contract 5.
#
# What it pins:
#   * Start makes <judges folder>/<agent_type>.<session_id>.<agent_id>, empty, mode 0600 whatever the
#     umask; Stop removes it; the folder itself is never made;
#   * only the two judge types, only the two events, only whole words, only IDs of 1 to 64 ASCII letters,
#     digits, "_" and "-" -- checked for both IDs, on Start AND on Stop (a Stop with a path in its ID must
#     not remove a file outside the folder);
#   * after EVERY case, in one place (run_hook): nothing on stdout, nothing on stderr, exit 0, over within 5 s;
#   * what lies at the name already (a link, a folder, a named pipe or a link to one, a file with content and
#     an old time): a Start opens none of them; input that is not exactly one object, a folder the hook cannot
#     write to, a closed stdin;
#   * the hook behind hooks/run-hook.sh with a "keep" switch note (a COPY of the launcher in a temp folder).
#
# Every case runs with HOME set to a fresh folder from mktemp -d, so the real ~/.local/state is never read or
# written. Every payload is built with /usr/bin/jq from the two recorded ones in session-board/fixtures/, so
# that only the thing under test differs.
#
# BOARD_JUDGE_UNDER_TEST=<path> picks a different hook (to falsify the suite against a stand-in); a run
# against an override never writes a test marker.
#
# Run: bash hooks/board-judge.test.sh
set -u
MARKER_SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
MARKER_ROOT="$(git rev-parse --show-toplevel)" || exit 1

export LC_ALL=C
HERE="$(cd "$(dirname "$0")" && pwd)"
DEFAULT_HOOK="$HERE/board-judge.sh"
HOOK="${BOARD_JUDGE_UNDER_TEST:-$DEFAULT_HOOK}"
RUN_HOOK_SRC="$HERE/run-hook.sh"
FIXDIR="$MARKER_ROOT/session-board/fixtures"
START="$FIXDIR/subagent-start.json"
STOP="$FIXDIR/subagent-stop.json"
JQ=/usr/bin/jq
J_REL=.local/state/session-board/judges
MAX_ID=64
POLL_MAX=500   # polls of 10 ms: the hook must be over within 5 seconds
BIG_BYTES=2097152
TYPES="compliance-judge observability-judge"

TMP="$(mktemp -d)" || exit 1
TMP="$(cd "$TMP" && pwd -P)"
trap 'chmod -R u+rwx "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT
P="$TMP/p"; mkdir -p "$P"
OUT="$TMP/stdout"; ERR="$TMP/stderr"

pass=0; fail=0; skipped=0
ok()   { printf 'ok   -- %s\n' "$1"; pass=$((pass+1)); }
bad()  { printf 'FAIL -- %s\n%s\n' "$1" "$2"; fail=$((fail+1)); }
skip() { printf 'skip -- %s\n' "$1"; skipped=$((skipped+1)); }
fatal() { printf 'FAIL -- %s\n' "$1" >&2; exit 1; }

for f in "$START" "$STOP"; do [ -r "$f" ] || fatal "recorded payload missing: $f"; done
[ -x "$JQ" ] || fatal "$JQ is missing"
[ -r "$RUN_HOOK_SRC" ] || fatal "$RUN_HOOK_SRC is missing"
SID="$($JQ -r .session_id "$START")"
AID="$($JQ -r .agent_id "$START")"
LONG64="$(printf 'a%.0s' $(seq 1 $MAX_ID))"
LONG65="${LONG64}a"

# ---------------------------------------------------------------- helpers

CUR=""            # the failures of the test that is running, one per line
note() { CUR="$CUR"$'\n'"    $1"; }
req() {           # description, command...: the assertion is the command's exit status
  local d="$1"; shift
  "$@" || note "$d"
}

H=""; J=""
new_home() { # a fresh HOME with the judges folder in it
  H="$(mktemp -d "$TMP/home.XXXXXX")" || fatal "mktemp failed"
  J="$H/$J_REL"
  mkdir -p "$J"
}
new_home_bare() { # a fresh HOME with nothing in it
  H="$(mktemp -d "$TMP/home.XXXXXX")" || fatal "mktemp failed"
  J="$H/$J_REL"
}

RUN_CMD=("$HOOK")
HOME_MODE=set
RC=0; TIMED=0
# run_hook <label> <stdin file | CLOSED> [umask]: runs the hook in $H and holds it to the one rule every case
# shares: over within 5 seconds, exit 0, nothing on stdout, nothing on stderr.
run_hook() {
  local label="$1" in="$2" um="${3-022}" pid i=0
  : >"$OUT"; : >"$ERR"; TIMED=0
  if [ "$in" = CLOSED ]; then
    ( umask "$um"; HOME="$H"; export HOME; [ "$HOME_MODE" = unset ] && unset HOME; exec "${RUN_CMD[@]}" ) <&- >"$OUT" 2>"$ERR" &
  else
    ( umask "$um"; HOME="$H"; export HOME; [ "$HOME_MODE" = unset ] && unset HOME; exec "${RUN_CMD[@]}" ) <"$in" >"$OUT" 2>"$ERR" &
  fi
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    i=$((i+1))
    if [ "$i" -gt "$POLL_MAX" ]; then
      pkill -9 -P "$pid" 2>/dev/null; kill -9 "$pid" 2>/dev/null; TIMED=1; break
    fi
    sleep 0.01
  done
  wait "$pid" 2>/dev/null; RC=$?
  [ "$TIMED" -eq 0 ] || note "$label: still running after 5 seconds"
  [ "$TIMED" -ne 0 ] || [ "$RC" -eq 0 ] || note "$label: exit $RC, wanted 0"
  [ ! -s "$OUT" ] || note "$label: printed on stdout"
  [ ! -s "$ERR" ] || note "$label: printed on stderr"
  return 0
}

# mkp <out> <source payload> <jq filter> [jq options...]
mkp() {
  local out="$1" src="$2" filter="$3"; shift 3
  "$JQ" -c "$@" "$filter" "$src" >"$out" || fatal "jq could not build $out from $filter"
}
# name_of <payload> <type>: the file name the payload's own IDs would give (a trailing X guards a line break)
name_of() { "$JQ" -j --arg t "$2" '"\($t).\(.session_id).\(.agent_id)"' "$1"; printf X; }
# snap <folder>: name, mode and size of everything under it, never the time
snap() { find "$1" -exec stat -f '%N %p %z' {} + 2>/dev/null | sort; }
mode_of() { stat -f %Lp "$1" 2>/dev/null; }
# plant <name>: the folders a path in that name would go through, so that only the hook's own check stops it
plant() { case "$1" in */*) mkdir -p "$J/${1%/*}" 2>/dev/null;; esac; return 0; }
# names_are <description> <name>...: the judges folder holds exactly these names
names_are() {
  local d="$1" got want; shift
  got="$(cd "$J" 2>/dev/null && ls -A)"
  want="$(printf '%s\n' "$@" | sed '/^$/d' | sort)"
  [ "$got" = "$want" ] || note "$d: folder holds [$(printf '%s' "$got" | tr '\n' ' ')], wanted [$(printf '%s' "$want" | tr '\n' ' ')]"
}
# is_marker <description> <path>: a regular file, not a link, empty, mode 0600
is_marker() {
  local d="$1" p="$2"
  if [ -L "$p" ] || [ ! -f "$p" ]; then note "$d: not a regular file: $p"; return 0; fi
  [ ! -s "$p" ] || note "$d: not empty"
  [ "$(mode_of "$p")" = 600 ] || note "$d: mode $(mode_of "$p"), wanted 600"
  return 0
}
# unchanged <description> <snapshot before> <folder>
unchanged() {
  local after; after="$(snap "$3")"
  [ "$after" = "$2" ] || note "$1: the tree changed: $(diff <(printf '%s\n' "$2") <(printf '%s\n' "$after") | head -4 | tr '\n' ' ')"
}

# ---------------------------------------------------------------- the tests

t_start_stop() {
  local type want ps pt
  for type in $TYPES; do
    new_home
    ps="$START"; pt="$STOP"
    if [ "$type" != compliance-judge ]; then
      mkp "$P/s.json" "$START" '.agent_type=$t' --arg t "$type"; ps="$P/s.json"
      mkp "$P/t.json" "$STOP" '.agent_type=$t' --arg t "$type"; pt="$P/t.json"
    fi
    want="$type.$SID.$AID"
    run_hook "$type start" "$ps"
    names_are "$type start" "$want"
    is_marker "$type start" "$J/$want"
    run_hook "$type stop" "$pt"
    names_are "$type stop" ""
  done
  # a judge's last message is part of the Stop payload and can be long: its file goes all the same
  new_home
  head -c "$BIG_BYTES" /dev/zero | tr '\0' 'a' >"$P/long.txt"
  "$JQ" -c --rawfile v "$P/long.txt" '.last_assistant_message=$v' "$STOP" >"$P/long.json" || fatal "jq could not build long.json"
  run_hook "start before a long stop" "$START"
  run_hook "stop with a last message of 2 MB" "$P/long.json"
  names_are "stop with a last message of 2 MB" ""
}

t_two_judges() {
  local a1=a1aaaa a2=b2bbbb a3=c3cccc
  new_home
  # both types, one session
  mkp "$P/c1.json" "$START" '.agent_id=$a' --arg a "$a1"
  mkp "$P/o2.json" "$START" '.agent_id=$a|.agent_type="observability-judge"' --arg a "$a2"
  mkp "$P/c1s.json" "$STOP" '.agent_id=$a' --arg a "$a1"
  mkp "$P/o2s.json" "$STOP" '.agent_id=$a|.agent_type="observability-judge"' --arg a "$a2"
  run_hook "start compliance" "$P/c1.json"; run_hook "start observability" "$P/o2.json"
  names_are "two types, both started" "compliance-judge.$SID.$a1" "observability-judge.$SID.$a2"
  run_hook "stop compliance" "$P/c1s.json"
  names_are "two types, one stopped" "observability-judge.$SID.$a2"
  is_marker "the other's file" "$J/observability-judge.$SID.$a2"
  run_hook "stop observability" "$P/o2s.json"
  names_are "two types, both stopped" ""
  # two of the same type, one session
  mkp "$P/c3.json" "$START" '.agent_id=$a' --arg a "$a3"
  mkp "$P/c3s.json" "$STOP" '.agent_id=$a' --arg a "$a3"
  run_hook "start first" "$P/c1.json"; run_hook "start second" "$P/c3.json"
  names_are "one type, both started" "compliance-judge.$SID.$a1" "compliance-judge.$SID.$a3"
  run_hook "stop second" "$P/c3s.json"
  names_are "one type, second stopped" "compliance-judge.$SID.$a1"
  is_marker "the first's file" "$J/compliance-judge.$SID.$a1"
  run_hook "stop first" "$P/c1s.json"
  names_are "one type, both stopped" ""
  # the same agent ID in two sessions
  mkp "$P/d1.json" "$START" '.session_id="sessionone"'; mkp "$P/d2.json" "$START" '.session_id="sessiontwo"'
  mkp "$P/d1s.json" "$STOP" '.session_id="sessionone"'
  run_hook "start session one" "$P/d1.json"; run_hook "start session two" "$P/d2.json"
  run_hook "stop session one" "$P/d1s.json"
  names_are "two sessions, one stopped" "compliance-judge.sessiontwo.$AID"
}

TYPE_FILTERS=(
  '.agent_type="Explore"' '.agent_type="general-purpose"' '.agent_type=""' 'del(.agent_type)' '.agent_type=null'
  '.agent_type=7' '.agent_type=["compliance-judge"]' '.agent_type="compliance-judge-x"'
  '.agent_type="xcompliance-judge"' '.agent_type="compliance-judges"' '.agent_type="observability-judge2"'
  '.agent_type="Compliance-Judge"' '.agent_type="OBSERVABILITY-JUDGE"' '.agent_type="compliance-judge\n"'
  '.agent_type="\ncompliance-judge"' '.agent_type="compliance-judge observability-judge"'
  '.agent_type="compliance-judge|observability-judge"' '.agent_type="compliance-judge."'
  '.agent_type="compliance-judge/../x"')
EVENT_FILTERS=(
  '.hook_event_name="Stop"' '.hook_event_name="PreToolUse"' '.hook_event_name="SubagentStarted"'
  '.hook_event_name="subagentstart"' '.hook_event_name="SubagentStart\n"' '.hook_event_name="SubagentStop\n"'
  '.hook_event_name=""' 'del(.hook_event_name)' '.hook_event_name=null' '.hook_event_name=3'
  '.hook_event_name="SubagentStart SubagentStop"')

t_other_agent_or_event() {
  local base f i=0 before ty
  for base in "$START" "$STOP"; do
    for f in "${TYPE_FILTERS[@]}" "${EVENT_FILTERS[@]}"; do
      i=$((i+1))
      new_home
      for ty in $TYPES; do : >"$J/$ty.$SID.$AID"; done  # live files that a wrong match could remove
      mkp "$P/o$i.json" "$base" "$f"
      before="$(snap "$H")"
      run_hook "$(basename "$base") with $f" "$P/o$i.json"
      unchanged "$(basename "$base") with $f" "$before" "$H"
    done
  done
  # the same payloads with no live file: still nothing made
  new_home
  for i in 1 2; do
    for f in "${TYPE_FILTERS[@]}" "${EVENT_FILTERS[@]}"; do
      mkp "$P/oo.json" "$START" "$f"
      run_hook "start with $f, empty folder" "$P/oo.json"
    done
  done
  names_are "empty folder after all of them" ""
}

BAD_EXPRS=('"a/b"' '"../../keep"' '"/../../keep"' '"../keep"' '"/etc/x"' '".."' '"."' '"..."' '"a.b"' '"abc\n"'
  '"\nabc"' '"a\nb"' '"abcé"' '"é"' '"e\u0301"' '"\uff11\uff12"' '""' 'null' 'true' '12345' '["a"]' '{"a":1}'
  '"a b"' '"a*"' '"a;b"' 'DEL')

t_bad_ids() {
  local field expr filter base type name victim before label tag=0
  for field in session_id agent_id; do
    for expr in "${BAD_EXPRS[@]}" "\"$LONG65\""; do
      tag=$((tag+1))
      if [ "$expr" = DEL ]; then filter="del(.$field)"; else filter=".$field = $expr"; fi
      label="$field = $expr"; [ "$expr" = "\"$LONG65\"" ] && label="$field = 65 letters"
      for type in compliance-judge; do
        # Start, in a home that holds only the folders a path in the ID would go through
        new_home
        mkp "$P/bs$tag.json" "$START" "$filter"
        name="$(name_of "$P/bs$tag.json" "$type")"; name="${name%X}"; plant "$name"
        before="$(snap "$H")"
        run_hook "start, $label" "$P/bs$tag.json"
        unchanged "start, $label" "$before" "$H"
        # Stop, in a home that holds a file where the ID would point, and a live file of its own
        new_home
        mkp "$P/bt$tag.json" "$STOP" "$filter"
        name="$(name_of "$P/bt$tag.json" "$type")"; name="${name%X}"; plant "$name"
        victim="$J/$name"; : >"$victim" 2>/dev/null
        : >"$J/$type.$SID.$AID"
        before="$(snap "$H")"
        run_hook "stop, $label" "$P/bt$tag.json"
        [ -e "$victim" ] || note "stop, $label: removed the file the ID pointed at"
        unchanged "stop, $label" "$before" "$H"
      done
    done
  done
}

t_accepted_ids() {
  local field v want
  for field in session_id agent_id; do
    for v in a 0 - _ A_b-9 "$LONG64"; do
      new_home
      mkp "$P/a.json" "$START" ".$field=\$v" --arg v "$v"
      mkp "$P/as.json" "$STOP" ".$field=\$v" --arg v "$v"
      want="$("$JQ" -j --arg t compliance-judge '"\($t).\(.session_id).\(.agent_id)"' "$P/a.json")"
      run_hook "start, $field = $v" "$P/a.json"
      names_are "start, $field = $v" "$want"
      run_hook "stop, $field = $v" "$P/as.json"
      names_are "stop, $field = $v" ""
    done
  done
}

t_no_folder() {
  local before kind
  for kind in nothing state board file; do
    new_home_bare
    case $kind in
      state) mkdir -p "$H/.local/state";;
      board) mkdir -p "$H/.local/state/session-board";;
      file) mkdir -p "$H/.local/state/session-board"; : >"$J";;
    esac
    before="$(snap "$H")"
    run_hook "start, $kind" "$START"
    unchanged "start, $kind" "$before" "$H"
    run_hook "stop, $kind" "$STOP"
    unchanged "stop, $kind" "$before" "$H"
    case $kind in file) ;; *) [ ! -e "$J" ] || note "$kind: the judges folder was made";; esac
  done
  if [ "$(id -u)" -ne 0 ]; then
    new_home_bare; HOME_MODE=unset
    run_hook "start with HOME unset" "$START"; run_hook "stop with HOME unset" "$STOP"
    HOME_MODE=set
    [ -z "$(ls -A "$H")" ] || note "HOME unset: something appeared in the unused home"
  else
    skip "no judges folder: HOME unset (running as root, where a wrong path could be written)"
  fi
}

t_timing() {
  local before i n
  # broken JSON, empty input, a closed input, a binary input, input that is not JSON
  new_home
  : >"$P/empty"; printf '{"hook_event_name":' >"$P/broken1"; printf 'not json at all' >"$P/broken2"
  printf '\0\0\0{' >"$P/binary"; printf '{"a":1}}}' >"$P/broken3"
  before="$(snap "$H")"
  for i in empty broken1 broken2 broken3 binary; do
    run_hook "start, input $i" "$P/$i"; run_hook "stop, input $i" "$P/$i"
  done
  run_hook "closed input" CLOSED
  run_hook "input from /dev/null" /dev/null
  unchanged "bad input" "$before" "$H"
  # a folder without write permission: Start makes nothing, Stop leaves the file
  if [ "$(id -u)" -eq 0 ]; then
    skip "a folder without write permission, broken JSON, empty input and a closed input: the folder part (running as root, where write permission is not enforced)"
    return 0
  fi
  new_home
  n="compliance-judge.$SID.$AID"; : >"$J/$n"; chmod 500 "$J"
  before="$(snap "$H")"
  run_hook "start, folder without write permission" "$START"
  run_hook "stop, folder without write permission" "$STOP"
  [ -e "$J/$n" ] || note "a file was removed from a folder without write permission"
  unchanged "folder without write permission" "$before" "$H"
  chmod 700 "$J"
  rm -f "$J/$n"; chmod 500 "$J"
  run_hook "start, empty folder without write permission" "$START"
  chmod 700 "$J"
  names_are "start in a folder without write permission" ""
}

t_umask() {
  local um before_mode
  for um in 000 022 077 0277; do
    new_home; chmod 700 "$J"; before_mode="$(mode_of "$J")"
    run_hook "start, umask $um" "$START" "$um"
    names_are "umask $um" "compliance-judge.$SID.$AID"
    is_marker "umask $um" "$J/compliance-judge.$SID.$AID"
    [ "$(mode_of "$J")" = "$before_mode" ] || note "umask $um: the judges folder's mode changed"
    run_hook "stop, umask $um" "$STOP" "$um"
    names_are "umask $um, after stop" ""
  done
}

t_repeat() {
  local n="compliance-judge.$SID.$AID"
  new_home
  run_hook "stop without a file" "$STOP"
  names_are "stop without a file" ""
  run_hook "first start" "$START"
  run_hook "second start" "$START"
  names_are "second start" "$n"
  is_marker "second start" "$J/$n"
  run_hook "first stop" "$STOP"
  run_hook "second stop" "$STOP"
  names_are "second stop" ""
  # a start whose file is there with another mode: still quiet, still one file
  : >"$J/$n"; chmod 644 "$J/$n"
  run_hook "start over a file with another mode" "$START"
  names_are "start over a file with another mode" "$n"
}

t_link_or_folder() {
  local n="compliance-judge.$SID.$AID" out d
  # a link to a file outside: Start does not write through it
  new_home; out="$TMP/out-file.$$.$RANDOM"; printf 'keep' >"$out"; chmod 644 "$out"
  ln -s "$out" "$J/$n"
  run_hook "start over a link to a file" "$START"
  [ "$(cat "$out")" = keep ] || note "start wrote through a link: content changed"
  [ "$(mode_of "$out")" = 644 ] || note "start changed the mode of the file a link points to"
  names_are "start over a link to a file" "$n"
  run_hook "stop on a link to a file" "$STOP"
  [ "$(cat "$out")" = keep ] && [ "$(mode_of "$out")" = 644 ] || note "stop changed the file a link points to"
  # a dangling link: Start makes nothing at the target
  new_home; out="$TMP/nowhere.$$.$RANDOM"; ln -s "$out" "$J/$n"
  run_hook "start over a dangling link" "$START"
  [ ! -e "$out" ] || note "start made the file a dangling link points to"
  run_hook "stop on a dangling link" "$STOP"
  [ ! -e "$out" ] || note "stop made the file a dangling link points to"
  # a link to a folder outside
  new_home; d="$TMP/out-dir.$$.$RANDOM"; mkdir -p "$d"; printf 'keep' >"$d/inner"
  ln -s "$d" "$J/$n"
  run_hook "start over a link to a folder" "$START"
  run_hook "stop on a link to a folder" "$STOP"
  [ "$(cat "$d/inner" 2>/dev/null)" = keep ] && [ "$(ls -A "$d")" = inner ] || note "a link to a folder: the folder was changed"
  # a folder at the name
  new_home; mkdir -p "$J/$n"; printf 'keep' >"$J/$n/inner"
  run_hook "start over a folder" "$START"
  run_hook "stop on a folder" "$STOP"
  [ -d "$J/$n" ] && [ "$(cat "$J/$n/inner" 2>/dev/null)" = keep ] && [ "$(ls -A "$J/$n")" = inner ] || note "a folder at the name was changed or removed"
}

t_not_one_object() {
  local before n="compliance-judge.$SID.$AID" i
  new_home
  "$JQ" -c . "$START" >"$P/one.json"
  cat "$P/one.json" "$P/one.json" >"$P/two-same.json"
  mkp "$P/other.json" "$START" '.agent_id="zzzz"'
  cat "$P/one.json" "$P/other.json" >"$P/two-other.json"
  { cat "$P/one.json"; printf 'trailing'; } >"$P/trailing.json"
  { printf 'leading'; cat "$P/one.json"; } >"$P/leading.json"
  "$JQ" -c '[.]' "$START" >"$P/array1.json"
  "$JQ" -c -s '.' "$P/one.json" "$P/other.json" >"$P/array2.json"
  head -c "$BIG_BYTES" /dev/zero | tr '\0' 'a' >"$P/big-text.json"
  "$JQ" -c --rawfile v "$P/big-text.json" '.agent_id=$v' "$START" >"$P/big-id.json" || fatal "jq could not build big-id.json"
  head -c "$BIG_BYTES" /dev/zero | tr '\0' '[' >"$P/big-nest.json"
  before="$(snap "$H")"
  for i in two-same two-other trailing leading array1 array2 big-text big-id big-nest; do
    run_hook "start, $i" "$P/$i.json"
    unchanged "start, $i" "$before" "$H"
  done
  # a Stop in the same shapes leaves the live file alone
  : >"$J/$n"
  sed 's/SubagentStart/SubagentStop/' "$P/two-same.json" >"$P/stop-two.json"
  sed 's/SubagentStart/SubagentStop/' "$P/array1.json" >"$P/stop-array.json"
  before="$(snap "$H")"
  for i in stop-two stop-array big-text; do
    run_hook "stop, $i" "$P/$i.json"
    unchanged "stop, $i" "$before" "$H"
  done
}

t_launcher() {
  local L="$TMP/launch" n="compliance-judge.$SID.$AID" lines
  new_home
  mkdir -p "$L/state/switches"
  cp "$RUN_HOOK_SRC" "$L/run-hook.sh"; cp "$HOOK" "$L/board-judge.sh"; chmod 755 "$L/run-hook.sh" "$L/board-judge.sh"
  printf 'board-judge keep\n' >"$L/switch-rules.conf"
  RUN_CMD=("$L/run-hook.sh" "$L/board-judge.sh")
  # no note: the hook runs
  run_hook "launcher, no note, start" "$START"; names_are "launcher, no note, start" "$n"
  run_hook "launcher, no note, stop" "$STOP"; names_are "launcher, no note, stop" ""
  # a keep note: skipped, in both directions
  printf 'keep\n' >"$L/state/switches/board-judge"
  run_hook "launcher, keep note, start" "$START"; names_are "launcher, keep note, start" ""
  : >"$J/$n"
  run_hook "launcher, keep note, stop" "$STOP"; names_are "launcher, keep note, stop" "$n"
  lines="$(cat "$L"/state/skips/*.log 2>/dev/null | grep -c board-judge)"
  [ "$lines" = 2 ] || note "launcher: $lines skip lines for board-judge, wanted 2"
  rm -f "$J/$n"
  # the note taken away: the hook runs again
  rm -f "$L/state/switches/board-judge"
  run_hook "launcher, note removed, start" "$START"; names_are "launcher, note removed, start" "$n"
  run_hook "launcher, note removed, stop" "$STOP"; names_are "launcher, note removed, stop" ""
  RUN_CMD=("$HOOK")
}

# release <pipe>: lets go of a writer that a run past its time limit may have left waiting on the pipe
release() { [ "$TIMED" -eq 0 ] || : <>"$1"; }

t_named_pipe() {
  local n="compliance-judge.$SID.$AID" before target was
  # a pipe at the name: opening it for writing would wait for a reader that never comes
  new_home
  mkfifo -m 640 "$J/$n" || fatal "mkfifo failed"
  before="$(snap "$H")"
  run_hook "start over a named pipe" "$START"
  release "$J/$n"
  [ -p "$J/$n" ] && [ ! -L "$J/$n" ] || note "start over a named pipe: there is no pipe at the name any more"
  unchanged "start over a named pipe" "$before" "$H"
  run_hook "stop on a named pipe" "$STOP"
  names_are "stop on a named pipe" ""
  # a link to a pipe outside the folder
  new_home; target="$TMP/pipe.$$.$RANDOM"
  mkfifo -m 640 "$target" || fatal "mkfifo failed"
  ln -s "$target" "$J/$n"
  before="$(snap "$H")"; was="$(stat -f '%p %m' "$target")"
  run_hook "start over a link to a named pipe" "$START"
  release "$target"
  [ -L "$J/$n" ] && [ "$(readlink "$J/$n")" = "$target" ] || note "start over a link to a named pipe: the link is not what it was"
  [ -p "$target" ] && [ "$(stat -f '%p %m' "$target")" = "$was" ] || note "start over a link to a named pipe: the pipe is not what it was"
  unchanged "start over a link to a named pipe" "$before" "$H"
  run_hook "stop on a link to a named pipe" "$STOP"
  release "$target"
  [ -p "$target" ] || note "stop on a link to a named pipe: the pipe it points to is gone"
}

t_old_file() {
  local n="compliance-judge.$SID.$AID" was now
  new_home
  printf 'keep' >"$J/$n"; chmod 640 "$J/$n"; touch -t 202001020304.05 "$J/$n"
  was="$(stat -f '%p %m %z' "$J/$n")"
  run_hook "start over a file with content and an old time" "$START"
  now="$(stat -f '%p %m %z' "$J/$n")"
  [ "$(cat "$J/$n")" = keep ] || note "start over a file with content: the content changed"
  [ "$now" = "$was" ] || note "start over a file with an old time: mode, time, size are $now, were $was"
  names_are "start over a file with content and an old time" "$n"
}

# ---------------------------------------------------------------- run

run_test() { # name, function
  local name="$1" fn="$2"
  CUR=""
  if [ ! -x "$HOOK" ]; then bad "$name" "    $HOOK is missing or not executable"; return 0; fi
  RUN_CMD=("$HOOK"); HOME_MODE=set
  "$fn"
  if [ -z "$CUR" ]; then ok "$name"; else bad "$name" "${CUR#$'\n'}"; fi
}

run_test "start makes one empty 0600 file, stop removes it" t_start_stop
run_test "two judges in one session are two files, and one stop leaves the other" t_two_judges
run_test "another agent or another event makes nothing" t_other_agent_or_event
run_test "an ID with a slash, dots, a line break, an accent, 65 letters, none, or a number makes nothing, inside or outside the folder" t_bad_ids
run_test "no judges folder: nothing is made" t_no_folder
run_test "a folder without write permission, broken JSON, empty input and a closed input" t_timing
run_test "through run-hook.sh with a keep note it is skipped" t_launcher
run_test "an ID of 1 to 64 letters, digits, underscore or hyphen is accepted" t_accepted_ids
run_test "the file is 0600 whatever the umask" t_umask
run_test "a repeated start, a stop without a file and a start over a file that is there are quiet" t_repeat
run_test "a link or a folder at the name is not written through, and a stop removes at most the link" t_link_or_folder
run_test "more than one object, an array, and 2 MB of input make nothing" t_not_one_object
run_test "a start over a named pipe or a link to one is over at once and opens nothing, and a stop removes the pipe" t_named_pipe
run_test "a start over a file with content and an old time leaves its content, time and mode" t_old_file

# ================================================================ tally
printf '%d/%d passed' "$pass" "$((pass+fail))"
[ "$skipped" -eq 0 ] || printf ' (%d skipped)' "$skipped"
printf '\n'
if [ "$fail" -eq 0 ] && [ "$HOOK" = "$DEFAULT_HOOK" ]; then
  ( cd "$MARKER_ROOT" && python3 -I hooks/lib/write-test-marker.py "$MARKER_SELF" ) \
    || { printf 'marker write FAILED\n' >&2; exit 1; }
fi
[ "$fail" -eq 0 ]
