# API

The FastAPI backend exposes a small JSON API under `/api/*`. ClickHouse queries
run over the HTTP interface with HTTP Basic auth, within the session's
[query timeout](../user_guide/queryview.md#query-timeout). All
connection-config bodies validate `host` (non-empty) and `port` (integer
`1..65535`); validation errors return `400`. Every one takes an optional
`read_only` ([overview.md](./overview.md#read-only-connections)), a JSON
boolean.

**Locked connections:** a request on a session whose active connection is
[locked](../user_guide/connect.md#locked-connections) must also carry the tab's unlock
token as `X-QV-Token`.

- Without the unlock token, every data route answers `403 {ok:false, message:
  "connection is locked"}`, and so do reading and replacing the connection's config.
  <!-- req: connect, lock, rest, routes -->
- The connection's `lock_hash` is a salted scrypt hash of the passphrase, the only trace
  of it. <!-- req: connect, lock, card, hash -->
- A second wrong guess waits 2 s, the next 4 s, up to 30 s, whoever sends them; a right
  one resets the wait. <!-- req: connect, lock, guesses, backoff -->
- `POST /api/db/unlock` exchanges the passphrase for a token that opens the connection
  to that session alone, one token per session. <!-- req: connect, lock, asks, token -->
- A restart forgets the tokens, never the lock.
  <!-- req: connect, lock, tab, restart -->
- A lock reaches the sessions already on the connection.
  <!-- req: connect, lock, card, others -->

**Sessions:** every `/api/*` request names its session with an `X-QV-Session`
header; there is no session cookie. A session is a persisted row holding one
tab's UI state — route, connection, database, workspace, view settings — so two
tabs can be on two different connections at once.

- `/session`, `/connect`, `/open` and `/database` act on the header's session, and every
  page request sends it. <!-- req: session, api, header -->
- `PATCH /api/sessions/{id}` answers with the updated session, and an unknown id is
  refused. <!-- req: session, api, patch -->

Saved connections are shared (SQLite). See [session.md](../user_guide/session.md).

- `POST /api/db/connections/save` saves this session's own session connection, or the
  agent's: its config moves into the saved store unchanged and leaves memory, so the
  tabs on it keep working. <!-- req: connect, session only, save, route -->
- Saving a name that is not such a session connection is a `404`.
  <!-- req: connect, session only, save, other name -->
- A failed save keeps the session connection, and of two saves at once one moves it and
  the other finds nothing to save. <!-- req: connect, session only, save, once -->
- `GET /api/db/connections/<name>` returns the config with a blank password, and a
  re-save with a blank password keeps the saved one.
  <!-- req: connect, edit, blank password, route -->
- A name is unique across the saved connections and every session's own.
  <!-- req: connect, names, unique -->
- A failed connect to `localhost` from inside a container adds a hint to try
  `host.docker.internal`. <!-- req: connect, open, localhost -->
- `GET /api/db/connections` lists the most recently used first, with metadata only,
  never the config. <!-- req: connect, cards, listed -->
- Listing a session's databases again keeps the selected one, and keeps the old list
  when the listing fails. <!-- req: connect, open, relist, refresh -->
- Selecting a database not in the cached list lists them once more before it is refused.
  <!-- req: connect, open, relist, miss -->
- `connect` and `test` answer `400` to an unknown `type` or a config the driver refuses.
  <!-- req: connect, add, checked -->
- A `connect` with `new: true` under a saved name, or a blank one already taken, saves
  nothing and answers `exists`. <!-- req: connect, add, replace, new -->
- `picks_database` is false when the config names a **Database**.
  <!-- req: connect, add, named database, reply -->

- `/api/health` reports the installed package's `version`.
  <!-- req: app, health, version -->
- An unknown `/api/*` path is a JSON `404`. <!-- req: app, health, unknown route -->

A release's version is its tag and the latest [`CHANGELOG.md`](../../CHANGELOG.md)
section; a build between releases carries a `.dev` suffix.

| Method | Path                        | Body                                   | Description |
| ------ | --------------------------- | -------------------------------------- | ----------- |
| GET    | `/api/health`               | —                                      | `{status, service, version}`. |
| GET    | `/api/session`              | —                                      | This session's connection state `{connected, name?, type?, databases?, database?, root?, picks_database?, locked?, unlocked?}` (`root` only for a DuckDB folder; `picks_database` when the user picks the database: a server connection with a blank **Database**, or a DuckDB folder), reconnecting the connection the session is on; `unlocked` says whether this request's `X-QV-Token` opens a locked one. |
| POST   | `/api/db/test`      | `{type, …driver config}`               | Test a connection (test only — no save, no activation). `{ok, message}`. |
| POST   | `/api/db/connect`   | `{type, name, session?, new?, …driver config}` | Create: open + save + activate for this session; lists databases (new-connection form). `session:true` keeps it session-only. `new:true` refuses a name already saved, blank names included, with `{ok:false, exists: name, message}`: the form [asks](../user_guide/connect.md#add-a-connection) and sends it again without. `{ok, name, type, databases, database, root?, picks_database}` \| `{ok:false, message}`. |
| GET    | `/api/db/connections` | —                                    | This session's connections, then the saved ones most recent first: `{connections:[{name, type, database, last_active_at, scope, created_by, locked}]}` — metadata only, never the config. |
| GET    | `/api/db/connections/<name>` | —                             | A saved connection's config for the edit form, password blanked: `{ok, name, type, config}`. Unknown → `404`; locked without this tab's token → `403`. Re-saving via `POST /api/db/connect` with a blank password keeps the saved one. |
| POST   | `/api/db/connections/save` | `{name}`                          | Save this session's session connection, or the agent's, under its name ([connect.md](../user_guide/connect.md#session-connections)). `{ok}`; neither's → `404`. |
| DELETE | `/api/db/connections` | `{name, passphrase?}`                | Delete a connection (this session's own, else a saved one) and disconnect every session on it. `{ok}`; a locked one takes its passphrase (`403` without). |
| POST   | `/api/db/open`      | `{name, database?}`                    | Open a connection by name for this session, its own session connections first (a card on the Connect page), on `database` when given (a [page link](../user_guide/session.md#links-carry-the-connection)'s `db`; one it does not list fails the open). `{ok, …}` plus the `/api/session` state \| `{ok:false, message}`; a [locked](../user_guide/connect.md#locked-connections) one lands with `unlocked:false` until this tab unlocks it. |
| POST   | `/api/db/lock`      | `{name, passphrase}`                   | Lock a saved connection; `{ok, token}`. `DELETE` with the same body removes the lock; `POST /api/db/unlock` exchanges the passphrase for this session's token. Wrong passphrase → `403`; an empty passphrase, an unknown or already locked connection, or unlocking one that is not locked → `400`. See [connect.md](../user_guide/connect.md#locked-connections). |
| GET    | `/api/db/databases` | —                                      | Re-list this session's connection's databases. `{ok, name, databases, databases_truncated?}` (`databases_truncated` when a DuckDB folder list was cut at the Explorer's Max entries) \| `{ok:false, message}`. No session → `409`. |
| POST   | `/api/db/database`  | `{database}`                           | Select this session's active connection's database; a name not in the cached list is re-listed once. `{ok}`. |
| POST   | `/api/db/query`     | `{query, limit?, offset?, format?, order_by?, params?, values?, connection?, database?, when?}` | Run SQL against this session's selected database, paginated by `limit`/`offset` (defaults 100/0). `order_by` is `[{name, dir}]` (`dir` ASC/DESC, names quoted with the driver's identifier quote; one holding that quote character, or a backslash where the dialect escapes with it, fails the query with `{ok:false, message}`) sorting the pagination wrapper. `{ok, meta:[{name, type}], data:[[…]]}` — ClickHouse's `JSONCompact` shape, 64-bit integers and decimals quoted, collections as JSON arrays/objects — \| `{ok:false, message}`. `format:"csv"` returns `{ok, output}` (CSV text) instead. With `params` (a dashboard's declaration) and `values`, `query` is a template: its `{name}` placeholders are substituted server-side from `values` as given; a bad value or one still unchosen → `400` (see [dashboard.md](../user_guide/dashboard_authoring.md#dashboard-parameters)). With `connection` (a [federated](./dashboards.md#which-connection-which-database) widget's query) it runs on that connection and `database`, not the session's, and a failed lookup is a `400` `{ok:false, reason:"query", message}`; so is a [`when`](./dashboards.md#running-the-queries-apirunqueries) that `values` do not meet. Empty query → `400`; no session → `409`. |
| POST   | `/api/db/execute`   | `{script}`                               | Run a `;`-separated script as written on this session's selected database — writes and DDL included, no pagination — statement by statement on one connection, stopping at the first failure (the Scripts page). `{ok, database, results:[{statement, ok, meta, data, truncated, status, message, elapsed_ms}]}`, one entry per statement run; `meta`/`data` for a row-returning statement (`data` capped at 100 rows), else `status` is the driver's word (`OK`, `INSERT 0 3`). See [scripts.md](../user_guide/scripts.md). Empty `script` → `400`; no session / no database → `409`. |
| POST   | `/api/db/describe`  | `{query, params?, values?, connection?, database?, when?}` | Describe the query's output columns via ClickHouse `DESCRIBE` (no data scanned). `{ok, fields:[{name, type}]}` \| `{ok:false, message}`. `params`, `values`, `connection`, `database` and `when` as for `/api/db/query`. Empty query → `400`; without `connection`, no session / no database → `409`. |
| GET    | `/api/db/tables`    | `?union=1` (optional)                  | Tables of this session's selected database (the Explorer sidebar). `{ok, tables:[{name, rows, bytes, query, key?}]}` — rows/bytes are engine estimates (null when untracked); `key` is a Postgres, MySQL or SQLite table's primary key columns ([Rows as a graph](#rows-as-a-graph)); `query` is the browse SELECT quoted with the driver's identifier quote, or the driver's own `read_*` call for a DuckDB folder, where `union=1` adds `union_by_name` to glob entries and `truncated: true` marks a file list cut at the Explorer's Max entries — \| `{ok:false, message}`. No session / no database → `409`. |
| POST   | `/api/db/around`    | `{id, limit?}`                         | A row and the rows one foreign key away, on this session's Postgres, MySQL or SQLite database ([Rows as a graph](#rows-as-a-graph)). `limit` is clamped to 1..300 (default 300). `{ok, meta, data}` \| `{ok:false, message}`; no `id` → `400`. |
| POST   | `/api/db/linked`    | `{ids}`                                | Which of a page's rows, given as node ids of one table, have a row one foreign key away ([Rows as a graph](#rows-as-a-graph)). At most 1000 ids are read. `{ok, ids}` \| `{ok:false, message}`; no `ids` → `400`. |
| POST   | `/api/sessions/attach`      | `{tab, session_id?, keep?}`            | Resolve and claim this tab's session: its own id if free, else the most recently active named session if no tab holds it, else a new one. Also sweeps unnamed sessions unheld and idle for 90s. Doubles as the 90s-TTL claim heartbeat, sent with `keep`: then a session another live tab holds → `409` instead of a different one. `{ok, created, session}`. Missing `tab` → `400`. |
| POST   | `/api/sessions/select`      | `{tab, id?, force?}`                   | Switch this tab to session `id`, or to a brand-new session when `id` is omitted; sweeps as `attach` does. `{ok, session}`; a session another live tab holds → `409`, unless `force` takes it over. |
| GET    | `/api/sessions`             | —                                      | Every session, most recently active first: `{sessions:[{id, label, pinned, connection, database, held, deletable}]}`. |
| PATCH  | `/api/sessions/{id}`        | `{url?, ui?, label?, workspace?, table?}` | Update a session. `ui` merges per view namespace; the rest replace. An empty `label` unpins; a `Session <n>` one is refused with `400`. `table` is the Explorer's selection, kept as the open connection's last visited table (empty = none). `{ok, session}`; unknown id → `404`. |
| DELETE | `/api/sessions/{id}`        | —                                      | Delete a session. `{ok}`; held by a live tab → `409`, unknown → `404`. |
| POST   | `/api/sessions/release`     | `{tab}`                                | Free whatever this tab holds — the `pagehide` beacon. `{ok}`. |
| GET    | `/api/remote/events`        | `?session=<id>`                        | SSE stream a browser opens when "remote control" is armed; the channel is keyed by that session id (`EventSource` cannot send the header). Emits a `ready` event (`{id}`) then `script`, `dashboard` and `explorer` events with pushed payloads (each emitted under the SSE event named by the payload's `type`). |
| POST   | `/api/remote/lock`          | `{session_id, action:"acquire"\|"release"}` | The browser's [edit lock](../user_guide/query.md#co-edit--edit-lock) on a live session: acquired on editor focus with a ~10s heartbeat, released on blur. `{ok, message}`; bad action → `400`. |
| POST   | `/api/runqueries`           | `{queries:{name:SQL or {connection, query, database?}}, params?, values?}` | Run a dashboard's named queries on this session's connection and selected database. Fail-fast: `{ok, results:{name:{col:[…]}}, meta:{name:[{name, type}]}}` (column-oriented, values typed as the driver returns them) on full success; on any failure an HTTP error with `{ok:false, message, reason}` — `409` not connected / no database selected (not when nothing needs the database: no queries and no `options_query`), `400` bad body / a failing query (message prefixed with the panel name). With `params` (the dashboard's declaration) the queries are templates: the server resolves each selector's options and value from `values`, substitutes, skips a query still waiting on a choice, runs one naming an `each` param once per option, and adds `params:[{name, kind, options, value}]` to the reply (also to a failing query's); `queries` may then be empty, and a bad value is a `400` (values are matched as the page's text: [why](./mcp.md#why-a-param-value-is-matched-as-the-pages-text)). Each malformed declaration is left out and named in `warning`. A federated body runs each query on its own connection, without the session gate, and its reply, failed or not, adds `connections:[{name, database, status, queries, message?}]` and [`query_status`](./dashboards.md#running-the-queries-apirunqueries); a mixed one → `400`. A value carried for a [workspace parameter](./dashboards.md#workspace-parameters) is stored. See [dashboards.md](./dashboards.md#running-the-queries-apirunqueries) and [dashboard.md](../user_guide/dashboard_authoring.md#dashboard-parameters). |
| POST   | `/api/dashboards`           | `{name, html, queries, params?, session_id?, workspace?}` | Upsert a dashboard by name within a workspace; with `session_id`, also pushes it to that live session. In a workspace with a git remote, also one commit (see [gitsync.md](../user_guide/gitsync.md#committing)); a failed push → `502`, nothing saved. `{ok, persisted, pushed, committed, message}`. Missing `name`/`html` or malformed `params` → `400`. A new name [its folder can't hold](../user_guide/gitsync.md#repository-layout): too long → `400`, a case twin → `409`. |
| GET    | `/api/dashboards`           | `?workspace=`                          | List a workspace's dashboards (no payload): `{dashboards:[{name, updated_at, commit_sha}]}`, ordered by name. |
| GET    | `/api/dashboards/{name}`    | `?workspace=`                          | A saved dashboard `{name, html, queries, params, commit_sha}` (`queries` parsed to a dict; `commit_sha` is the git commit holding this content, `null` when unsynced or edited since), or `404 {error:"not found"}`. |
| POST   | `/api/dashboards/{name}/rename` | `{new_name, workspace?}`           | Rename a dashboard, committing when synced. `{ok, committed, sha, imported, conflicts}`; blank or too long `new_name` → `400`, unknown → `404`, taken or a case twin → `409`. |
| DELETE | `/api/dashboards/{name}`    | `?workspace=`                          | Delete a dashboard, committing when synced. `{ok, committed, sha, imported, conflicts}`; unknown → `404`. |

### Dashboards

- `/api/dashboards` saves, lists, reads, renames and deletes a workspace's dashboards by
  name, the list ordered by name and without their payload.
  <!-- req: dashboard, save, api, routes -->
- A missing `name` or `html` is a `400`, an unknown dashboard a `404`, a taken name a
  `409`. <!-- req: dashboard, save, api, refused -->
- Federated entries, `when` included, are stored and read back as sent.
  <!-- req: dashboard, save, api, entries -->
- A malformed federated entry is left out of the saved dashboard.
  <!-- req: dashboard, save, api, malformed -->
- Saving a mixed dashboard, or a `when` naming an undeclared param, is a `400`.
  <!-- req: dashboard, save, api, mixed -->
- With `session_id` a save also pushes the dashboard to that live session.
  <!-- req: dashboard, save, api, push -->
- Two workspaces can each hold a dashboard of the same name.
  <!-- req: dashboard, save, api, workspace -->
- A new name or a rename too long for its folder is a `400`, one differing from
  another's only by case a `409`. <!-- req: dashboard, save, name, folder -->
- `list_dashboards` lists the dashboards of the session's workspace.
  <!-- req: dashboard, agent, list -->

### Connecting

`test`/`connect` resolve the driver from `type` and validate per driver
(ClickHouse/Postgres/MySQL/Neo4j require `host` + `port` `1..65535`, `database` optional;
GraphQL a `url`, `http` or `https`; DuckDB takes an optional `path`, SQLite a required file path); validation errors
return `400`. ClickHouse queries run over the HTTP interface with HTTP Basic auth,
within the session's [query timeout](../user_guide/queryview.md#query-timeout).

### Cursor paging

`/api/db/query` also takes `cursor`, for a
[cursor-paged](./graphql.md#cursor) query.

- `/api/db/query` returns the page after the `cursor` it is sent, the first page without
  one; `format:"csv"` and `connection` take it the same way.
  <!-- req: query, cursor, sent -->
- The answer to a cursor-paged query adds `cursor_paged: true` and `next_cursor`, the
  value to send for the next page, `null` on the last. <!-- req: query, cursor, next -->
- Any other query's answer carries neither field.
  <!-- req: query, cursor, other queries -->

### Sorting and limits

- A sort column is quoted with the driver's identifier quote and its direction is `ASC`
  unless it says `DESC`, so `order_by` cannot inject SQL.
  <!-- req: query, order, quoted -->
- A sort column whose name holds the driver's quote character, or a backslash where the
  dialect escapes with it, fails the query rather than leaving it unsorted.
  <!-- req: query, order, refused -->
- A request runs within the session's [query
  timeout](../user_guide/queryview.md#query-timeout), the connect probe included.
  <!-- req: query, timeout, applies, session -->
- A stored timeout outside 1–600 counts as 30.
  <!-- req: query, timeout, applies, out of range -->
- ClickHouse, Postgres, SQLite and Neo4j end a request at that limit.
  <!-- req: query, timeout, applies, drivers -->

### Running a script

- `/api/db/execute` answers one entry per statement run, with its text, status or rows,
  and time. <!-- req: scripts, run, all, route -->
- A blank script is a `400`; no session or no selected database is a `409`.
  <!-- req: scripts, run, all, refused -->

**MCP:** an MCP server is mounted at `/mcp/` (Streamable HTTP) exposing
`push_script` (push a script to a session's Scripts editor), `push_dashboard`
(push a dashboard draft to a session), `run_dashboard` (run a draft's queries for the agent), `session_info`,
`run_query`, `run_script`, `list_dashboards`
and `git_history` / `git_restore`. They delegate to the in-process
hubs the matching REST endpoints call. See [mcp.md](../user_guide/mcp.md) and
[dashboard_authoring.md](../user_guide/dashboard_authoring.md).

- A slashless `/mcp` redirects to `/mcp/` for every MCP method (`POST`, `GET`,
  `DELETE`), and `/mcp/` itself is not redirected. <!-- req: mcp, connect, redirect -->

## Rows as a graph

What the Explorer draws is in
[explorer.md](../user_guide/explorer.md#rows-as-a-graph).

`POST /api/db/around` answers with columns `n`, `r`, `m`: the shape a Neo4j result
has ([neo4j.md](./neo4j.md)).

- `n` is the row `id` names, and each result row adds one relationship `r` and the row
  `m` at its other end, typed `Node`, `Relationship`, `Node`.
  <!-- req: explorer, row graph, around, shape -->
- A row with no relationship is a single `[n, null, null]`.
  <!-- req: explorer, row graph, around, alone -->
- A node is `{id, labels: [table], properties}`, its properties the row's columns in the
  table's order. <!-- req: explorer, row graph, around, node -->
- A node's `id` is a compact JSON array of the table name and the key values as text, in
  key order: `["orders","42"]`. <!-- req: explorer, row graph, around, node id -->
- A relationship is `{id, type, start, end, properties: {}}`: `type` is the foreign
  key's constraint name, `start` the referencing row, `end` the referenced one.
  <!-- req: explorer, row graph, around, relationship -->
- A foreign key to its own table draws both the row referenced and the rows referencing.
  <!-- req: explorer, row graph, around, self -->
- Every column of a composite key takes part, in the picked row and in its links.
  <!-- req: explorer, row graph, around, composite -->
- Property values are written as `/api/db/query` writes a row's.
  <!-- req: explorer, row graph, around, values -->
- The statements run read-only with identifiers quoted, and no key value is written into
  them as sent. <!-- req: explorer, row graph, around, quoted -->
- `limit` is clamped to 1..300, 300 by default.
  <!-- req: explorer, row graph, around, limit -->
- `{ok:false}` says `invalid node id` (not a JSON array of two or more strings), `no
  such table or key`, `row not found`, or `this connection has no row graph` on any
  other driver; no `id` is a `400`. <!-- req: explorer, row graph, around, refused -->

Only a table with a usable key is a node: a primary key whose columns are all of
the driver's key types.

- `/api/db/tables` gives a table with a usable key its `key` when a foreign key links it
  to another. <!-- req: explorer, row graph, key, listed -->
- A foreign key to or from a table without a usable key is left out.
  <!-- req: explorer, row graph, key, unusable -->
- A partitioned table's foreign key is read once, on the table itself.
  <!-- req: explorer, row graph, key, partitioned -->
- A SQLite file with a virtual table whose module is missing still lists its tables and
  their keys. <!-- req: explorer, row graph, key, virtual -->

Per driver:

- Postgres reads `pg_constraint`; key types `int2`, `int4`, `int8`, `text`,
  `varchar`, `uuid`. A partition's own page draws its rows without relationships.
- MySQL reads `information_schema`; key types the integer ones, signed or
  unsigned, `char` and `varchar`.
- SQLite reads `pragma_table_info` and `pragma_foreign_key_list`, skipping
  virtual tables; key columns of INTEGER or TEXT affinity. A foreign key
  naming no parent column references the parent's primary key.
- Postgres fetches the picked row, then every row one foreign key away in a single
  statement, each as its `row_to_json`: there a number other than an integer
  comes as text and `bytea` as its `\x` hex.
- Postgres and SQLite bind key values. MySQL writes them as hex literals
  (`_utf8mb4 X'31'`): no server setting such as `NO_BACKSLASH_ESCAPES` reads them
  differently, and they take the key column's own collation.

`POST /api/db/linked` takes the node ids of one table's rows:

- The reply holds the ids that `around` would give a relationship, asked in one
  statement however many foreign keys there are.
  <!-- req: explorer, row graph, linked, page -->
- Every column of a composite key is matched.
  <!-- req: explorer, row graph, linked, composite -->
- At most 1000 ids are read. <!-- req: explorer, row graph, linked, cap -->
- No ids, or a table no foreign key links, asks the database nothing.
  <!-- req: explorer, row graph, linked, none -->
- Ids of two tables are an `invalid node id`; the other messages are `around`'s, and no
  `ids` is a `400`. <!-- req: explorer, row graph, linked, refused -->

The page is bound once, with a `UNION` branch per foreign key end.

- The keys are read from the catalog once per database and kept in the server's memory;
  `around` and `linked` use what was kept until the table list (`/api/db/tables`) is
  loaded again. <!-- req: explorer, row graph, catalog -->

A database is its host, port, user and name, or a SQLite file's path.

**Why the keys are cached:** they change only when the schema does, yet every
row click and every page would otherwise read them again, two catalog queries
each time. Reloading the table list, by reopening the Explorer or pressing its
refresh, is when a changed schema is expected to show. Until then a dropped or
altered table can fail the next click with the database's own error.

**Memory:** one entry per database (or SQLite file) opened since the server
started. An entry holds only names: each key's table,
columns and types, and each foreign key's constraint, tables and columns, about
100 to 200 bytes apiece. A database with a thousand tables and as many foreign
keys stays under half a megabyte.

**Why text keys of a few types:** the browser builds the same id from the page
it already shows, so the id must not depend on how the database prints a type.

## Persistence

Connections are stored in SQLite via SQLModel. See
[storage.md](./storage.md#persistence-sqlite) for the schema, and [session.md](../user_guide/session.md) for the session model.

## Workspaces

Dashboards belong to a workspace; each workspace syncs
to its own git remote. See [workspace.md](../user_guide/workspace.md).
Scoped endpoints (dashboards, export/import, `/api/git/*`) accept an optional
`workspace` name, defaulting to the fallback workspace.

- `/api/workspaces` lists, creates, renames, reconfigures and deletes workspaces.
  <!-- req: workspace, manage, routes -->
- An unknown workspace is a `404`. <!-- req: workspace, manage, unknown -->
- A taken workspace name is a `409`; an empty one, or one with a `/`, a `400`.
  <!-- req: workspace, manage, taken, conflict -->
- A workspace's remote is encrypted at rest and listed without its credential.
  <!-- req: workspace, manage, token, stripped -->
- An absent `remote` leaves the workspace's remote unchanged, and a null one clears it.
  <!-- req: workspace, manage, remote kept -->
- A workspace's settings are saved even when the remote can't be reached, with the
  reason in `sync_error`. <!-- req: workspace, manage, unreachable -->
- A workspace's rename carries the sessions on it along.
  <!-- req: workspace, manage, rename, sessions -->
- The fallback workspace is found by age, so renaming `default` keeps it.
  <!-- req: workspace, default, fallback, renamed -->
- Deleting a workspace moves its sessions to the fallback workspace, which the reply
  names. <!-- req: workspace, delete, empty, sessions -->
- A workspace that still owns an entity is a `409`, also when the entity is saved during
  the delete. <!-- req: workspace, delete, not empty, refused -->
- Deleting the only workspace is a `409`. <!-- req: workspace, delete, last, refused -->
- `PUT /api/workspaces/{name}/values/{param}` stores the value runs then read, a
  read-only one's included. <!-- req: dashboard, workspace value, push, api -->
- A `param` not of letters, digits and `_`, or a `value` that is no string, cannot be
  stored as text or is over 10,000 characters, is a `400`.
  <!-- req: dashboard, workspace value, push, refused -->

| Method | Path                      | Body                          | Description |
| ------ | ------------------------- | ----------------------------- | ----------- |
| GET    | `/api/workspaces`         | —                             | List workspaces: `{workspaces:[{name, branch, configured, remote}]}`; `remote` has any embedded credential stripped. |
| POST   | `/api/workspaces`         | `{name, remote?, branch?}` | Create a workspace. `{ok}`, plus the merge-in result (`sync` or `sync_error`) when a remote is given; empty/`/`-containing name → `400`, duplicate → `409`. |
| PATCH  | `/api/workspaces/{name}`  | `{name?, remote?, branch?}` | Rename/reconfigure. A null `remote` clears it; an absent key leaves it unchanged. Entering a remote merges the repo in: `{ok, sync: {imported, conflicts}}`, or `{ok, sync_error}` if the repo is unreachable (the settings are saved either way). |
| PUT    | `/api/workspaces/{name}/values/{param}` | `{value}` | Set a [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters), `param` without its `workspace.` prefix. `{ok}`; a `param` not of letters, digits and `_`, or a `value` that is not a string or is over 10 000 characters → `400`; unknown workspace → `404`. |
| DELETE | `/api/workspaces/{name}`  | —                             | Delete an empty workspace; its sessions move to the fallback workspace. `{ok, workspace}` (where they moved); unknown → `404`, still owns entities or is the last one → `409`. |

## Hooks

A [hook](./hooks.md) belongs to a workspace and is scoped like a
dashboard: `workspace` in the query string for GET and DELETE, in the body
otherwise. In a workspace with a git remote, each save, rename and delete is
one commit, as for a dashboard; a failed push → `502`, nothing changed.

- `/api/hooks` saves, lists, renames and deletes a workspace's hooks by name.
  <!-- req: hooks, api, save -->
- A hook saved without `env` has none. <!-- req: hooks, api, no env -->
- A field breaking its rule is refused with the reason, `400`.
  <!-- req: hooks, api, refused -->
- Renaming to a taken name is a `409`, an unknown hook a `404`.
  <!-- req: hooks, api, rename, refused -->
- `last_run` is how the hook's last scheduled run ended, `{at, value}` or `{at, error}`
  (`at` in unix ms), absent before its first run. <!-- req: hooks, api, last run -->
- `/api/hooks/run` runs a script once and stores nothing. <!-- req: hooks, api, run -->
- A failed run is `{ok:false, message}`. <!-- req: hooks, api, run failed -->
- A malformed run body is a `400`. <!-- req: hooks, api, run malformed -->

| Method | Path                        | Body / params                        | Description |
| ------ | --------------------------- | ------------------------------------ | ----------- |
| GET    | `/api/hooks`                | `?workspace=`                        | `{hooks:[{name, every, updated_at, last_run?}]}`, ordered by name. |
| GET    | `/api/hooks/{name}`         | `?workspace=`                        | `{name, script, every, env, updated_at, last_run?}`, or `404 {error:"not found"}`. |
| POST   | `/api/hooks`                | `{name, script, every, env?, workspace?}` | Save a hook. `{ok, committed, sha, imported, conflicts}`; a field breaking its [rule](./hooks.md) → `400` with the reason. |
| POST   | `/api/hooks/{name}/rename`  | `{new_name, workspace?}`             | `{ok, committed, …}`; a bad `new_name` → `400`, unknown → `404`, taken → `409`. |
| DELETE | `/api/hooks/{name}`         | `?workspace=`                        | `{ok, committed, …}`; unknown → `404`. |
| POST   | `/api/hooks/run`            | `{script, env?}`                     | Run a script once and store nothing: `{ok, value}`, or `{ok:false, message}` when the run fails. A `script` that is not a non-empty string, or an `env` that is not a list of strings → `400`. |

## Saved scripts

A [saved script](../user_guide/scripts.md#save-a-script) is scoped like a
hook, and [kept in git](../user_guide/gitsync.md#repository-layout) like one.

- `/api/scripts` saves, lists, renames and deletes a workspace's scripts by name.
  <!-- req: scripts, save, api -->
- A script breaking its limits is refused with the reason, `400`.
  <!-- req: scripts, save, limits, api -->
- A script name breaking its rule is refused with the reason, `400`.
  <!-- req: scripts, save, name rule, api -->
- Renaming to a taken name is a `409`, an unknown script a `404`.
  <!-- req: scripts, save, rename, refused -->

| Method | Path                          | Body / params                 | Description |
| ------ | ----------------------------- | ----------------------------- | ----------- |
| GET    | `/api/scripts`                | `?workspace=`                 | `{scripts:[{name, updated_at}]}`, ordered by name. |
| GET    | `/api/scripts/{name}`         | `?workspace=`                 | `{name, script, updated_at}`, or `404 {error:"not found"}`. |
| POST   | `/api/scripts`                | `{name, script, workspace?}`     | Save a script. `{ok, committed, sha, imported, conflicts}`; a field breaking its [rule](../user_guide/scripts.md#save-a-script) → `400` with the reason. |
| POST   | `/api/scripts/{name}/rename`  | `{new_name, workspace?}`      | `{ok, committed, …}`; a bad `new_name` → `400`, unknown → `404`, taken → `409`. |
| DELETE | `/api/scripts/{name}`         | `?workspace=`                 | `{ok, committed, …}`; unknown → `404`. |

In a `/api/runqueries` reply, a resolved `workspace.<name>` parameter tells how the
hook `<name>` of the session's workspace fares:

- The parameter carries `hook_error`, the one-line message, while the hook's last
  scheduled run failed. <!-- req: hooks, failure, stale, reply -->
- A stale parameter also carries `hook_value_at`, when the last good run in this server
  process stored the value (unix ms; absent when none has).
  <!-- req: hooks, failure, stale, since -->

## YAML export / import

Dashboards, hooks and scripts can be downloaded as self-describing YAML
documents and imported back — one at a time or a whole workspace at once. See
[export_import.md](../user_guide/export_import.md) for the document shapes.

- An exported dashboard imports unchanged, params and federated entries included, under
  a filename of its name and kind. <!-- req: export, dashboard, round trip -->
- An exported hook imports unchanged. <!-- req: export, hook, round trip -->
- An exported script imports unchanged. <!-- req: export, script, round trip -->
- A workspace document holds its dashboards, hooks and scripts, names no workspace, and
  imports into another. <!-- req: export, workspace, round trip -->
- A bad argument is a `400`, an unknown entity or workspace a `404`.
  <!-- req: export, api, export refused -->
- An empty body, invalid YAML or an unknown `kind` is a `400`.
  <!-- req: export, api, import refused -->
- An import checks every entry, a hook's and a script's rules included, before it writes
  any. <!-- req: export, format, checked -->
- An entry without a required field is refused; a workspace document may be empty.
  <!-- req: export, format, required -->
- `kind: query`, or a non-empty `queries` list in a workspace document, is refused.
  <!-- req: export, format, saved queries, refused -->
- A new name too long for a folder, or a case twin of a saved dashboard or of another
  entry, is refused. <!-- req: export, format, new name, checked -->

| Method | Path          | Body / params                              | Description |
| ------ | ------------- | ------------------------------------------ | ----------- |
| GET    | `/api/export` | `?kind=&name=&workspace=`                  | Download one dashboard (`kind=dashboard`, `name`), one hook (`kind=hook`, `name`), one saved script (`kind=script`, `name`) or the whole workspace (`kind=workspace`) as YAML, with a `Content-Disposition` filename (`{name}.dashboard.yaml` / `{name}.hook.yaml` / `{name}.script.yaml` / `{workspace}.workspace.yaml`). `400` bad args, `404` unknown entity/workspace. |
| POST   | `/api/import` | raw YAML body, `?workspace=`               | Import a document into a workspace, upserting by name; the document's `kind` decides what is written. `{ok, kind, dashboards, hooks, scripts}`, the counts upserted. `400` malformed document (a hook or script breaking its rules included), missing arguments, one carrying saved queries, a dashboard mixing named and unnamed queries, or a new name that is too long; `404` unknown workspace; `409` a new name that is a case twin of a saved dashboard or of an earlier entry. |

## Git sync

Dashboards can be backed up to (and restored from) each
workspace's git repository, per entity. See
[gitsync.md](../user_guide/gitsync.md) for the UI and
[architecture/gitsync.md](./gitsync.md) for what each call does.

| Method | Path              | Body                                            | Description |
| ------ | ----------------- | ------------------------------------------------ | ----------- |
| GET    | `/api/git/status`  | `?workspace=`                                    | Whether the workspace has a git remote configured, and the conflicts the last sync recorded. `{configured, conflicts: [{kind, name}]}`. |
| POST   | `/api/git/sync`    | `{workspace?}`                                   | Merge the repo in (see [gitsync.md](../user_guide/gitsync.md#merge-in)). `{ok, imported, conflicts}`; no remote → `409`. |
| GET    | `/api/git/history` | `?kind=&name=&before=&limit=10&workspace=` | The entity's revisions, newest first. `{ok, revisions: [{sha, date, message}], has_more}`. |
| POST   | `/api/git/restore` | `{kind, name, ref?, workspace?}`                | Overwrite the local DB row with the entity's content at `ref`: a sha from history or a branch name (read as `origin/<name>`), by default the remote branch head. `{ok, restored, sha, imported, conflicts}`. Bringing back a name [its folder can't hold](../user_guide/gitsync.md#repository-layout) → `400` / `409`, as on Save. |

`kind` is `"dashboard"`. MCP tools `git_history` and
`git_restore` mirror the same surface, resolving the workspace from an
optional `session_id` (see [workspace.md](../user_guide/workspace.md)).
