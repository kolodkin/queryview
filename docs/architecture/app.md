# Architecture

The components of QueryView, the contracts between them and how they work
together, on one page. The viewer server has its own:
[viewer_server_api.md](./viewer_server_api.md).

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

### Contracts

Stated on the page that owns them:

- Where all state lives: [storage.md](#storage--migrations).
- Which session a request acts on: [api.md](#api).
- Arming as the gate to the agent channel: [mcp.md](#security).
- What a locked connection refuses: [mcp.md](#security).
- How a dashboard's HTML is isolated: [below](#isolation--security).
- The redirect onto the MCP mount: [api.md](#api).

<!-- arch: driver-contract -->
Every registered driver answers the shared operations (parse, config round trip, tables, fields, rows, text, databases) with the same typed results or an error.

<!-- arch: static-spa -->
The backend serves the built SPA's files, falls back to `index.html` for client-side routes, and answers `404` for a missing file.

### Isolation & security

The HTML renders in
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>`
**without** `allow-same-origin`, giving it an opaque origin: it can run JS and load CDN
assets but cannot read the app's storage or call `/api/*` as the session (it
has neither the session id nor any credential). A link the page opens with
`target="_blank"` lands in a normal tab. The page cannot print or download;
[Snapshot](../user_guide/dashboard.md#snapshot) is the way out; its file runs no script because the
host puts a script-blocking policy ahead of the frame's text. Data reaches the page only through the
injected `window.queries` and the [widget](../user_guide/dashboard.md#widgets) replies; the
`window.queries` JSON has `<` escaped so result data containing `</script>` can't break out
of the prologue.

Persisted dashboards are shared via SQLite and keyed by name within their
[workspace](../user_guide/workspace.md). The agent HTML
is untrusted and confined to the sandbox; it never sees connection secrets or
the session id.

## API

The FastAPI backend exposes a small JSON API under `/api/*`. ClickHouse queries
run over the HTTP interface with HTTP Basic auth, within the session's
[query timeout](../user_guide/queryview.md#query-timeout). All
connection-config bodies validate `host` (non-empty) and `port` (integer
`1..65535`); validation errors return `400`.

**Locked connections:** a request on a session whose active connection is
[locked](../user_guide/connect.md#locked-connections) must also carry the tab's unlock
token as `X-QV-Token`, or every data route answers `403 {ok:false, message:
"connection is locked"}`. `POST /api/db/unlock` issues the token for the
passphrase.

**Sessions:** every `/api/*` request names its session with an `X-QV-Session`
header; there is no session cookie. A session is a persisted row holding one
tab's UI state — route, connection, database, workspace, view settings — so two
tabs can be on two different connections at once.

<!-- arch: session-scoped-api -->
`/session`, `/connect`, `/open` and `/database` act on the header's session.

Saved connections are shared (SQLite). See [session.md](../user_guide/session.md).

| Method | Path                        | Body                                   | Description |
| ------ | --------------------------- | -------------------------------------- | ----------- |
| GET    | `/api/health`               | —                                      | Service health check. |
| GET    | `/api/session`              | —                                      | This session's connection state `{connected, name?, type?, databases?, database?, root?, locked?, unlocked?}` (`root` only for a DuckDB folder), reconnecting the connection the session is on; `unlocked` says whether this request's `X-QV-Token` opens a locked one. |
| POST   | `/api/db/test`      | `{type, …driver config}`               | Test a connection (test only — no save, no activation). `{ok, message}`. |
| POST   | `/api/db/connect`   | `{type, name, session?, …driver config}` | Create: open + save + activate for this session; lists databases (new-connection form). `session:true` keeps it session-only. `{ok, name, type, databases, database, root?}` \| `{ok:false, message}`. |
| GET    | `/api/db/connections` | —                                    | This session's connections, then the saved ones most recent first: `{connections:[{name, type, database, last_active_at, scope, created_by, locked}]}` — metadata only, never the config. |
| GET    | `/api/db/connections/<name>` | —                             | A saved connection's config for the edit form, password blanked: `{ok, name, type, config}`. Unknown → `404`; locked without this tab's token → `403`. Re-saving via `POST /api/db/connect` with a blank password keeps the saved one. |
| DELETE | `/api/db/connections` | `{name, passphrase?}`                | Delete a connection (this session's own, else a saved one) and disconnect every session on it. `{ok}`; a locked one takes its passphrase (`403` without). |
| POST   | `/api/db/open`      | `{name}`                               | Open a connection by name for this session, its own session connections first (a card on the Connect page). `{ok, …}` plus the `/api/session` state \| `{ok:false, message}`; a [locked](../user_guide/connect.md#locked-connections) one lands with `unlocked:false` until this tab unlocks it. |
| POST   | `/api/db/lock`      | `{name, passphrase}`                   | Lock a saved connection; `{ok, token}`. `DELETE` with the same body removes the lock; `POST /api/db/unlock` exchanges the passphrase for this session's token. Wrong passphrase → `403`; an empty passphrase, an unknown or already locked connection, or unlocking one that is not locked → `400`. See [connect.md](../user_guide/connect.md#locked-connections). |
| GET    | `/api/db/databases` | —                                      | Re-list this session's connection's databases. `{ok, name, databases, databases_truncated?}` (`databases_truncated` when a DuckDB folder list was cut at the Explorer's Max entries) \| `{ok:false, message}`. No session → `409`. |
| POST   | `/api/db/database`  | `{database}`                           | Select this session's active connection's database; a name not in the cached list is re-listed once. `{ok}`. |
| POST   | `/api/db/query`     | `{query, limit?, offset?, format?, order_by?, params?, values?, connection?, database?}` | Run SQL against this session's selected database, paginated by `limit`/`offset` (defaults 100/0). `order_by` is `[{name, dir}]` (`dir` ASC/DESC, names quoted with the driver's identifier quote; one holding that quote character, or a backslash where the dialect escapes with it, fails the query with `{ok:false, message}`) sorting the pagination wrapper. `{ok, meta:[{name, type}], data:[[…]]}` — ClickHouse's `JSONCompact` shape, 64-bit integers and decimals quoted, collections as JSON arrays/objects — \| `{ok:false, message}`. `format:"csv"` returns `{ok, output}` (CSV text) instead. With `params` (a dashboard's declaration) and `values`, `query` is a template: its `{name}` placeholders are substituted server-side from `values` as given; a bad value or one still unchosen → `400` (see [dashboard.md](../user_guide/dashboard.md#dashboard-parameters)). With `connection` (a [federated](#which-connection-which-database) widget's query) it runs on that connection and `database`, not the session's, and a failed lookup is a `400` `{ok:false, reason:"query", message}`. Empty query → `400`; no session → `409`. |
| POST   | `/api/db/execute`   | `{sql}`                                | Run a `;`-separated script as written on this session's selected database — writes and DDL included, no pagination — statement by statement on one connection, stopping at the first failure (the Scripts page). `{ok, database, results:[{sql, ok, meta, data, truncated, status, message, elapsed_ms}]}`, one entry per statement run; `meta`/`data` for a row-returning statement (`data` capped at 100 rows), else `status` is the driver's word (`OK`, `INSERT 0 3`). See [scripts.md](../user_guide/scripts.md). Empty `sql` → `400`; no session / no database → `409`. |
| POST   | `/api/db/describe`  | `{query, params?, values?, connection?, database?}` | Describe the query's output columns via ClickHouse `DESCRIBE` (no data scanned). `{ok, fields:[{name, type}]}` \| `{ok:false, message}`. `params`, `values`, `connection` and `database` as for `/api/db/query`. Empty query → `400`; without `connection`, no session / no database → `409`. |
| GET    | `/api/db/tables`    | `?union=1` (optional)                  | Tables of this session's selected database (the Explorer sidebar). `{ok, tables:[{name, rows, bytes, query}]}` — rows/bytes are engine estimates (null when untracked); `query` is the browse SELECT quoted with the driver's identifier quote, or the driver's own `read_*` call for a DuckDB folder, where `union=1` adds `union_by_name` to glob entries and `truncated: true` marks a file list cut at the Explorer's Max entries — \| `{ok:false, message}`. No session / no database → `409`. |
| POST   | `/api/sessions/attach`      | `{tab, session_id?, keep?}`            | Resolve and claim this tab's session: its own id if free, else the most recent unheld named session, else a new one. Also sweeps unnamed sessions unheld and idle for 90s. Doubles as the 90s-TTL claim heartbeat, sent with `keep`: then a session another live tab holds → `409` instead of a different one. `{ok, created, session}`. Missing `tab` → `400`. |
| POST   | `/api/sessions/select`      | `{tab, id?, force?}`                   | Switch this tab to session `id`, or to a brand-new session when `id` is omitted; sweeps as `attach` does. `{ok, session}`; a session another live tab holds → `409`, unless `force` takes it over. |
| GET    | `/api/sessions`             | —                                      | Every session, most recently active first: `{sessions:[{id, label, pinned, connection, database, held, last_active_at}]}`. |
| PATCH  | `/api/sessions/{id}`        | `{url?, ui?, label?, workspace?, table?}` | Update a session. `ui` merges per view namespace; the rest replace. An empty `label` unpins; a `Session <n>` one is refused with `400`. `table` is the Explorer's selection, kept as the open connection's last visited table (empty = none). `{ok}`; unknown id → `404`. |
| DELETE | `/api/sessions/{id}`        | —                                      | Delete a session. `{ok}`; held by a live tab → `409`, unknown → `404`. |
| POST   | `/api/sessions/release`     | `{tab}`                                | Free whatever this tab holds — the `pagehide` beacon. `{ok}`. |
| GET    | `/api/remote/events`        | `?session=<id>`                        | SSE stream a browser opens when "remote control" is armed; the channel is keyed by that session id (`EventSource` cannot send the header). Emits a `ready` event (`{id}`) then `script`, `dashboard` and `explorer` events with pushed payloads (each emitted under the SSE event named by the payload's `type`). |
| POST   | `/api/remote/lock`          | `{session_id, action:"acquire"\|"release"}` | The browser's [edit lock](../user_guide/query.md#co-edit--edit-lock) on a live session: acquired on editor focus with a ~10s heartbeat, released on blur. `{ok, message}`; bad action → `400`. |
| POST   | `/api/runqueries`           | `{queries:{name:SQL or {connection, sql, database?}}, params?, values?}` | Run a dashboard's named queries on this session's connection and selected database. Fail-fast: `{ok, results:{name:{col:[…]}}, meta:{name:[{name, type}]}}` (column-oriented, values typed as the driver returns them) on full success; on any failure an HTTP error with `{ok:false, message, reason}` — `409` not connected / no database selected (not when nothing needs the database: no queries and no `options_sql`), `400` bad body / a failing query (message prefixed with the panel name). With `params` (the dashboard's declaration) the queries are templates: the server resolves each selector's options and value from `values`, substitutes, skips a query still waiting on a choice, runs one naming an `each` param once per option, and adds `params:[{name, kind, options, value}]` to the reply (also to a failing query's); `queries` may then be empty, and a bad value is a `400` (values are matched as the page's text: [why](#why-a-param-value-is-matched-as-the-pages-text)). Each malformed declaration is left out and named in `warning`. A federated body runs each query on its own connection, without the session gate, and its reply, failed or not, adds `connections:[{name, database, status, queries, message?}]`; a mixed one → `400`. A value carried for a [workspace parameter](#workspace-parameters) is stored. See [dashboards.md](#running-the-queries-apirunqueries) and [dashboard.md](../user_guide/dashboard.md#dashboard-parameters). |
| POST   | `/api/dashboards`           | `{name, html, queries, params?, session_id?, workspace?}` | Upsert a dashboard by name within a workspace; with `session_id`, also pushes it to that live session. In a workspace with a git remote, also one commit (see [Git sync](../user_guide/workspace.md#committing)); a failed push → `502`, nothing saved. `{ok, persisted, pushed, committed, message}`. Missing `name`/`html` or malformed `params` → `400`. A new name [its folder can't hold](../user_guide/workspace.md#repository-layout): too long → `400`, a case twin → `409`. |
| GET    | `/api/dashboards`           | `?workspace=`                          | List a workspace's dashboards (no payload): `{dashboards:[{name, updated_at, commit_sha}]}`, ordered by name. |
| GET    | `/api/dashboards/{name}`    | `?workspace=`                          | A saved dashboard `{name, html, queries, params, commit_sha}` (`queries` parsed to a dict; `commit_sha` is the git commit holding this content, `null` when unsynced or edited since), or `404 {error:"not found"}`. |
| POST   | `/api/dashboards/{name}/rename` | `{new_name, workspace?}`           | Rename a dashboard, committing when synced. `{ok, committed, sha, imported, conflicts}`; blank or too long `new_name` → `400`, unknown → `404`, taken or a case twin → `409`. |
| DELETE | `/api/dashboards/{name}`    | `?workspace=`                          | Delete a dashboard, committing when synced. `{ok, committed, sha, imported, conflicts}`; unknown → `404`. |

**Connecting:** `test`/`connect` resolve the driver from `type` and validate per driver
(ClickHouse/Postgres/MySQL require `host` + `port` `1..65535`, `database` optional;
DuckDB takes an optional `path`, SQLite a required file path); validation errors
return `400`. ClickHouse queries run over the HTTP interface with HTTP Basic auth,
within the session's [query timeout](../user_guide/queryview.md#query-timeout).

**MCP:** an MCP server is mounted at `/mcp/` (Streamable HTTP) exposing
`push_script` (push a script to a session's Scripts editor), `push_dashboard`
(push a dashboard draft to a session), `run_dashboard` (run a draft's queries for the agent), `session_info`,
`run_sql`, `run_script`, `list_dashboards`
and `git_history` / `git_restore`. They delegate to the in-process
hubs the matching REST endpoints call. See [mcp.md](../user_guide/mcp.md) and
[dashboard.md](../user_guide/dashboard.md).

<!-- arch: mcp-mount -->
A slashless `/mcp` redirects to `/mcp/` for every MCP method (`POST`, `GET`,
`DELETE`), and `/mcp/` itself is not redirected.

### Persistence

Connections are stored in SQLite via SQLModel. See
[storage.md](#persistence-sqlite) for the schema, and [session.md](../user_guide/session.md) for the session model.

### Workspaces

<!-- arch: workspaces -->
Dashboards belong to a workspace; each workspace syncs
to its own git remote. The remote URL may embed a token — it is encrypted at
rest and never returned by the API. See [workspace.md](../user_guide/workspace.md).
Scoped endpoints (dashboards, export/import, `/api/git/*`) accept an optional
`workspace` name, defaulting to the fallback workspace.

| Method | Path                      | Body                          | Description |
| ------ | ------------------------- | ----------------------------- | ----------- |
| GET    | `/api/workspaces`         | —                             | List workspaces: `{workspaces:[{name, branch, configured, remote}]}`; `remote` has any embedded credential stripped. |
| POST   | `/api/workspaces`         | `{name, remote?, branch?}` | Create a workspace. `{ok}`, plus the merge-in result (`sync` or `sync_error`) when a remote is given; empty/`/`-containing name → `400`, duplicate → `409`. |
| PATCH  | `/api/workspaces/{name}`  | `{name?, remote?, branch?}` | Rename/reconfigure. A null `remote` clears it; an absent key leaves it unchanged. Entering a remote merges the repo in: `{ok, sync: {imported, conflicts}}`, or `{ok, sync_error}` if the repo is unreachable (the settings are saved either way). |
| PUT    | `/api/workspaces/{name}/values/{param}` | `{value}` | Set a [workspace parameter](../user_guide/dashboard.md#workspace-parameters), `param` without its `workspace.` prefix. `{ok}`; a `param` not of letters, digits and `_`, or a `value` that is not a string or is over 10 000 characters → `400`; unknown workspace → `404`. |
| DELETE | `/api/workspaces/{name}`  | —                             | Delete an empty workspace; its sessions move to the fallback workspace. `{ok, workspace}` (where they moved); unknown → `404`, still owns entities or is the last one → `409`. |

### YAML export / import

<!-- arch: export-import -->
Dashboards can be downloaded as self-describing YAML
documents and imported back — one at a time or a whole workspace at once. See
[YAML export & import](../user_guide/workspace.md#yaml-export--import) for the document shapes.

| Method | Path          | Body / params                              | Description |
| ------ | ------------- | ------------------------------------------ | ----------- |
| GET    | `/api/export` | `?kind=&name=&workspace=`                  | Download one dashboard (`kind=dashboard`, `name`) or the whole workspace (`kind=workspace`) as YAML, with a `Content-Disposition` filename (`{name}.dashboard.yaml` / `{workspace}.workspace.yaml`). `400` bad args, `404` unknown entity/workspace. |
| POST   | `/api/import` | raw YAML body, `?workspace=`               | Import a document into a workspace, upserting by name; the document's `kind` decides what is written. `{ok, kind, dashboards}`, `dashboards` being the count upserted. `400` malformed document, missing arguments, one carrying saved queries, a dashboard mixing named and unnamed queries, or a new name that is too long; `404` unknown workspace; `409` a new name that is a case twin of a saved dashboard or of an earlier entry. |

### Git sync

<!-- arch: git-sync -->
Dashboards can be backed up to (and restored from) each
workspace's git repository, per entity. Connections are never written to the
repo. See [Git sync](../user_guide/workspace.md#git-sync--backup--restore) for configuration, repository layout, and
the UI.

| Method | Path              | Body                                            | Description |
| ------ | ----------------- | ------------------------------------------------ | ----------- |
| GET    | `/api/git/status`  | `?workspace=`                                    | Whether the workspace has a git remote configured, and the conflicts the last sync recorded. `{configured, conflicts: [{kind, name}]}`. |
| POST   | `/api/git/sync`    | `{workspace?}`                                   | Merge the repo in (see [Git sync](../user_guide/workspace.md#merge-in)). `{ok, imported, conflicts}`; no remote → `409`. |
| GET    | `/api/git/history` | `?kind=&name=&before=&limit=10&workspace=` | The entity's revisions, newest first. `{ok, revisions: [{sha, date, message}], has_more}`. |
| POST   | `/api/git/restore` | `{kind, name, ref?, workspace?}`                | Overwrite the local DB row with the entity's content at `ref`: a sha from history or a branch name (read as `origin/<name>`), by default the remote branch head. `{ok, restored, sha, imported, conflicts}`. Bringing back a name [its folder can't hold](../user_guide/workspace.md#repository-layout) → `400` / `409`, as on Save. |

`kind` is `"dashboard"`. MCP tools `git_history` and
`git_restore` mirror the same surface, resolving the workspace from an
optional `session_id` (see [workspace.md](../user_guide/workspace.md)).

## Storage

Where connections live and how they are kept: the SQLite data directory, migrations, the `connections` table and config encryption. Connecting from the app is in [connect.md](../user_guide/connect.md).

### Storage & migrations

<!-- arch: data-dir -->
State lives in one data directory (`DATA_DIR`, defaulting to `~/.queryview`),
whose SQLite file is `db.sqlite`.

<!-- design: alembic-schema -->
The backend is **single-process** — SQLite is single-writer, so one process owns
the file, and no cross-process migration lock is needed. The schema is owned by
**Alembic**: on startup the FastAPI lifespan runs `alembic upgrade head` (via
`connect._ensure_schema()`) before serving any request, so an Alembic-managed DB
is migrated forward in place rather than rebuilt. Migrations ship inside the
package (`backend/queryview/migrations/`). To author a new revision after
changing a model, from `backend/`:

```
DATA_DIR=/tmp/qv-dev uv run alembic revision --autogenerate -m "describe change"
```

Review the generated script (column changes use batch mode for SQLite) and
commit it; the app applies it on next start.

> A DB predating Alembic (created by the old `create_all`, so it has no
> `alembic_version` table) is not upgraded automatically — delete it and let the
> app recreate it on next start.

### Persistence (SQLite)

Connection details are stored via SQLModel in the SQLite database (see
[Storage & migrations](#storage--migrations)). Schema (the `connections` table):

```sql
CREATE TABLE connections (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL UNIQUE,
  type           TEXT NOT NULL,   -- selects the driver (clickhouse | postgres | mysql | duckdb | sqlite)
  config         TEXT NOT NULL,   -- base64(AES-GCM(json.dumps(driver config)))
  database       TEXT,            -- last selected database (nullable)
  last_active_at INTEGER NOT NULL -- unix ms; when it was last opened
);
```

- **Connect** upserts the row by `name` and bumps `last_active_at`.
- **Selecting a database** updates `database` for that row.
- `last_active_at` orders the saved cards, most recent first.

Driver-specific fields (host/port/user/pass for ClickHouse, Postgres and MySQL, a file
path for DuckDB) are not columns — each driver serializes its own config to a
dict that is JSON-encoded and stored encrypted in `config`. Adding a future
driver needs no schema change.

### Config encryption

<!-- arch: config-encrypted -->
The whole `config` blob is **encrypted at rest** with AES-256-GCM; the stored
value is `base64(iv ‖ ciphertext)` (AES-GCM appends its 16-byte tag to the
ciphertext), never plaintext. Storing the entire config (not just a password
field) keeps the storage layer secret-agnostic. The key is resolved once and
memoized on first use:

- `DB_ENCRYPTION_KEY` — base64 of 32 bytes, if set (use this in CI/shared envs);
- otherwise a key is generated and written to `encryption.key` in the data dir
  (gitignored, mode `600`).

If the key changes (or a row predates encryption) the value can't be decrypted;
a session on that connection reads as disconnected and the user reconnects,
which re-encrypts it with the current key.

A [workspace](../user_guide/workspace.md)'s git remote URL, which may embed a
token, is encrypted with the same key, so a changed key also loses saved remote
tokens until each remote is entered again.

### Workspace values

<!-- arch: workspace-values -->
A [workspace parameter](../user_guide/dashboard.md#workspace-parameters)'s
value is one row of `workspace_values`: `workspace_id`, `name` (without the
`workspace.` prefix) and `value`, one row per workspace and name. The rows
follow a renamed workspace, are deleted with it, and are not among the
entities that keep it from being deleted.

## Session storage

How a session is stored and how a tab claims one. What a session is to a user is in [session.md](../user_guide/session.md).

### How it is stored

One row per session in SQLite (`sessions`), alongside connections and workspaces
— see [storage.md](#storage--migrations).

```sql
id              TEXT PRIMARY KEY  -- also the agent channel id
seq             INTEGER           -- stable ordinal behind "Session 3"
label           TEXT              -- NULL = Session <n>; set = pinned by you
connection_name TEXT              -- NULL is the durable "disconnected" state
connection_by   TEXT              -- "agent" | "user": who switched it (agent → toast)
database        TEXT
workspace       TEXT
url             TEXT              -- path + query string
ui              TEXT              -- JSON, namespaced by view
last_visited    TEXT              -- JSON {connection: {database, table}}
claimed_by      TEXT              -- the tab token holding it
claim_seen_at   INTEGER           -- unix ms; stale after 90s
last_active_at  INTEGER           -- unix ms
tab             TEXT              -- set on an agent's tab: what it opened it for
```

`ui` is a blob rather than columns for the same reason a connection's config is:
a view can remember a new setting without a migration.

```json
{"query": {"sql": "…", "limit": 100, "visibleCols": [], "orderBy": []},
 "scripts": {"sql": "…"},
 "explorer": {"sidebarWidth": 256}}
```

Every `/api/*` request names its session with an `X-QV-Session` header. There is
no session cookie — a session is named by its id, not by the browser it is open
in, which is what lets two tabs sit on two different databases. The one
exception is the remote-control SSE stream, which takes `?session=` because
`EventSource` cannot send headers.

<!-- design: row-is-durable -->
Only the live driver state — the decrypted config and the database list — is
held in memory, as a cache. A backend restart costs one reconnect, not the
session.

**Nothing is written while you are still typing.** Leaving the query panel is
what "done editing" means, so that is when its state is written — the same
focus-out signal the [edit lock](../user_guide/mcp.md) uses, so both agree on when you
have finished. Discrete acts (a navigation, a workspace switch, a rename) write
at once.

Everything else rides two backstops: `pagehide` beacons whatever is still
pending, covering a reload, a close or a navigation away, and a 5s idle timer,
so a tab that dies mid-edit loses at most what was typed since its last pause.
The explorer's sidebar width has no focus to leave, so it is written by those
alone.

Writes are fire-and-forget — the page never waits on one, and a lost patch costs
a remembered preference, never your work in the live tab.

<!-- design: release-then-attach -->
**A reload keeps what you typed just before it.** A reload sends the server two
requests for the same session, milliseconds apart: the old page's `pagehide`
beacon with its unsaved edits, then the new page's `attach`, which reads the
session back. If `attach` read the row before the beacon's write was committed,
the page would come back without those last edits. Session writes therefore run
one at a time (the `_writes` lock in `sessions.py`), so `attach` waits for the
beacon:

```mermaid
sequenceDiagram
    participant Old as Old page
    participant New as Reloaded page
    participant Srv as Server
    Old->>Srv: pagehide beacon (unsaved edits)
    New->>Srv: attach
    Note over Srv: _writes: one session write at a time
    Srv->>Srv: beacon: save edits, release, commit
    Srv->>Srv: attach: read row (edits included), claim
    Srv-->>New: session state with your last edits
```

The `/api/sessions/*` shapes are in [api.md](#api). Connection and database
are not among them — `/api/db/connect`, `/open` and `/database` write those
through, so connection changes keep one path.

### Claims and the heartbeat

What a user sees of this is in
[session.md](../user_guide/session.md#refresh-new-tabs-and-the-claim).

Each tab keeps `qv_tab` (a token it mints) and `qv_session` (what it is attached
to) in `sessionStorage`. Both survive a refresh, neither crosses to a new tab —
so **a tab that already has an id is refreshing, a tab without one is new.**

Tabs re-attach every 10 seconds, which doubles as the heartbeat, and beacon a
release when they close. The 90-second hold is well past a minute because
browsers throttle a hidden tab's timers to about one run a minute.

<!-- design: attach -->
`POST /api/sessions/attach` decides in one server-side pass, so two tabs opening
at once cannot race: the id the tab already has if it is free or already this
tab's, else the most recently active unheld session, else a new one. The first
case falls through when a *different* live tab holds that id — duplicating a tab
copies its `sessionStorage`, and the copy must not hijack the original.

The 90 seconds before an unnamed session is swept are the reload grace: a
reload's release beacon can land after its re-attach, and the next heartbeat
re-claims the session well within it.

<!-- arch: lapsed-claim-409 -->
A tab whose claim lapsed learns it on its next heartbeat (sent with `keep`, see
[api.md](#api)), which gets a `409`.

The row is also the truth for the connection and its database. Every row the tab
adopts is checked against the connection it shows. A switch the tab makes itself
holds the heartbeat off, so no beat that read the row before it lands after it
with the old database.

## Dashboard query runs

How a dashboard's queries run and which connection each runs on. Building and
using a dashboard is in [dashboard.md](../user_guide/dashboard.md); the request
and reply are in [api.md](#api).

### Running the queries: `/api/runqueries`

<!-- arch: runqueries -->
The browser POSTs `{queries, params, values}` to `/api/runqueries`: the
dashboard's queries as written, its `params` declaration and the chosen
values. The backend resolves each selector's options and value, substitutes
them into the queries, and runs each one on the session's connection and
selected database (wrapped in a paginated subselect capped at 1000 rows). It
returns column-oriented results and the resolved selectors. Up to five queries
run at once, across connections. Switching the connection or database re-runs
them.

A [federated](../user_guide/dashboard.md#federated-dashboards) dashboard's queries and
`options_sql` each run on the connection they name instead, with no session
gate: it runs in a disconnected session, or one on a locked connection. Its
reply, failed or not, carries `connections`, one entry per named connection
in first-use order: `{name, database, status, queries, message?}`, `status`
being `ok`, `failed` (a query or `options_sql` on it failed, or it has no
database), `locked` or `unknown`. A mixed body is a `400`:
`every query and options_sql names a connection, or none does`.

<!-- arch: fail-fast -->
It is **fail-fast**: if any query fails, or the session is not connected or has
no database selected, the whole request returns an HTTP error and the page shows a
dashboard-level error banner instead of partial panels. On success every named
query is present in `window.queries`. A failing query's message is prefixed with
its panel name (e.g. `churn: Unknown table …`) so it's clear which one to fix. When
several fail, the first in the dashboard's order is the one reported.

### Which connection, which database

<!-- arch: named-connection -->
Each `(connection, database)` a federated run names is looked up once, before
any query runs, on the requesting session:

1. The name resolves to this session's session connection, else the saved
   one. None: `orders: unknown connection "warehouse"`.
2. A locked saved connection needs this tab's unlock token. Without it:
   `orders: connection "warehouse" is locked`.
3. The database is the entry's `database`; else the session's selected one
   when the name is its active connection; else the saved connection's
   stored one; else the one its config pins. None on a driver that needs one:
   `orders: no database selected on "warehouse"`.

A failed lookup fails the query (`reason: query`), or for an `options_sql`,
its params (`reason: params`). Placeholders are quoted in the dialect of the
connection the SQL runs on. A [widget](../user_guide/dashboard.md#widgets) over a
federated query sends `connection` and `database` to `/api/db/query` and
`/api/db/describe`, which apply the same lookup.

### Workspace parameters

<!-- arch: workspace-param-run -->
A run for a session settles each declared
[workspace parameter](../user_guide/dashboard.md#workspace-parameters) from
the session's workspace before the other params resolve. A run that carries a
value for it uses that value; one that does not uses the
[stored](#workspace-values) one, else the `default`.
Only the app page's `/api/runqueries` stores what it carries:

| Caller | Sends a value | Stored |
|---|---|---|
| The app's dashboard page | only an edit | yes |
| A widget's request | the last run's values | no |
| The agent's `run_dashboard` tool | when the agent passes one | no |

<!-- arch: workspace-param-readonly-run -->
A run ignores a value it carries for a read-only workspace parameter, whoever
sends it, and takes the stored one, else the `default`: only
[`PUT /api/workspaces/{name}/values/{param}`](#workspaces)
writes it.

<!-- design: workspace-param-host -->
The app's host keeps typed text and sends it with every re-run, so it leaves
out a workspace value equal to the one the page was last given. A page that is
behind then sends nothing for it, and the run returns the stored value. A run
of some queries only (**Execute** in the SQL panel) runs them all instead,
since a newer value would leave the other blocks on the older one.

**Why:** sent as is, a page opened before someone else's edit would write its
old text back on its next re-run of any other selector.

## MCP tools and channels

The MCP tools and the channel they push through. Connecting an agent and arming a session are in [mcp.md](../user_guide/mcp.md).

### Tools

Every tool acts on a browser session: a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) of the agent's own, or one
you [armed](../user_guide/mcp.md#arming-a-session).

<!-- arch: session-info -->
- `session_info(session_id)` — what the session is on: `{ok, connected,
  connection, type, database, databases, workspace, tables: [{name, …}]}`
  (`tables` lists the selected database's). The starting point for schema
  discovery. The agent may switch to any listed connection (below). On a
  [locked](../user_guide/connect.md#locked-connections) connection it returns
  only `{ok, connected, locked: true, workspace, tables: []}`.
  <!-- arch: connections -->
- Connections ([access rule](../user_guide/connect.md#session-connections)):
  `list_connections(session_id)` tags each with `scope`, `created_by`,
  `active`, leaving out [locked](../user_guide/connect.md#locked-connections) ones;
  `list_databases(session_id, connection?)` lists the databases of each listed
  connection, or of `connection` only.
  `add_connection(session_id, name, type, config)` adds a ClickHouse,
  Postgres or MySQL session connection; `use_connection(session_id, name, database?)`
  works on any unlocked ClickHouse, Postgres or MySQL one (not DuckDB or SQLite: they
  read local files), `select_database(session_id, database)` on any unlocked
  active one; `remove_connection(session_id, name)` only on the agent's own.
  In the browser, an add/remove refreshes an armed tab's connection lists
  (pill menu, Connect). A `use_connection` marks the session row `connection_by: agent`;
  every tab picks it up on its next heartbeat, toasts "Agent switched to
  <name>", and the pill reads `<connection> · <database>` with the menu entry
  marked active and badged `agent`. Switches made in the UI never toast.
  <!-- arch: run-sql -->
- `run_sql(session_id, sql, limit?=1000)` — run one read-only statement as
  written (so `DESCRIBE`/`SHOW`/`EXPLAIN` work; page with your own
  `LIMIT`/`OFFSET`) on the session's connection and database, returning
  `{ok, database, columns, types, rows, truncated}` to the agent. Values are
  typed as the driver returns them (64-bit integers and decimals as strings,
  collections as JSON); `truncated` means rows past `limit` were dropped. Fails
  with `not connected` on a disconnected session; stops after 60s, server-side
  too ([MySQL: a `SELECT` only](../user_guide/queryview.md#query-timeout)).
  Refuses the statements that write files
  ([scripts.md](../user_guide/scripts.md#file-writes)). ClickHouse errors name
  the `query_id` to look up in `system.query_log`.
  <!-- arch: run-script -->
- `run_script(session_id, sql)` — run a script like the [Scripts](../user_guide/scripts.md)
  page's Run all, **writes included**, returning `{ok, database, results: [{sql,
  ok, status, message, columns, types, rows, truncated, elapsed_ms}]}` to the
  agent. Stops at the first failure; `columns`/`types`/`rows` are null for a
  statement without rows.
  <!-- arch: push-script -->
- `push_script(session_id, sql, run?=false)` — replace the Scripts editor's
  text; the browser navigates there and, with `run`, runs it all (results stay
  in the browser). Returns
  `{ok, message, database}`; `ok:false` for an unknown id, a held lock
  (`"blocked, user editing"`), or a session whose Scripts page can't open yet
  (`"not connected"`, `"select a database first"`).
  <!-- arch: open-explorer -->
- `open_explorer(session_id, database, table?)` —
  switch the session to `database` and send the browser to its
  [Explorer](../user_guide/explorer.md), on `table` when given (refused when the database
  doesn't list it). Returns `{ok, message, database}`; past the switch, a
  failure still leaves the session on `database`.
  <!-- arch: push-dashboard -->
- `push_dashboard(session_id, html?, queries?, params?, name?, dir?)` — push a
  dashboard **draft**; the browser navigates to it and renders it. Without
  `name` the push is an unnamed draft; `name` selects a saved dashboard to
  [edit](../user_guide/mcp.md#naming-and-saving): it must be one `list_dashboards`
  returns, and any other is refused. `dir` reads the draft from
  [a folder](../user_guide/dashboard.md#pushing-from-a-folder) instead of `html` and
  `queries`; the symlink check runs just before the read, so it does not hold
  against a process on the server's machine that swaps a file for a link in
  between. Returns `{ok, pushed, message, database}`; a disconnected session fails with
  `not connected` unless the draft is [federated](#federated-drafts). See
  [dashboard.md](../user_guide/dashboard.md).
  <!-- arch: run-dashboard -->
- `run_dashboard(session_id, queries?, params?, values?, dir?, limit?=100)` — run
  a draft's queries with `values` substituted into their
  [placeholders](../user_guide/dashboard.md#dashboard-parameters), as the page would,
  returning `{ok, database, results, meta, params}` to the agent: `results` in
  the `window.queries` shape, at most `limit` rows a query (max 1000). A param
  without a value takes its default (a
  [workspace parameter](../user_guide/dashboard.md#workspace-parameters) its
  stored value first); a number or boolean value is read as its
  text (`2`, `true`); see [why](#why-a-param-value-is-matched-as-the-pages-text). Stops at the first failing query, whose
  name opens the `message`, and after 60s; nothing reaches the browser. A
  [federated](#federated-drafts) run needs a known session (else
  `unknown session`) but no session connection, adds `connections: [{name,
  database, status, queries, message?}]` and has a null `database`.
- `new_tab(name)` — a session of the agent's own; see [agent tabs](../user_guide/mcp.md#let-the-agent-open-its-own-tabs).
- `list_dashboards()` — list saved dashboards: `{dashboards: [{name, updated_at}]}`.
  <!-- arch: git-tools -->
- `git_history` / `git_restore` — list and restore a saved dashboard's
  versions in [workspace git](../user_guide/workspace.md#git-sync--backup--restore); only the user's Save commits.

A pushed dashboard's queries run through the browser's own `/api/runqueries`
and `/api/db/query` calls; the push layer never talks to a database.

### Federated drafts

Both dashboard tools take a query as SQL or as a
[federated](../user_guide/dashboard.md#federated-dashboards)
`{connection, sql, database?}` map, and refuse a malformed entry or a mixed
dashboard before anything runs. A pushed page's script can send
`window.queries` anywhere, so either tool reads data, and a named connection
obeys `use_connection`'s rules: one `list_connections` does not show is
`unknown connection "warehouse"`, and a DuckDB or SQLite one the agent did not
add gets `use_connection`'s refusal. `run_dashboard` fails that query;
`push_dashboard` refuses the push, naming the first query or param that names
it (`orders: unknown connection "warehouse"`).

### Security

<!-- arch: locked-refuses-both -->
**Locked connections keep the agent out.** While a session is on a saved
connection the user [locked](../user_guide/connect.md#locked-connections) behind a
passphrase, the tools that query it, push to its tab, pick its database or
switch to it refuse with `connection is locked`: `run_sql`, `run_script`,
an unfederated `run_dashboard`, `push_script`, `push_dashboard`,
`open_explorer`,
`select_database` and `use_connection`. `session_info` reports only that it is locked, with no name,
type, database or tables, and a refused tool names no database;
`list_connections` leaves it out, and a dashboard query naming it reads as
`unknown connection`, never `locked`. REST calls without the tab's unlock token are
refused too, so copying a session id into `/api/db/query` gets the agent
nowhere.

`list_dashboards`, `git_history`, `git_restore` and `new_tab` work on the
workspace or open a tab, never on a connection, so the lock does not reach
them.

<!-- arch: remote-channel -->
**Arming is the gate, not the id.** Disarming closes the channel, and any later
push fails with `unknown or inactive session`.

The id is stable across refreshes
and re-arms, so the command you copy stops changing under you; equally, an id
you have shared stays usable whenever that session is armed.

### The agent channel

When armed, the browser opens an SSE stream
(`GET /api/remote/events?session=<id>`); the backend registers an in-memory
channel **keyed by that session's id** (see [session.md](../user_guide/session.md)).
The push tools enqueue onto that channel; the SSE stream delivers the payload
and the page renders it.

Because the channel is named after a session, the agent's session-scoped tools
read that session's database and workspace straight from its row — the browser
reports nothing (see [workspace.md](../user_guide/workspace.md)).

<!-- design: tab-queue -->
A push to a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) nobody has opened yet lands in a channel `new_tab`
opened in advance, which answers `queued for the tab`; arming takes that
channel over with its pushes queued. One whose tab never comes is dropped
after a minute.

State is in-memory and per-process (like the active-connection session map): a
backend restart drops channels; the browser reconnects while armed and gets a
new id.

### Why a param value is matched as the page's text

A request's param value (`run_dashboard` above, [api.md](#api),
[viewer_server_api.md](./viewer_server_api.md)) is compared with the options
as the text the page shows for them. A number or boolean becomes that text
(`2`, `true`), and a value no option offers takes the param's default without
an error:

- **One rule for every caller.** The page sends the option text it showed, so
  an agent or a script sending `2` selects the same option the page would.
- **No guessing across spellings.** `false` does not select an option declared
  as the string `"False"`: matching case-insensitively would make `"false"`
  and `"False"` one option where a dashboard declares both.
- **A stale value is not an error.** A selection saved before the options
  changed falls back to the default, so an unoffered value has to do the same.
- The cost: a mistyped value runs the default silently. The reply's `params`
  carries each param's `options` and chosen `value`, which is where a caller
  sees it.

## Script splitting

How the Scripts page and the server agree on a script's statements. What a
user sees of the split is in [scripts.md](../user_guide/scripts.md#statements).

### One split, twice

<!-- design: same-split -->
The server and the page split a script into the same statements. The server
runs each one; the page uses the split to find the statement under the cursor
(**▶ Run**) and to mark the k-th statement when the k-th result failed. Both
first blank every quote and comment to spaces, keeping the text's length, then
cut at each `;` left; on MySQL both read MySQL's comments. The backend's
version is `mask_sql` in the `queryview/drivers/` package, the page's is in
`frontend/src/app/scriptRun.ts`; one list of scripts and their statements,
`split_cases.json` in the drivers package, is checked against both.

### Why

The page splits for itself because **▶ Run** must know the statement before
anything is sent, without a round trip. The server splits again rather than
trust the page's, because an agent's `run_script` has no page.
