#!/usr/bin/env bash
# Record a demo movie: demo/record.sh <1-basic|2-agent-dashboard|3-agent-tab> <path to record_demo.py> [out.mp4]
# Needs the recipes seed (demo/recipes.sql) and a fresh QueryView on :8000
# (`npm run build`, then `DATA_DIR=$(mktemp -d) uv run queryview`).
# A scenario naming QV_URL gets the agent's tab opened over MCP first, its id and link in the environment.
set -euo pipefail
cd "$(dirname "$0")/.."
if grep -q QV_URL "demo/$1.yaml"; then
  tab=$(demo/mcp.sh new_tab '{"name":"recipes"}')
  export QV_SID=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["session_id"])' "$tab")
  export QV_URL=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["url"])' "$tab")
fi
export QV_DEMO="$PWD/demo"
"${PYTHON:-python3}" "$2" "demo/$1.yaml" -o "${3:-$1.mp4}"
