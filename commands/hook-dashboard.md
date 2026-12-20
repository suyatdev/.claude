---
description: Open the hook dashboard in the browser, where Mark can see every hook and switch hooks off
---

# /hook-dashboard

Start the hook dashboard, a local web page that lists every hook in plain English and lets Mark switch hooks off.

## Steps

1. Start the server in the background with the Bash tool (`run_in_background: true`):

   ```
   /usr/bin/python3 ~/.claude/hooks/dashboard/server.py
   ```

   It opens the browser by itself. If a dashboard is already running it opens that one and exits 0. It stops
   by itself after 30 minutes with no use.

2. Tell Mark the address in one line: `http://127.0.0.1:8423/`

3. If the server exits 1, the port is held by something else. Relay the message it printed and suggest running
   it again with `--port <another number>` (the server then prints its own address; pass that on).

## What Claude must not do

This command only starts the page. The page is for Mark. Claude never flips a switch from here and never turns
"all off" on. A switch reaches every Claude session and agent on this Mac and removes refusals, so Claude changes
one only when Mark names that hook, and uses "all off" only when Mark asks for it in so many words.
