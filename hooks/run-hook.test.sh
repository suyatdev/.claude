#!/bin/bash
# run-hook.test.sh -- tests for hooks/run-hook.sh, the launcher that can skip a hook while its switch is on.
# Spec: docs/features/hook-dashboard.md, "Contract 1 -- the switch".
#
# What it pins:
#   * the run path: no switch file means exec of the hook with its own stdin, stdout, stderr, exit code
#     and arguments, and no helper process (checked by pid and by PATH stubs that log every call);
#   * the skip path: exit 0, nothing printed, stdin drained so the producer never sees SIGPIPE;
#   * every row of hooks/lib/switch-cases.tsv (the table the Python mirror's suite also runs), each
#     under the C locale and, when installed, en_US.UTF-8 -- a bracket range can admit non-ASCII digits
#     under UTF-8 collation, and a suite run only under C would never see it;
#   * what a table cannot hold: no rules file, an unreadable rules file, the rules-file grammar, a note
#     that is a folder, a link, unreadable, holds a NUL or is 1 MB, and a clock that cannot be read;
#   * the spec's Gherkin scenarios, with the REAL hooks/git-guard.sh and hooks/lib/launcher-check.sh;
#   * facts about the real repo: modes, the rules file's exact contents, and hook IDs against settings.json.
#
# The launcher under test is COPIED into a throwaway hooks folder, because it resolves its folders
# beside itself. The clock is a stub `date` earlier on PATH that prints a file this suite controls.
#
# RUN_HOOK_UNDER_TEST=<path> picks a different launcher (to falsify the suite against a stub); a run
# against an override never writes a test marker.
#
# Run: bash hooks/run-hook.test.sh
set -u
MARKER_SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
MARKER_ROOT="$(git rev-parse --show-toplevel)" || exit 1

export LC_ALL=C
ORIG_PATH="$PATH"
HERE="$(cd "$(dirname "$0")" && pwd)"
DEFAULT_LAUNCHER="$HERE/run-hook.sh"
LAUNCHER="${RUN_HOOK_UNDER_TEST:-$DEFAULT_LAUNCHER}"
CHECK="$HERE/lib/launcher-check.sh"
CASES="$HERE/lib/switch-cases.tsv"
REAL_GIT_GUARD="$HERE/git-guard.sh"
REAL_RULES="$HERE/switch-rules.conf"
SETTINGS="$MARKER_ROOT/settings.json"
FAKE_NOW=1765000000
PAYLOAD='payload-line'
HOOK_EXIT=3
CHECK_EXIT=47
MIN_TABLE_ROWS=150

TMP="$(mktemp -d)" || exit 1
trap 'chmod -R u+rwx "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT

pass=0; fail=0
ok()  { printf 'ok   -- %s\n' "$1"; pass=$((pass+1)); }
bad() { printf 'FAIL -- %s\n%s\n' "$1" "$2"; fail=$((fail+1)); }
check() { # name, command... : the assertion is the command's exit status
  local name="$1"; shift
  if "$@"; then ok "$name"; else bad "$name" "    (assertion failed: $*)"; fi
}

LOCALES="C"
if locale -a 2>/dev/null | grep -qx 'en_US.UTF-8'; then LOCALES="C en_US.UTF-8"; fi

# ---------------------------------------------------------------- fixtures

# The clock: a stub `date` that prints whatever $TMP/clk/now holds, or exits 1 when $TMP/clk/fail exists.
mkdir -p "$TMP/bin" "$TMP/clk"
printf '#!/bin/bash\nCLK=%s\nIFS= read -r v <"$CLK/now"\n[ -n "$v" ] && printf "%%s\\n" "$v"\n[ -e "$CLK/fail" ] && exit 1\nexit 0\n' "$TMP/clk" >"$TMP/bin/date"
chmod 755 "$TMP/bin/date"
set_clock() { printf '%s' "$1" >"$TMP/clk/now"; rm -f "$TMP/clk/fail"; }
set_clock_failing() { : >"$TMP/clk/now"; : >"$TMP/clk/fail"; }
# date prints a good epoch and then exits non-zero: still a bad clock.
set_clock_failing_with_time() { printf '%s' "$1" >"$TMP/clk/now"; : >"$TMP/clk/fail"; }
set_clock "$FAKE_NOW"

printf '%s' "$PAYLOAD" >"$TMP/stdin"

# Fixture hooks: print pid, args, stdin; write to stderr; exit 3.
mk_hook() { # path
  mkdir -p "$(dirname "$1")"
  printf '%s\n' '#!/bin/bash' \
    'printf "pid=%s\n" "$$"' \
    'printf "argc=%s\n" "$#"' \
    'for a in "$@"; do printf "arg=[%s]\n" "$a"; done' \
    'printf "stdin=[%s]\n" "$(cat)"' \
    'printf "hook-stderr\n" >&2' \
    "exit $HOOK_EXIT" >"$1"
  chmod 755 "$1"
}
FIX="$TMP/fix"
for id in t-hook k-hook n-hook doc-guard; do mk_hook "$FIX/$id.sh"; done

DEFAULT_RULES=$'# fixture\nt-hook timer\nk-hook keep\n'
# One throwaway hooks folder per scenario, with a COPY of the launcher beside its rules and switches.
mk_env() { # name [rules-content]; sets H (hooks folder), SW (switches folder), L (launcher copy)
  H="$TMP/$1/hooks"; SW="$H/state/switches"; L="$H/run-hook.sh"
  mkdir -p "$SW"
  cp "$LAUNCHER" "$L" 2>/dev/null || printf 'note: could not copy launcher %s\n' "$LAUNCHER" >&2
  chmod 755 "$L" 2>/dev/null
  if [ "$#" -ge 2 ]; then printf '%s' "$2" >"$H/switch-rules.conf"; else printf '%s' "$DEFAULT_RULES" >"$H/switch-rules.conf"; fi
}
clear_notes() { rm -rf "$SW"; mkdir -p "$SW"; }
note() { printf '%s' "$2" >"$SW/$1"; } # id, bytes

# Run the launcher copy: LC_ALL, PATH and stdin are overridable per call through RL_*.
run_launcher() { # launcher, args...
  local l="$1"; shift
  LC_ALL="${RL_LOCALE:-C}" PATH="${RL_PATH:-$TMP/bin:$ORIG_PATH}" "$l" "$@" <"${RL_STDIN:-$TMP/stdin}" >"$TMP/out" 2>"$TMP/err"
  RC=$?
}
# Same, but a launcher that has not answered in 20 s is killed and reported as RC=124.
run_launcher_timed() {
  local l="$1"; shift
  LC_ALL="${RL_LOCALE:-C}" PATH="${RL_PATH:-$TMP/bin:$ORIG_PATH}" "$l" "$@" <"${RL_STDIN:-$TMP/stdin}" >"$TMP/out" 2>"$TMP/err" &
  local p=$! n=0
  while kill -0 "$p" 2>/dev/null; do
    n=$((n+1))
    if [ "$n" -gt 200 ]; then kill -9 "$p" 2>/dev/null; wait "$p" 2>/dev/null; RC=124; return; fi
    sleep 0.1
  done
  wait "$p"; RC=$?
}

detail() { printf '    rc=%s stdout=[%s] stderr=[%s]' "$RC" "$(head -c 300 "$TMP/out")" "$(head -c 300 "$TMP/err")"; }
ran_hook()  { [ "$RC" -eq "$HOOK_EXIT" ] && grep -qF "stdin=[$PAYLOAD]" "$TMP/out" && [ "$(<"$TMP/err")" = "hook-stderr" ]; }
was_skipped() { [ "$RC" -eq 0 ] && [ ! -s "$TMP/out" ] && [ ! -s "$TMP/err" ]; }
expect_run()  { if ran_hook; then ok "$1"; else bad "$1 (expected the hook to run)" "$(detail)"; fi; }
expect_skip() { if was_skipped; then ok "$1"; else bad "$1 (expected a silent skip)" "$(detail)"; fi; }

# ---------------------------------------------------------------- table decoding

decode_note() { # raw column text -> DECODED bytes: {now+N}/{now-N} first, then the four escapes
  local s="$1" re='\{now([+-])([0-9]+)\}' pre rest n val
  while [[ $s =~ $re ]]; do
    n="${BASH_REMATCH[2]}"
    if [ "${BASH_REMATCH[1]}" = "+" ]; then val=$((FAKE_NOW + 10#$n)); else val=$((FAKE_NOW - 10#$n)); fi
    pre="${s%%\{now*}"; rest="${s#"$pre"}"; s="$pre$val${rest#*\}}"
  done
  local out="" i=0 len=${#s} c e
  while [ "$i" -lt "$len" ]; do
    c="${s:$i:1}"
    if [ "$c" = '\' ]; then
      i=$((i+1)); e="${s:$i:1}"
      case "$e" in
        n) out="$out"$'\n';; r) out="$out"$'\r';; t) out="$out"$'\t';; '\') out="$out"'\';;
        *) printf 'bad escape in table: \\%s\n' "$e" >&2; DECODE_FAILED=1;;
      esac
    else
      out="$out$c"
    fi
    i=$((i+1))
  done
  DECODED="$out"
}
DECODE_FAILED=0
write_table_note() { # path, column
  case "$2" in
    -) ;;
    EMPTY) : >"$1";;
    *) decode_note "$2"; printf '%s' "$DECODED" >"$1";;
  esac
}

# ================================================================ 1. argument handling
mk_env noarg
run_launcher "$L"
if [ "$RC" -eq 1 ] && [ ! -s "$TMP/out" ] && [ "$(wc -l <"$TMP/err" | tr -d ' ')" = 1 ] && [ -s "$TMP/err" ]; then
  ok "no argument: exit 1, empty stdout, exactly one line on stderr"
else bad "no argument: exit 1, empty stdout, exactly one line on stderr" "$(detail)"; fi

# ================================================================ 2. the run path
mk_env runpath
for variant in no-state-folder empty-switches-folder; do
  if [ "$variant" = no-state-folder ]; then rm -rf "$H/state"; else mkdir -p "$SW"; fi
  run_launcher "$L" "$FIX/t-hook.sh"
  expect_run "run path ($variant): the hook runs and its stdin, stdout, stderr and exit code reach the caller"
done
mkdir -p "$SW"

# Same output, same exit code as running the hook directly; arguments with spaces survive.
direct() { PATH="$TMP/bin:$ORIG_PATH" "$@" <"${RL_STDIN:-$TMP/stdin}" >"$TMP/dout" 2>"$TMP/derr"; DRC=$?; }
same_as_direct() { # name, hook, args...
  local name="$1"; shift
  direct "$@"
  run_launcher "$L" "$@"
  grep -v '^pid=' "$TMP/dout" >"$TMP/dout2"; grep -v '^pid=' "$TMP/out" >"$TMP/out2"
  if [ "$RC" = "$DRC" ] && cmp -s "$TMP/dout2" "$TMP/out2" && cmp -s "$TMP/derr" "$TMP/err" && [ -s "$TMP/dout2" ]; then
    ok "$name"
  else bad "$name" "    direct rc=$DRC, launcher rc=$RC; stdout same: $(cmp -s "$TMP/dout2" "$TMP/out2" && echo yes || echo no); stderr same: $(cmp -s "$TMP/derr" "$TMP/err" && echo yes || echo no)"; fi
}
same_as_direct "run path: arguments with spaces, empty, glob, dash and tab are preserved" \
  "$FIX/t-hook.sh" "first arg" "" '*' "-n" "--" "-e" "a	b" 'it is "quoted"' '$HOME'
same_as_direct "run path: no arguments after the hook" "$FIX/k-hook.sh"
mkdir -p "$TMP/dir with space"; mk_hook "$TMP/dir with space/n-hook.sh"
same_as_direct "run path: a hook under a folder with a space in its name" "$TMP/dir with space/n-hook.sh" x
# stdin: multi-line, and a large payload
printf 'line one\nline two\n\nline four' >"$TMP/stdin.multi"
RL_STDIN="$TMP/stdin.multi" same_as_direct "run path: multi-line stdin reaches the hook unchanged" "$FIX/t-hook.sh" a
/usr/bin/python3 -I -c 'import sys; sys.stdout.write("x" * 262144)' >"$TMP/stdin.big"
RL_STDIN="$TMP/stdin.big" same_as_direct "run path: 256 KB of stdin reaches the hook unchanged" "$FIX/t-hook.sh" a

# exec: the launcher's own pid is the hook's pid.
"$L" "$FIX/t-hook.sh" <"$TMP/stdin" >"$TMP/out" 2>"$TMP/err" &
bgpid=$!; wait "$bgpid"; RC=$?
if grep -qx "pid=$bgpid" "$TMP/out"; then ok "run path: the launcher execs the hook (same pid)"
else bad "run path: the launcher execs the hook (same pid)" "    launcher pid $bgpid; hook printed: $(grep '^pid=' "$TMP/out")"; fi

# no helper process: every external a launcher could call is a logging stub; the log must stay empty.
STUBS="$TMP/stubs"; STUBLOG="$TMP/stubs.log"; mkdir -p "$STUBS"; : >"$STUBLOG"
for prog in date cat head wc stat dirname basename tr sed awk grep python3 env; do
  printf '#!/bin/bash\necho %s >>%s\nexit 0\n' "$prog" "$STUBLOG" >"$STUBS/$prog"; chmod 755 "$STUBS/$prog"
done
# Control: the log mechanism records a call.
PATH="$STUBS:$ORIG_PATH" cat </dev/null;
if grep -qx cat "$STUBLOG"; then ok "stub control: a call to a stubbed program is logged"; else bad "stub control: a call to a stubbed program is logged" "    log empty"; fi
: >"$STUBLOG"
# a builtin-only hook, so nothing the log records can be blamed on the hook itself
mkdir -p "$TMP/fixb"; printf '%s\n' '#!/bin/bash' 'echo "pid=$$"' 'echo ran' 'exit 3' >"$TMP/fixb/t-hook.sh"; chmod 755 "$TMP/fixb/t-hook.sh"
for variant in no-state-folder empty-switches-folder; do
  if [ "$variant" = no-state-folder ]; then rm -rf "$H/state"; else mkdir -p "$SW"; fi
  : >"$STUBLOG"
  RL_PATH="$STUBS:$ORIG_PATH" run_launcher "$L" "$TMP/fixb/t-hook.sh" arg
  if [ "$RC" -eq 3 ] && grep -qx ran "$TMP/out" && [ ! -s "$STUBLOG" ]; then
    ok "run path ($variant): no external program is started before the hook"
  else bad "run path ($variant): no external program is started before the hook" "$(detail) stub calls: $(tr '\n' ' ' <"$STUBLOG")"; fi
done
mkdir -p "$SW"

# ================================================================ 3. the skip path
mk_env skippath
note t-hook "until $((FAKE_NOW + 3600))"
run_launcher "$L" "$FIX/t-hook.sh" a b
expect_skip "skip path: exit 0, nothing on stdout, nothing on stderr"
# stdin is drained: a 1 MB producer must finish without SIGPIPE.
{ head -c 1048576 /dev/zero | PATH="$TMP/bin:$ORIG_PATH" "$L" "$FIX/t-hook.sh" >"$TMP/out" 2>"$TMP/err"; PS=("${PIPESTATUS[@]}"); }
if [ "${PS[0]}" = 0 ] && [ "${PS[1]}" = 0 ] && [ ! -s "$TMP/out" ] && [ ! -s "$TMP/err" ]; then
  ok "skip path: 1 MB of stdin is read and discarded (producer exit ${PS[0]}, launcher exit ${PS[1]})"
else bad "skip path: 1 MB of stdin is read and discarded" "    PIPESTATUS=${PS[*]} stdout=[$(head -c 200 "$TMP/out")] stderr=[$(head -c 200 "$TMP/err")]"; fi
# the skipped hook really is not run: a hook that leaves a marker file
mkdir -p "$TMP/fixm"; printf '%s\n' '#!/bin/bash' "echo ran >$TMP/ran.marker" 'exit 3' >"$TMP/fixm/t-hook.sh"; chmod 755 "$TMP/fixm/t-hook.sh"; rm -f "$TMP/ran.marker"
run_launcher "$L" "$TMP/fixm/t-hook.sh"
if [ ! -e "$TMP/ran.marker" ] && was_skipped; then ok "skip path: the hook script is not started"; else bad "skip path: the hook script is not started" "$(detail) marker exists: $([ -e "$TMP/ran.marker" ] && echo yes || echo no)"; fi

# ================================================================ 4. every row of the shared table
mk_env table
check "table: switch-cases.tsv exists and is readable" test -r "$CASES"
rows=0; malformed=0
if [ -r "$CASES" ]; then
  while IFS=$'\t' read -r cid crule cown call cexpect; do
    case "$cid" in ''|'#'*) continue;; esac
    rows=$((rows+1))
    case "$crule" in timer) hid=t-hook;; keep) hid=k-hook;; none) hid=n-hook;; *) hid="";; esac
    case "$cexpect" in skip|run) ;; *) hid="";; esac
    if [ -z "$hid" ]; then malformed=$((malformed+1)); bad "table row $cid is well formed" "    rule=[$crule] expect=[$cexpect]"; continue; fi
    clear_notes
    DECODE_FAILED=0
    write_table_note "$SW/$hid" "$cown"
    write_table_note "$SW/all" "$call"
    if [ "$DECODE_FAILED" -ne 0 ]; then malformed=$((malformed+1)); bad "table row $cid decodes" "    bad escape"; continue; fi
    for loc in $LOCALES; do
      RL_LOCALE="$loc" run_launcher "$L" "$FIX/$hid.sh" one
      if [ "$cexpect" = skip ]; then expect_skip "row $cid [$loc] -> skip"; else expect_run "row $cid [$loc] -> run"; fi
    done
  done <"$CASES"
fi
check "table: has at least $MIN_TABLE_ROWS rows (read $rows)" test "$rows" -ge "$MIN_TABLE_ROWS"
EXPECTED_ROWS="$(grep -c '^[^#]' "$CASES" 2>/dev/null)"; EXPECTED_ROWS="${EXPECTED_ROWS:-0}"
check "table: every non-comment line was run as a row ($rows of $EXPECTED_ROWS)" test "$rows" -eq "$EXPECTED_ROWS"
check "table: no malformed row" test "$malformed" -eq 0

# ================================================================ 5. what the table cannot hold
UNTIL_OK="until $((FAKE_NOW + 3600))"

# --- rules file missing or unreadable
mk_env norules; rm -f "$H/switch-rules.conf"; note t-hook "$UNTIL_OK"; note all "$UNTIL_OK"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "no rules file: a valid own note does not skip"
note k-hook keep; run_launcher "$L" "$FIX/k-hook.sh"; expect_run "no rules file: a valid keep note does not skip"
mk_env unreadablerules; note t-hook "$UNTIL_OK"; note all "$UNTIL_OK"; chmod 000 "$H/switch-rules.conf"
if [ -r "$H/switch-rules.conf" ]; then bad "unreadable rules file: precondition (running as a user that bypasses chmod 000?)" "    file is still readable"
else run_launcher "$L" "$FIX/t-hook.sh"; expect_run "unreadable rules file: the hook runs"; fi

# --- the rules-file grammar. Each case writes the rules, sets a valid own note, and says what t-hook does.
rules_case() { # name, expect(run|skip), rules content (printf %b-free: passed verbatim)
  mk_env "rules-$RULES_N"; RULES_N=$((RULES_N+1))
  printf '%s' "$3" >"$H/switch-rules.conf"; note t-hook "$UNTIL_OK"
  run_launcher "$L" "$FIX/t-hook.sh"
  if [ "$2" = skip ]; then expect_skip "rules: $1"; else expect_run "rules: $1"; fi
}
RULES_N=0
rules_case "a plain two-field line lists the hook (control)" skip $'t-hook timer\n'
rules_case "a last line with no trailing newline still counts" skip 't-hook timer'
rules_case "blank lines and a comment around a valid line" skip $'\n# header\n\n   \nt-hook timer\n\n'
rules_case "leading spaces before a valid line still count" skip $'   t-hook timer\n'
rules_case "leading tabs and spaces before a valid line still count" skip $'\t \tt-hook timer\n'
rules_case "a tab between the fields" skip $'t-hook\ttimer\n'
rules_case "several spaces and tabs between the fields" skip $'t-hook \t  timer\n'
rules_case "trailing spaces after the rule" skip $'t-hook timer   \n'
rules_case "the keep rule also lists a hook (control)" skip $'t-hook keep\n'
rules_case "a duplicate ID (same rule twice) is not listed" run $'t-hook timer\nt-hook timer\n'
rules_case "a duplicate ID with different rules is not listed" run $'t-hook timer\nt-hook keep\n'
rules_case "a duplicate ID with a line between is not listed" run $'t-hook timer\nk-hook keep\nt-hook timer\n'
rules_case "a duplicate ID counts even when the second line is invalid (unknown rule word): not listed" run $'t-hook timer\nt-hook bogus\n'
rules_case "a duplicate ID counts even when the first line is the invalid one: not listed" run $'t-hook bogus\nt-hook timer\n'
rules_case "a duplicate ID counts even when the second line has three fields: not listed" run $'t-hook timer\nt-hook timer extra\n'
# the keep-rule version: a keep hook with its own keep note (listed once is skipped; duplicated, even by an invalid line, runs)
keep_rules_case() { # name, expect, rules
  mk_env "rules-$RULES_N"; RULES_N=$((RULES_N+1))
  printf '%s' "$3" >"$H/switch-rules.conf"; note k-hook keep
  run_launcher "$L" "$FIX/k-hook.sh"
  if [ "$2" = skip ]; then expect_skip "rules: $1"; else expect_run "rules: $1"; fi
}
keep_rules_case "a keep hook listed once, with an own keep note, is skipped (control)" skip $'k-hook keep\n'
keep_rules_case "a duplicate keep ID counts even when the second line has an extra field: not listed" run $'k-hook keep\nk-hook keep extra\n'
keep_rules_case "a duplicate keep ID counts even when the first line is the one with an extra field: not listed" run $'k-hook keep extra\nk-hook keep\n'
rules_case "an ID that appears once in a comment and once as a line is listed" skip $'# t-hook timer\nt-hook timer\n'
rules_case "an unknown rule word is ignored" run $'t-hook always\n'
rules_case "the rule word is case sensitive" run $'t-hook TIMER\n'
rules_case "three fields is ignored" run $'t-hook timer extra\n'
rules_case "one field is ignored" run $'t-hook\n'
rules_case "a trailing comment makes four fields, ignored" run $'t-hook timer # note\n'
rules_case "a CRLF line ends the rule with a carriage return, so it is ignored" run $'t-hook timer\r\n'
rules_case "an ID that appears only in a comment is not listed" run $'# t-hook timer\n'
rules_case "a comment with no space after the hash is not a listing" run $'#t-hook timer\n'
rules_case "a comment indented by spaces is still a comment" run $'  # t-hook timer\n'
rules_case "a comment indented by a tab is still a comment" run $'\t# t-hook timer\n'
rules_case "a longer ID does not list the shorter one" run $'t-hook-2 timer\n'
rules_case "ID matching is case sensitive" run $'T-hook timer\n'
rules_case "a no-break space is not a separator" run $'t-hook\xc2\xa0timer\n'
rules_case "a no-break space before the ID makes a different ID" run $'\xc2\xa0t-hook timer\n'
rules_case "an em space is not a separator" run $'t-hook\xe2\x80\x83timer\n'
rules_case "an empty rules file lists nothing" run ''
rules_case "a line that is not valid UTF-8 is ignored and the next valid line counts" skip $'\xff\xfe junk\nt-hook timer\n'

# --- an unlisted hook is never skipped, even with every note valid
mk_env unlisted; note n-hook "$UNTIL_OK"; note all "$UNTIL_OK"
run_launcher "$L" "$FIX/n-hook.sh"; expect_run "an unlisted hook is never skipped, even with a valid own note and a valid all note"

# --- notes that are not plain regular files
mk_env odd
mkdir "$SW/t-hook"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "own note is a folder: the hook runs"
note all "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "own note is a folder + valid all note: skipped (each note judged alone)"
rm -rf "$SW"; mkdir -p "$SW"
printf '%s' "$UNTIL_OK" >"$TMP/valid-note"; ln -s "$TMP/valid-note" "$SW/t-hook"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "own note is a symlink to a valid note: the hook runs"
note all "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "own note is a symlink + valid all note: skipped"
rm -rf "$SW"; mkdir -p "$SW"
ln -s "$TMP/does-not-exist" "$SW/t-hook"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "own note is a dangling symlink: the hook runs"
rm -rf "$SW"; mkdir -p "$SW"
mkdir "$SW/all"; note t-hook "$UNTIL_OK"
run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "all note is a folder + valid own note: skipped"
rm -rf "$SW"; mkdir -p "$SW"
mkdir "$SW/all"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "all note is a folder alone: the hook runs"
rm -rf "$SW"; mkdir -p "$SW"
ln -s "$TMP/valid-note" "$SW/all"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "all note is a symlink to a valid note: the hook runs"
rm -rf "$SW"; mkdir -p "$SW"
note t-hook "$UNTIL_OK"; chmod 000 "$SW/t-hook"
if [ -r "$SW/t-hook" ]; then bad "unreadable own note: precondition" "    still readable"
else
  run_launcher "$L" "$FIX/t-hook.sh"; expect_run "unreadable own note: the hook runs"
  note all "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "unreadable own note + valid all note: skipped"
fi
rm -rf "$SW"; mkdir -p "$SW"
note all "$UNTIL_OK"; chmod 000 "$SW/all"
if [ -r "$SW/all" ]; then bad "unreadable all note: precondition" "    still readable"
else
  run_launcher "$L" "$FIX/t-hook.sh"; expect_run "unreadable all note alone: the hook runs"
  note t-hook "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "unreadable all note + valid own note: skipped"
fi
rm -rf "$SW"
printf 'not a folder' >"$H/state/switches"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "the switches folder is a plain file: the hook runs"
rm -f "$H/state/switches"; mkdir -p "$SW"

# --- NUL bytes and size
mk_env bytes
printf 'until %s\000' "$((FAKE_NOW + 3600))" >"$SW/t-hook"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "a NUL byte after a valid until note: the hook runs"
rm -f "$SW/t-hook"; printf 'keep\000' >"$SW/k-hook"
run_launcher "$L" "$FIX/k-hook.sh"; expect_run "a NUL byte after keep: the hook runs"
printf 'until 17650\00003600' >"$SW/t-hook"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "a NUL byte inside the digits: the hook runs"
printf '\000' >"$SW/t-hook"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "a note that is one NUL byte: the hook runs"
printf 'until %s\000' "$((FAKE_NOW + 3600))" >"$SW/all"; rm -f "$SW/t-hook" "$SW/k-hook"
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "a NUL byte after a valid until all note: the hook runs"
rm -f "$SW/all"
head -c 1048576 /dev/zero | tr '\000' 'a' >"$SW/t-hook"
RL_LOCALE=C run_launcher_timed "$L" "$FIX/t-hook.sh"; expect_run "a 1 MB note of text: answers promptly and the hook runs"
{ printf 'until %s\n' "$((FAKE_NOW + 3600))"; head -c 1048576 /dev/zero | tr '\000' 'a'; } >"$SW/t-hook"
run_launcher_timed "$L" "$FIX/t-hook.sh"; expect_run "a valid first line followed by 1 MB of text: the hook runs"
head -c 1048576 /dev/zero >"$SW/t-hook"
run_launcher_timed "$L" "$FIX/t-hook.sh"; expect_run "a 1 MB note of NUL bytes: answers promptly and the hook runs"
rm -f "$SW/t-hook"
{ printf 'keep'; head -c 1048576 /dev/zero | tr '\000' '\n'; } >"$SW/k-hook"
run_launcher_timed "$L" "$FIX/k-hook.sh"; expect_run "keep followed by 1 MB of newlines: the hook runs"
rm -f "$SW/k-hook"

# --- a clock that cannot be read makes every note doubtful, keep included
mk_env clock
control_note() { clear_notes; note t-hook "$UNTIL_OK"; }
control_note; set_clock "$FAKE_NOW"; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "clock control: a valid until note skips when the clock reads"
clear_notes; note k-hook keep; run_launcher "$L" "$FIX/k-hook.sh"; expect_skip "clock control: a keep note on a keep hook skips when the clock reads"
for badclock in "" "abc" "-5" "12 34" "1765000000x" "0x6a"; do
  set_clock "$badclock"; label="date prints [$badclock]"; [ -z "$badclock" ] && label="date prints nothing"
  control_note; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "bad clock ($label): a valid until own note does not skip"
  clear_notes; note k-hook keep; run_launcher "$L" "$FIX/k-hook.sh"; expect_run "bad clock ($label): a valid keep own note on a keep hook does not skip"
  clear_notes; note all "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "bad clock ($label): a valid all note does not skip"
done
set_clock_failing
control_note; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "bad clock (date exits 1, prints nothing): a valid until own note does not skip"
clear_notes; note k-hook keep; run_launcher "$L" "$FIX/k-hook.sh"; expect_run "bad clock (date exits 1, prints nothing): a valid keep own note on a keep hook does not skip"
clear_notes; note all "$UNTIL_OK"; run_launcher "$L" "$FIX/k-hook.sh"; expect_run "bad clock (date exits 1, prints nothing): a valid all note does not skip"
set_clock_failing_with_time "$FAKE_NOW"
control_note; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "bad clock (date prints a good epoch but exits 1): a valid until own note does not skip"
clear_notes; note k-hook keep; run_launcher "$L" "$FIX/k-hook.sh"; expect_run "bad clock (date prints a good epoch but exits 1): a valid keep own note on a keep hook does not skip"
clear_notes; note all "$UNTIL_OK"; run_launcher "$L" "$FIX/t-hook.sh"; expect_run "bad clock (date prints a good epoch but exits 1): a valid all note does not skip"
set_clock "$FAKE_NOW"
control_note; run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "clock control after the failing-date cases: the same note skips again once date succeeds"

# --- the folders come from beside the launcher, never from the environment or the working directory
mk_env beside
note t-hook "$UNTIL_OK"
mkdir -p "$TMP/decoyhome/.claude/hooks/state/switches" "$TMP/elsewhere/state/switches"
env -u HOME PATH="$TMP/bin:$ORIG_PATH" "$L" "$FIX/t-hook.sh" <"$TMP/stdin" >"$TMP/out" 2>"$TMP/err"; RC=$?
expect_skip "HOME unset: the note beside the launcher still skips"
HOME="$TMP/decoyhome" PATH="$TMP/bin:$ORIG_PATH" "$L" "$FIX/t-hook.sh" <"$TMP/stdin" >"$TMP/out" 2>"$TMP/err"; RC=$?
expect_skip "HOME points elsewhere: the note beside the launcher still skips"
mk_env beside2
printf '%s' "$UNTIL_OK" >"$TMP/decoyhome/.claude/hooks/state/switches/t-hook"
printf '%s' "$UNTIL_OK" >"$TMP/elsewhere/state/switches/t-hook"
printf '%s' "$UNTIL_OK" >"$TMP/elsewhere/state/switches/all"
printf '%s\n' 't-hook timer' >"$TMP/elsewhere/switch-rules.conf"
( cd "$TMP/elsewhere" && HOME="$TMP/decoyhome" CLAUDE_HOOKS_DIR="$TMP/decoyhome/.claude/hooks" HOOKS_DIR="$TMP/elsewhere" PATH="$TMP/bin:$ORIG_PATH" "$L" "$FIX/t-hook.sh" <"$TMP/stdin" >"$TMP/out" 2>"$TMP/err" ); RC=$?
expect_run "notes in HOME/.claude/hooks and in the working directory are ignored; nothing beside the launcher means run"

# ================================================================ 6. the spec's scenarios, with real hooks
# Scenario: a hook with no switch behaves exactly as before
printf '%s' '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"git push --force origin main"},"session_id":"s1","cwd":"/tmp"}' >"$TMP/stdin.guard"
check "git-guard.sh is executable on disk" test -x "$REAL_GIT_GUARD"
mk_env gherkin $'# fixture\ngit-guard timer\nt-hook timer\nk-hook keep\ndoc-guard keep\n'
( cd "$MARKER_ROOT" && "$REAL_GIT_GUARD" <"$TMP/stdin.guard" >"$TMP/dout" 2>"$TMP/derr" ); DRC=$?
( cd "$MARKER_ROOT" && PATH="$TMP/bin:$ORIG_PATH" "$L" "$REAL_GIT_GUARD" <"$TMP/stdin.guard" >"$TMP/out" 2>"$TMP/err" ); RC=$?
if [ "$DRC" -eq 2 ] && [ "$RC" -eq 2 ] && cmp -s "$TMP/dout" "$TMP/out" && cmp -s "$TMP/derr" "$TMP/err" && [ -s "$TMP/err" ]; then
  ok "no switch: the launcher runs the real git-guard.sh, exit 2, hook's own message on stderr, same output as running it directly"
else bad "no switch: the launcher runs the real git-guard.sh and matches a direct run" "    direct rc=$DRC, launcher rc=$RC, stdout same: $(cmp -s "$TMP/dout" "$TMP/out" && echo yes || echo no), stderr same: $(cmp -s "$TMP/derr" "$TMP/err" && echo yes || echo no)"; fi

# Scenario: a switched-off hook is skipped, then comes back by itself
note git-guard "until $((FAKE_NOW + 3600))"
before="$(cksum <"$SW/git-guard")"
guard_run() { ( cd "$MARKER_ROOT" && PATH="$TMP/bin:$ORIG_PATH" "$L" "$REAL_GIT_GUARD" <"$TMP/stdin.guard" >"$TMP/out" 2>"$TMP/err" ); RC=$?; }
set_clock "$FAKE_NOW"; guard_run
expect_skip "switch 1 hour ahead: the real git-guard.sh is skipped (exit 0, nothing printed)"
set_clock $((FAKE_NOW + 3599)); guard_run
expect_skip "switch 1 second before it expires: still skipped"
set_clock $((FAKE_NOW + 3600)); guard_run
if [ "$RC" -eq 2 ] && [ -s "$TMP/err" ]; then ok "the time has passed: the real git-guard.sh runs again (exit 2) with nothing having edited the file"
else bad "the time has passed: the real git-guard.sh runs again" "$(detail)"; fi
after="$(cksum <"$SW/git-guard")"
check "the expired note file is byte-identical afterwards (checksum before and after)" test "$before" = "$after"
printf '%s' "until $((FAKE_NOW + 3600))" | cmp -s - "$SW/git-guard" && ok "the expired note file still holds exactly what was written" || bad "the expired note file still holds exactly what was written" "    changed"
set_clock "$FAKE_NOW"

# Scenario: the all-off switch skips every switchable hook and nothing else
check "launcher-check.sh is executable on disk" test -x "$CHECK"
"$CHECK" >/dev/null 2>&1; CRC=$?
check "launcher-check.sh exits $CHECK_EXIT when run directly (got $CRC)" test "$CRC" -eq "$CHECK_EXIT"
clear_notes; note all "until $((FAKE_NOW + 3600))"
guard_run; expect_skip "all-off note 1 hour ahead, no own notes: git-guard is skipped"
run_launcher "$L" "$FIX/doc-guard.sh"; expect_skip "all-off note: doc-guard is skipped"
run_launcher "$L" "$FIX/t-hook.sh"; expect_skip "all-off note: a timer hook is skipped"
run_launcher "$L" "$FIX/k-hook.sh"; expect_skip "all-off note: a keep hook is skipped"
run_launcher "$L" "$FIX/n-hook.sh"; expect_run "all-off note: a hook that is not in the rules file still runs"
PATH="$TMP/bin:$ORIG_PATH" "$L" "$CHECK" <"$TMP/stdin" >"$TMP/out" 2>"$TMP/err"; RC=$?
if [ "$RC" -eq "$CHECK_EXIT" ]; then ok "all-off note: launcher-check.sh, which is not in the rules file, still runs and returns $CHECK_EXIT"
else bad "all-off note: launcher-check.sh still runs and returns $CHECK_EXIT" "$(detail)"; fi
set_clock $((FAKE_NOW + 3600))
guard_run; if [ "$RC" -eq 2 ]; then ok "the all-off time has passed: git-guard runs again (exit 2)"; else bad "the all-off time has passed: git-guard runs again" "$(detail)"; fi
run_launcher "$L" "$FIX/doc-guard.sh"; expect_run "the all-off time has passed: doc-guard runs again"
set_clock "$FAKE_NOW"

# Scenario: an all-off note cannot keep hooks off
clear_notes; note all keep
guard_run; if [ "$RC" -eq 2 ]; then ok "all note says keep: git-guard runs"; else bad "all note says keep: git-guard runs" "$(detail)"; fi
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "all note says keep: a timer hook runs"
run_launcher "$L" "$FIX/k-hook.sh"; expect_run "all note says keep: a keep hook runs"
run_launcher "$L" "$FIX/doc-guard.sh"; expect_run "all note says keep: doc-guard runs"
PATH="$TMP/bin:$ORIG_PATH" "$L" "$CHECK" <"$TMP/stdin" >/dev/null 2>&1; RC=$?
check "all note says keep: launcher-check.sh runs and returns $CHECK_EXIT" test "$RC" -eq "$CHECK_EXIT"

# Scenario: a protected hook cannot be kept off
clear_notes; note t-hook keep
run_launcher "$L" "$FIX/t-hook.sh"; expect_run "a timer hook whose own note says keep: the hook runs"
clear_notes; note git-guard keep
guard_run; if [ "$RC" -eq 2 ]; then ok "git-guard (a timer hook) with own note keep: runs and refuses"; else bad "git-guard with own note keep runs" "$(detail)"; fi
clear_notes; note k-hook keep
run_launcher "$L" "$FIX/k-hook.sh"; expect_skip "a keep hook whose own note says keep: skipped (control for the two rows above)"

# ================================================================ 7. the real repository
check "hooks/run-hook.sh is executable on disk" test -x "$DEFAULT_LAUNCHER"
check "hooks/lib/launcher-check.sh is executable on disk" test -x "$CHECK"
check "hooks/run-hook.sh starts with a bash shebang" test "$(head -n 1 "$DEFAULT_LAUNCHER" 2>/dev/null)" = '#!/bin/bash'
check "hooks/switch-rules.conf exists" test -r "$REAL_RULES"

EXPECT_TIMER="secret-command-guard scan-secrets git-guard merge-guard worktree-guard dependency-guard git-quiet-toggle"
EXPECT_KEEP="doc-guard judge-guard feature-sync-guard test-marker-guard hook-exec-pr-guard pane-dispatch-guard phase-guard memsearch-nudge slim-session-start pre-compact proactive-handoff pre-compact-handoff live-handoff handoff-keep-guard post-edit-hook context-handoff-watch"
want="$( { for i in $EXPECT_TIMER; do echo "$i timer"; done; for i in $EXPECT_KEEP; do echo "$i keep"; done; } | LC_ALL=C sort)"
got=""; nlines=0; junk=0
if [ -r "$REAL_RULES" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    set -f; set -- $line; set +f
    [ "$#" -eq 0 ] && continue
    case "$1" in '#'*) continue;; esac
    nlines=$((nlines+1))
    if [ "$#" -ne 2 ]; then junk=$((junk+1)); fi
    got="$got$1 ${2-}"$'\n'
  done <"$REAL_RULES"
  got="$(printf '%s' "$got" | LC_ALL=C sort)"
fi
if [ "$got" = "$want" ] && [ -n "$got" ]; then ok "switch-rules.conf lists exactly the 7 timer and 16 keep hooks, each once, and no others"
else bad "switch-rules.conf lists exactly the 7 timer and 16 keep hooks, each once, and no others" "$(diff <(printf '%s\n' "$want") <(printf '%s\n' "$got") 2>&1 | head -20)"; fi
check "switch-rules.conf has no line that is not a comment, blank or a two-field listing" test "$junk" -eq 0 -a "$nlines" -eq 23
for notlisted in verify-hook-wiring create-worktree launcher-check all; do
  if grep -Eq "^[[:space:]]*$notlisted([[:space:]]|\$)" "$REAL_RULES" 2>/dev/null; then bad "switch-rules.conf does not list $notlisted" "    listed"; else
    if [ -r "$REAL_RULES" ]; then ok "switch-rules.conf does not list $notlisted"; else bad "switch-rules.conf does not list $notlisted" "    rules file missing"; fi
  fi
done

# Hook IDs against settings.json. Both the old shape (the script path is the command) and the
# launcher shape (run-hook.sh, then the script path) are handled: the launcher's own token is skipped.
IDS_PY='
import json, os, re, sys
s = json.load(open(sys.argv[1]))
seen = []
for event, groups in s.get("hooks", {}).items():
    for g in groups:
        for h in g.get("hooks", []):
            for tok in re.findall(r"\$HOME/\.claude/hooks/[^\s\"\x27]+\.sh", h.get("command", "")):
                rel = tok[len("$HOME/.claude/hooks/"):]
                if rel == "run-hook.sh":
                    continue
                seen.append((os.path.basename(rel)[:-3], rel))
for i, rel in seen:
    print(i + "\t" + rel)
'
REG="$(/usr/bin/python3 -I -c "$IDS_PY" "$SETTINGS" 2>"$TMP/idserr")"; IDRC=$?
check "settings.json parses and registers hook scripts (rc=$IDRC)" test "$IDRC" -eq 0 -a -n "$REG"
if [ -n "$REG" ]; then printf '%s\n' "$REG" | LC_ALL=C sort -u >"$TMP/pairs"; else : >"$TMP/pairs"; fi
dups="$(cut -f1 "$TMP/pairs" | LC_ALL=C uniq -d | tr '\n' ' ')"
check "hook IDs are unique across different script paths in settings.json${dups:+ (duplicated: $dups)}" test -z "$dups" -a -s "$TMP/pairs"
check "no registered hook has the ID all" test -s "$TMP/pairs" -a -z "$(cut -f1 "$TMP/pairs" | grep -x all)"
check "no file under hooks/ is named all.sh" test -z "$(find "$HERE" -name all.sh 2>/dev/null)"
unmatched=""
if [ -r "$REAL_RULES" ]; then
  for id in $EXPECT_TIMER $EXPECT_KEEP; do
    n="$(cut -f1 "$TMP/pairs" | grep -cx -- "$id")"
    [ "$n" -eq 1 ] || unmatched="$unmatched $id($n)"
  done
else unmatched=" (rules file missing)"; fi
check "every rules-file ID matches exactly one registered script in settings.json${unmatched:+ (not: $unmatched)}" test -z "$unmatched"

# ================================================================ tally
printf '%d/%d passed\n' "$pass" "$((pass+fail))"
if [ "$fail" -eq 0 ] && [ "$LAUNCHER" = "$DEFAULT_LAUNCHER" ]; then
  ( cd "$MARKER_ROOT" && python3 -I hooks/lib/write-test-marker.py "$MARKER_SELF" ) \
    || { printf 'marker write FAILED\n' >&2; exit 1; }
fi
[ "$fail" -eq 0 ]
