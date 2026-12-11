#!/usr/bin/env bash
# Call one QueryView MCP tool the way an agent does: demo/mcp.sh <tool> '<json args>'.
# `@session` in the args stands for the connected browser session's id.
# Prints the tool's JSON result; exits 1 unless it is ok.
set -euo pipefail
origin="${QV_ORIGIN:-http://127.0.0.1:8000}"
args=$2
# @session: the connected browser session, for a tab whose id is only known once it is open
if [[ $args == *@session* ]]; then
  sid=$(curl -sS "$origin/api/sessions" | python3 -c '
import json, sys
print(next(s["id"] for s in json.load(sys.stdin)["sessions"] if s["connection"]))')
  args=${args//@session/$sid}
fi
curl -sS -X POST "$origin/mcp/" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$1\",\"arguments\":$args}}" |
  python3 -c '
import json, sys
msg = next(json.loads(l.removeprefix("data:")) for l in sys.stdin if l.lstrip("data: ").startswith("{"))
out = msg["result"]["content"][0]["text"]
print(out)
sys.exit(0 if json.loads(out).get("ok") else 1)'
