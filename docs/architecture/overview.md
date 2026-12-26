# Architecture overview

The components of QueryView and the contracts between them: [api.md](./api.md)
(endpoints), [mcp.md](./mcp.md) (agent tools),
[storage.md](./storage.md) (the data directory) and
[viewer_server_api.md](./viewer_server_api.md) (the viewer server). How
components work together: [sessions.md](./sessions.md) (session rows and
claims), [dashboards.md](./dashboards.md) (dashboard query runs) and
[scripts.md](./scripts.md) (splitting a script).

## Components

```
+-----+  /api  +-------------+------>+---------------+
| SPA |------->| FastAPI app |       | session store |
+-----+        +-------------+       +---------------+
   ^            |      |   |
   |            |      |   +-------->+---------+
   |            |      |             | drivers |
   |            |      v             +---------+
   |            |   +------------+
   |            |   | MCP server |  /mcp/
   |            |   +------------+
   |            |      |
+---------+     |      |
| remote  |<----+------+
| channel |
+---------+
FastAPI app --> git sync;  viewer server runs as its own process
```

## Contracts

Stated on the page that owns them:

- Where all state lives: [storage.md](./storage.md#storage--migrations).
- Which session a request acts on: [api.md](./api.md).
- Arming as the gate to the agent channel: [mcp.md](./mcp.md#security).
- What a locked connection refuses: [mcp.md](./mcp.md#security).
- How a dashboard's HTML is isolated: [below](#isolation--security).
- The redirect onto the MCP mount: [api.md](./api.md).

<!-- req: driver-contract -->
Every registered driver answers the shared operations (parse, config round trip, tables, fields, rows, text, databases) with the same typed results or an error.

<!-- req: static-spa -->
The backend serves the built SPA's files, falls back to `index.html` for client-side routes, and answers `404` for a missing file.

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

## Isolation & security

The HTML renders in
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>`
**without** `allow-same-origin`, giving it an opaque origin: it can run JS and load CDN
assets but cannot read the app's storage or call `/api/*` as the session (it
has neither the session id nor any credential). A link the page opens with
`target="_blank"` lands in a normal tab. The page cannot print or download;
[Snapshot](../user_guide/dashboard.md#snapshot) is the way out; its file runs no script because the
host puts a script-blocking policy ahead of the frame's text. Data reaches the page only through the
injected `window.queries` and the [widget](../user_guide/dashboard_authoring.md#widgets) replies; the
`window.queries` JSON has `<` escaped so result data containing `</script>` can't break out
of the prologue.

Persisted dashboards are shared via SQLite and keyed by name within their
[workspace](../user_guide/workspace.md). The agent HTML
is untrusted and confined to the sandbox; it never sees connection secrets or
the session id.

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
A session's requests reuse a connection instead of opening one each. Each
driver describes the connections it wants held (how to open, close, reset and
test one), and one holder keeps them. What stays open, idle, between a
session's calls:

| Driver | Held | One per |
| --- | --- | --- |
| Postgres, MySQL | the connection | session, database, timeout, and read or script |
| Neo4j | the Bolt driver; its sessions still open per call, each in its own access mode | session and timeout |
| ClickHouse, GraphQL | one HTTP client, which keeps no cookies; a GraphQL mutation opens its own connection | process |
| DuckDB, SQLite | nothing: a file opens per call | |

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
