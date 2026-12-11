#!/usr/bin/env bash
# Ensure a local Neo4j Community server is available for the e2e suite.
#
# Reuses one already listening on $NEO4J_PORT. Otherwise downloads the
# Community tarball into .cache/neo4j and starts it in the background, Bolt
# only, with authentication off (local dev only): what CI's neo4j:community
# service provides with NEO4J_AUTH=none. Needs Java 21.
#
# Usage:
#   claudeai/setup_neo4j.sh          # ensure a server is running
#   claudeai/setup_neo4j.sh stop     # stop the server this script started
#
# Env: NEO4J_PORT (default 7687), NEO4J_VERSION (default 2026.11.0)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$ROOT/claudeai/_guard.sh"
CACHE="$ROOT/.cache"
PORT="${NEO4J_PORT:-7687}"
VERSION="${NEO4J_VERSION:-2026.11.0}"
NEO="$CACHE/neo4j"
PIDFILE="$CACHE/neo4j.pid"
LOG="$CACHE/neo4j.log"

log() { printf '\033[36m[neo4j]\033[0m %s\n' "$*"; }
die() { printf '\033[31m[neo4j] error:\033[0m %s\n' "$*" >&2; exit 1; }

if [ "${1:-}" = "stop" ]; then
  # The pid is the launcher's: on SIGTERM it stops the server it started.
  if [ -f "$PIDFILE" ] && kill "$(cat "$PIDFILE")" 2>/dev/null; then
    log "stopped"
  else
    log "nothing to stop"
  fi
  rm -f "$PIDFILE"
  exit 0
fi

up() { (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; }

if up; then
  log "already up on :$PORT"
  exit 0
fi

java -version 2>&1 | grep -q 'version "21' || die "Neo4j $VERSION needs Java 21 on PATH (apt-get install openjdk-21-jre-headless)"

mkdir -p "$CACHE"
if [ ! -f "$NEO/lib/neo4j-kernel-$VERSION.jar" ]; then
  name="neo4j-community-$VERSION"
  log "downloading $name"
  curl -fsSL --retry 3 -o "$CACHE/$name.tar.gz" "https://dist.neo4j.org/$name-unix.tar.gz" || die "download failed"
  rm -rf "$NEO" "$CACHE/$name"
  tar -xzf "$CACHE/$name.tar.gz" -C "$CACHE"
  mv "$CACHE/$name" "$NEO"
  rm -f "$CACHE/$name.tar.gz"
fi

# Rewritten on every start, so a changed NEO4J_PORT takes effect. The stock
# file's own lines for these settings are dropped: a setting declared twice is
# a startup error.
CONF="$NEO/conf/neo4j.conf"
SETTINGS="dbms.security.auth_enabled=false
server.default_listen_address=127.0.0.1
server.bolt.listen_address=:$PORT
server.http.enabled=false"
for setting in $SETTINGS; do
  sed -i "/^${setting%%=*}=/d" "$CONF"
done
echo "$SETTINGS" >> "$CONF"

log "starting server on :$PORT"
"$NEO/bin/neo4j" console >"$LOG" 2>&1 &
echo $! > "$PIDFILE"

for _ in $(seq 1 90); do
  if up; then
    log "up on :$PORT (pid $(cat "$PIDFILE"))"
    exit 0
  fi
  sleep 1
done
die "did not come up on :$PORT (see $LOG)"
