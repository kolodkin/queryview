#!/usr/bin/env bash
# Call one QueryView MCP tool the way an agent does: demo/mcp.sh <tool> '<json args>'.
# Prints the tool's JSON result; exits 1 unless it is ok.
set -euo pipefail
curl -sS -X POST "${QV_ORIGIN:-http://127.0.0.1:8000}/mcp/" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$1\",\"arguments\":$2}}" |
  python3 -c '
import json, sys
msg = next(json.loads(l.removeprefix("data:")) for l in sys.stdin if l.lstrip("data: ").startswith("{"))
out = msg["result"]["content"][0]["text"]
print(out)
sys.exit(0 if json.loads(out).get("ok") else 1)'
