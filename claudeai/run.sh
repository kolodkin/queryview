#!/usr/bin/env bash
# Start (or stop) the e2e backing services: ClickHouse on :8123, Postgres on
# :5432, MySQL on :3306, Neo4j (Bolt) on :7687 and a loopback git daemon on
# :9418 serving a fresh bare repo for the git-sync e2e. Each claudeai/setup_<svc>.sh reuses a server
# already listening, installs under .cache/ when missing, then starts it.
# Binaries and data under .cache/ survive a container suspend/resume; the
# processes don't, so run this at the start of each session.
#
# Every service is opt-in: start only what the task needs. No flags prints
# the service table.
#
# Usage:
#   claudeai/run.sh --<svc> ...        # e.g. --clickhouse --git-daemon
#   claudeai/run.sh stop [--<svc> ...] # stop all, or only these (reverse order)
#
# Env overrides: CLICKHOUSE_PORT (8123), PGPORT (5432), PGUSER (postgres), MYSQL_PORT (3306),
# NEO4J_PORT (7687), GIT_DAEMON_PORT (9418). Run the e2e suite with
# E2E_GIT_REMOTE=git://127.0.0.1:9418/queryview.git.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$ROOT/claudeai/_guard.sh"

# One entry per claudeai/setup_<svc>.sh; stopped in reverse order.
SERVICES=(clickhouse postgres mysql neo4j git_daemon)

log() { printf '\033[32m[run]\033[0m %s\n' "$*"; }

usage() {
  cat >&2 <<EOF
usage: $0 --<svc> ...  |  $0 stop [--<svc> ...]   (stop without flags stops all)
  --clickhouse   :${CLICKHOUSE_PORT:-8123}   e2e ClickHouse connections
  --postgres     :${PGPORT:-5432}   e2e Postgres connections
  --mysql        :${MYSQL_PORT:-3306}   e2e MySQL connections
  --neo4j        :7687   e2e Neo4j connections (Bolt)
  --git-daemon   :${GIT_DAEMON_PORT:-9418}   git-sync e2e (E2E_GIT_REMOTE)
EOF
  exit 2
}

action=start picked=()
for arg in "$@"; do
  case "$arg" in
    start|stop) action="$arg" ;;
    --?*) svc="${arg#--}"; svc="${svc//-/_}"
          [[ " ${SERVICES[*]} " == *" $svc "* ]] || usage
          picked+=("$svc") ;;
    *) usage ;;
  esac
done
# Start needs a pick; stop without one stops all.
[ "$action" = stop ] || ((${#picked[@]})) || usage
# Flags pick services; SERVICES keeps its order whatever the flag order.
if ((${#picked[@]})); then
  all=("${SERVICES[@]}") SERVICES=()
  for svc in "${all[@]}"; do [[ " ${picked[*]} " == *" $svc "* ]] && SERVICES+=("$svc"); done
fi

case "$action" in
  stop)
    failed=()
    for ((i = ${#SERVICES[@]} - 1; i >= 0; i--)); do
      "$ROOT/claudeai/setup_${SERVICES[i]}.sh" stop || failed+=("${SERVICES[i]}")   # keep stopping the rest
    done
    if ((${#failed[@]})); then
      echo "[run] failed to stop: ${failed[*]}" >&2
      exit 1
    fi
    log "stopped: ${SERVICES[*]}"
    exit 0
    ;;
esac

for svc in "${SERVICES[@]}"; do
  "$ROOT/claudeai/setup_$svc.sh"
done
log "up: ${SERVICES[*]}"
[[ " ${SERVICES[*]} " != *" git_daemon "* ]] ||
  log "run e2e with E2E_GIT_REMOTE=git://127.0.0.1:${GIT_DAEMON_PORT:-9418}/queryview.git"
