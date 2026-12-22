# Postgres and MySQL: a connection pool per login

## Why

`drivers/postgres.py` and `drivers/mysql.py` open a new connection for every
request and close it after: a TCP + TLS handshake and a login per query. On a
remote server that is most of a short query's time, and a federated dashboard
pays it per query. Same problem as Neo4j (#207), which reuses one pooled driver
per login.

## Approaches

1. **A pool per login and database, for reads; scripts keep their own
   connection (chosen).** Reads (browse, dashboards, run_sql, the Explorer,
   describe) borrow a pooled connection. A script can change session state
   (`SET`, temp tables, `SET SESSION TRANSACTION`), which would leak into the
   next borrower, so it keeps a fresh connection, closed after, as today.
2. **Pool everything, reset on release.** asyncpg's reset (`RESET ALL`) does
   not drop temp tables; MySQL has no full reset short of reconnecting.
   Rejected: one user's script could change what another's query sees.
3. **Keep connecting per request.** Rejected: the cost this removes.

## Design

- Cache key: `(event loop, host, port, username, password, database)`. A
  Postgres connection is bound to one database, so the database is in the key;
  MySQL keeps it in the key too, to borrow a connection already `USE`d to it.
- Pools: `asyncpg.create_pool` and `aiomysql.create_pool`, min 0, max 5 (the
  dashboard's concurrency); idle connections close after 5 minutes.
- Per borrow, what today is set per connect is set per statement or per
  borrow:
  - Postgres: the statement timeout is passed per call (`timeout=`), not as
    the pool's `command_timeout`; reads stay in `transaction(readonly=True)`.
  - MySQL: `SET SESSION max_execution_time` and the read-only transaction
    mode are set on each borrow (one round trip, no handshake).
- A query cancelled mid-flight (a dashboard's fail-fast, a closed tab): its
  connection is closed, not returned, so a half-read result never reaches the
  next borrower.
- `close_pools()` in each driver, called on shutdown beside `close_client()`
  and `close_drivers()`.
- An edited connection gets a new key; the old pool idles until shutdown
  (`shortcut:` comment, as #207).

## Async

Every driver already runs off the event loop: ClickHouse (httpx), Neo4j,
Postgres (asyncpg), MySQL (aiomysql) and SQLite (aiosqlite) are async;
DuckDB runs its blocking calls in `asyncio.to_thread`. Nothing changes there.

## Docs and tests

- `docs/architecture/overview.md`, beside the drivers:
  one pool per login and database, reads borrow, scripts connect alone; a req
  id each.
- Tests beside each driver: two reads share one pool; a script opens its own
  connection; another password gets another pool; `close_pools` closes them.
  The contract tests and e2e on real Postgres and MySQL cover the rest.
- CHANGELOG **Changed**.
