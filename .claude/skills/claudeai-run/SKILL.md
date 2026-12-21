---
name: claudeai-run
description: Start the local backing services (ClickHouse, PostgreSQL, MySQL, Neo4j) needed for the e2e suite by running claudeai/run.sh. Use at the start of a new session, or whenever the services are down (e.g. after a container suspend/resume) and tests need them up.
---

# claudeai-run Skill

Brings up the local e2e backing services. `claudeai/run.sh` calls one
`claudeai/setup_<svc>.sh` per service; each installs its binary and on-disk state
under `.cache/` when missing, then starts it. That state survives a container
resume, but the processes don't — so each session must run it again.

## Preflight: web environment only

These services are meant only for the Claude Code web (cloud) environment. Before
running anything, verify you're there — abort the skill if not:

```bash
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || { echo "Not the Claude Code web environment — skipping claudeai-run."; exit 1; }
```

`CLAUDE_CODE_REMOTE=true` is set only in the remote/web container (`CLAUDECODE=1`
is set for any Claude Code session, local included, so don't gate on that). The
`claudeai/*.sh` scripts enforce the same guard via `claudeai/_guard.sh`; a
deliberate local run can override with `CLAUDEAI_ALLOW_LOCAL=1`.

## Start

Every service is opt-in: start only what the task needs (`claudeai/run.sh`
with no flags prints the flags and exits 2).

```bash
claudeai/run.sh --clickhouse --git-daemon                       # just what the task needs
claudeai/run.sh --clickhouse --postgres --mysql --git-daemon    # the full e2e suite
```

Start only what the task needs. Flags: `--clickhouse`, `--postgres`, `--mysql`, `--neo4j`,
`--git-daemon`. Idempotently starts (reusing anything already up, installing anything missing):

1. **ClickHouse** — `:8123` (24.8 LTS binary from its GitHub release in `.cache/clickhouse`, user `default`, no password)
2. **PostgreSQL** — `:5432` (cluster in `.cache/pgdata`, trust auth, superuser `postgres`)
3. **MySQL** — `:3306` (MySQL 8.4 tarball in `.cache/mysql`, data dir `.cache/mysqldata`, user `root`, no password)
4. **Neo4j** — Bolt on `:7687` (Community tarball in `.cache/neo4j`, authentication off, HTTP off; needs Java 21)
5. **git daemon** — `:9418` (`setup_git_daemon.sh`), serving a bare
   `queryview.git` under `.cache/gitsrv`, what CI's `start-git-daemon` action
   provides. The repo is recreated empty on every `run.sh`, so rerun it before
   each e2e run.

Prints `[run] up: <services>` on success. A failure exits non-zero with a
`[<svc>] error:` line pointing at its log under `.cache/`.

Then run the suite with the git remote the daemon serves, so the git-sync
round trip runs instead of skipping:

```bash
E2E_GIT_REMOTE=git://127.0.0.1:9418/queryview.git npm run e2e   # or npx playwright test -g <expr>
```

## Stop

```bash
claudeai/run.sh stop [--<svc> ...]   # all, or only these; reverse dependency order
```

## If a service won't start

To start over, stop the services, delete that service's files under `.cache/`,
then re-run `claudeai/run.sh`.

Per-service logs: `.cache/clickhouse.log`, `.cache/postgres.log`, `.cache/mysql.log`,
`.cache/neo4j.log`, `.cache/git-daemon.log`.
