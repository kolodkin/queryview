# MCP tools and channels

The MCP tools and the channel they push through. Connecting an agent and arming a session are in [mcp.md](../user_guide/mcp.md).

## Tools

Every tool acts on a browser session: a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) of the agent's own, or one
you [armed](../user_guide/mcp.md#arming-a-session).

<!-- req: session-info -->
- `session_info(session_id)` — what the session is on: `{ok, connected,
  connection, type, read_only, database, databases, workspace, tables: [{name, …}]}`.
  `tables` lists the selected database's. `read_only` is the connection's
  [read-only](../user_guide/connect.md#read-only-connections) setting. It is
  the starting point for schema discovery. On a
  [locked](../user_guide/connect.md#locked-connections) connection it returns
  only `{ok, connected, locked: true, workspace, tables: []}`.
  <!-- req: connections -->
- Connections ([access rule](../user_guide/connect.md#session-connections)):
  - `list_connections(session_id)` tags each with `scope`, `created_by`,
    `active`, `read_only` and [`reachable`](#agent-file-paths). It leaves out
    [locked](../user_guide/connect.md#locked-connections) ones, and also
    returns the allowed `file_paths`.
  - `list_databases(session_id, connection?)` lists the databases of each
    listed connection, or of `connection` only. Each is marked `reachable`
    too; an unreachable one lists no databases.
  - `add_connection(name, type, config)` adds a ClickHouse, Postgres, MySQL,
    Neo4j or GraphQL connection, or a reachable DuckDB or SQLite one. It takes no
    session: every session resolves it by name, so a `new_*` tool opens a tab
    on it. `read_only: true` in `config` makes it
    [read-only](../user_guide/connect.md#read-only-connections).
  - `remove_connection(name)` works only on the agent's own, and disconnects
    every session on it.
  - In the browser, an add or remove refreshes every armed tab's connection
    lists (pill menu, Connect).
  <!-- req: agent-tabs -->
- Agent tabs: `new_script`, `new_dashboard`, `new_hook` and `new_explorer`
  take `session_name` and otherwise their push tool's arguments. Each creates
  the [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs), opens its
  `connection` and `database` when given, and pushes; a refused connection or
  push deletes the tab again and returns the refusal. The agent's connection
  rules apply. No tool switches a session's connection or database: a tab
  keeps the one its `new_*` tool opened.
  <!-- req: run-sql -->
- `run_query(session_id, query, limit?=1000, connection?, database?)` — run one
  read-only statement as written (so `DESCRIBE`/`SHOW`/`EXPLAIN` work; page
  with your own `LIMIT`/`OFFSET`) on the session's connection and database, or
  on `connection` / `database` without switching the session (a
  [federated](#federated-drafts) entry's rules), returning
  `{ok, database, columns, types, rows, truncated}` to the agent. Values are
  typed as the driver returns them (64-bit integers and decimals as strings,
  collections as JSON); `truncated` means rows past `limit` were dropped. Fails
  with `not connected` on a disconnected session; stops after 60s, server-side
  too ([MySQL: a `SELECT` only](../user_guide/queryview.md#query-timeout)).
  Refuses the statements that write files
  ([scripts.md](../user_guide/scripts.md#file-writes)). ClickHouse errors name
  the `query_id` to look up in `system.query_log`.
  <!-- req: run-script -->
- `run_script(session_id, script, connection?, database?)` — run a script like
  the [Scripts](../user_guide/scripts.md) page's Run all, on a target chosen as
  `run_query`'s, **writes included** unless the connection is
  [read-only](./overview.md#read-only-connections), returning `{ok, database, results: [{statement,
  ok, status, message, columns, types, rows, truncated, elapsed_ms}]}` to the
  agent. Stops at the first failure; `columns`/`types`/`rows` are null for a
  statement without rows.
  <!-- req: push-script -->
- `push_script(session_id, script, run?=false)` — replace the Scripts editor's
  text; the browser navigates there and, with `run`, runs it all (results stay
  in the browser). Returns
  `{ok, message, database}`; `ok:false` for an unknown id, a held lock
  (`"blocked, user editing"`), or a session whose Scripts page can't open yet
  (`"not connected"`, `"select a database first"`).
  <!-- req: open-explorer -->
- `open_explorer(session_id, table?)` —
  send the browser to the session's [Explorer](../user_guide/explorer.md), on
  `table` when given (refused when the database doesn't list it). Returns
  `{ok, message, database}`.
  <!-- req: push-dashboard -->
- `push_dashboard(session_id, html?, queries?, params?, name?, dir?)` — push a
  dashboard **draft**; the browser navigates to it and renders it. Without
  `name` the push is an unnamed draft; `name` selects a saved dashboard to
  [edit](../user_guide/mcp.md#naming-and-saving): it must be one `list_dashboards`
  returns, and any other is refused. `dir` reads the draft from
  [a folder](../user_guide/dashboard_authoring.md#pushing-from-a-folder) instead of `html` and
  `queries`, ignoring a `name` in its `meta.yaml`; the symlink check runs just before the read, so it does not hold
  against a process on the server's machine that swaps a file for a link in
  between. Returns `{ok, pushed, message, database}`; a disconnected session fails with
  `not connected` unless the draft is [federated](#federated-drafts). See
  [dashboard_authoring.md](../user_guide/dashboard_authoring.md).
  <!-- req: run-dashboard -->
- `run_dashboard(session_id, queries?, params?, values?, dir?, limit?=100,
  connection?, database?)` — run
  a draft's queries with `values` substituted into their
  [placeholders](../user_guide/dashboard_authoring.md#dashboard-parameters), as the page would,
  returning `{ok, database, results, meta, params}` to the agent: `results` in
  the `window.queries` shape, at most `limit` rows a query (max 1000). A param
  without a value takes its default (a
  [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters) its
  stored value first); a number or boolean value is read as its
  text (`2`, `true`); see [why](#why-a-param-value-is-matched-as-the-pages-text). Stops at the first failing query, whose
  name opens the `message`, and after 60s; nothing reaches the browser. A
  [federated](#federated-drafts) run needs a known session (else
  `unknown session`) but no session connection, adds `connections: [{name,
  database, status, queries, message?}]` and has a null `database`. With
  `connection` (or `database` alone, on the session's connection) an
  unfederated draft runs there, its `database` in the reply, and the session
  is not switched.
  <!-- req: push-hook -->
- `push_hook(session_id, script?, every?, env?, name?, dir?)` — push a
  [hook](../user_guide/hooks.md) **draft**; the browser navigates to `/hooks`
  and shows it unsaved. Without `name` it is an unnamed draft and needs a
  `script`; `name` selects a saved hook to edit (one `list_hooks` returns, any
  other is refused), and what the push leaves out keeps the saved value. `dir`
  reads `hook.py` and an optional `meta.yaml` (`every`, `env`) from a
  folder, under a dashboard folder's rules; inline values win, and `dir` with
  `script` is refused. A field breaking a hook's rule refuses the push.
  Returns `{ok, pushed, message}`; `blocked, user editing` while the user
  types in the page.
  <!-- req: run-hook -->
- `run_hook(session_id, script?, env?, dir?)` — run a hook once, as **Run
  now** does, returning `{ok, value}` or `{ok: false, message}` to the agent.
  Nothing is stored and nothing reaches the browser. Unlike **Run now**, its
  `query()` is held to the [agent file paths](#agent-file-paths).
- `list_dashboards()` — list saved dashboards: `{dashboards: [{name, updated_at}]}`.
- `list_hooks()` — list saved hooks: `{hooks: [{name, every, updated_at}]}`.
  <!-- req: git-tools -->
- `git_history` / `git_restore` — list and restore a saved dashboard's
  versions in [workspace git](../user_guide/gitsync.md); only the user's Save commits.

A pushed dashboard's queries run through the browser's own `/api/runqueries`
and `/api/db/query` calls; the push layer never talks to a database.

## Dashboard view

<!-- req: dashboard-view -->
`new_dashboard` is an [MCP Apps](https://modelcontextprotocol.io/docs/extensions/apps)
tool: its `_meta.ui.resourceUri` names `ui://queryview/dashboard.html`
(`text/html;profile=mcp-app`), a page that frames the reply's `url`, so a
client that renders MCP Apps shows the live agent tab inline. A refused call
shows its message. The page's `_meta.ui.csp.frameDomains` are
`http://localhost:*` and `http://127.0.0.1:*`; when the `url` is on one of
them, the reply to such a client adds `"shown_inline": true`, so the agent
doesn't open the tab a second time. Other replies are unchanged.
`push_dashboard` names no view: a push updates the framed tab in place, and a
second frame would contend for its session. The frame also needs a
same-origin sandbox and a browser that can reach the server; without either
it stays blank and the reply's link still works.

## Federated drafts

Both dashboard tools take a query as SQL or as a
[federated](../user_guide/dashboard_authoring.md#federated-dashboards)
`{connection, query, database?}` map, and refuse a malformed entry or a mixed
dashboard before anything runs. A pushed page's script can send
`window.queries` anywhere, so either tool reads data, and a named connection
obeys the agent's [connection rules](#tools): one `list_connections` does not
show is `unknown connection "warehouse"`, and an unreachable one is refused.
`run_dashboard` fails that query. `push_dashboard` refuses the push, naming the
first query or param on it (`orders: unknown connection "warehouse"`), whatever
its `on_error` or `when`: the page runs in the user's tab, which may have
unlocked what the agent may not reach.

## Agent file paths

<!-- req: agent-file-paths -->
A DuckDB or SQLite connection is **reachable** by the agent only when its file
lies inside an entry of
[`AGENT_FILE_PATHS`](../user_guide/connect.md#agent-file-paths), symlinks
resolved, and outside QueryView's data folder, whose `db.sqlite` holds the
connections and their locks. A DuckDB folder and `:memory:` never are; every
other driver always is. Every tool that opens, queries or pushes to a
connection, a `query()` in a `run_hook` script included, refuses an
unreachable one with `the agent may switch only to …`; the listings show it,
marked `reachable: false`, without opening it.

The check runs at each use, the agent's own connections included, so a file
moved out of the paths is refused again. Nothing reaches past the file: a
DuckDB file connection runs with external access off, and a SQLite file inside
the paths refuses `ATTACH` and `VACUUM INTO` in every script.

**Why a DuckDB folder stays out:** its data files need external file access,
and DuckDB cannot scope that access to the folder.

## Security

<!-- req: locked-refuses-both -->
**Locked connections keep the agent out.** While a session is on a saved
connection the user [locked](../user_guide/connect.md#locked-connections) behind a
passphrase, the tools that query it or push to its tab refuse with
`connection is locked`: `run_query`, `run_script`, an unfederated
`run_dashboard`, `push_script`, `push_dashboard` and `open_explorer`; so does a
`new_*` tool naming it. `session_info` reports only that it is locked, with no name,
type, database or tables, and a refused tool names no database;
`list_connections` leaves it out, and a dashboard query naming it reads as
`unknown connection`, never `locked`. REST calls without the tab's unlock token are
refused too, so copying a session id into `/api/db/query` gets the agent
nowhere.

`list_dashboards`, `git_history` and `git_restore` work on the workspace,
never on a connection, so the lock does not reach them.

<!-- req: remote-channel -->
**Arming is the gate, not the id.** Disarming closes the channel, and any later
push fails with `unknown or inactive session`.

The id is stable across refreshes
and re-arms, so the command you copy stops changing under you; equally, an id
you have shared stays usable whenever that session is armed.

## The agent channel

When armed, the browser opens an SSE stream
(`GET /api/remote/events?session=<id>`); the backend registers an in-memory
channel **keyed by that session's id** (see [session.md](../user_guide/session.md)).
The push tools enqueue onto that channel; the SSE stream delivers the payload
and the page renders it.

Because the channel is named after a session, the agent's session-scoped tools
read that session's database and workspace straight from its row — the browser
reports nothing (see [workspace.md](../user_guide/workspace.md)).

<!-- req: tab-queue -->
A push to a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) nobody has opened yet lands in a channel its `new_*` tool
opened in advance, which answers `queued for the tab`; arming takes that
channel over with its pushes queued. One whose tab never comes is dropped
after a minute.

State is in-memory and per-process (like the active-connection session map): a
backend restart drops channels; the browser reconnects while armed and gets a
new id.

## Why a param value is matched as the page's text

A request's param value (`run_dashboard` above, [api.md](./api.md),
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
