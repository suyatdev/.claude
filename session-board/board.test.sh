#!/bin/bash
# board.test.sh -- tests for session-board/board.sh (setup, on, off, status) and its launchd job file.
# Spec: docs/features/session-board.md, Contract 5, "Observability", "Running it, and turning it off".
#
# Nothing here reaches the real launchd, Tailscale, ~/Library/LaunchAgents or ~/.local/state: every call of the
# script gets a fresh HOME and a PATH of five stand-ins (launchctl, tailscale, curl, sleep, lsof) before the system
# folders, so /usr/local/bin is never searched. A script that names one of the five by a full path, or sets PATH,
# is not run at all. The stand-ins agree with each other across calls, over files in one folder per case.
# The script is copied with its template and store.py into a throwaway folder; collect.py and server.py there are
# stand-ins too.
#
# BOARD_UNDER_TEST=<path> and TEMPLATE_UNDER_TEST=<path> pick other files (to falsify the suite against
# stand-ins); such a run never writes a test marker.
#
# Run: bash session-board/board.test.sh
set -u
export LC_ALL=C
MARKER_SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
MARKER_ROOT="$(git rev-parse --show-toplevel)" || exit 1
HERE="$(cd "$(dirname "$0")" && pwd)"
LABEL=local.session-board
BOARD="${BOARD_UNDER_TEST:-$HERE/board.sh}"
TEMPLATE="${TEMPLATE_UNDER_TEST:-$HERE/launchd/$LABEL.plist.template}"
FIX="$HERE/fixtures"
SYSPATH=/usr/bin:/bin:/usr/sbin:/sbin
JQ=/usr/bin/jq
ADDR='http://desk.example.ts.net/'
POLL_MAX=3000   # polls of 20 ms: one call of the script must be over within a minute
BOOTSTRAP='^launchctl bootstrap '
BOOTOUT='^launchctl bootout '
SERVE_ON='^tailscale serve --bg '
SERVE_OFF='^tailscale serve --http=80 off$'
ELSEWHERE='{"TCP":{"80":{"HTTP":true}},"Web":{"desk.example.ts.net:80":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:3000"}}}}}'
TWO_HANDLERS='{"TCP":{"80":{"HTTP":true}},"Web":{"desk.example.ts.net:80":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8424"},"/x":{"Proxy":"http://127.0.0.1:3000"}}}}}'
OURS_80='"desk.example.ts.net:80":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8424"}}}'; OLD_80="${OURS_80/desk./old.}"
HTTP_80='"TCP":{"80":{"HTTP":true}}'; FG_80='"Foreground":{"s1":{"TCP":{"80":{"HTTP":true}}}}'
NOT_OURS=("{$HTTP_80,\"Web\":{$OLD_80}}" "{$HTTP_80,\"Web\":{$OURS_80,$OLD_80}}" "{$FG_80}" "{$HTTP_80,\"Web\":{$OURS_80},$FG_80}"
  "{\"TCP\":{\"80\":{\"HTTP\":false}},\"Web\":{$OURS_80}}" "{\"TCP\":{\"80\":{\"HTTPS\":true}},\"Web\":{$OURS_80}}")

TMP="$(mktemp -d)" || exit 1
TMP="$(cd "$TMP" && pwd -P)"
trap '/usr/bin/chflags -R nouchg "$TMP" 2>/dev/null; chmod -R u+rwx "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT
STUBS="$TMP/stubs"; NOTS="$TMP/stubs-without-tailscale"
OUT="$TMP/stdout"; ERR="$TMP/stderr"; BADCALLS="$TMP/bad-calls"
mkdir -p "$STUBS" "$NOTS"

fatal() { printf 'FAIL -- %s\n' "$1" >&2; exit 1; }

# ---------------------------------------------------------------- stand-ins

cat >"$STUBS/launchctl" <<'STUB'
#!/bin/bash
S="${STUB_STATE:?}"
echo "launchctl $*" >>"$S/calls"
domain="gui/$(id -u)"; label="$domain/local.session-board"
plist="$HOME/Library/LaunchAgents/local.session-board.plist"
bad() { echo "launchctl $*" >>"${STUB_BAD:?}"; exit 99; }
there() { if [ -e "$1" ]; then echo yes; else echo no; fi; }
case "${1:-}" in
  print)
    [ "${2:-}" = "$label" ] || bad "$@"
    if [ -e "$S/looks-left" ]; then   # a job that holds its pid for some looks and then finds the port taken
      n="$(cat "$S/looks-left")"
      if [ "$n" -gt 0 ]; then echo $((n-1)) >"$S/looks-left"
      else rm -f "$S/looks-left" "$S/running"; echo "$(date +%s) stopped why=port_taken" >>"$HOME/.local/state/session-board/board.log"; fi
    fi
    if [ -e "$S/leaving" ]; then
      n="$(cat "$S/leaving")"
      if [ "$n" -le 0 ]; then rm -f "$S/loaded" "$S/running" "$S/leaving"; else echo $((n-1)) >"$S/leaving"; fi
    fi
    [ -e "$S/loaded" ] || { echo 'Could not find service' >&2; exit 113; }
    printf '%s = {\n\tactive count = 1\n' "$label"
    if [ -e "$S/running" ]; then printf '\tstate = running\n\tpid = 4242\n'
    else printf '\tstate = not running\n\tlast exit code = 0\n'; fi
    printf '}\n' ;;
  bootout)
    case "${2:-}" in "$label") : ;; "$domain") [ "${3:-}" = "$plist" ] || bad "$@" ;; *) bad "$@" ;; esac
    [ -e "$S/loaded" ] || { echo 'Boot-out failed: 3: No such process' >&2; exit 3; }
    echo "bootout judges=$(there "$HOME/.local/state/session-board/judges") job=$(there "$plist")" >>"$S/seen"
    [ -e "$S/stuck" ] && exit 0
    if [ -e "$S/slow-bootout" ]; then echo 2 >"$S/leaving"; else rm -f "$S/loaded" "$S/running"; fi ;;
  bootstrap)
    [ "${2:-}" = "$domain" ] && [ "${3:-}" = "$plist" ] || bad "$@"
    [ -e "$S/bootstrap-fails" ] && { echo 'Bootstrap failed: 5: Input/output error' >&2; exit 5; }
    [ -e "$S/loaded" ] && { echo 'refused bootstrap' >>"$S/calls"; echo 'Bootstrap failed: 37' >&2; exit 37; }
    [ "$(plutil -extract Label raw -o - "$3" 2>/dev/null)" = local.session-board ] || { echo 'Bootstrap failed: 5' >&2; exit 5; }
    [ -e "$S/lies" ] && exit 0
    : >"$S/loaded"
    if [ -e "$S/not-running" ]; then rm -f "$S/running"; else : >"$S/running"; fi
    [ ! -e "$S/dies-after" ] || cp "$S/dies-after" "$S/looks-left"
    if [ -e "$S/line-at-bootstrap" ]; then
      mkdir -p "$HOME/.local/state/session-board"
      echo "$(date +%s) $(cat "$S/line-at-bootstrap")" >>"$HOME/.local/state/session-board/board.log"
    fi ;;
  *) bad "$@" ;;
esac
exit 0
STUB

cat >"$STUBS/tailscale" <<'STUB'
#!/bin/bash
S="${STUB_STATE:?}"
echo "tailscale $*" >>"$S/calls"
there() { if [ -e "$1" ]; then echo yes; else echo no; fi; }
fail() { echo "failed to connect to local Tailscale service ${1:-}" >&2; exit 1; }
case "$*" in
  "status --json") [ -e "$S/status-fails" ] && fail; cat "$S/status.json" ;;
  "serve status --json") [ -e "$S/serve-status-fails" ] && fail; cat "$S/serve.json" ;;
  "serve --bg --http=80 8424")
    [ -e "$S/serve-fails" ] && fail listener-busy
    cp "${STUB_FIX:?}/serve-status.json" "$S/serve.json"
    printf 'Available within your tailnet:\n\nhttp://desk.example.ts.net/\n\nServe started and running in the background.\n' ;;
  "serve --http=80 off")
    echo "serveoff loaded=$(there "$S/loaded") job=$(there "$HOME/Library/LaunchAgents/local.session-board.plist") judges=$(there "$HOME/.local/state/session-board/judges")" >>"$S/seen"
    [ -e "$S/serve-off-fails" ] && fail handler-gone
    echo '{}' >"$S/serve.json" ;;
  *) echo "tailscale $*" >>"${STUB_BAD:?}"; exit 99 ;;
esac
STUB

# curl answers 200 while the job runs; the file "curl" can say: always, never, from:N (the job starts at call N)
cat >"$STUBS/curl" <<'STUB'
#!/bin/bash
S="${STUB_STATE:?}"
echo "curl $*" >>"$S/calls"
fmt=""; out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in
    --write-out) fmt="$2"; shift ;;
    --output) out="$2"; shift ;;
    --max-time|--connect-timeout) shift ;;
    --*) ;;
    -*w) fmt="$2"; shift ;;
    -*o) out="$2"; shift ;;
    -*m) shift ;;
    http*|127.*|localhost*) url="$1" ;;
  esac
  shift
done
case "$url" in http://127.0.0.1:8424|http://127.0.0.1:8424/) ;; *) echo "curl to $url" >>"${STUB_BAD:?}"; exit 99 ;; esac
up=""
mode="$(cat "$S/curl" 2>/dev/null)"
case "$mode" in
  always) up=1 ;;
  never) ;;
  from:*) if [ "$(grep -c '^curl ' "$S/calls")" -ge "${mode#from:}" ]; then up=1; : >"$S/running"; fi ;;
  *) [ -e "$S/loaded" ] && [ -e "$S/running" ] && up=1 ;;
esac
code=000
if [ -n "$up" ]; then
  code=200; echo answered >>"$S/calls"
  if [ -z "$out" ]; then echo '<html></html>'; else echo '<html></html>' >"$out"; fi
fi
[ -z "$fmt" ] || printf '%b' "$(printf '%s' "$fmt" | sed "s/%{http_code}/$code/g")"
[ -n "$up" ] || exit 7
STUB

cat >"$STUBS/sleep" <<'STUB'
#!/bin/bash
echo "sleep $*" >>"${STUB_STATE:?}/calls"
STUB

# 0 only if the pid is the job's, the job runs and no other program ("port-other") holds the port
cat >"$STUBS/lsof" <<'STUB'
#!/bin/bash
S="${STUB_STATE:?}"
echo "lsof $*" >>"$S/calls"
[[ "$*" =~ ^-a\ -nP\ -p\ ([0-9]+)\ -iTCP:8424\ -sTCP:LISTEN$ ]] || { echo "lsof $*" >>"${STUB_BAD:?}"; exit 99; }
[ "${BASH_REMATCH[1]}" = 4242 ] && [ -e "$S/loaded" ] && [ -e "$S/running" ] && [ ! -e "$S/port-other" ]
STUB

cat >"$TMP/collect.py" <<'STUB'
import os
import sys

state = os.getenv("STUB_STATE")


def read(name, default):
    try:
        with open(os.path.join(state, name)) as handle:
            return handle.read()
    except OSError:
        return default


with open(os.path.join(state, "calls"), "a") as log:
    log.write("collect {} isolated={}\n".format(" ".join(sys.argv[1:]), sys.flags.isolated))
sys.stdout.write(read("hook", "on\n"))
sys.exit(int(read("hook-exit", "0")))
STUB

chmod +x "$STUBS"/*
cp "$STUBS/launchctl" "$STUBS/curl" "$STUBS/sleep" "$STUBS/lsof" "$NOTS/"

# ---------------------------------------------------------------- safety, before the first test

for p in launchctl tailscale curl sleep lsof; do
  [ "$(env -i PATH="$STUBS:$SYSPATH" /bin/bash -c "command -v $p")" = "$STUBS/$p" ] || fatal "the stand-in for $p is not found first"
done
[ -z "$(env -i PATH="$NOTS:$SYSPATH" /bin/bash -c 'command -v tailscale')" ] || fatal "a real tailscale is on the PATH for 'missing Tailscale'"
if [ -f "$BOARD" ] && grep -vE '^[[:space:]]*#' "$BOARD" \
   | grep -qiE '/(s?bin|MacOS)/(launchctl|tailscale|curl|sleep|lsof)([^a-z]|$)|(^|[;[:space:]])PATH='; then
  fatal "$BOARD names launchctl, tailscale, curl, sleep or lsof by a full path, or sets PATH: not run, it could reach the real ones"
fi

# ---------------------------------------------------------------- helpers

pass=0; fail=0
CUR=""   # the failures of the test that is running, one per line
note() { CUR="$CUR"$'\n'"    $1"; }
req() { local d="$1"; shift; "$@" || note "$d"; }          # description, command: its exit status is the assertion
no() { local d="$1"; shift; ! "$@" || note "$d"; }         # the same, for what must not be so
eq() { [ "$1" = "$2" ] || note "$3: got [$1], wanted [$2]"; }

# board_in <folder>: the script, its template and store.py, with stand-ins for collect.py and server.py
board_in() {
  mkdir -p "$1/launchd"
  cp "$BOARD" "$1/board.sh"
  [ ! -f "$TEMPLATE" ] || cp "$TEMPLATE" "$1/launchd/$LABEL.plist.template"
  cp "$HERE/store.py" "$TMP/collect.py" "$1/"
  [ ! -f "$(dirname "$BOARD")/serve_port.jq" ] || cp "$(dirname "$BOARD")/serve_port.jq" "$1/"
  echo '# stand-in: launchd is not real here, so this never runs' >"$1/server.py"
}

# world [home name]: a fresh HOME with the board in it, a main checkout, a second folder and the stand-ins' files
world() {
  W="$(mktemp -d "$TMP/w.XXXXXX")" || fatal "mktemp failed"
  H="$W/${1:-home}"; S="$W/stub"; B="$H/.claude/session-board"
  REPO="$H/code/watched-repo"; TREES="$H/wt-private"
  ST="$H/.local/state/session-board"; JOB="$H/Library/LaunchAgents/$LABEL.plist"
  mkdir -p "$S" "$W/tmp" "$REPO/.git" "$TREES"
  cp "$FIX/tailscale-status.json" "$S/status.json"
  echo '{}' >"$S/serve.json"
  : >"$S/calls"; : >"$S/seen"; : >"$S/outputs"
  board_in "$B"
  SCRIPT="$B/board.sh"; RUN_PATH="$STUBS:$SYSPATH"; CWD="$W"; UM=022
}

# run <args of board.sh...>: sets RC, $OUT and $ERR
run() {
  local pid i=0
  : >"$OUT"; : >"$ERR"
  ( cd "$CWD" && umask "$UM" && exec /usr/bin/env -i HOME="$H" PATH="$RUN_PATH" STUB_STATE="$S" STUB_FIX="$FIX" \
      STUB_BAD="$BADCALLS" TMPDIR="$W/tmp" LANG=en_US.UTF-8 USER=tester LOGNAME=tester "$SCRIPT" "$@" ) \
    </dev/null >"$OUT" 2>"$ERR" &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    i=$((i+1))
    if [ "$i" -gt "$POLL_MAX" ]; then
      pkill -9 -P "$pid" 2>/dev/null; kill -9 "$pid" 2>/dev/null; note "board.sh ${1-}: still running after a minute"; break
    fi
    /bin/sleep 0.02
  done
  wait "$pid" 2>/dev/null; RC=$?
  cat "$OUT" "$ERR" >>"$S/outputs"
}
rc() { [ "$RC" -eq "$1" ] || note "$2: exit $RC, wanted $1; stderr: $(head -2 "$ERR" | tr '\n' ' ')"; }
said() { grep -qiE -- "$1" "$OUT" "$ERR" || note "$2: the output does not say /$1/"; }
unsaid() { ! grep -qiE -- "$1" "$OUT" "$ERR" || note "$2: the output says /$1/"; }
# on_line <word> <regex> <description>: some line with the word also matches the regex
on_line() { grep -iE -- "$1" "$OUT" "$ERR" | grep -qiE -- "$2" || note "$3: no line with /$1/ says /$2/"; }
# refused <exit> <label> <word>: a refusal or a failed step, named in a sentence on stderr
refused() {
  rc "$1" "$2"
  grep -q '^board\.sh: ' "$ERR" || note "$2: no 'board.sh: ' sentence on stderr"
  grep -qiE -- "$3" "$ERR" || note "$2: stderr does not say /$3/: $(head -2 "$ERR" | tr '\n' ' ')"
}
address_last() { tail -n 1 "$OUT" | grep -qF "$ADDR"; }
unserved() { unsaid "$ADDR" "$1: the address"; none "$SERVE_ON" "$1"; }
at() { grep -nE -m 1 -- "$1" "$S/calls" | cut -d: -f1; }   # the line of the first such call
count() { grep -cE -- "$1" "$S/calls"; }
none() { [ "$(count "$1")" -eq 0 ] || note "$2: called '$(grep -E -- "$1" "$S/calls" | head -1)'"; }
once() { [ "$(count "$1")" -eq 1 ] || note "$2: $(count "$1") calls like /$1/, wanted 1"; }
reset_calls() { : >"$S/calls"; : >"$S/seen"; }
flag() { : >"$S/$1"; }
unflag() { rm -f "$S/$1"; }
loaded() { [ -e "$S/loaded" ]; }
running() { [ -e "$S/loaded" ] && [ -e "$S/running" ]; }
ts_status() { "$JQ" "$1" "$FIX/tailscale-status.json" >"$S/status.json" || fatal "jq failed on $1"; }
served() { "$JQ" -cS . "$S/serve.json" 2>/dev/null; }
ours() { [ "$(served)" = "$("$JQ" -cS . "$FIX/serve-status.json")" ]; }
mode_of() { stat -f %Lp "$1" 2>/dev/null; }
listing() { ls -A "$1" 2>/dev/null | tr '\n' ' '; }
sum_of() { shasum "$@" 2>/dev/null; }
argument() { plutil -extract "ProgramArguments.$1" raw -o - "$JOB" 2>/dev/null; }
cfg() { "$JQ" -c "$1" "$ST/config.json" 2>/dev/null; }
# logline <seconds ago> <text> [file]
logline() { mkdir -p "$ST"; printf '%s %s\n' "$(( $(date +%s) - $1 ))" "$2" >>"$ST/${3:-board.log}"; }
judges() { mkdir -p "$ST/judges"; : >"$ST/judges/compliance-judge.MARKSESSION.agent1"; }
# write_state <day> <calls> <tokens>: a state.json full of words that no command may print
write_state() {
  mkdir -p "$ST"
  cat >"$ST/state.json" <<EOF
{"v":1,"reset_at":null,"focus":"MARKFOCUS","cards":{"k7Qm2x":{"name":"MARKNAME","job":"MARKJOB","pid":4321,
"started":1,"sessions":["0b1f0c9e-1111-4222-8333-444455556666"],"folder_said":"MARKSAID",
"link":{"card":"MARKCARD","over":"MARKOVER"},"named":"MARKNAMED","pin":2,"gone":null}},
"ranking":{"order":["k7Qm2x"],"given":{},"open":[],"last":"ok","at":1,"day":"$1","calls":$2,"tokens":$3}}
EOF
}
today() { date +%Y-%m-%d; }

setup_board() { run setup --repo example/watched-repo --folder "$REPO" --folder "$TREES"; rc 0 "setup"; }
ready() { world "$@"; setup_board; reset_calls; }
started() { ready; run on; rc 0 "on"; reset_calls; }
private_modes() {   # description
  eq "$(mode_of "$ST")" 700 "$1: mode of the state folder"
  eq "$(mode_of "$ST/config.json")" 600 "$1: mode of config.json"
  eq "$(mode_of "$ST/ping-topic")" 600 "$1: mode of ping-topic"
  eq "$(listing "$ST")" "config.json ping-topic " "$1: files in the state folder"
}

# ---------------------------------------------------------------- template and setup

t_template() {
  local px="plutil -extract"
  req "plutil -lint refuses it" plutil -lint -s "$TEMPLATE"
  no "it holds an absolute home path" grep -qE '/Users/|/home/' "$TEMPLATE"
  eq "$($px Label raw -o - "$TEMPLATE" 2>&1)" "$LABEL" "Label"
  eq "$($px ProgramArguments raw -o - "$TEMPLATE" 2>&1)" 2 "number of ProgramArguments"
  eq "$($px ProgramArguments.0 raw -o - "$TEMPLATE" 2>&1)" /usr/bin/python3 "ProgramArguments.0"
  eq "$($px ProgramArguments.1 raw -o - "$TEMPLATE" 2>&1)" '__HOME__/.claude/session-board/server.py' "ProgramArguments.1"
  eq "$($px RunAtLoad raw -o - "$TEMPLATE" 2>&1)" true "RunAtLoad"
  eq "$($px KeepAlive.SuccessfulExit raw -o - "$TEMPLATE" 2>&1)" false "KeepAlive.SuccessfulExit"
  eq "$($px ThrottleInterval raw -o - "$TEMPLATE" 2>&1)" 10 "ThrottleInterval"
  eq "$($px StandardOutPath raw -o - "$TEMPLATE" 2>&1)" /dev/null "StandardOutPath"
  eq "$($px StandardErrorPath raw -o - "$TEMPLATE" 2>&1)" /dev/null "StandardErrorPath"
}
t_config() {
  local got
  world
  # another user stands first, so that the login must be looked up by Self.UserID
  ts_status '.User = {"0": {"ID": 0, "LoginName": "other@example.com"}} + .User'; setup_board
  got="$(/usr/bin/python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1])
import store
c = store.load_config(sys.argv[2])
print("|".join([c.host, c.login, c.repo] + list(c.folders) + [str(c.ranking)]))' "$B" "$ST" 2>&1 | tail -n 1)"
  eq "$got" "desk.example.ts.net|you@example.com|example/watched-repo|$REPO|$TREES|True" "what store.load_config reads"
  eq "$(cfg 'keys')" '["folders","host","login","ranking","repo","v"]' "the keys"
  eq "$(cfg '[.v, .ranking]')" '[1,true]' "v and ranking"; private_modes "after setup"
}
t_umask() {
  local um
  for um in 000 077; do
    world; UM="$um"; setup_board; private_modes "umask $um"; run on; rc 0 "on under umask $um"
    eq "$(mode_of "$H/.local/state")" 700 "umask $um: mode of a new ~/.local/state"
    eq "$(mode_of "$JOB")" 644 "umask $um: mode of the job file"
  done
  ready; chmod 755 "$ST"; chmod 644 "$ST/config.json" "$ST/ping-topic"; setup_board
  private_modes "over a folder and a file that were open to others"
}
t_host() {
  world; ts_status '.Self.DNSName = "Desk.Example.ts.net."'; setup_board; eq "$(cfg .host)" '"desk.example.ts.net"' "host"
}

# spoil <case>: breaks one thing for setup; sets F1, F2 and the word the sentence must hold
spoil() {
  F1="$REPO"; F2="$TREES"; WORD=Tailscale
  case "$1" in
    signed-out) ts_status '.BackendState = "NeedsLogin"' ;;
    status-fails) flag status-fails ;;
    no-json) echo 'not json' >"$S/status.json" ;;
    no-name) ts_status 'del(.Self.DNSName)' ;;
    no-login) ts_status '.User = {}' ;;
    no-tailscale) RUN_PATH="$NOTS:$SYSPATH" ;;
    missing-folder) F2="$H/gone-private"; WORD=folder ;;
    file-as-folder) : >"$H/file-private"; F2="$H/file-private"; WORD=folder ;;
    no-checkout) F1="$TREES"; F2="$REPO"; WORD='checkout|first' ;;
    worktree-first) mkdir -p "$H/tree-private"; echo 'gitdir: elsewhere' >"$H/tree-private/.git"; F1="$H/tree-private"; WORD='checkout|first' ;;
  esac
}
t_setup_refused() {
  local c before
  for c in signed-out status-fails no-json no-name no-login no-tailscale missing-folder file-as-folder no-checkout worktree-first; do
    world; spoil "$c"; run setup --repo example/watched-repo --folder "$F1" --folder "$F2"; refused 1 "$c" "$WORD"
    no "$c: the state folder was made" test -e "$ST"; unsaid 'private|watched-repo' "$c: a path"; world; setup_board
    before="$(sum_of "$ST"/*)"
    spoil "$c"
    run setup --repo example/other --folder "$F1" --folder "$F2"; rc 1 "$c, over an old config"
    eq "$(sum_of "$ST"/*)" "$before" "$c: the old config and topic"
    eq "$(listing "$ST")" "config.json ping-topic " "$c: files in the state folder"
  done
}
t_topic() {
  local topic
  ready; topic="$(cat "$ST/ping-topic" 2>/dev/null)"; eq "$(wc -c <"$ST/ping-topic" | tr -d ' ')" 32 "bytes in ping-topic"
  [[ "$topic" =~ ^[A-Za-z0-9]{32}$ ]] || { note "ping-topic is not 32 letters and digits"; return 0; }
  setup_board; run on; rc 0 "on"; run status; run off; rc 0 "off"; no "the topic was printed" grep -qF -- "$topic" "$S/outputs"
}
t_two_topics() {
  local first
  ready; first="$(cat "$ST/ping-topic" 2>/dev/null)"; ready
  no "two homes got the same topic, or none" test "$first" = "$(cat "$ST/ping-topic" 2>/dev/null)"
}
t_bad_topic() {
  local good=abcdefghijklmnopqrstuvwxyz012345 bad before
  for bad in "${good%?}" "$good"$'\n' "${good}6" "${good%?}-"; do
    world; mkdir -p "$ST"
    printf '%s' "$bad" >"$ST/ping-topic"
    before="$(sum_of "$ST/ping-topic")"; run setup --repo example/watched-repo --folder "$REPO"
    refused 1 "a topic of ${#bad} bytes" topic; eq "$(sum_of "$ST/ping-topic")" "$before" "a topic of ${#bad} bytes stays"
    eq "$(listing "$ST")" "ping-topic " "a topic of ${#bad} bytes: files"; unsaid 'abcdefghij' "a refused topic is printed"
  done
}
t_second_run() {
  local topic
  ready; topic="$(sum_of "$ST/ping-topic")"; run setup --repo example/second-repo --folder "$REPO"; rc 0 "second setup"
  eq "$(cfg '[.repo, .ranking, (.folders | length)]')" '["example/second-repo",true,1]' "repo, ranking, folders"
  "$JQ" '.ranking = false' "$ST/config.json" >"$W/new" && cp "$W/new" "$ST/config.json"
  setup_board; eq "$(cfg .ranking)" false 'a "ranking": false is kept'
  "$JQ" '.ranking = "false"' "$ST/config.json" >"$W/new" && cp "$W/new" "$ST/config.json"
  setup_board; eq "$(cfg .ranking)" true 'only a real false is kept'; echo 'not json' >"$ST/config.json"; setup_board
  eq "$(cfg '[.repo, .ranking]')" '["example/watched-repo",true]' "a config that is no JSON is replaced"
  eq "$(sum_of "$ST/ping-topic")" "$topic" "the topic's bytes"
}
t_paths() {
  world; mkdir -p "$H/code/two words" "$H/real-private"; ln -s "$H/real-private" "$H/link-private"; CWD="$H/code"
  run setup --repo my.org/re_po-2 --folder watched-repo --folder "two words" --folder ../link-private/
  rc 0 "setup with relative folders"
  eq "$("$JQ" -r '.folders[]' "$ST/config.json" 2>/dev/null)" "$REPO"$'\n'"$H/code/two words"$'\n'"$H/real-private" "folders"
}
t_next_step() {
  local last
  world; setup_board; last="$(tail -n 1 "$OUT")"
  [[ "$last" == *"board.sh on"* && "$last" != *off* ]] || note "not loaded: the last line is [$last]"
  flag loaded; flag running; setup_board; last="$(tail -n 1 "$OUT")"
  [[ "$last" == *off* && "$last" =~ (^|[^a-z])on([^a-z]|$) ]] || note "loaded: the last line is [$last]"
  unflag running; setup_board
  [[ "$(tail -n 1 "$OUT")" == *off* ]] || note "loaded but stopped: the last line does not name off"
}
t_write_fails() {
  local before
  ready; before="$(sum_of "$ST"/*)"
  /usr/bin/chflags uchg "$ST/config.json"
  run setup --repo example/second-repo --folder "$REPO"; refused 2 "config.json cannot be replaced" 'config'
  eq "$(listing "$ST")" "config.json ping-topic " "files after a failed write"
  eq "$(sum_of "$ST"/*)" "$before" "config and topic after a failed write"
  /usr/bin/chflags nouchg "$ST/config.json"
}
usage() {   # args of board.sh that are wrong use
  run "$@"
  local what="board.sh $(printf '%q ' "$@" | sed "s|$H|~|g")"
  rc 64 "$what"; eq "$(grep -c . "$ERR")" 1 "$what: lines on stderr"
  grep -qi usage "$ERR" || note "$what: no usage line"
}
t_usage() {
  local bad
  world; usage; usage start; usage on now; usage off now; usage status now; usage setup; usage setup --repo a/b
  usage setup --folder "$REPO"; usage setup --repo a/b --repo c/d --folder "$REPO"; usage setup --repo
  usage setup --folder "$REPO" --repo; usage setup --repo a/b --folder; usage setup --repo a/b --folder "$REPO" extra
  usage setup --repo a/b --folder "$REPO" --port 80
  for bad in nobody a/b/c 'a/b c' a/ /b 'a b/c' 'a/b;c' $'a/b\nc' ''; do
    usage setup --repo "$bad" --folder "$REPO"
  done
  no "wrong use made the state folder" test -e "$ST"; no "wrong use made a job file" test -e "$JOB"
  none "$BOOTSTRAP|$BOOTOUT|$SERVE_ON|$SERVE_OFF" "wrong use"
}

# ---------------------------------------------------------------- on

t_on() {
  ready; run on; rc 0 "on"; req "the last line is not the address: $(tail -n 1 "$OUT")" address_last
  req "the job does not run" running; req "port 80 is not served to 8424" ours
  once "$BOOTSTRAP" "first on"; once "$SERVE_ON" "first on"
  [ "$(count '^curl ')" -ge 1 ] || note "on never asked the board for an answer"
  [ "$(at '^answered')" -lt "$(at "$SERVE_ON")" ] 2>/dev/null || note "port 80 was served before the board had answered"
  unsaid 'within your tailnet|Serve started' "what tailscale serve writes to stdout"
  req "plutil refuses the job file" plutil -lint -s "$JOB"; eq "$(mode_of "$JOB")" 644 "mode of the job file"
  eq "$(argument 0) $(argument 1)" "/usr/bin/python3 $B/server.py" "ProgramArguments"
  no "__HOME__ is left in the job file" grep -q __HOME__ "$JOB"
  eq "$(listing "$H/Library/LaunchAgents")" "$LABEL.plist " "files in LaunchAgents"; reset_calls; run on; rc 0 "second on"
  req "second on: the last line is not the address" address_last; none "$BOOTSTRAP|$BOOTOUT|$SERVE_ON|$SERVE_OFF" "second on"
  eq "$(listing "$H/Library/LaunchAgents")" "$LABEL.plist " "files in LaunchAgents after two"
}

# untouched <label>: a refused on changed nothing
untouched() {
  none "$BOOTSTRAP|$BOOTOUT|$SERVE_ON|$SERVE_OFF" "$1"; no "$1: a job file was made" test -e "$JOB"
  no "$1: the address was printed as a success" address_last
}
t_on_refused() {
  world; run on; refused 1 "without a config" 'setup'; untouched "without a config"; ready; echo "$ELSEWHERE" >"$S/serve.json"
  run on; refused 1 "port 80 in use" '80'; untouched "port 80 in use"; ready; flag serve-status-fails; run on
  refused 1 "serve status fails" 'tailscale|serve|80'; untouched "serve status fails"; ready; echo 'not json' >"$S/serve.json"
  run on; refused 1 "serve status is no JSON" 'tailscale|serve|80'; untouched "serve status is no JSON"
  ready; flag bootstrap-fails; run on; refused 2 "bootstrap fails" 'job|launchd|bootstrap|load|start'
  none "$SERVE_ON" "bootstrap fails"; ready; flag serve-fails; run on; refused 2 "serve fails" 'serve|address|tailscale'
  req "serve fails: the job is gone" loaded; no "serve fails: the address was printed as a success" address_last
  said 'listener-busy' "serve fails: Tailscale's own words"; ready; rm -f "$B/serve_port.jq"; run on
  refused 1 "without serve_port.jq" '.'; untouched "without serve_port.jq"
}
t_port80() {
  local conf before
  for conf in "$ELSEWHERE" "$TWO_HANDLERS" "${NOT_OURS[@]}" \
      '{"TCP":{"80":{"TCPForward":"127.0.0.1:22"}}}' \
      '{"TCP":{"80":{"HTTP":true}},"Web":{"desk.example.ts.net:80":{"Handlers":{"/api":{"Proxy":"http://127.0.0.1:8424"}}}}}' \
      '{"TCP":{"80":{"HTTP":true}},"Web":{"desk.example.ts.net:80":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:84240"}}}}}' \
      '{"TCP":{"80":{"HTTP":true}},"Web":{"desk.example.ts.net:80":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8424"}}},"other.example.ts.net:80":{"Handlers":{"/":{"Path":"/tmp/x"}}}}}'; do
    ready; echo "$conf" >"$S/serve.json"; before="$(served)"; run on; refused 1 "in use: $conf" '80'; untouched "in use: $conf"
    eq "$(served)" "$before" "serve config"
  done
  for conf in '{"TCP":{"443":{"HTTPS":true}},"Web":{"desk.example.ts.net:443":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:3000"}}}}}' \
      "{${FG_80/\"80\"/\"443\"}}" \
      '{"TCP":{"8080":{"HTTP":true}},"Web":{"desk.example.ts.net:8080":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:3000"}}}}}'; do
    ready; echo "$conf" >"$S/serve.json"; run on; rc 0 "free: $conf"; once "$SERVE_ON" "free: $conf"
  done
  ready; cp "$FIX/serve-status.json" "$S/serve.json"; run on; rc 0 "already served to 8424"
  none "$SERVE_ON|$SERVE_OFF" "already served to 8424"
}
t_bad_template() {
  ready
  printf '<?xml version="1.0"?>\n<plist version="1.0"><dict><key>Label</key>\n' >"$B/launchd/$LABEL.plist.template"
  run on; refused 2 "a broken template" 'job|plist|plutil|template'; none "$BOOTSTRAP|$SERVE_ON" "a broken template"
  eq "$(listing "$H/Library/LaunchAgents")" "" "files left in LaunchAgents"
}
t_reason() {
  ready; flag not-running; echo 'stopped why=config_type field=repo' >"$S/line-at-bootstrap"; run on
  rc 2 "a server that stops at once"; on_line config_type repo "on"; no "the address was printed as a success" address_last
  run status; rc 0 "status"; on_line config_type repo "status"; ready; logline 500 'stopped why=config_version field=v'
  flag not-running; echo 'error type=KeyError file=server.py line=77' >"$S/line-at-bootstrap"; run on
  rc 2 "an older stopped line and a newer error line"; on_line KeyError 'server\.py.*77' "on"
  unsaid config_version "the older line"; run status; on_line KeyError 'server\.py.*77' "status"
  unsaid config_version "status: the older line"
}
t_error_tries_again() {
  ready; flag not-running; echo 'error type=KeyError file=server.py line=77' >"$S/line-at-bootstrap"; echo from:3 >"$S/curl"
  run on
  rc 0 "launchd's second try works"
  req "the last line is not the address" address_last
}
t_port_taken() {
  ready; flag not-running; echo 'stopped why=port_taken' >"$S/line-at-bootstrap"; echo always >"$S/curl"; run on
  rc 2 "another program answers on 8424"; said port_taken "on"; no "the address was printed as a success" address_last
  [ "$(count '^sleep ')" -le 2 ] || note "a stopped line did not end the wait at once: $(count '^sleep ') sleeps"
  ready; flag port-other; echo 3 >"$S/dies-after"; echo always >"$S/curl"; run on
  refused 2 "a pid at first, then port_taken" port_taken; unserved "a pid at first, then port_taken"
  ready; flag not-running; echo always >"$S/curl"; run on; rc 2 "no pid, and another program answers"; unserved "no pid"
  ready; flag port-other; run on; rc 2 "the job's pid does not hold the port"; unserved "a pid without the port"
}
t_old_stopped() {
  ready; logline 100 'stopped why=port_taken'; run on; rc 0 "a good start after an old stopped line"
  req "the last line is not the address" address_last; echo never >"$S/curl"; run on; rc 2 "the job left alone and no answer"
  unsaid port_taken "an old stopped line is given as the reason"
}
t_never_answers() {
  local n
  ready; echo never >"$S/curl"; run on; refused 2 "never an answer" '.'; n="$(count '^sleep ')"
  { [ "$n" -ge 9 ] && [ "$n" -le 10 ]; } || note "$n sleeps, wanted 9 or 10 (10 looks, 1 second apart)"
  eq "$(count '^sleep 1$')" "$n" "sleeps of 1 second"
  [ "$(count '^curl ')" -le 11 ] || note "$(count '^curl ') looks"
  no "the address was printed as a success" address_last; none "$SERVE_ON" "never an answer"
}
t_stopped_job() {
  started; unflag running; run on; rc 0 "a job that had stopped"
  once "$BOOTOUT" "a job that had stopped"; once "$BOOTSTRAP" "a job that had stopped"; req "it does not run again" running
  echo ' ' >>"$JOB"; reset_calls; run on; rc 0 "another job file"
  once "$BOOTOUT" "another job file"; once "$BOOTSTRAP" "another job file"
}
t_slow_bootout() {
  started; unflag running; flag slow-bootout; run on; rc 0 "a slow bootout"
  none '^refused bootstrap' "bootstrap before the job was gone"; req "the job does not run" running
  [ "$(count '^sleep ')" -le 12 ] || note "$(count '^sleep ') sleeps"
}
t_lying_bootstrap() {
  ready; flag lies; run on; refused 2 "a bootstrap that loads nothing" 'job|launchd|bootstrap|load|start'
  none "$SERVE_ON" "nothing is loaded"; no "the address was printed as a success" address_last
}
t_serve_again() {
  ready; flag serve-fails; run on; rc 2 "serve fails"; unflag serve-fails; reset_calls; run on; rc 0 "second on"
  req "port 80 is not served" ours; req "the last line is not the address" address_last
  none "$BOOTSTRAP|$BOOTOUT" "the job that runs is left alone"
}
t_odd_path() {
  ready 'a b&c<d|e'; run on; rc 0 "on in a home with a space, &, < and |"
  req "plutil refuses the job file" plutil -lint -s "$JOB"; eq "$(argument 1)" "$B/server.py" "ProgramArguments.1"; run status
  req "status does not name the folder" grep -qF -- "$B" "$OUT"
}
t_other_folder() {
  local other
  ready
  other="$W/second copy"; board_in "$other"
  SCRIPT="$other/board.sh"; run on; rc 0 "on from another folder"; eq "$(argument 1)" "$other/server.py" "ProgramArguments.1"
  SCRIPT="$B/board.sh"; reset_calls; run on; rc 0 "on from the first folder"
  once "$BOOTOUT" "the other folder's job"; once "$BOOTSTRAP" "the other folder's job"
  eq "$(argument 1)" "$B/server.py" "ProgramArguments.1"; CWD="$other"; SCRIPT=./board.sh; run on; rc 0 "on by a relative path"
  eq "$(argument 1)" "$other/server.py" "ProgramArguments.1 by a relative path"
}

# ---------------------------------------------------------------- off

gone() {   # label: job, job file and judges folder are gone
  no "$1: the job is still loaded" loaded; no "$1: the job file is still there" test -e "$JOB"
  no "$1: the judges folder is still there" test -e "$ST/judges"
}
t_off() {
  local before
  started; write_state "$(today)" 1 2; judges; : >"$ST/judges/.hidden"
  before="$(sum_of "$ST/config.json" "$ST/state.json" "$ST/ping-topic")"; run off; rc 0 "off"; gone "off"
  eq "$(served)" '{}' "serve config"
  eq "$(sum_of "$ST/config.json" "$ST/state.json" "$ST/ping-topic")" "$before" "config, state and topic"; reset_calls; run off
  rc 0 "second off"; none "$SERVE_OFF|$SERVE_ON|$BOOTSTRAP" "second off"
  eq "$(sum_of "$ST/config.json" "$ST/state.json" "$ST/ping-topic")" "$before" "config, state and topic after two"; world
  run off; rc 0 "off before any setup"
}
t_off_order() {
  started; judges; flag slow-bootout; run off; rc 0 "off with a slow bootout"
  eq "$(cat "$S/seen")" 'bootout judges=yes job=yes
serveoff loaded=no job=no judges=yes' "what was there at each step"
  gone "off"
}
t_off_elsewhere() {
  local conf before
  for conf in "$ELSEWHERE" "$TWO_HANDLERS" "${NOT_OURS[@]}"; do
    started; judges; echo "$conf" >"$S/serve.json"; before="$(served)"; status "not ours: $conf"
    unsaid "$ADDR" "status, $conf"; said 'not( [a-z]+)? served' "status, $conf"; run off; rc 0 "port 80 led elsewhere"
    eq "$(served)" "$before" "serve config"; none "$SERVE_OFF" "port 80 led elsewhere"
    said '80|left' "no line says that the address was left alone"; gone "port 80 led elsewhere"
  done
}
t_off_stuck() {
  started; judges; flag stuck; run off; refused 2 "a job that will not go" 'job|launchd|stop|boot'
  req "the judges folder went while the job runs" test -e "$ST/judges/compliance-judge.MARKSESSION.agent1"
  no "the job file is still there" test -e "$JOB"; eq "$(served)" '{}' "the address is still taken down"
  [ "$(count '^sleep ')" -le 12 ] || note "$(count '^sleep ') sleeps"
}
t_off_tailscale() {
  local how
  for how in serve-status-fails serve-off-fails no-tailscale; do
    started; judges
    if [ "$how" = no-tailscale ]; then RUN_PATH="$NOTS:$SYSPATH"; else flag "$how"; fi
    run off; refused 2 "$how" 'tailscale|address|serve|80'; gone "$how"
    [ "$how" != serve-off-fails ] || said 'handler-gone' "$how: Tailscale's own words"
  done
}
t_off_link() {
  started; mkdir -p "$W/kept"; echo keep >"$W/kept/file"; ln -s "$W/kept" "$ST/judges"; run off
  rc 0 "off with judges as a link"; no "the link is still there" test -L "$ST/judges"
  eq "$(cat "$W/kept/file" 2>/dev/null)" keep "the file behind the link"
}

# ---------------------------------------------------------------- status

# mark <name> <value>
mark() { grep -qiE -- "(^|[^a-z])$1[^a-z]{1,8}$2([^a-z]|\$)" "$OUT" || note "status: $1 is not '$2'"; }
marks() {   # sessions bell github ping judges
  mark sessions "$1"; mark bell "$2"; mark github "$3"; mark ping "$4"; mark judges "$5"
}
first_line() { local line; line="$(head -n 1 "$OUT")"; printf '%s' "${line//"$B"/}"; }
says_runs() { { first_line | grep -qi run; } && ! { first_line | grep -qiE 'not |stopped'; }; }
says_not_running() { first_line | grep -qiE 'not |stopped'; }
spent() {   # calls tokens label
  on_line 'call' "(^|[^0-9])$1([^0-9]|\$)" "$3: calls"; on_line 'token' "(^|[^0-9])$2([^0-9]|\$)" "$3: tokens"
}
status() { run status; rc 0 "status ($1)"; }

t_status() {
  ready; status "never started"
  req "never started: the first line does not say that it does not run: $(first_line)" says_not_running
  said 'not( [a-z]+)? served' "never started"; said 'no ping yet' "never started"
  grep -i yet "$OUT" | grep -qvi 'no ping' || note "no health line: nothing says that there is none yet"
  unsaid '(sessions|bell|github|judges)[^a-z]{1,8}(ok|not working|off)' "a mark without a health line"
  logline 900 'health ping=1 sessions=0 bell=0 github=0 judges=0'
  logline 180 'health ping=off sessions=1 bell=1 github=0 judges=1'; logline 90 'read why=bell ms=61 cards=11 changed=1'
  status "first marks"; marks ok ok 'not working' off ok; said '(^|[^0-9])(2|3|4) min' "the age of the health line"
  logline 60 'health ping=0 sessions=0 bell=0 github=1 judges=0'; status "marks turned"
  marks 'not working' 'not working' ok 'not working' 'not working'
  logline 50 'health ping=1 sessions=0 bell=0 github=1 judges=0'; status "ping works"; mark ping ok
  logline 2400 'github why=ping ms=580 ok=1'; logline 600 'github why=ping ms=580 ok=1'
  logline 5 'github why=backup ms=460 ok=1'; status "a ping"; on_line ping '(^|[^0-9])(9|10|11) min' "the last ping"
  unsaid 'no ping yet' "after a ping"; write_state "$(today)" 7 9123
  status "today's calls"
  spent 7 9123 "today"; write_state "$(date -v-1d +%Y-%m-%d)" 7 9123
  status "yesterday's calls"
  spent 0 0 "yesterday"
  unsaid '9123' "yesterday's tokens"
  run on; rc 0 "on"; logline 100 'stopped why=port_taken'; status "running"
  req "the first line does not say that it runs: $(first_line)" says_runs
  head -n 2 "$OUT" | grep -qF -- "$B" || note "the folder it runs from is not named"
  said "$ADDR" "served: the address"; no "served: the address line says not" grep -qiE "not .*$ADDR|$ADDR.* not " "$OUT"
  unsaid 'not( [a-z]+)? served' "served"; unsaid 'port_taken' "a reason although it runs"
  board_in "$W/second copy"; SCRIPT="$W/second copy/board.sh"; status "asked from another folder"
  head -n 2 "$OUT" | grep -qF -- "$B" || note "the folder is not the job file's"
  unflag running; status "loaded, not running"; req "loaded but stopped: the first line: $(first_line)" says_not_running
  said port_taken "loaded but stopped: its reason"
  logline 20 'error type=KeyError file=server.py line=77'; run off; status "after off"
  req "after off: the first line: $(first_line)" says_not_running; said 'not( [a-z]+)? loaded' "after off"
  unsaid 'KeyError|line=77|port_taken|again' "after off: a reason from the log"
}
t_status_logs() {
  ready; flag loaded; logline 700 'stopped why=config_type field=repo' board.log.1; logline 600 'github why=ping ms=580 ok=1' board.log.1
  status "only board.log.1"; on_line config_type repo "the reason from board.log.1"
  on_line ping '(^|[^0-9])(9|10|11) min' "the last ping from board.log.1"
  logline 300 'error type=OSError file=server.py line=77'; logline 240 'github why=ping ms=580 ok=1'
  status "newer lines in board.log"; on_line OSError 'server\.py.*77' "the newer error"; unsaid config_type "the older reason"
  on_line ping '(^|[^0-9])(3|4|5) min' "the newer ping"; logline 200 'stopped why=port_taken'; status "a newer stopped line"
  said port_taken "the newer stopped line"; unsaid OSError "the older error"
}
t_status_hook() {
  local sentence='Odd: 100%s && "quoted" $(touch pwned) `touch pwned2` \n %d end.'
  ready; status "hook on"; on_line 'hook' 'works' "a hook that is on"
  on_line 'hook' '~/\.claude' "which tree the hook line speaks of"
  grep -qxF 'collect judge-hook isolated=0' "$S/calls" || note "collect.py was not asked for judge-hook without -I"
  printf '%s\n' "$sentence" >"$S/hook"
  status "a sentence"
  grep -F -- "$sentence" "$OUT" | grep -qF '~/.claude' || note "the sentence is not printed as it is, on the line that names ~/.claude"
  eq "$(find "$W" "$TMP" -maxdepth 4 -name 'pwned*' 2>/dev/null)" "" "something in the sentence ran"
}
t_status_silent() {
  ready
  : >"$S/hook"
  status "collect.py says nothing"; said 'could not be checked' "no output"; echo on >"$S/hook"; echo 1 >"$S/hook-exit"
  status "collect.py exits 1"; said 'could not be checked' "exit 1"; unflag hook; unflag hook-exit
  write_state "$(today)" 7 9123; echo '{broken' >"$ST/state.json"; status "a broken state.json"; spent 0 0 "broken state.json"
  flag serve-status-fails; status "tailscale does not answer"; said 'not known' "serve status fails"
  unflag serve-status-fails; RUN_PATH="$NOTS:$SYSPATH"; status "tailscale is missing"; said 'not known' "tailscale missing"
  RUN_PATH="$STUBS:$SYSPATH"; echo 'not json' >"$S/serve.json"; status "serve status is no JSON"; world; status "never set up"
}
t_private() {
  local topic word
  ready; topic="$(cat "$ST/ping-topic" 2>/dev/null)"
  [ -n "$topic" ] || { note "no topic to look for"; return 0; }
  write_state "$(today)" 1 2; judges; logline 100 'health ping=off sessions=1 bell=1 github=1 judges=1'
  setup_board; run on; run status; setup_board; run off; run status; run off
  run setup --repo example/watched-repo --folder "$REPO" example/watched-repo
  run setup --repo example/watched-repo --folder "$H/gone-private"; run setup --repo example/watched-repo --folder "$TREES"
  echo "$ELSEWHERE" >"$S/serve.json"; run on; echo '{}' >"$S/serve.json"; flag bootstrap-fails; run on; unflag bootstrap-fails
  flag serve-fails; run on; unflag serve-fails; flag stuck; run off; unflag stuck; unflag running; run status
  grep -qF -e "$topic" "$S/outputs" && note "the topic was printed"
  for word in you@example.com watched-repo -private MARK 0b1f0c9e; do
    ! grep -qF -e "$word" "$S/outputs" || note "printed: $(grep -F -e "$word" "$S/outputs" | head -1)"
  done
}

# ---------------------------------------------------------------- run

# run_test <name> <function>
run_test() {
  local name="$1" fn="$2" missing=""
  CUR=""; : >"$BADCALLS"
  if [ "$fn" = t_template ]; then [ -f "$TEMPLATE" ] || missing="${TEMPLATE##*/} is missing"
  else [ -x "$BOARD" ] || missing="${BOARD##*/} is missing or not executable"; fi
  if [ -n "$missing" ]; then printf 'FAIL -- %s (%s)\n' "$name" "$missing"; fail=$((fail+1)); return 0; fi
  "$fn"
  [ ! -s "$BADCALLS" ] || note "a stand-in got a call it does not know: $(head -2 "$BADCALLS" | tr '\n' ' ')"
  if [ -z "$CUR" ]; then printf 'ok   -- %s\n' "$name"; pass=$((pass+1))
  else printf 'FAIL -- %s\n%s\n' "$name" "${CUR#$'\n'}"; fail=$((fail+1)); fi
}

run_test "template: valid, no absolute path, starts at login, again only after a failure" t_template
run_test "setup: writes the spec's config, 0600 in a 0700 folder" t_config
run_test "setup: Tailscale signed out or missing, a missing folder, a first folder that is no main checkout: it says which, changes nothing, exits 1" t_setup_refused
run_test "setup: the topic is 32 letters and digits without a newline, and is never printed" t_topic
run_test 'setup: a second run writes the config again, keeps the topic and a "ranking": false' t_second_run
run_test "on: loads the job, serves port 80, waits for the answer, prints the address; twice is once" t_on
run_test "on: without a config, with port 80 in use, with a job or a serve that fails" t_on_refused
run_test "on: a server that stops at once shows the reason from the log" t_reason
run_test "on: started from another folder, the job runs the server.py beside it" t_other_folder
run_test "off: job, address and judges folder are gone, config, state and topic are not; twice is no error" t_off
run_test "status: each mark on and off, not running, not served, no ping yet, yesterday's calls" t_status
run_test "status: no name, no note and no topic" t_private

run_test "setup: the host is stored in lower case, without the dot at its end" t_host
run_test "setup: the same modes under any umask, and no temporary file" t_umask
run_test "setup: two homes get two topics" t_two_topics
run_test "setup: a topic of another form is refused and stays" t_bad_topic
run_test "setup: folders are stored resolved and absolute, spaces and all" t_paths
run_test "setup: the last line names the next step, off first if the job is loaded" t_next_step
run_test "setup: a write that fails is named, exits 2 and leaves no temporary file" t_write_fails
run_test "usage: wrong use of any command is 64 with one usage line, and changes nothing" t_usage
run_test "on: port 80 is in use by anything but our one handler; other ports do not count" t_port80
run_test "on: a job file that plutil refuses is never loaded" t_bad_template
run_test "on: an error line does not end the wait, because launchd tries again" t_error_tries_again
run_test "on: another program that answers on 8424 does not count when the log says port_taken" t_port_taken
run_test "on: an old stopped line spoils no good start, and is no reason for a job left alone" t_old_stopped
run_test "on: never an answer exits 2 after ten looks" t_never_answers
run_test "on: a loaded job that does not run, or has another file, is started again" t_stopped_job
run_test "on: a bootout that takes a moment is waited for" t_slow_bootout
run_test "on: a bootstrap that says 0 and loads nothing exits 2" t_lying_bootstrap
run_test "on: after a serve that failed, a second on works and leaves the job alone" t_serve_again
run_test "on: a home with a space, &, < and | reaches the job file right" t_odd_path
run_test "off: the job goes first and is waited for, then its file, the address and judges" t_off_order
run_test "off: an address that leads elsewhere is left alone" t_off_elsewhere
run_test "off: a job that will not go keeps judges, exit 2" t_off_stuck
run_test "off: a tailscale that fails is named, the rest is done, exit 2" t_off_tailscale
run_test "off: judges as a link goes alone, its target stays" t_off_link
run_test "status: the reason and the last ping are found in board.log.1, and newer lines win" t_status_logs
run_test "status: the judge hook's sentence is printed as it is and runs nothing" t_status_hook
run_test "status: a hook check, a state file or a tailscale that gives nothing still ends in 0" t_status_silent

# ---------------------------------------------------------------- tally
printf '%s: %d passed, %d failed\n' board.sh "$pass" "$fail"
if [ "$fail" -eq 0 ] && [ -z "${BOARD_UNDER_TEST:-}" ] && [ -z "${TEMPLATE_UNDER_TEST:-}" ]; then
  ( cd "$MARKER_ROOT" && python3 -I hooks/lib/write-test-marker.py "$MARKER_SELF" ) \
    || { printf 'marker write FAILED\n' >&2; exit 1; }
fi
[ "$fail" -eq 0 ]
