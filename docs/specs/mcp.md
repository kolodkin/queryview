# MCP tools and channels

The MCP tools and the channel they push through. Connecting an agent and arming a session are in [mcp.md](../user_guide/mcp.md).

## The mount

An MCP server is mounted at `/mcp/` (Streamable HTTP) exposing
`push_script` (push a script to a session's Scripts editor), `push_dashboard`
(push a dashboard draft to a session), `run_dashboard` (run a draft's queries for the agent), `session_info`,
`run_query`, `run_script`, `list_dashboards`
and `git_history`. They delegate to the in-process
hubs the matching REST endpoints call. See [mcp.md](../user_guide/mcp.md) and
[dashboard_authoring.md](../user_guide/dashboard_authoring.md).

- A slashless `/mcp` redirects to `/mcp/` for every MCP method (`POST`, `GET`,
  `DELETE`), and `/mcp/` itself is not redirected. <!-- req: mcp, connect, redirect -->

## Tools

Every tool acts on a browser session: a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) of the agent's own, or one
you [armed](../user_guide/mcp.md#arming-a-session).

- `session_info(session_id)` — what the session is on: `{ok, connected,
  connection, type, read_only, database, databases, workspace, tables: [{name, …}]}`,
  the starting point for schema discovery.
  - `session_info` names the session's connection, database and workspace, and lists the
    selected database's tables. <!-- req: mcp, session, info -->
  - `session_info` carries the connection's
    [read-only](../user_guide/connect.md#read-only-connections) setting.
    <!-- req: mcp, session, info, read only -->
  - A disconnected session answers with no tables, and an unknown one is an error.
    <!-- req: mcp, session, info, disconnected -->
- Connections ([access rule](../user_guide/connect.md#session-connections)):
  `list_connections(session_id)`, `list_databases(session_id, connection?)`,
  `add_connection(name, type, config)` and `remove_connection(name)`.
  - `list_connections` tags each connection with `scope`, `created_by`, `active`,
    `read_only` and [`reachable`](#agent-file-paths), and returns the allowed
    `file_paths`. <!-- req: connect, agent, use, listed -->
  - `list_databases` lists the databases of each listed connection, or of `connection`
    only. <!-- req: connect, agent, use, databases -->
  - A connection that fails in `list_databases` carries its error without failing the
    rest. <!-- req: connect, agent, use, databases failed -->
  - `session_info` gives each REST endpoint's request line and parameter names, for
    `run_query`. <!-- req: mcp, session info, rest -->
  - `add_connection` adds a ClickHouse, Postgres, MySQL, Neo4j, GraphQL or REST connection, or
    a reachable DuckDB or SQLite one, in memory only.
    <!-- req: connect, agent, add, kinds -->
  - `add_connection` takes no session: every session resolves the connection by name, so
    a `new_*` tool opens a tab on it. <!-- req: connect, agent, add, any session -->
  - `add_connection` refuses a taken name, an unknown type and a config the driver
    refuses. <!-- req: connect, agent, add, refused -->
  - `add_connection` makes the connection
    [read-only](../user_guide/connect.md#read-only-connections), and refuses
    `read_only: false` in `config`. <!-- req: connect, read only, agent, script -->
  - `remove_connection` works only on the agent's own connections, and disconnects every
    session on it. <!-- req: connect, agent, remove, own -->
  - An add or remove tells every armed tab to refresh its connection lists.
    <!-- req: connect, agent, refresh, message -->
  - An unknown connection name's error lists the available ones.
    <!-- req: connect, open, unknown -->
- Agent tabs: `new_script`, `new_dashboard`, `new_hook` and `new_explorer`
  take `session_name` and otherwise their push tool's arguments. The agent's connection
  rules apply.
  - Each of these tools creates the
    [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs), opens its `connection`
    and `database` when given, pushes, and returns the link at the origin the agent
    reached the server on. <!-- req: mcp, tab, opens, connection -->
  - A blank `session_name`, a refused connection or a refused push leaves no tab and
    returns the refusal; so does a push that crashes.
    <!-- req: mcp, tab, opens, refused -->
- `run_query(session_id, query, limit?=1000, connection?, database?)` returns
  `{ok, database, columns, types, rows, truncated}` to the agent, values typed as
  the driver returns them. Page with your own `LIMIT`/`OFFSET`. `connection` and
  `database` follow a [federated](#federated-drafts) entry's rules.
  - `run_query` runs on the session's connection and database.
    <!-- req: query, agent, session -->
  - `run_query` on a `connection` it names leaves the session's own as it is.
    <!-- req: query, agent, named connection -->
  - `run_query` runs one read-only statement as written, so `DESCRIBE`, `SHOW` and
    `EXPLAIN` work. <!-- req: query, agent, as written -->
  - `run_query` refuses a statement that writes, a file included
    ([scripts.md](../user_guide/scripts.md#file-writes)).
    <!-- req: query, agent, read only -->
  - `truncated` means rows past `limit` were dropped.
    <!-- req: query, agent, truncated -->
  - `run_query` fails with `not connected` on a disconnected session.
    <!-- req: query, agent, not connected -->
  - `run_query` fails on a session id it does not know.
    <!-- req: query, agent, unknown session -->
  - `run_query` stops after 60 s, server-side too ([MySQL: a `SELECT`
    only](../user_guide/queryview.md#query-timeout)).
    <!-- req: query, agent, time limit -->
  - A ClickHouse error names the `query_id` to look up in `system.query_log`.
    <!-- req: query, agent, query id -->
- `run_script(session_id, script, connection?, database?)` returns `{ok,
  database, results: [{statement, ok, status, message, columns, types, rows,
  truncated, elapsed_ms}]}` to the agent, on a target chosen as `run_query`'s,
  **writes included** unless the connection is
  [read-only](./connect.md#read-only-connections).
  - `run_script` returns one result per statement run; `columns`, `types` and `rows` are
    null for a statement without rows. <!-- req: scripts, agent, run, each statement -->
  - `run_script` stops at the first failure. <!-- req: scripts, agent, run, stops -->
  - `run_script` fails on a blank script, and with `not connected` on a disconnected
    session. <!-- req: scripts, agent, run, refused -->
  - `run_script` on a `connection` it names leaves the session's own as it is.
    <!-- req: scripts, agent, run, named connection -->
- `push_script(session_id, script, run?=false)` replaces the Scripts editor's
  text and returns `{ok, message, database}`; the browser navigates there and,
  with `run`, runs it all (results stay in the browser).
  - `push_script` puts the script on the armed session's channel, `run` with it.
    <!-- req: scripts, agent, push, delivered -->
  - A push fails for an unknown id, a held lock (`blocked, user editing`), or a session
    whose Scripts page can't open yet (`not connected`, `select a database first`).
    <!-- req: scripts, agent, push, refused -->
- `open_explorer(session_id, table?, view?, row?)` —
  send the browser to the session's [Explorer](../user_guide/explorer.md), on
  `table` when given. `view` is `table`, `graph` or `both`; without it the page opens
  as it does for a user: `table`, or `both` on a Neo4j label. Returns
  `{ok, message, database}`.
  - `open_explorer` on a table the database doesn't list is refused before anything is
    pushed, unless the list was cut at its limit. <!-- req: explorer, agent, missing -->
  - `open_explorer` pushes the table's name, or none, to the armed tab.
    <!-- req: explorer, agent, push -->
  - It pushes `view` as given, and `row` as the
    [node id](./explorer.md#rows-as-a-graph) the page gives that row.
    <!-- req: explorer, agent, graph, push -->
  - `row` is the primary key's value, or a list of them in key order for a composite
    key. <!-- req: explorer, agent, graph, key -->
  - On a Neo4j label `row` is the element id of a node with that label.
    <!-- req: explorer, agent, graph, neo4j, node id -->
  - A graph `view` or `row` is refused, and nothing pushed, without a `table`
    or on a table with no [`key`](./explorer.md#rows-as-a-graph) listed.
    <!-- req: explorer, agent, graph, no graph -->
  - A `row` that doesn't exist, or has the wrong number of key values, is refused, and
    nothing pushed. <!-- req: explorer, agent, graph, no row -->
- `push_dashboard(session_id, html?, queries?, params?, name?, dir?)` — push a
  dashboard **draft**; the browser navigates to it and renders it. Returns
  `{ok, pushed, message, database}`. See
  [dashboard_authoring.md](../user_guide/dashboard_authoring.md).
  - `push_dashboard` stores nothing and carries no connection: the draft runs on
    whichever session views it. <!-- req: dashboard, agent, push, draft -->
  - Without `name`, `push_dashboard` pushes an unnamed draft.
    <!-- req: dashboard, agent, name, draft -->
  - `push_dashboard`'s `name` selects a saved dashboard to
    [edit](../user_guide/mcp.md#naming-and-saving), one `list_dashboards` returns; any
    other is refused. <!-- req: dashboard, agent, name, saved only -->
  - On a disconnected session `push_dashboard` fails with `not connected` and pushes
    nothing, unless the draft is [federated](#federated-drafts).
    <!-- req: dashboard, agent, push, not connected -->
  - `push_dashboard`'s `dir` reads the draft from [a
    folder](../user_guide/dashboard_authoring.md#pushing-from-a-folder) instead of
    `html` and `queries`. <!-- req: dashboard, agent, folder, own files, read -->
  - A relative `dir`, one in the data directory, a symlink in it or a malformed file is
    refused with the reason. <!-- req: dashboard, agent, folder, own files, refused -->
  - Inline `params` win over the folder's, an empty list included.
    <!-- req: dashboard, agent, folder, params, inline -->
  - A `name` in the folder's `meta.yaml` is an unknown key, and refused.
    <!-- req: dashboard, agent, folder, name, unknown key -->

  The symlink check runs just before the read, so it does not hold against a
  process on the server's machine that swaps a file for a link in between.
- `run_dashboard(session_id, queries?, params?, values?, dir?, limit?=100,
  connection?, database?)` — run a draft's queries as the page would, returning
  `{ok, database, results, meta, params}` to the agent, `results` in the
  `window.queries` shape. Nothing reaches the browser.
  - `values` are substituted into the queries'
    [placeholders](../user_guide/dashboard_authoring.md#dashboard-parameters); a param
    without a value, or with one its options don't offer, takes its default.
    <!-- req: dashboard, agent, run, values -->
  - A number or boolean value is read as its text (`2`, `true`); see
    [why](#why-a-param-value-is-matched-as-the-pages-text).
    <!-- req: dashboard, agent, run, typed -->
  - `run_dashboard` leaves out a query waiting on a choice, and runs an `each` param's
    once per option. <!-- req: dashboard, agent, run, params -->
  - `run_dashboard` returns at most `limit` rows a query, 1 to 1000.
    <!-- req: dashboard, agent, run, limit -->
  - `run_dashboard`'s `dir` reads the queries and params from a folder, which needs no
    HTML. <!-- req: dashboard, agent, run, folder -->
  - `run_dashboard` with both `dir` and `queries` is refused.
    <!-- req: dashboard, agent, run, folder alone -->
  - `run_dashboard` skips a blank query, and a call with none to run is refused.
    <!-- req: dashboard, agent, run, blank -->
  - `run_dashboard` stops at the first failing query, whose name opens the `message`,
    and still returns `params`. <!-- req: dashboard, agent, run, failed -->
  - A query that writes fails in `run_dashboard`.
    <!-- req: dashboard, agent, run, read only -->
  - `run_dashboard` stops after 60s. <!-- req: dashboard, agent, run, timeout -->
  - With `connection`, `run_dashboard` runs an unfederated draft there, and the session
    is not switched; a federated one is refused.
    <!-- req: dashboard, agent, run, named connection -->
- `push_hook(session_id, script?, every?, env?, name?, dir?)` — push a
  [hook](../user_guide/hooks.md) **draft**; the browser navigates to `/hooks`
  and shows it unsaved. Returns `{ok, pushed, message}`.
  - Without `name`, `push_hook` pushes an unnamed draft and needs a `script`.
    <!-- req: hooks, agent, new, script -->
  - `push_hook`'s `name` selects a saved hook to edit, any other is refused, and what
    the push leaves out keeps the saved value. <!-- req: hooks, agent, change, saved -->
  - `push_hook`'s `dir` reads `hook.py` and an optional `meta.yaml` (`every`, `env`)
    from a folder; inline values win. <!-- req: hooks, agent, folder -->
  - `push_hook` refuses `dir` with `script`, a relative path, or a folder without
    `hook.py`. <!-- req: hooks, agent, folder, refused -->
  - A field breaking a hook's rule makes `push_hook` refuse the push.
    <!-- req: hooks, agent, refused -->
- `run_hook(session_id, script?, env?, dir?)` — run a hook once, as **Run
  now** does, returning `{ok, value}` or `{ok: false, message}` to the agent; `dir` as for
  `push_hook`. Nothing reaches the browser.
- `list_dashboards()` — list saved dashboards: `{dashboards: [{name, updated_at}]}`.
- `list_hooks()` — list saved hooks: `{hooks: [{name, every, updated_at}]}`.
  - `list_hooks` lists the session's workspace, without the scripts.
    <!-- req: hooks, agent, listed -->
- `git_history` — list a saved dashboard's revisions in the
  [workspace's repo](../user_guide/gitsync.md).
  - `git_history` is the only git tool: the agent neither restores nor commits.
    <!-- req: gitsync, agent, tools -->
  - `git_history` works in the session's workspace, or the fallback one without a
    session. <!-- req: gitsync, agent, workspace -->
  - `git_history` serves dashboards only, and fails with the reason in a workspace whose
    folder is no repo. <!-- req: gitsync, agent, refused -->

  **Why the agent cannot restore:** a restore overwrites the dashboard's files and
  drops what the user has not committed, so it stays a click of the user's own.

A pushed dashboard's queries run through the browser's own `/api/runqueries`
and `/api/db/query` calls; the push layer never talks to a database.

## Federated drafts

Both dashboard tools take a query as SQL or as a
[federated](../user_guide/dashboard_authoring.md#federated-dashboards)
`{connection, query, database?}` map. A pushed page's script can send
`window.queries` anywhere, so either tool reads data, and a named connection
obeys the agent's [connection rules](#tools).

- A malformed entry or a mixed dashboard is refused before anything runs.
  <!-- req: dashboard, agent, federated, malformed -->
- A federated `run_dashboard` needs a known session but no session connection; it adds
  `connections` and has a null `database`.
  <!-- req: dashboard, agent, federated, run -->
- `push_dashboard` takes a federated draft, from `dir` too, on a disconnected session.
  <!-- req: dashboard, agent, federated, push -->
- A connection `list_connections` does not show is `unknown connection "warehouse"`: it
  fails the query, or refuses the push naming the first query or param that names it,
  whatever its `on_error` or `when`. <!-- req: dashboard, agent, federated, unknown -->
- An [unreachable](#agent-file-paths) connection is refused the same way.
  <!-- req: dashboard, agent, federated, unreachable -->
- A run on an unknown session answers `unknown session`, and a push `not connected`.
  <!-- req: dashboard, agent, federated, unknown session -->

**Why a push ignores `on_error` and `when`:** the page runs in the user's tab, which
may have unlocked what the agent may not reach.

## Agent file paths

A DuckDB or SQLite connection is **reachable** by the agent only when its file or
folder lies inside an entry of
[`AGENT_FILE_PATHS`](../user_guide/connect.md#agent-file-paths). An unreachable one is
refused with `the agent may use only …`:

- A tool that names an unreachable connection, a dashboard query's `connection`
  included, is refused. <!-- req: connect, files, paths, named -->
- An armed session that is on an unreachable connection is refused the same way:
  `run_query`, `run_script`, an unfederated `run_dashboard`, `push_script`,
  `push_dashboard` and `open_explorer`, whoever opened the connection.
  <!-- req: connect, files, paths, session -->
- `session_info` names an unreachable connection, marked `reachable: false`, with no
  databases or tables. <!-- req: connect, files, paths, session, info -->
- A `query()` in a `run_hook` script on an unreachable connection is refused the same
  way, as an error raised in the script. <!-- req: connect, files, paths, hook -->
- A file counts as inside an entry of the paths, a folder or the file itself, with its
  symlinks resolved; an unset variable has no entries.
  <!-- req: connect, files, paths, resolved -->
- A file in QueryView's data folder is never reachable, since its `db.sqlite` holds the
  connections and their locks; nor is a folder that is the data folder, is inside it or
  holds it. <!-- req: connect, files, paths, own data -->
- A DuckDB folder is reachable when it is a listed folder or inside one; `:memory:` never
  is, and every other driver always is. <!-- req: connect, files, paths, folder -->
- The listings show an unreachable connection, marked `reachable: false`, without
  opening it. <!-- req: connect, files, paths, listed -->
- The path check runs at each use, the agent's own connections included, so a file moved
  out of the paths is refused again. <!-- req: connect, files, paths, moved -->
- A SQLite file inside the paths refuses `ATTACH` and `VACUUM INTO` in every script.
  <!-- req: connect, files, attach, vacuum -->

Nothing reaches past the file or folder: a DuckDB connection inside the paths runs
with external access off, but for its own folder
([creds.md](../user_guide/creds.md#duckdb)).

**Why the limit follows the path, not the caller:** what the agent pushes runs in the
user's tab, so a limit on the agent's own calls alone would not hold.

## Security

**Locked connections keep the agent out.** While a session is on a saved
connection the user [locked](../user_guide/connect.md#locked-connections) behind a
passphrase:

- `run_query`, `run_script`, an unfederated `run_dashboard`, `push_script`,
  `push_dashboard`, `open_explorer` and a `new_*` tool naming the locked connection
  refuse with `connection is locked`, and name no database.
  <!-- req: connect, lock, agent, tools -->
- `session_info` reports only that the connection is locked, with no name, type,
  database or tables. <!-- req: connect, lock, agent, session info -->
- `list_connections` and `list_databases` leave a locked connection out.
  <!-- req: connect, lock, hidden, lists -->
- A dashboard query naming a locked connection reads as `unknown connection`, never
  `locked`, also when it was locked mid-run.
  <!-- req: connect, lock, hidden, unknown -->

REST calls without the tab's unlock token are refused too, so copying a session id
into `/api/db/query` gets the agent nowhere.

`list_dashboards` and `git_history` work on the workspace,
never on a connection, so the lock does not reach them.

**Arming is the gate, not the id.**

- Disarming closes the channel, and any later push fails with `unknown or inactive
  session`, as one to an unknown id does. <!-- req: mcp, arm, disarm, refused -->

The id is stable across refreshes
and re-arms, so the command you copy stops changing under you; equally, an id
you have shared stays usable whenever that session is armed.

## The agent channel

When armed, the browser opens an SSE stream
(`GET /api/remote/events?session=<id>`); the backend registers an in-memory
channel **keyed by that session's id** (see [session.md](../user_guide/session.md)).
The push tools enqueue onto that channel; the SSE stream delivers the payload
and the page renders it.

- A push to an armed session's id reaches the page as it was sent.
  <!-- req: mcp, push, delivered -->
- The tools read the session's database and workspace from its row: the browser reports
  nothing. <!-- req: mcp, push, database -->
- A push to a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) nobody has
  opened yet answers `queued for the tab`, and arming delivers what is queued, in order.
  <!-- req: mcp, tab, link, queued -->
- The queue of a tab that never comes is dropped after a minute.
  <!-- req: mcp, tab, link, dropped -->
- Any push is refused while the human holds the session's [edit
  lock](../user_guide/query.md#co-edit--edit-lock), and only the holder releases it.
  <!-- req: query, edit lock, taken -->
- A lock not refreshed for 30 s no longer blocks, so a frozen tab can't hold it forever.
  <!-- req: query, edit lock, lapsed -->
- An editor with the focus refreshes its lock every 10 s.
  <!-- req: query, edit lock, refreshed -->
- A closed tab's lock goes with its channel. <!-- req: query, edit lock, closed tab -->
- A lock request that fails never disturbs the editor, and none is sent without a
  session. <!-- req: query, edit lock, lost post -->

State is in-memory and per-process (like the active-connection session map): a
backend restart drops channels, and the browser reconnects while armed, on the same
id.

## The skill

- The server lists one skill over the MCP Skills extension,
  `skill://queryview/SKILL.md`, serves its text, and names it in its instructions.
  <!-- req: mcp, connect, skill -->
- The listed skill's digest matches the text served.
  <!-- req: mcp, connect, skill digest -->

## Why a param value is matched as the page's text

A [`search`](./dashboard.md#searching-parameters) param's value is not matched at all. For the rest:

A request's param value (`run_dashboard` above, [api.md](./api.md)) is compared with the options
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
