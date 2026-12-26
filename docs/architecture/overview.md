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

- Every driver answers each call (parse, config round trip, tables, fields, rows, text,
  databases, script) with the same typed result, or a typed error.
  <!-- req: query, drivers, contract -->

- The backend serves the built SPA's files, answers client-side routes with
  `index.html`, and a missing file with a `404`. <!-- req: app, serving, files -->
- Only a file whose URL carries its content hash is cached for good; `index.html` never
  is. <!-- req: app, serving, cached -->
- Without a build on disk every page is a `404`. <!-- req: app, serving, no build -->
- The viewer server's page has no client-side routes, so any other path is a `404`.
  <!-- req: app, serving, viewer page -->
- The API-only app has the same routes without the frontend, and importing the module
  builds neither. <!-- req: app, serving, api only -->
- A config naming a **Database** makes the driver test and list that one alone.
  <!-- req: connect, add, named database, only -->

## Table listing per driver

[`GET /api/db/tables`](./api.md) lists tables through the driver's
`list_tables`.

- The session layer attaches each entry's `query`, the browse SELECT quoted with the
  driver's own identifier quote, so the frontend never guesses dialect quoting.
  <!-- req: explorer, tables, listed, query -->
- A driver with a database picker answers `no-database` until one is selected.
  <!-- req: explorer, tables, listed, no database -->
- Each driver's table names and estimates come from the source in the table below.
  <!-- req: explorer, tables, estimates, drivers -->

Rows and bytes are cheap engine estimates, never a `COUNT(*)` scan, and null
when the engine doesn't track them:

| Driver     | Names                                                       | Estimates |
| ---------- | ----------------------------------------------------------- | --------- |
| ClickHouse | `system.tables` for the selected database (same set as `SHOW TABLES`); `view: true` for the `View`, `MaterializedView`, `LiveView` and `WindowView` engines | `total_rows` / `total_bytes` (null for views) <!-- req: explorer, tables, estimates, drivers, clickhouse --> |
| Postgres   | `pg_class` for the `public` schema, tables and views — what an unqualified name resolves to under the default `search_path`; `view: true` for `relkind` `v`/`m`; other schemas need explicit SQL on the query page | planner's `reltuples` (null until first ANALYZE/VACUUM) / `pg_total_relation_size` <!-- req: explorer, tables, estimates, drivers, postgres --> |
| MySQL      | `information_schema.TABLES` for the selected database; `view: true` for `TABLE_TYPE` `VIEW` / `SYSTEM VIEW` | `TABLE_ROWS` (estimate, null for views) / `DATA_LENGTH + INDEX_LENGTH` <!-- req: explorer, tables, estimates, drivers, mysql --> |
| Neo4j      | the selected database's node labels (`CALL db.labels()`) | node count from the count store, no scan; no size <!-- req: explorer, tables, estimates, drivers, neo4j --> |
| GraphQL    | the API's root query fields that need no argument (no database picker) | none (both null) <!-- req: explorer, tables, estimates, drivers, graphql --> |
| DuckDB file | `SHOW TABLES` against the file (no database picker)         | `duckdb_tables()`'s `estimated_size` rows; bytes = distinct `pragma_storage_info` blocks × block size (null for views / `:memory:`) <!-- req: explorer, tables, estimates, drivers, duckdb file --> |
| DuckDB folder | the selected folder's data files and `*.<ext>` globs ([folder mode](../user_guide/explorer.md#duckdb-folder-mode)) | rows null (never scanned); bytes = file size, summed for a glob <!-- req: explorer, tables, estimates, drivers, duckdb folder --> |
| SQLite     | `sqlite_master` tables and views (no database picker)        | none — SQLite keeps no estimates (both null) <!-- req: explorer, tables, estimates, drivers, sqlite --> |

## DuckDB folders

A DuckDB connection on a folder opens `:memory:` with `file_search_path` set to
the root ([folder mode](../user_guide/explorer.md#duckdb-folder-mode)).

- A listing holds the selected folder, its parents and its own subfolders, never the
  whole tree; hidden entries and symlinks are skipped.
  <!-- req: explorer, folder, menu, one level -->
- A file's browse query is the matching reader, e.g. `SELECT * FROM
  read_csv('items.csv')`, with the compression named.
  <!-- req: explorer, folder, files, reader -->
- Queries name a file by its path from the root, so SQL reads the same file whichever
  folder is selected. <!-- req: explorer, folder, files, from root -->
- Hidden files, symlinks and names with `*`, `?` or `[` are not listed.
  <!-- req: explorer, folder, files, skipped -->
- A `*.<ext>` entry's query names the listed files one by one, so it never reads a
  skipped or cut one. <!-- req: explorer, folder, glob, named files -->
- The union flag changes only the `*.<ext>` queries.
  <!-- req: explorer, folder, union, globs only -->
- The **Max entries** limit, read from the session, cuts the level shown, never the path
  to the selected folder. <!-- req: explorer, folder, max entries, level -->
- A path is checked one step at a time: a hidden, `..` or empty step refuses it, and a
  symlink or a missing one ends it there. <!-- req: explorer, folder, reach, checked -->
- A rebuilt session whose folder is gone stops at the nearest parent, and its row is
  updated to match. <!-- req: explorer, folder, gone, nearest -->
- A root that is gone is an error, never a new database file in its place.
  <!-- req: explorer, folder, root gone, no file -->
- **Test** and connecting both refuse a root with a comma, which DuckDB reads as a list.
  <!-- req: connect, folder, comma -->

## Isolation & security

The HTML renders in
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>`
**without** `allow-same-origin`, giving it an opaque origin: it can run JS and load CDN
assets, but has neither the session id nor any credential. A link the page opens with
`target="_blank"` lands in a normal tab. The page cannot print or download;
[Snapshot](../user_guide/dashboard.md#snapshot) is the way out. Data reaches the page only
through the injected `window.queries` and the
[widget](../user_guide/dashboard_authoring.md#widgets) replies.

- The `window.queries` JSON has `<` escaped, so result data containing `</script>` can't
  break out of the prologue. <!-- req: dashboard, run, queries, escaped -->
- A federated run's statuses are injected with the results, as `window.queryStatus` and
  `window.connections`. <!-- req: dashboard, status, queries, prologue -->
- The host puts a script-blocking policy ahead of the frame's text and neutralizes every
  `http-equiv` the frame sent. <!-- req: dashboard, snapshot, no script, policy -->
- The widget bundle loads only for dashboards that use a tag.
  <!-- req: dashboard, widget, only when used -->

Persisted dashboards are shared via SQLite and keyed by name within their
[workspace](../user_guide/workspace.md). The agent HTML
is untrusted and confined to the sandbox; it never sees connection secrets or
the session id.

## Read-only connections

- Every driver config carries `read_only`, off unless the body sends JSON `true`.
  <!-- req: connect, read only, config -->
- A `read_only` that is no boolean is refused.
  <!-- req: connect, read only, not boolean -->
- With `read_only` on, the driver's script run hands each statement to its own `run_sql`
  ([mcp.md](./mcp.md)), so it is refused what `run_query` is.
  <!-- req: connect, read only, run sql -->
- On a DuckDB or SQLite file the reads of a read-only script run and its first write is
  refused. <!-- req: connect, read only, refused, file -->
- A re-save drops the cached state of every session on the connection, so each rebuilds
  from the saved row. <!-- req: connect, read only, open tabs, re-save -->

Every other driver method is read-only already. What a user sees of it is in
[connect.md](../user_guide/connect.md#read-only-connections). What each `run_sql`
refuses:

- Postgres: `COPY` and `DO`.
- MySQL: `INTO OUTFILE` and `INTO DUMPFILE`.
- Neo4j: `TERMINATE TRANSACTIONS`.
- GraphQL: a `mutation` or `subscription`.
- DuckDB: anything but one query-shaped statement.
- ClickHouse: a `SET`, a statement naming its own `FORMAT`, and one longer
  than the server's URI limit, since it travels in the URL.

The split, the row cap and the stop at the first failure stay the script
run's.
