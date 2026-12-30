#!/bin/bash
# board.sh -- set up, start, stop and look at the session board (docs/features/session-board.md, "Running it, and
# turning it off").
#
#   board.sh setup --repo <owner/name> --folder <main checkout> [--folder <path>...]
#       writes config.json and, if there is none, the ping topic into ~/.local/state/session-board
#   board.sh on        loads the launchd job beside this script; once it answers, serves port 80 and prints the address
#   board.sh off       stops the job, removes its file, takes the address down and removes the judges folder
#   board.sh status    one fact per line; it prints no name, note, folder of work or topic
#
# Exit codes:
#    0  done
#    1  refused, nothing was changed
#    2  a step failed and is named on stderr
#   64  wrong use
set -u
export LC_ALL=C; unset CDPATH; umask 077

readonly LABEL=local.session-board PORT=8424
readonly OUR_PROXY="http://127.0.0.1:$PORT"
readonly LOOKS=10                # how often launchd or the board is looked at, one second apart
readonly TOPIC_LENGTH=32
readonly RANDOM_BYTES=4096       # about a quarter of them are letters or digits, far more than a topic needs
readonly IN_TREE='__HOME__/.claude/session-board' ANY_HOME='__HOME__'
readonly REPO_FORM='^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$'
readonly MARKS='sessions bell github ping judges'
readonly EXIT_REFUSED=1 EXIT_FAILED=2 EXIT_USAGE=64

HERE="$(cd "$(dirname "$0")" && pwd -P)" || exit "$EXIT_FAILED"
readonly HERE
readonly TEMPLATE="$HERE/launchd/$LABEL.plist.template"
readonly SERVE_FILTER="$HERE/serve_port.jq"   # answers who has port 80
readonly STATE_DIR="$HOME/.local/state/session-board" AGENTS="$HOME/Library/LaunchAgents"
readonly CONFIG="$STATE_DIR/config.json" TOPIC="$STATE_DIR/ping-topic" JOB="$AGENTS/$LABEL.plist"
DOMAIN="gui/$(id -u)"
readonly DOMAIN
readonly SERVICE="$DOMAIN/$LABEL"

PENDING=""    # a file that is being written under its temporary name
RENDERED=""   # the job file as made from the template
trap 'rm -f ${PENDING:+"$PENDING"} ${RENDERED:+"$RENDERED"}' EXIT

err() { printf 'board.sh: %s\n' "$1" >&2; }
die() { err "$2"; exit "$1"; }
readonly USAGE='usage: board.sh setup --repo <owner/name> --folder <path> [--folder <path>...] | on | off | status'
usage() { printf '%s\n' "$USAGE" >&2; exit "$EXIT_USAGE"; }

# ------------------------------------------------------------------ what is there
is_loaded() { launchctl print "$SERVICE" >/dev/null 2>&1; }
job_pid() { launchctl print "$SERVICE" 2>/dev/null | sed -nE 's/^[[:space:]]*pid = ([0-9]+)$/\1/p' | head -n 1; }
has_pid() { [ -n "$(job_pid)" ]; }
# has_port: the job's own process holds the port. A pid alone does not show that: the job lives for a moment before
# it finds the port taken, and the other program answers meanwhile.
has_port() {
  local pid; pid="$(job_pid)"
  [ -n "$pid" ] && lsof -a -nP -p "$pid" -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1
}

# serve_state: sets SERVED; when that cannot be found out it fails and says why in UNREAD
serve_state() {
  local answer
  UNREAD='serve_port.jq is missing beside board.sh'
  [ -f "$SERVE_FILTER" ] || return 1
  UNREAD="'tailscale serve status' gave no answer that can be read"
  answer="$(tailscale serve status --json 2>/dev/null)" || return 1
  SERVED="$(printf '%s' "$answer" |
    /usr/bin/jq -er --arg ours "$OUR_PROXY" --arg at "$(config_host):80" -f "$SERVE_FILTER" 2>/dev/null)" || return 1
}

config_host() { /usr/bin/jq -r '.host | strings' "$CONFIG" 2>/dev/null; }
log_lines() { cat "$STATE_DIR/board.log.1" "$STATE_DIR/board.log" 2>/dev/null; }

# log_line <since> <events>: the newest line for one of these events, written at <since> or later
log_line() {
  log_lines | awk -v since="$1" -v events=" $2 " \
    '$1 + 0 >= since + 0 && index(events, " " $2 " ") { line = $0 } END { if (line != "") print line }'
}

# reason <since>: why the board is not up, from its log, and what to do about it
reason() {
  local line what advice='see board.log'
  line="$(log_line "$1" 'stopped error')"
  [ -n "$line" ] || { printf 'the log says nothing about why'; return 0; }
  what="${line#* }"
  case "$what" in
    *why=port_taken*) advice="another program uses port $PORT; stop it" ;;
    stopped*why=config_*) advice='run board.sh setup again' ;;
    error*) advice='the board hit an error; launchd tries it again' ;;
  esac
  printf '%s (%s)' "$what" "$advice"
}

# ------------------------------------------------------------------ setup
parse_setup() {
  local repos=0
  REPO=""; FOLDERS=(); COUNT=0
  while [ $# -gt 0 ]; do
    case "$1" in --repo|--folder) ;; *) usage ;; esac
    [ $# -ge 2 ] && [ -n "$2" ] || usage
    case "$2" in --*) usage ;; esac
    if [ "$1" = --repo ]; then REPO="$2"; repos=$((repos+1)); else FOLDERS[COUNT]="$2"; COUNT=$((COUNT+1)); fi
    shift 2
  done
  [ "$repos" -eq 1 ] && [ "$COUNT" -gt 0 ] || usage
  [[ "$REPO" =~ $REPO_FORM ]] || usage
}

check_folders() {
  local i=0
  RESOLVED=()
  while [ "$i" -lt "$COUNT" ]; do
    RESOLVED[i]="$(cd -- "${FOLDERS[i]}" 2>/dev/null && pwd -P)" ||
      die "$EXIT_REFUSED" "folder number $((i+1)) does not exist, or cannot be opened: check the --folder values"
    i=$((i+1))
  done
  [ -d "${RESOLVED[0]}/.git" ] ||
    die "$EXIT_REFUSED" "the first folder is not a main checkout (its .git is not a folder): name that one first"
}

# field <json> <jq path>: the text there, or nothing
field() { printf '%s' "$1" | /usr/bin/jq -r "($2) // \"\" | strings" 2>/dev/null; }

read_tailscale() {
  local answer
  command -v tailscale >/dev/null 2>&1 ||
    die "$EXIT_REFUSED" "the tailscale command is missing: install Tailscale, then run setup again"
  answer="$(tailscale status --json 2>/dev/null)" ||
    die "$EXIT_REFUSED" "Tailscale does not answer: start it, then run setup again"
  printf '%s' "$answer" | /usr/bin/jq -e 'type == "object"' >/dev/null 2>&1 ||
    die "$EXIT_REFUSED" "Tailscale's answer is not JSON: update Tailscale, then run setup again"
  [ "$(field "$answer" '.BackendState')" = Running ] ||
    die "$EXIT_REFUSED" "Tailscale is not running: sign in to Tailscale, then run setup again"
  HOST="$(field "$answer" '.Self.DNSName' | tr 'A-Z' 'a-z')"
  HOST="${HOST%.}"
  [ -n "$HOST" ] || die "$EXIT_REFUSED" "Tailscale gives this Mac no name: turn MagicDNS on, then run setup again"
  LOGIN="$(field "$answer" '.User[.Self.UserID | tostring].LoginName')"
  [ -n "$LOGIN" ] || die "$EXIT_REFUSED" "Tailscale gives no login: sign in to Tailscale again, then run setup"
}

# A topic is read only through redirections, so that it never stands in a command's arguments.
topic_ok() {
  [ -f "$1" ] &&
    [ "$(wc -c <"$1" | tr -d ' ')" = "$TOPIC_LENGTH" ] &&
    [ "$(tr -d 'A-Za-z0-9' <"$1" | wc -c | tr -d ' ')" = 0 ]
}

# Dropping every other byte leaves each letter and digit equally likely. The input is bounded, because tr would not
# stop by itself where a closed pipe is ignored.
make_topic() { head -c "$RANDOM_BYTES" /dev/urandom | tr -dc 'A-Za-z0-9' | head -c "$TOPIC_LENGTH"; }

config_json() {
  local ranking=true
  if /usr/bin/jq -e '.ranking == false' "$CONFIG" >/dev/null 2>&1; then ranking=false; fi
  /usr/bin/jq -n --arg host "$HOST" --arg login "$LOGIN" --arg repo "$REPO" --argjson ranking "$ranking" \
    '{v: 1, host: $host, login: $login, repo: $repo, folders: $ARGS.positional, ranking: $ranking}' \
    --args "${RESOLVED[@]}"
}

not_empty() { [ -s "$1" ]; }

# write_private <name> <producer> <check>: the producer's output becomes this file of the state folder, 0600
write_private() {
  local target="$STATE_DIR/$1"
  [ ! -d "$target" ] || return 1
  PENDING="$(mktemp "$STATE_DIR/.$1.XXXXXX")" || return 1
  "$2" >"$PENDING" 2>/dev/null && "$3" "$PENDING" && chmod 600 "$PENDING" && mv -f "$PENDING" "$target" 2>/dev/null ||
    { rm -f "$PENDING"; PENDING=""; return 1; }
  PENDING=""
}

write_files() {
  mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null ||
    die "$EXIT_FAILED" "the folder ~/.local/state/session-board could not be made"
  if [ -e "$TOPIC" ]; then
    chmod 600 "$TOPIC" 2>/dev/null || die "$EXIT_FAILED" "ping-topic could not be closed to others (chmod 600)"
  else
    write_private ping-topic make_topic topic_ok || die "$EXIT_FAILED" "ping-topic could not be written"
  fi
  write_private config.json config_json not_empty || die "$EXIT_FAILED" "config.json could not be written"
}

cmd_setup() {
  parse_setup "$@"
  check_folders
  read_tailscale
  if [ -e "$TOPIC" ] || [ -L "$TOPIC" ]; then
    topic_ok "$TOPIC" || die "$EXIT_REFUSED" \
      "ping-topic is not $TOPIC_LENGTH letters and digits: repair it, or remove it and give GitHub the new topic"
  fi
  write_files
  printf 'setup is done: config.json is written, and there is a ping topic\n'
  local next='Next: board.sh on'
  ! is_loaded || next='Next: board.sh off, then board.sh on; the board reads its config only when it starts.'
  printf '%s\n' "$next"
}

# ------------------------------------------------------------------ on
xml_text() {
  local text="${1//&/&amp;}"
  text="${text//</&lt;}"
  printf '%s' "${text//>/&gt;}"
}

render_job() {
  local text own home
  text="$(cat "$TEMPLATE" 2>/dev/null)" && [ -n "$text" ] ||
    die "$EXIT_FAILED" "the job file's template is missing in the launchd folder beside board.sh"
  own="$(xml_text "$HERE")"
  home="$(xml_text "$HOME")"
  text="${text//$IN_TREE/$own}"
  text="${text//$ANY_HOME/$home}"
  RENDERED="$(mktemp "${TMPDIR:-/tmp}/session-board-job.XXXXXX")" && printf '%s\n' "$text" >"$RENDERED" ||
    die "$EXIT_FAILED" "no temporary file for the job file could be written"
  /usr/bin/plutil -lint "$RENDERED" >/dev/null 2>&1 ||
    die "$EXIT_FAILED" "plutil refuses the job file made from the template: nothing was loaded"
}

# stop_job: bootout, then wait, because launchd takes a moment to let a job go
stop_job() {
  local look=1
  launchctl bootout "$SERVICE" >/dev/null 2>&1
  while is_loaded; do
    [ "$look" -lt "$LOOKS" ] || return 1
    sleep 1
    look=$((look+1))
  done
}

install_job() {
  mkdir -p -m 0755 "$AGENTS" 2>/dev/null
  [ ! -d "$JOB" ] || return 1
  PENDING="$(mktemp "$AGENTS/.$LABEL.XXXXXX")" || return 1
  cp "$RENDERED" "$PENDING" && chmod 644 "$PENDING" && mv -f "$PENDING" "$JOB" || return 1
  PENDING=""
}

start_job() {
  if has_pid && cmp -s "$RENDERED" "$JOB"; then return 0; fi
  if is_loaded; then
    stop_job || die "$EXIT_FAILED" "the old launchd job would not stop: run board.sh off, then on"
  fi
  install_job || die "$EXIT_FAILED" "the job file could not be written in ~/Library/LaunchAgents"
  launchctl bootstrap "$DOMAIN" "$JOB" >/dev/null 2>&1 ||
    die "$EXIT_FAILED" "launchd would not load the job (bootstrap failed): run board.sh on again"
  is_loaded || die "$EXIT_FAILED" "launchctl bootstrap said it worked, but the job is not loaded: run board.sh on again"
}

serve_address() {
  [ "$SERVED" != ours ] || return 0
  tailscale serve --bg --http=80 "$PORT" >/dev/null </dev/null ||
    die "$EXIT_FAILED" "tailscale serve could not set up the address: the job stays, run board.sh on again"
}

answers() {
  [ "$(curl --silent --noproxy '*' --max-time 2 --output /dev/null --write-out '%{http_code}' \
    "$OUR_PROXY/" 2>/dev/null)" = 200 ]
}

# wait_for_answer <since>: until the job itself answers on the port. A "stopped" line ends the wait at once.
wait_for_answer() {
  local look=1
  while [ -z "$(log_line "$1" stopped)" ]; do
    if answers && has_port; then return 0; fi
    [ "$look" -lt "$LOOKS" ] || break
    sleep 1
    look=$((look+1))
  done
  die "$EXIT_FAILED" "the board did not start: $(reason "$1")"
}

cmd_on() {
  local since; since="$(date +%s)"
  [ -f "$CONFIG" ] || die "$EXIT_REFUSED" "there is no config yet: run setup first"
  serve_state || die "$EXIT_REFUSED" "port 80 cannot be checked: $UNREAD; put that right, then run on again"
  [ "$SERVED" != other ] ||
    die "$EXIT_REFUSED" "port 80 already leads somewhere else (see 'tailscale serve status'): free it first"
  render_job
  start_job
  wait_for_answer "$since"
  serve_address   # only now, so that port 80 is never set up to lead to another program
  printf 'the board is on\nhttp://%s/\n' "$(config_host)"
}

# ------------------------------------------------------------------ off
take_address_down() {
  serve_state || { err "$UNREAD, so the address on port 80 was not taken down: run board.sh off again"; return 1; }
  case "$SERVED" in
    free) return 0 ;;
    other) printf 'port 80 leads somewhere else, so it was left alone\n'; return 0 ;;
  esac
  tailscale serve --http=80 off >/dev/null </dev/null && return 0
  err "tailscale could not take the address down: run 'tailscale serve --http=80 off'"
  return 1
}

cmd_off() {
  local failed="" stopped=yes
  if is_loaded && ! stop_job; then
    err "the launchd job would not stop: run board.sh off again"
    failed=yes; stopped=""
  fi
  rm -f "$JOB" 2>/dev/null || { err "the job file in ~/Library/LaunchAgents could not be removed"; failed=yes; }
  take_address_down || failed=yes
  # A board that still runs watches this folder. rm takes a link itself, never what it leads to.
  if [ -n "$stopped" ]; then
    rm -rf "$STATE_DIR/judges" 2>/dev/null || { err "the judges folder could not be removed"; failed=yes; }
  fi
  [ -z "$failed" ] || exit "$EXIT_FAILED"
  printf 'the board is off\n'
}

# ------------------------------------------------------------------ status
show_job() {
  local server from=""
  if [ -f "$JOB" ] && server="$(/usr/bin/plutil -extract ProgramArguments.1 raw -o - "$JOB" 2>/dev/null)"; then
    from=", from ${server%/*}"
  fi
  if has_pid; then printf 'running%s\n' "$from"; return 0; fi
  # A job that is not loaded was turned off, or never on: an old line of the log is not why.
  is_loaded || { printf 'not running%s: the job is not loaded, board.sh on starts it\n' "$from"; return 0; }
  printf 'not running%s\nreason: %s\n' "$from" "$(reason 0)"
}

show_address() {
  serve_state || { printf 'address: not known, %s\n' "$UNREAD"; return 0; }
  case "$SERVED" in
    free) printf 'not served\n' ;;
    other) printf 'not served: port 80 leads somewhere else\n' ;;
    ours) printf 'served at http://%s/\n' "$(config_host)" ;;
  esac
}

# minutes_since <now> <log time>: only digits reach the arithmetic
minutes_since() {
  if [[ "$2" =~ ^[0-9]+$ ]]; then printf '%s' "$((($1 - 10#$2) / 60))"; else printf '?'; fi
}

# The health line is written only when a mark changes, so its age is how long the marks have stood.
show_marks() {
  local line age name form word
  line="$(log_line 0 health)"
  [ -n "$line" ] || { printf 'health: nothing recorded yet\n'; return 0; }
  age="$(minutes_since "$1" "${line%% *}")"
  for name in $MARKS; do
    form=" $name=([^ ]+)"
    word=""
    [[ "$line" =~ $form ]] && word="${BASH_REMATCH[1]}"
    case "$word" in
      1) word=ok ;;
      0) word='not working' ;;
      off) ;;
      *) word='not known' ;;
    esac
    printf '%s: %s (since %s min ago)\n' "$name" "$word" "$age"
  done
}

show_ping() {
  local line
  line="$(log_lines | grep -E ' why=ping( |$)' | tail -n 1)"
  if [ -n "$line" ]; then printf 'last ping: %s min ago\n' "$(minutes_since "$1" "${line%% *}")"
  else printf 'no ping yet\n'; fi
}

show_spent() {
  local counts
  counts="$(/usr/bin/jq -r --arg day "$(date +%Y-%m-%d)" \
    '.ranking | if .day == $day then "\(.calls) \(.tokens)" else "0 0" end' "$STATE_DIR/state.json" 2>/dev/null)"
  [[ "$counts" =~ ^[0-9]+\ [0-9]+$ ]] || counts='0 0'
  printf 'calls to Claude today: %s\ntokens used today: %s\n' "${counts% *}" "${counts#* }"
}

# Without -I: the check has to import the modules beside collect.py. Its sentence is only ever printed as text.
show_hook() {
  local answer
  if answer="$(/usr/bin/python3 "$HERE/collect.py" judge-hook 2>/dev/null </dev/null)" &&
     [ -n "$answer" ] && [[ "$answer" != *$'\n'* ]]; then
    [ "$answer" != on ] || answer=works
  else
    answer='could not be checked'
  fi
  printf 'judge hook of ~/.claude: %s\n' "$answer"
}

cmd_status() {
  local now; now="$(date +%s)"
  show_job; show_address; show_marks "$now"; show_ping "$now"; show_spent; show_hook
}

# ------------------------------------------------------------------ the command
[ $# -ge 1 ] || usage
case "$1" in
  setup) shift; cmd_setup "$@" ;;
  on|off|status) [ $# -eq 1 ] || usage; "cmd_$1" ;;
  *) usage ;;
esac
