#!/usr/bin/env bash
# Call one QueryView MCP tool the way an agent does: demo/mcp.sh <tool> '<json args>'.
# `@session` in the args stands for the session's id (see below).
# Prints the tool's JSON result; exits 1 unless it is ok.
set -euo pipefail
origin="${QV_ORIGIN:-http://127.0.0.1:8000}"
args=$2
# @session: QV_SID when set (the agent's tab), else the connected browser session
if [[ $args == *@session* ]]; then
  sid=${QV_SID:-$(curl -sS "$origin/api/sessions" | python3 -c '
import json, sys
print(next(s["id"] for s in json.load(sys.stdin)["sessions"] if s["connection"]))')}
  args=${args//@session/$sid}
fi
curl -sS -X POST "$origin/mcp/" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$1\",\"arguments\":$args}}" |
  python3 -c '
import json, sys
lines = (l.removeprefix("data:").strip() for l in sys.stdin)  # plain JSON or an SSE data: line
msg = next(json.loads(l) for l in lines if l.startswith("{"))
out = msg["result"]["content"][0]["text"]
print(out)
sys.exit(0 if json.loads(out).get("ok") else 1)'
