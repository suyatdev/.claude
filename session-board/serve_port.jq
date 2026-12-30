# Who has port 80, from "tailscale serve status --json". $at is "<host of config.json>:80", $ours the board's address.
# One of three answers:
#   "free"   nothing leads there
#   "ours"   HTTP, and the only entry for port 80 is $at, with the one handler "/" that leads to $ours
#   "other"  anything else, also a foreground serve on port 80 and an entry under an old name of this Mac
if type != "object" then error("no object") else
  [(.Web // {}) | to_entries[] | select(.key | endswith(":80")) | [.key, (.value.Handlers // {})]] as $web
  | if any((.Foreground // {})[]; .TCP["80"] != null) then "other"
    elif $web == [] and .TCP["80"] == null then "free"
    elif .TCP["80"].HTTP == true and ($web | map([.[0], (.[1] | keys), .[1]["/"].Proxy])) == [[$at, ["/"], $ours]]
    then "ours"
    else "other" end
end
