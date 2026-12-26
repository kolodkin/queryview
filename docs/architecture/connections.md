# Connections

How a driver lists tables, what a read-only connection refuses, and which
connections stay open between a session's calls. Connecting, as a user sees
it, is in [connect.md](../user_guide/connect.md); the endpoints are in
[api.md](./api.md).

## Table listing per driver

<!-- req: table-listing -->
[`GET /api/db/tables`](./api.md) lists tables through the driver's
`list_tables`. The session layer attaches each entry's `query`, the browse
SELECT quoted with the driver's own identifier quote, so the frontend never
guesses dialect quoting; a driver with a database picker answers `no-database`
until one is selected.

Rows and bytes are cheap engine estimates, never a `COUNT(*)` scan, and null
when the engine doesn't track them:

| Driver     | Names                                                       | Estimates |
| ---------- | ----------------------------------------------------------- | --------- |
| ClickHouse | `system.tables` for the selected database (same set as `SHOW TABLES`); `view: true` for the `View`, `MaterializedView`, `LiveView` and `WindowView` engines | `total_rows` / `total_bytes` (null for views) |
| Postgres   | `pg_class` for the `public` schema, tables and views — what an unqualified name resolves to under the default `search_path`; `view: true` for `relkind` `v`/`m`; other schemas need explicit SQL on the query page | planner's `reltuples` (null until first ANALYZE/VACUUM) / `pg_total_relation_size` |
| MySQL      | `information_schema.TABLES` for the selected database; `view: true` for `TABLE_TYPE` `VIEW` / `SYSTEM VIEW` | `TABLE_ROWS` (estimate, null for views) / `DATA_LENGTH + INDEX_LENGTH` |
| Neo4j      | the selected database's node labels (`CALL db.labels()`) | node count from the count store, no scan; no size |
| GraphQL    | the API's root query fields that need no argument (no database picker) | none (both null) |
| DuckDB file | `SHOW TABLES` against the file (no database picker)         | `duckdb_tables()`'s `estimated_size` rows; bytes = distinct `pragma_storage_info` blocks × block size (null for views / `:memory:`) |
| DuckDB folder | the selected folder's data files and `*.<ext>` globs ([folder mode](../user_guide/explorer.md#duckdb-folder-mode)) | rows null (never scanned); bytes = file size, summed for a glob |
| SQLite     | `sqlite_master` tables and views (no database picker)        | none — SQLite keeps no estimates (both null) |

## Read-only connections

<!-- req: read-only-connection -->
Every driver config carries `read_only`, off unless the body sends JSON
`true`; a value that is no boolean is refused. With it on, the driver's
script run hands each statement to its own `run_sql`
([mcp.md](./mcp.md)); every other driver method is read-only already. A
re-save drops the cached state of every session on the connection, so each
rebuilds from the saved row.

What a user sees of it is in
[connect.md](../user_guide/connect.md#read-only-connections). What `run_sql`
refuses, a read-only script statement is refused too:

- Postgres: `COPY` and `DO`.
- MySQL: `INTO OUTFILE` and `INTO DUMPFILE`.
- Neo4j: `TERMINATE TRANSACTIONS`.
- GraphQL: a `mutation` or `subscription`.
- DuckDB: anything but one query-shaped statement.
- ClickHouse: a `SET`, a statement naming its own `FORMAT`, and one longer
  than the server's URI limit, since it travels in the URL.

The split, the row cap and the stop at the first failure stay the script
run's.

## Held connections

<!-- req: held-connections -->
A session's requests reuse a connection instead of opening one each
([how](#design-the-holder)). What stays open, idle, between a session's calls:

| Driver | Held | One per | Read and write |
| --- | --- | --- | --- |
| Postgres | one `asyncpg` connection: a socket (TLS when the server offers it) logged in to one database, with its server process | session, database, timeout, and read or script | a script never runs on the connection reads use |
| MySQL | one `aiomysql` connection: a socket logged in on one database, with its server thread | as Postgres | as Postgres |
| Neo4j | the Bolt driver | session and timeout | one driver; each call opens its own Neo4j session, in read or write mode |
| ClickHouse, GraphQL | one HTTP client, which keeps no cookies | process | a read on a connection the server closed is sent again once, a write never; a GraphQL mutation opens its own connection |
| DuckDB, SQLite | nothing: a file opens per call | | |

- No session uses another's held connection, and a script never runs on the
  one reads use.
- A call outside a session (the agent's, the viewer server's) opens and
  closes its own.
- A held connection is reset before its next call: an open transaction is
  rolled back, and temporary tables, session settings, prepared statements and
  locks are gone, as when each call closed its connection.

<!-- req: held-busy -->
A call that finds its session's connection in use opens its own, so parallel
queries never wait on each other; one is kept afterwards and the rest closed.

<!-- req: held-dropped -->
A held connection is closed, and the next call opens a fresh one:

- when its call fails or is cancelled, or leaves an unread result;
- when the server closed it, or its reset fails or takes over ten seconds;
- after two idle minutes, by the wall clock too, so a machine that slept
  wakes to none;
- when its session disconnects or is deleted (after the call, if one is
  using it);
- on Postgres, when its session selects another database: an idle connection
  would keep the one just left from being dropped;
- when its saved connection is re-saved or removed, for every session on it;
- when its session already holds six idle: the longest idle goes;
- at shutdown.

A MySQL connection opened on no database is never held.

**Why per session, and why one:** a connection costs TCP, TLS and login round
trips, a second on a slow link, on every query. A pool shared by sessions
would save the same, but carries one session's leftover state into another's
query; per session, a missed reset stays with the tab that caused it. One idle
connection per key, not a pool, bounds what a server holds open, and a
dashboard's burst still runs in parallel. Two idle minutes is under the idle
time after which a load balancer or NAT commonly drops a quiet connection
without a word: that one would look open and hang the next query.

## Design: the holder

Two parts, in `backend/queryview/drivers/held.py`:

- **A description**, written by each driver that holds something (Postgres,
  MySQL, Neo4j): how to open a connection, close it, reset it and tell that
  the server closed it, and which database an idle one keeps from being
  dropped. Its fields are what the "One per" column lists after the session,
  so two calls with equal descriptions share a connection.
- **The holder**, one for the process: it keeps each session's idle
  connections by description. A call takes one out, or opens one, and the
  holder resets it and puts it back after; the idle time, the cap of six and
  every close in the list above are its.

The session layer tells the holder which session a call runs for, and when
one goes; it knows no driver. ClickHouse and GraphQL are outside it: their
shared HTTP client holds nothing of a session.

**Why a description, not a pool per driver:** the rules on when a connection
may be reused are the same for every driver and easy to get wrong, so they
are written once; a driver adds only what differs, its reset.
