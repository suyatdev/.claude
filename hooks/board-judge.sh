#!/bin/bash
# board-judge.sh -- SubagentStart/SubagentStop hook: tells the session board that a judge is running, by making
# one empty file (mode 0600) in ~/.local/state/session-board/judges/ and removing it again.
# Spec: docs/features/session-board.md, "The judge hook" in Contract 5.
#
# It prints nothing and always exits 0. It never makes the folder (a missing one means the board is off) and
# never writes through a link at that name. It does not see a judge that runs in a terminal pane of its own,
# and a judge that is interrupted never sends its Stop, so its file stays until the session is cleared or closed.

JQ_BIN=/usr/bin/jq
JUDGES_DIR="${HOME:-/nonexistent}/.local/state/session-board/judges"
# Slurped: only exactly one JSON object counts. Prints "<event> <type>.<session>.<agent>", or nothing when any
# field is missing, not a string or outside its rule. \A and \z, not ^ and $: $ also matches before a newline.
JQ_PROGRAM='def id: type == "string" and test("\\A[A-Za-z0-9_-]{1,64}\\z");
  (if length == 1 and (.[0] | type) == "object" then .[0] else {} end)
  | select((.hook_event_name | IN("SubagentStart", "SubagentStop"))
      and (.agent_type | IN("compliance-judge", "observability-judge"))
      and (.session_id | id) and (.agent_id | id))
  | "\(.hook_event_name) \(.agent_type).\(.session_id).\(.agent_id)"'

[ -e /dev/fd/0 ] || exec </dev/null # a closed stdin would leave jq waiting on its own pipe
fields=$("$JQ_BIN" -rs "$JQ_PROGRAM" 2>/dev/null)
event=${fields%% *} # empty, and so no branch below, when jq printed nothing
[ -d "$JUDGES_DIR" ] || exit 0
marker="$JUDGES_DIR/${fields#* }"
case $event in
  # -e: what is there stays, unopened (a pipe would wait); set -C: refuses a link to nothing, which -e does not see
  SubagentStart) [ -e "$marker" ] || (set -C; umask 077; : >"$marker") 2>/dev/null;;
  SubagentStop) rm -f -- "$marker" 2>/dev/null;;
esac
exit 0
