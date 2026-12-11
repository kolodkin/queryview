#!/usr/bin/env bash
# Record a demo movie: demo/record.sh <startup|dashboard> <path to record_demo.py> [out.mp4]
# Needs the recipes seed (demo/recipes.sql) and a fresh QueryView on :8000
# (`npm run build`, then `DATA_DIR=$(mktemp -d) uv run queryview`).
# Opens the agent's tab over MCP first: the scenario reads its id and link from the environment.
set -euo pipefail
cd "$(dirname "$0")/.."
tab=$(demo/mcp.sh new_tab '{"name":"recipes"}')
export QV_SID=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["session_id"])' "$tab")
export QV_URL=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["url"])' "$tab")
export QV_DEMO="$PWD/demo"
"${PYTHON:-python3}" "$2" "demo/$1.yaml" -o "${3:-$1.mp4}"
