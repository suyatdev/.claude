#!/usr/bin/env bash
# verify-hook-wiring.launcher.test.sh — the launcher half of the verify-hook-wiring.sh suite.
#
# Run: bash hooks/verify-hook-wiring.launcher.test.sh
# Also run as a child by hooks/verify-hook-wiring.test.sh, which adds this file's tally into its own
# before it writes the one test marker — so the marker covers both files. This file writes no marker.
#
# What it covers: hooks routed through hooks/run-hook.sh (the switch launcher). Contract: task 2 of
# docs/features/hook-dashboard.md, "Contract 2 — registration". Three things have to hold once a
# settings.json command reads `run-hook.sh <hook>`:
#   1. check 1 looks at the hook BEHIND the launcher, not only the launcher;
#   2. drift lines name that hook, never `run-hook.sh`;
#   3. when anything is routed, the launcher is probed and the switch notes are read, and a broken
#      launcher, a valid all-off note, or a hook whose own note counts is announced on screen (one JSON line)
#      as well as to the model (Contract 4 of docs/features/hook-switch-visibility.md names the last one).
# A settings.json with no launcher command must stay exactly as silent as before: that is asserted too.
#
# Same conventions as the main suite: a throwaway ~/.claude under a FAKE $HOME per case, and every case
# asserts exit 0, an exact stdout line count, empty stderr, wanted substrings present AND unwanted ones
# absent. The REAL task-1 files (run-hook.sh, switch-rules.conf, lib/hook_switches.py,
# lib/launcher-check.sh) are copied into each fixture, so a change to them is exercised here.
#
# The whole case list runs once per python3 on offer: the default PATH (the system 3.9) and, when it is
# a different version, /opt/homebrew/bin first (3.14). The hook calls a plain `python3`, so PATH picks.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK="$HERE/verify-hook-wiring.sh"
SRC="$HERE"
TMP="$(mktemp -d)"
# A unique argument for the process the "hangs" launcher starts, so a leftover can be found by it.
SLEEP_ARG="30.$$"
cleanup() { pkill -f "sleep $SLEEP_ARG" 2>/dev/null; rm -rf "$TMP"; }
trap cleanup EXIT

pass=0; fail=0
PYTAG=""
ok()  { printf 'ok   — %s [%s]\n' "$1" "$PYTAG"; pass=$((pass+1)); }
bad() { printf 'FAIL — %s [%s]\n%s\n' "$1" "$PYTAG" "$2"; fail=$((fail+1)); }

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid
export GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
export GIT_CONFIG_NOSYSTEM=1
# See the main suite: a fake $HOME does not sever git's global config; only this does.
export GIT_CONFIG_GLOBAL=/dev/null
# Every printed time is local time; pinning TZ makes the expected string computable in this file.
export TZ=UTC

for f in run-hook.sh switch-rules.conf lib/hook_switches.py lib/launcher-check.sh; do
  [ -f "$SRC/$f" ] || { printf 'FAIL — precondition: hooks/%s is missing; nothing below means anything\n' "$f"; exit 1; }
done
[ -x "$SRC/run-hook.sh" ] && [ -x "$SRC/lib/launcher-check.sh" ] ||
  { printf 'FAIL — precondition: run-hook.sh / lib/launcher-check.sh are not executable\n'; exit 1; }

PFX='verify-hook-wiring:'

# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------
base_settings() { cat <<'JSON'
{
  "permissions": { "defaultMode": "default" },
  "model": "opus[1m]",
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "$HOME/.claude/hooks/git-guard.sh" },
          { "type": "command", "command": "$HOME/.claude/hooks/doc-guard.sh" },
          { "type": "command", "command": "$HOME/.claude/hooks/judge-guard.sh" }
        ]
      },
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "if [ -f \"$HOME/.orca/agent-hooks/claude-hook.sh\" ] && [ -r \"$HOME/.orca/agent-hooks/claude-hook.sh\" ]; then /bin/sh \"$HOME/.orca/agent-hooks/claude-hook.sh\"; else cat >/dev/null 2>&1 || :; fi",
            "timeout": 10
          }
        ]
      }
    ],
    "SessionStart": [
      {
        "hooks": [
          { "type": "command", "command": "$HOME/.claude/hooks/memsearch-nudge.sh" },
          { "type": "command", "command": "$HOME/.claude/hooks/handoff/proactive-handoff.sh save" }
        ]
      }
    ]
  },
  "statusLine": { "type": "command", "command": "bash \"$HOME/.claude/statusline-command.sh\"" },
  "enabledPlugins": { "superpowers@claude-plugins-official": true }
}
JSON
}

# Routes git-guard and doc-guard through the launcher, the way the real settings.json will.
ROUTE_BODY='for g in d["hooks"]["PreToolUse"][0]["hooks"]:
    if "git-guard" in g["command"] or "doc-guard" in g["command"]:
        g["command"] = "$HOME/.claude/hooks/run-hook.sh " + g["command"]'

REAL_HOOKS="git-guard.sh doc-guard.sh judge-guard.sh memsearch-nudge.sh"
stub_script() { printf '#!/bin/sh\nexit 0\n' > "$1"; chmod 755 "$1"; }

edit_json() { # $1 file, $2 python body operating on the dict `d`
  python3 -c '
import json, sys
p = sys.argv[1]
d = json.load(open(p))
exec(sys.argv[2])
json.dump(d, open(p, "w"), indent=2)
' "$1" "$2"
}

# new_fixture <name> <routed|plain> [python body applied to settings before the HEAD commit]
# -> echoes the fake HOME. The task-1 files are copied with their modes (cp -p); HEAD holds the
# settings as given, so a fresh fixture has no drift.
new_fixture() {
  local h="$TMP/$PYTAG-$1" s
  mkdir -p "$h/.claude/hooks/lib" "$h/.claude/hooks/handoff"
  for s in $REAL_HOOKS; do stub_script "$h/.claude/hooks/$s"; done
  stub_script "$h/.claude/hooks/handoff/proactive-handoff.sh"
  cp -p "$SRC/run-hook.sh" "$SRC/switch-rules.conf" "$h/.claude/hooks/"
  cp -p "$SRC/lib/hook_switches.py" "$SRC/lib/launcher-check.sh" "$h/.claude/hooks/lib/"
  base_settings > "$h/.claude/settings.json"
  [ "$2" = routed ] && edit_json "$h/.claude/settings.json" "$ROUTE_BODY"
  [ -n "${3:-}" ] && edit_json "$h/.claude/settings.json" "$3"
  git -C "$h/.claude" init -q -b main
  git -C "$h/.claude" add -A
  git -C "$h/.claude" commit -q -m base
  printf '%s' "$h"
}

# badhead <home>: commits a settings.json that is not valid JSON on top of the fixture's HEAD, then puts
# the valid live file back, uncommitted. The branch stays attached, so the HEAD comparison is armed.
badhead() {
  local g="$1/.claude"
  cp "$g/settings.json" "$TMP/live-settings.keep"
  printf '{"hooks": ' > "$g/settings.json"
  git -C "$g" commit -q -am "malformed settings.json"
  cp "$TMP/live-settings.keep" "$g/settings.json"
  git -C "$g" symbolic-ref -q HEAD >/dev/null || bad "fixture: badhead stays on a branch" "  HEAD is detached"
  git -C "$g" show HEAD:settings.json | python3 -c 'import json, sys
try:
    json.load(sys.stdin)
except ValueError:
    sys.exit(0)
sys.exit(1)' || bad "fixture: the committed settings.json is malformed" "  it parses as JSON"
}

switch_dir() { printf '%s/.claude/hooks/state/switches' "$1"; }
put_note() { # $1 home, $2 note file name, $3 content
  mkdir -p "$(switch_dir "$1")"; printf '%s\n' "$3" > "$(switch_dir "$1")/$2"
}
fmt_time() { /usr/bin/python3 -I -c 'import sys, time
print(time.strftime("%Y-%m-%d %H:%M", time.localtime(int(sys.argv[1]))))' "$1"; }

# ---------------------------------------------------------------------------
# Assertions
# ---------------------------------------------------------------------------
check() { # $1 desc, $2 fake HOME, $3 want-lines, $4 "pat|pat|..", $5 "notpat|.."  (plain text output)
  local desc="$1" h="$2" want="$3" wants="$4" nots="$5" out rc err lines ok_=1 detail=""
  out="$(HOME="$h" bash "$HOOK" 2>"$TMP/stderr")"; rc=$?
  err="$(cat "$TMP/stderr")"
  lines=0; [ -n "$out" ] && lines=$(printf '%s\n' "$out" | wc -l | tr -d ' ')
  [ "$rc" -eq 0 ] || { ok_=0; detail="$detail rc=$rc(want 0)"; }
  [ -z "$err" ] || { ok_=0; detail="$detail stderr:<$err>"; }
  [ "$lines" -eq "$want" ] || { ok_=0; detail="$detail lines=$lines want=$want"; }
  local IFS='|'
  for p in $wants; do
    [ -z "$p" ] && continue
    case "$out" in (*"$p"*) ;; (*) ok_=0; detail="$detail missing:<$p>";; esac
  done
  for p in $nots; do
    [ -z "$p" ] && continue
    case "$out" in (*"$p"*) ok_=0; detail="$detail unwanted:<$p>";; esac
  done
  unset IFS
  if [ "$ok_" -eq 1 ]; then ok "$desc"; else bad "$desc" "  got: $out
  why:$detail"; fi
}

# Reads the single JSON line: exactly the two top-level keys, SessionStart, every additionalContext
# line a finding line, then the four substring lists. Prints nothing and exits 0 when all hold.
JSONCHK="$TMP/jsoncheck.py"
cat > "$JSONCHK" <<'PY'
import json, sys

out, sm_want, sm_not, ac_want, ac_not = sys.argv[1:6]
problems = []
try:
    d = json.loads(out)
except ValueError as exc:
    print("not JSON: %s" % exc)
    sys.exit(1)
if not isinstance(d, dict) or set(d) != {"systemMessage", "hookSpecificOutput"}:
    print("top-level keys are not exactly systemMessage + hookSpecificOutput: %r" % (sorted(d) if isinstance(d, dict) else d,))
    sys.exit(1)
sm, hso = d["systemMessage"], d["hookSpecificOutput"]
if not isinstance(sm, str) or not sm.strip():
    problems.append("systemMessage is not a non-empty string")
    sm = ""
if not isinstance(hso, dict) or set(hso) != {"hookEventName", "additionalContext"}:
    problems.append("hookSpecificOutput keys are not exactly hookEventName + additionalContext")
    hso = {}
if hso.get("hookEventName") != "SessionStart":
    problems.append("hookEventName is %r, not SessionStart" % (hso.get("hookEventName"),))
ac = hso.get("additionalContext", "")
if not isinstance(ac, str) or not ac.strip():
    problems.append("additionalContext is not a non-empty string")
    ac = ""
for line in ac.split("\n"):
    if not line.startswith("verify-hook-wiring:"):
        problems.append("additionalContext line without the prefix: %r" % line)
for label, text, wants, nots in (("systemMessage", sm, sm_want, sm_not), ("additionalContext", ac, ac_want, ac_not)):
    for pat in wants.split("|"):
        if pat and pat not in text:
            problems.append("%s lacks <%s>" % (label, pat))
    for pat in nots.split("|"):
        if pat and pat in text:
            problems.append("%s unexpectedly has <%s>" % (label, pat))
if problems:
    print("; ".join(problems))
    sys.exit(1)
PY

check_json() { # $1 desc, $2 HOME, $3 systemMessage wants, $4 systemMessage nots, $5 context wants, $6 context nots
  local desc="$1" h="$2" out rc err lines why
  out="$(HOME="$h" bash "$HOOK" 2>"$TMP/stderr")"; rc=$?
  err="$(cat "$TMP/stderr")"
  lines=0; [ -n "$out" ] && lines=$(printf '%s\n' "$out" | wc -l | tr -d ' ')
  if [ "$rc" -ne 0 ]; then bad "$desc" "  rc=$rc(want 0)"; return; fi
  if [ -n "$err" ]; then bad "$desc" "  stderr:<$err>"; return; fi
  if [ "$lines" -ne 1 ]; then bad "$desc" "  lines=$lines want=1; got: $out"; return; fi
  why="$(/usr/bin/python3 -I "$JSONCHK" "$out" "$3" "$4" "$5" "$6")" && { ok "$desc"; return; }
  bad "$desc" "  got: $out
  why: $why"
}

# The shape of systemMessage as a whole. $3 is the last sentence, exactly; each further argument is a text that
# must come before it, in the order given. With no further argument the message IS $3 and nothing else. The
# sentence sits after a single space, so a stray separator or a doubled sentence fails.
MSGCHK="$TMP/msgcheck.py"
cat > "$MSGCHK" <<'PY'
import json, sys

out, tail = sys.argv[1], sys.argv[2]
before = sys.argv[3:]
try:
    message = json.loads(out)["systemMessage"]
except (ValueError, KeyError, TypeError) as exc:
    print("no systemMessage to read: %s" % exc)
    sys.exit(1)
if not before:
    if message != tail:
        print("systemMessage is %r, want exactly %r" % (message, tail))
        sys.exit(1)
    sys.exit(0)
if not message.endswith(" " + tail):
    print("systemMessage does not end with a space and %r: %r" % (tail, message))
    sys.exit(1)
at = 0
for text in before:
    found = message.find(text, at)
    if found < 0:
        print("%r is missing, or comes out of order, before the last sentence: %r" % (text, message))
        sys.exit(1)
    at = found + len(text)
if message.count(tail) != 1:
    print("the last sentence appears more than once: %r" % message)
    sys.exit(1)
PY

check_message() { # $1 desc, $2 HOME, $3 last sentence, $4... texts that must precede it, in order
  local desc="$1" h="$2" tail="$3" out why
  shift 3
  out="$(HOME="$h" bash "$HOOK" 2>/dev/null)"
  why="$(/usr/bin/python3 -I "$MSGCHK" "$out" "$tail" "$@")" && { ok "$desc"; return; }
  bad "$desc" "  got: $out
  why: $why"
}

# One launcher-fault case. $3 kind: "blocking" or "not running"; $4 the reason the finding states;
# $5 extra additionalContext wants; $6 (optional) text that must appear in NEITHER field (the old wording a
# case has just been moved off). The caller has already broken the launcher in $2.
fault_case() { # $1 desc, $2 home, $3 kind, $4 reason, $5 extra context wants, $6 optional text that must be absent
  local desc="$1" h="$2" L="$2/.claude/hooks/run-hook.sh" smw smn acw acn
  if [ "$3" = blocking ]; then
    smw="run-hook.sh|blocking every command|cd ~/.claude && git checkout -- hooks/run-hook.sh|claude --settings '{\"disableAllHooks\": true}'"
    smn=""
    acw="$PFX the hook launcher is broken — $L $4, so the switchable hooks are blocking every command|$5"
    acn="are not running"
  else
    smw="run-hook.sh|not running|$4|cd ~/.claude && git checkout -- hooks/run-hook.sh"
    smn="blocking every command|disableAllHooks"
    acw="$PFX the hook launcher is broken — $L $4, so the switchable hooks are not running|$5"
    acn="blocking every command"
  fi
  if [ -n "${6:-}" ]; then smn="${smn:+$smn|}$6"; acn="${acn:+$acn|}$6"; fi
  check_json "$desc" "$h" "$smw" "$smn" "$acw" "$acn"
}

run_cases() {
  local H L C now T T2 T3 TAIL ALL_SENTENCE t0 t1 left

  # =========================================================================
  # Fixture sanity: without this, "healthy" below could be healthy for the wrong reason
  # =========================================================================
  H="$(new_fixture sanity routed)"
  L="$H/.claude/hooks/run-hook.sh"; C="$H/.claude/hooks/lib/launcher-check.sh"
  "$L" "$C" </dev/null >/dev/null 2>&1; [ $? -eq 47 ] && ok "fixture: the copied launcher exits 47 on launcher-check.sh" ||
    bad "fixture: the copied launcher exits 47 on launcher-check.sh" "  the healthy cases below would not be healthy"

  # =========================================================================
  # 1. Routed and healthy
  # =========================================================================
  H="$(new_fixture healthy routed)"
  check "routed and healthy: no output at all" "$H" 0 "" ""

  # =========================================================================
  # 2-4. Check 1 follows the launcher to the hook behind it
  # =========================================================================
  H="$(new_fixture behind-missing routed)"; rm -f "$H/.claude/hooks/git-guard.sh"
  check "hook behind the launcher missing: that hook is named, the launcher is not" "$H" 1 \
    "$PFX|PreToolUse hook cannot run — no such file: $H/.claude/hooks/git-guard.sh" \
    "run-hook.sh|not executable|doc-guard.sh|judge-guard.sh"

  H="$(new_fixture behind-notexec routed)"; chmod 644 "$H/.claude/hooks/doc-guard.sh"
  check "hook behind the launcher not executable: named as not executable" "$H" 1 \
    "$PFX|PreToolUse hook cannot run — not executable: $H/.claude/hooks/doc-guard.sh" \
    "run-hook.sh|no such file|git-guard.sh|judge-guard.sh"

  H="$(new_fixture no-second-word routed \
    'd["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "$HOME/.claude/hooks/run-hook.sh"}]}]')"
  check "launcher command with no second word: says it is given no hook" "$H" 1 \
    "$PFX|Stop hook cannot run — run-hook.sh is given no hook to run" \
    "no such file|not executable|drift"

  H="$(new_fixture bare-second-word routed \
    'd["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "$HOME/.claude/hooks/run-hook.sh git-guard.sh"}]}]')"
  check "second word with no slash is not an identifiable hook path" "$H" 1 \
    "$PFX|Stop hook cannot run — run-hook.sh is given no hook to run" \
    "no such file|not executable|drift"

  H="$(new_fixture unresolved-second-word routed \
    'd["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "$HOME/.claude/hooks/run-hook.sh $NOPE/hooks/x.sh"}]}]')"
  check "second word with an unresolvable variable is not an identifiable hook path" "$H" 1 \
    "$PFX|Stop hook cannot run — run-hook.sh is given no hook to run" \
    "no such file|not executable|drift"

  # The hook's own arguments after the second word must not be read as the hook: the missing file
  # is named, and the argument `save` is not mistaken for it.
  H="$(new_fixture behind-with-args routed \
    'd["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "$HOME/.claude/hooks/run-hook.sh $HOME/.claude/hooks/handoff/missing-one.sh save"}]}]')"
  check "a hook behind the launcher with its own argument still resolves" "$H" 1 \
    "$PFX|Stop hook cannot run — no such file: $H/.claude/hooks/handoff/missing-one.sh" \
    "run-hook.sh|save|git-guard.sh|doc-guard.sh|proactive-handoff.sh"

  # =========================================================================
  # 5-11. The launcher itself is probed
  # =========================================================================
  H="$(new_fixture l-syntax routed)"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"
  fault_case "launcher with a syntax error: blocking, with the recovery steps" "$H" blocking "exited 2" ""

  H="$(new_fixture l-empty routed)"; : > "$H/.claude/hooks/run-hook.sh"; chmod 755 "$H/.claude/hooks/run-hook.sh"
  fault_case "empty launcher file: not running, could not be started in a test run" "$H" "not running" \
    "could not be started in a test run" "" "could not start"

  H="$(new_fixture l-skipall routed)"
  printf '#!/bin/bash\ncat >/dev/null; exit 0\n' > "$H/.claude/hooks/run-hook.sh"
  fault_case "launcher that skips every hook: not running, exited 0" "$H" "not running" "exited 0" ""

  H="$(new_fixture l-missing routed)"; rm -f "$H/.claude/hooks/run-hook.sh"
  fault_case "launcher missing: not running, and check 1 says no such file for it" "$H" "not running" \
    "could not be started in a test run" "$PFX PreToolUse hook cannot run — no such file: $H/.claude/hooks/run-hook.sh" "could not start"

  H="$(new_fixture l-notexec routed)"; chmod 644 "$H/.claude/hooks/run-hook.sh"
  fault_case "launcher not executable: not running, and check 1 says not executable for it" "$H" "not running" \
    "could not be started in a test run" "$PFX PreToolUse hook cannot run — not executable: $H/.claude/hooks/run-hook.sh" "could not start"

  H="$(new_fixture l-exit3 routed)"
  printf '#!/bin/bash\nexit 3\n' > "$H/.claude/hooks/run-hook.sh"
  fault_case "launcher that exits 3: not running, exited 3" "$H" "not running" "exited 3" ""

  # A hang: the probe must give up after 2 seconds, kill the whole process group, and not leave the
  # `sleep` behind. The unique argument is how a leftover is found.
  H="$(new_fixture l-hang routed)"
  printf '#!/bin/bash\nsleep %s\n' "$SLEEP_ARG" > "$H/.claude/hooks/run-hook.sh"
  t0="$(date +%s)"
  fault_case "launcher that hangs: not running, timed out after 2 seconds" "$H" "not running" "timed out after 2 seconds" ""
  t1="$(date +%s)"
  [ $((t1 - t0)) -le 5 ] && ok "the hang case finished in under 6 seconds" ||
    bad "the hang case finished in under 6 seconds" "  took $((t1 - t0))s"
  sleep 1
  left="$(pgrep -f "sleep $SLEEP_ARG" 2>/dev/null)"
  if [ -z "$left" ]; then ok "no sleep child is left running after the timeout"
  else pkill -f "sleep $SLEEP_ARG" 2>/dev/null; bad "no sleep child is left running after the timeout" "  still running: $left"; fi

  # =========================================================================
  # 12. launcher-check.sh itself broken: untested, and run-hook.sh is not blamed
  # =========================================================================
  for how in missing "not executable"; do
    H="$(new_fixture "untested-${how// /-}" routed)"
    C="$H/.claude/hooks/lib/launcher-check.sh"
    if [ "$how" = missing ]; then rm -f "$C"; else chmod 644 "$C"; fi
    check_json "launcher-check.sh $how: untested, naming it, without calling run-hook.sh broken" "$H" \
      "launcher-check.sh|cd ~/.claude && git checkout -- hooks/lib/launcher-check.sh" \
      "is broken|blocking every command|not running|checkout -- hooks/run-hook.sh" \
      "$PFX the hook launcher could not be tested — $C is $how" \
      "launcher is broken"
  done

  # =========================================================================
  # 13. Not routed: nothing about the launcher or the switches is read
  # =========================================================================
  now="$(date +%s)"
  H="$(new_fixture unrouted-broken plain)"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"
  put_note "$H" all "until $((now + 3600))"
  check "not routed: a broken launcher and an all-off note stay silent" "$H" 0 "" ""

  H="$(new_fixture unrouted-notes plain)"
  put_note "$H" doc-guard "until $((now + 3600))"
  put_note "$H" judge-guard keep
  check "not routed: own switch notes stay silent" "$H" 0 "" ""

  # =========================================================================
  # 14. Switch lines (routed, healthy launcher): one line per own note that counts in additionalContext,
  # and, since Contract 4 of docs/features/hook-switch-visibility.md, one sentence on screen, so the
  # output is JSON as soon as one such note counts.
  # =========================================================================
  now="$(date +%s)"; T="$(fmt_time $((now + 3600)))"
  H="$(new_fixture sw-until routed)"; put_note "$H" doc-guard "until $((now + 3600))"
  check_json "own until note on doc-guard: switched off until <time>" "$H" \
    "Switched off: doc-guard (until $T). Use /hook-dashboard to switch them back on." "git-guard|kept off" \
    "$PFX doc-guard is switched off until $T" "kept off|git-guard"

  H="$(new_fixture sw-until-timer routed)"; put_note "$H" git-guard "until $((now + 3600))"
  check_json "own until note on a timer hook: switched off until <time>" "$H" \
    "Switched off: git-guard (until $T). Use /hook-dashboard to switch them back on." "doc-guard|kept off" \
    "$PFX git-guard is switched off until $T" "kept off|doc-guard"

  H="$(new_fixture sw-keep routed)"; put_note "$H" doc-guard keep
  check_json "own keep note on doc-guard: kept off until switched back on" "$H" \
    "Switched off: doc-guard (kept off). Use /hook-dashboard to switch them back on." "git-guard|until" \
    "$PFX doc-guard is kept off until it is switched back on" "switched off until|git-guard"

  H="$(new_fixture sw-keep-timer routed)"; put_note "$H" git-guard keep
  check "keep note on a timer hook (git-guard): no line, it does not count" "$H" 0 "" ""

  H="$(new_fixture sw-doubtful routed)"
  put_note "$H" doc-guard "until $((now - 100))"
  put_note "$H" judge-guard banana
  check "expired and malformed notes: no line" "$H" 0 "" ""

  H="$(new_fixture sw-unlisted routed)"; put_note "$H" not-in-the-rules "until $((now + 3600))"
  check "a note for an ID the rules file does not list: no line" "$H" 0 "" ""

  H="$(new_fixture sw-stray routed)"
  put_note "$H" .doc-guard.k3j2.tmp "until $((now + 3600))"
  put_note "$H" all.tmp4471 "until $((now + 3600))"
  check "stray temp files in the switches folder: no line" "$H" 0 "" ""

  H="$(new_fixture sw-stray-real routed)"
  put_note "$H" .doc-guard.k3j2.tmp "until $((now + 3600))"
  put_note "$H" doc-guard "until $((now + 3600))"
  check "a stray temp file beside a real note: only the real note is reported" "$H" 1 \
    "$PFX doc-guard is switched off until $T" "tmp|k3j2"

  H="$(new_fixture sw-two routed)"
  put_note "$H" judge-guard keep
  put_note "$H" doc-guard "until $((now + 3600))"
  check_json "two own notes: two lines in additionalContext, one sentence on screen" "$H" \
    "Switched off: doc-guard (until $T), judge-guard (kept off). Use /hook-dashboard to switch them back on." "" \
    "$PFX doc-guard is switched off until $T|$PFX judge-guard is kept off until it is switched back on" ""
  # One JSON line holds every name, so the order is read inside the fields: the lines in
  # additionalContext are joined by a newline, the names in systemMessage by a comma.
  check_json "...and in alphabetical order of ID (doc-guard before judge-guard)" "$H" \
    "doc-guard (until $T), judge-guard (kept off)" "judge-guard (kept off), doc-guard" \
    "$PFX doc-guard is switched off until $T"$'\n'"$PFX judge-guard is kept off until it is switched back on" ""

  # Times are LOCAL time. Under UTC a gmtime-for-localtime mistake is invisible, so one case runs under
  # a zone with a half-hour offset and asserts the rendering moved with it.
  H="$(new_fixture sw-tz routed)"; put_note "$H" doc-guard "until $((now + 3600))"
  TZ=Asia/Kolkata; export TZ
  T2="$(fmt_time $((now + 3600)))"
  [ "$T2" != "$T" ] || bad "fixture: Asia/Kolkata renders differently from UTC" "  both gave $T"
  check "times print in local time (TZ=Asia/Kolkata)" "$H" 1 "$PFX doc-guard is switched off until $T2" "$T"
  # The case above only reads the line in additionalContext; this one reads the time on screen.
  check_json "the on-screen time is local time too (TZ=Asia/Kolkata)" "$H" \
    "Switched off: doc-guard (until $T2)." "$T" "$PFX doc-guard is switched off until $T2" "$T"
  TZ=UTC; export TZ

  # =========================================================================
  # 14b. Contract 4: the sentence "Switched off: ..." on screen. Exact wording, so each case reads the whole
  # of systemMessage (check_message) as well as the shape of the object and its two fields (check_json).
  # =========================================================================
  TAIL=" Use /hook-dashboard to switch them back on."
  now="$(date +%s)"; T="$(fmt_time $((now + 3600)))"; T3="$(fmt_time $((now + 7200)))"
  ALL_SENTENCE="All switchable hooks are switched off until $T3. To turn them back on early, use /hook-dashboard or delete ~/.claude/hooks/state/switches/all."

  H="$(new_fixture m-keep routed)"; put_note "$H" doc-guard keep
  check_message "one hook kept off: the message is that sentence and nothing else" "$H" \
    "Switched off: doc-guard (kept off).$TAIL"
  check_json "one hook kept off: additionalContext still has its line" "$H" \
    "Switched off: doc-guard" "launcher|All switchable" \
    "$PFX doc-guard is kept off until it is switched back on" ""

  H="$(new_fixture m-timer routed)"; put_note "$H" git-guard "until $((now + 3600))"
  check_message "one hook on a timer: the sentence names it with its time" "$H" \
    "Switched off: git-guard (until $T).$TAIL"

  H="$(new_fixture m-example routed)"
  put_note "$H" doc-guard keep; put_note "$H" git-guard "until $((now + 3600))"
  check_message "the sentence from the spec: doc-guard kept off, git-guard on a timer" "$H" \
    "Switched off: doc-guard (kept off), git-guard (until $T).$TAIL"

  # Four hooks, notes written in an order unlike the alphabet, each with its own time.
  H="$(new_fixture m-several routed)"
  put_note "$H" scan-secrets "until $((now + 7200))"; put_note "$H" judge-guard "until $((now + 7200))"
  put_note "$H" git-guard "until $((now + 3600))"; put_note "$H" doc-guard keep
  check_message "several hooks: alphabetical order, each with its own time" "$H" \
    "Switched off: doc-guard (kept off), git-guard (until $T), judge-guard (until $T3), scan-secrets (until $T3).$TAIL"

  H="$(new_fixture m-all-alone routed)"; put_note "$H" all "until $((now + 7200))"
  check_message "all-off alone: the message is the all-off sentence, with no switched-off sentence" "$H" "$ALL_SENTENCE"
  check_json "all-off alone: the sentence is absent from systemMessage" "$H" \
    "All switchable hooks are switched off until $T3" "Switched off:|(kept off)|(until" \
    "$PFX all switchable hooks are switched off until $T3" "$PFX doc-guard"

  H="$(new_fixture m-all-own routed)"
  put_note "$H" all "until $((now + 7200))"; put_note "$H" judge-guard "until $((now + 3600))"
  put_note "$H" doc-guard keep
  check_message "all-off plus own notes: all-off sentence first, then doc-guard before judge-guard" "$H" \
    "Switched off: doc-guard (kept off), judge-guard (until $T).$TAIL" "$ALL_SENTENCE"
  check_json "all-off plus own notes: additionalContext has the all-off line and both own lines" "$H" \
    "doc-guard (kept off), judge-guard (until $T)" "" \
    "$PFX all switchable hooks are switched off until $T3|$PFX doc-guard is kept off|$PFX judge-guard is switched off until $T" ""

  H="$(new_fixture m-bad-launcher routed)"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"; put_note "$H" doc-guard keep
  check_message "broken launcher plus an own note: the launcher sentence first, then the switched-off one" "$H" \
    "Switched off: doc-guard (kept off).$TAIL" "The hook launcher run-hook.sh is broken (exited 2)"
  check_json "broken launcher plus an own note: additionalContext has both lines" "$H" \
    "blocking every command|Switched off: doc-guard" "" \
    "$PFX the hook launcher is broken — $H/.claude/hooks/run-hook.sh exited 2, so the switchable hooks are blocking every command|$PFX doc-guard is kept off until it is switched back on" ""

  H="$(new_fixture m-untested routed)"; rm -f "$H/.claude/hooks/lib/launcher-check.sh"
  put_note "$H" git-guard "until $((now + 3600))"
  check_message "untested launcher plus an own note: the untested sentence first, then the switched-off one" "$H" \
    "Switched off: git-guard (until $T).$TAIL" "could not be tested because hooks/lib/launcher-check.sh is missing"

  H="$(new_fixture m-all-launcher-own routed)"
  printf '#!/bin/bash\nexit 3\n' > "$H/.claude/hooks/run-hook.sh"
  put_note "$H" all "until $((now + 7200))"; put_note "$H" doc-guard keep
  check_message "launcher, all-off and own notes together: three sentences in that order" "$H" \
    "Switched off: doc-guard (kept off).$TAIL" "The hook launcher run-hook.sh is broken (exited 3)" "$ALL_SENTENCE"

  # Only notes that count are named. An expired note alone changes nothing: plain text, no output.
  H="$(new_fixture m-expired routed)"; put_note "$H" doc-guard "until $((now - 100))"
  check "an expired note alone: no output at all" "$H" 0 "" ""

  H="$(new_fixture m-expired-launcher routed)"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"
  put_note "$H" doc-guard "until $((now - 100))"; put_note "$H" judge-guard banana
  check_json "an expired and a malformed note beside a broken launcher: not named" "$H" \
    "blocking every command" "Switched off:|doc-guard|judge-guard" \
    "$PFX the hook launcher is broken" "doc-guard|judge-guard|switched off|kept off"

  H="$(new_fixture m-wrong-kind routed)"
  put_note "$H" git-guard keep; put_note "$H" doc-guard "until $((now + 3600))"
  check_message "a keep note on a timer hook does not count: only doc-guard is named" "$H" \
    "Switched off: doc-guard (until $T).$TAIL"
  check_json "...and git-guard is in neither field" "$H" "doc-guard" "git-guard" "$PFX doc-guard" "git-guard"

  H="$(new_fixture m-stray routed)"
  put_note "$H" .doc-guard.k3j2.tmp "until $((now + 3600))"; put_note "$H" all.tmp4471 "until $((now + 3600))"
  put_note "$H" judge-guard keep
  check_message "stray temp files in the switches folder are not named" "$H" \
    "Switched off: judge-guard (kept off).$TAIL"

  H="$(new_fixture m-unlisted routed)"
  put_note "$H" not-in-the-rules "until $((now + 3600))"; put_note "$H" doc-guard keep
  check_message "a note for an ID the rules file does not list is not named" "$H" \
    "Switched off: doc-guard (kept off).$TAIL"

  # The readers broken: no sentence is invented, and the one line keeps its plain-text form.
  H="$(new_fixture m-readers-gone routed)"
  rm -f "$H/.claude/hooks/lib/hook_switches.py"; put_note "$H" doc-guard keep
  check "hook_switches.py missing beside a note: still the one plain line, no sentence" "$H" 1 \
    "$PFX the hook switches could not be read" "Switched off|{"

  # Not routed: nothing is read, nothing is said.
  H="$(new_fixture m-unrouted plain)"; put_note "$H" doc-guard keep
  check "not routed: a kept-off note says nothing, as before" "$H" 0 "" ""

  # The lines Claude gets are the same lines as before: the sentence is a screen-only addition.
  H="$(new_fixture m-claude-lines routed)"
  put_note "$H" doc-guard keep; put_note "$H" git-guard "until $((now + 3600))"
  check_json "the sentence is not repeated in additionalContext" "$H" "Switched off:" "" \
    "$PFX doc-guard is kept off until it is switched back on|$PFX git-guard is switched off until $T" \
    "Switched off:|/hook-dashboard"

  # =========================================================================
  # 15-17. The all-off note
  # =========================================================================
  now="$(date +%s)"; T="$(fmt_time $((now + 7200)))"
  H="$(new_fixture all-off routed)"; put_note "$H" all "until $((now + 7200))"
  check_json "all-off note valid, no own notes: one JSON line, no per-hook line" "$H" \
    "switched off until $T|/hook-dashboard|hooks/state/switches/all" \
    "is broken|blocking every command|launcher-check.sh" \
    "$PFX all switchable hooks are switched off until $T" \
    " is switched off until|is kept off|launcher is broken|could not be tested"

  H="$(new_fixture all-off-keep routed)"
  put_note "$H" all "until $((now + 7200))"; put_note "$H" doc-guard keep
  check_json "all-off note and an own keep note: both lines in additionalContext" "$H" \
    "switched off until $T|/hook-dashboard|hooks/state/switches/all" "is broken|blocking every command" \
    "$PFX all switchable hooks are switched off until $T|$PFX doc-guard is kept off until it is switched back on" \
    "launcher is broken"

  H="$(new_fixture all-off-expired routed)"; put_note "$H" all "until $((now - 100))"
  check "all-off note already expired: silent" "$H" 0 "" ""

  H="$(new_fixture all-off-bad-launcher routed)"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"
  put_note "$H" all "until $((now + 7200))"
  check_json "all-off note and a launcher syntax error: one message says both" "$H" \
    "run-hook.sh|blocking every command|cd ~/.claude && git checkout -- hooks/run-hook.sh|switched off until $T|/hook-dashboard" "" \
    "$PFX the hook launcher is broken — $H/.claude/hooks/run-hook.sh exited 2, so the switchable hooks are blocking every command|$PFX all switchable hooks are switched off until $T" \
    ""

  # =========================================================================
  # 18-19. The switch readers themselves broken: said once, and nothing else is lost
  # =========================================================================
  H="$(new_fixture hs-missing routed)"; rm -f "$H/.claude/hooks/lib/hook_switches.py"
  check "hook_switches.py missing: one line saying it did not load" "$H" 1 \
    "$PFX the hook switches could not be read — hooks/lib/hook_switches.py did not load" \
    "rules|no such file|{"

  H="$(new_fixture hs-missing-plus routed)"; rm -f "$H/.claude/hooks/lib/hook_switches.py" "$H/.claude/hooks/git-guard.sh"
  check "hook_switches.py missing: a missing hook behind the launcher is still reported" "$H" 2 \
    "$PFX the hook switches could not be read — hooks/lib/hook_switches.py did not load|PreToolUse hook cannot run — no such file: $H/.claude/hooks/git-guard.sh" \
    "run-hook.sh|{"

  H="$(new_fixture hs-syntax routed)"; printf 'def (:\n' > "$H/.claude/hooks/lib/hook_switches.py"
  check "hook_switches.py with a syntax error: one line saying it did not load" "$H" 1 \
    "$PFX the hook switches could not be read — hooks/lib/hook_switches.py did not load" \
    "rules|{"

  H="$(new_fixture hs-syntax-plus routed)"
  printf 'def (:\n' > "$H/.claude/hooks/lib/hook_switches.py"; chmod 644 "$H/.claude/hooks/doc-guard.sh"
  check "hook_switches.py with a syntax error: a hook behind the launcher still reported" "$H" 2 \
    "$PFX the hook switches could not be read — hooks/lib/hook_switches.py did not load|PreToolUse hook cannot run — not executable: $H/.claude/hooks/doc-guard.sh" \
    "run-hook.sh|{"

  H="$(new_fixture rules-missing routed)"; rm -f "$H/.claude/hooks/switch-rules.conf"
  check "switch-rules.conf missing: one line saying so" "$H" 1 \
    "$PFX the hook switches could not be read — hooks/switch-rules.conf is missing or unreadable" \
    "did not load|{"

  H="$(new_fixture rules-unreadable routed)"; chmod 000 "$H/.claude/hooks/switch-rules.conf"
  if [ -r "$H/.claude/hooks/switch-rules.conf" ]; then
    printf 'skip — chmod 000 does not stop this user reading (running as root?) [%s]\n' "$PYTAG"
  else
    check "switch-rules.conf unreadable: one line saying so" "$H" 1 \
      "$PFX the hook switches could not be read — hooks/switch-rules.conf is missing or unreadable" \
      "did not load|{"
  fi
  chmod 644 "$H/.claude/hooks/switch-rules.conf"

  # =========================================================================
  # 20. Drift names the hook behind the launcher, never run-hook.sh
  # =========================================================================
  H="$(new_fixture drift-head-routed routed)"
  edit_json "$H/.claude/settings.json" \
    'for g in d["hooks"]["PreToolUse"][0]["hooks"]:
    if g["command"].endswith("git-guard.sh"):
        g["command"] = "$HOME/.claude/hooks/git-guard.sh"'
  check "HEAD routes git-guard, live registers it directly: both lines name git-guard.sh" "$H" 2 \
    "$PFX|hook git-guard.sh is registered in HEAD but not in the live file|hook git-guard.sh is registered in the live file but not in HEAD" \
    "run-hook.sh|hooks\" differs"

  H="$(new_fixture drift-live-routed plain)"
  edit_json "$H/.claude/settings.json" \
    'for g in d["hooks"]["PreToolUse"][0]["hooks"]:
    if g["command"].endswith("git-guard.sh"):
        g["command"] = "$HOME/.claude/hooks/run-hook.sh " + g["command"]'
  check "HEAD registers git-guard directly, live routes it: both lines name git-guard.sh" "$H" 2 \
    "$PFX|hook git-guard.sh is registered in HEAD but not in the live file|hook git-guard.sh is registered in the live file but not in HEAD" \
    "run-hook.sh|hooks\" differs"

  H="$(new_fixture drift-gone routed)"
  edit_json "$H/.claude/settings.json" \
    'g = d["hooks"]["PreToolUse"][0]["hooks"]
d["hooks"]["PreToolUse"][0]["hooks"] = [h for h in g if not h["command"].endswith("git-guard.sh")]'
  check "HEAD routes git-guard, live does not register it at all: named, launcher not" "$H" 1 \
    "$PFX|PreToolUse hook git-guard.sh is registered in HEAD but not in the live file" \
    "run-hook.sh|doc-guard|hooks\" differs"

  # A launcher command that names no hook counts as unnamed: the vague hooks line, never a made-up name.
  H="$(new_fixture drift-unnamed routed)"
  edit_json "$H/.claude/settings.json" \
    'd["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "$HOME/.claude/hooks/run-hook.sh"}]}]'
  check "a launcher command naming no hook: the vague hooks line, and check 1's own line" "$H" 2 \
    "$PFX|Stop hook cannot run — run-hook.sh is given no hook to run|live \"hooks\" differs from HEAD:settings.json" \
    "registered in the live file but not in HEAD"

  # =========================================================================
  # 21. A malformed HEAD copy of settings.json must not silence the launcher alarm
  # =========================================================================
  # The comparison with HEAD cannot run when HEAD's file is not JSON, but checks 1 and the launcher
  # probe read only the LIVE file and must still speak. The live file here is valid and routed.
  H="$(new_fixture badhead-broken routed)"
  badhead "$H"
  printf '#!/bin/bash\nif then fi\n' > "$H/.claude/hooks/run-hook.sh"
  fault_case "a malformed HEAD settings.json does not silence the launcher alarm" "$H" blocking "exited 2" ""

  H="$(new_fixture badhead-missing routed)"
  badhead "$H"
  rm -f "$H/.claude/hooks/git-guard.sh"
  check "a malformed HEAD settings.json does not silence check 1 (hook behind a healthy launcher)" "$H" 1 \
    "$PFX|PreToolUse hook cannot run — no such file: $H/.claude/hooks/git-guard.sh" \
    "run-hook.sh|drift|{"
}

# ---------------------------------------------------------------------------
# Run the whole case list once per python3 on offer
# ---------------------------------------------------------------------------
py_version() { python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])'; }

PYVER="$(py_version)"; PYTAG="python$PYVER"
printf '== launcher cases, %s (PATH as given) ==\n' "$PYTAG"
run_cases
FIRST_VER="$PYVER"

if [ -x /opt/homebrew/bin/python3 ]; then
  PATH="/opt/homebrew/bin:$PATH"; export PATH
  PYVER="$(py_version)"; PYTAG="python$PYVER"
  if [ "$PYVER" != "$FIRST_VER" ]; then
    printf '\n== launcher cases, %s (/opt/homebrew/bin first on PATH) ==\n' "$PYTAG"
    run_cases
  else
    printf '\n(second pass skipped: /opt/homebrew/bin/python3 is also %s)\n' "$PYVER"
  fi
else
  printf '\n(second pass skipped: /opt/homebrew/bin/python3 not found)\n'
fi

printf '\n%d/%d passed\n' "$pass" "$((pass+fail))"
printf 'LAUNCHER_TALLY pass=%d fail=%d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
