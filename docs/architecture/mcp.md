# MCP tools and channels

The MCP tools and the channel they push through. Connecting an agent and arming a session are in [mcp.md](../user_guide/mcp.md).

## Tools

Every tool acts on a browser session: a [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) of the agent's own, or one
you [armed](../user_guide/mcp.md#arming-a-session).

- `session_info(session_id)` — what the session is on: `{ok, connected,
  connection, type, read_only, database, databases, workspace, tables: [{name, …}]}`,
  the starting point for schema discovery.
  - **mcp, session, info:** `session_info` names the session's connection, database and
    workspace, and lists the selected database's tables.
  - **mcp, session, info, read only:** it carries the connection's
    [read-only](../user_guide/connect.md#read-only-connections) setting.
  - **mcp, session, info, disconnected:** a disconnected session answers with no tables,
    and an unknown one is an error.
- Connections ([access rule](../user_guide/connect.md#session-connections)):
  `list_connections(session_id)`, `list_databases(session_id, connection?)`,
  `add_connection(name, type, config)` and `remove_connection(name)`.
  - **connect, agent, use, listed:** `list_connections` tags each connection with
    `scope`, `created_by`, `active`, `read_only` and
    [`reachable`](#agent-file-paths), and returns the allowed `file_paths`.
  - **connect, agent, use, databases:** `list_databases` lists the databases of each
    listed connection, or of `connection` only; one that fails carries its error
    without failing the rest.
  - **connect, agent, add, kinds:** `add_connection` adds a ClickHouse, Postgres,
    MySQL, Neo4j or GraphQL connection, or a reachable DuckDB or SQLite one, in
    memory only.
  - **connect, agent, add, any session:** it takes no session: every session resolves
    the connection by name, so a `new_*` tool opens a tab on it.
  - **connect, agent, add, refused:** `add_connection` refuses a taken name, an unknown
    type and a config the driver refuses.
  - **connect, read only, agent, script:** `read_only: true` in `config` makes the
    connection [read-only](../user_guide/connect.md#read-only-connections).
  - **connect, agent, remove, own:** `remove_connection` works only on the agent's own,
    and disconnects every session on it.
  - **connect, agent, refresh, message:** an add or remove tells every armed tab to
    refresh its connection lists.
  - **connect, open, unknown:** an unknown name's error lists the available ones.
- Agent tabs: `new_script`, `new_dashboard`, `new_hook` and `new_explorer`
  take `session_name` and otherwise their push tool's arguments. The agent's connection
  rules apply.
  - **mcp, tab, opens, connection:** each creates the
    [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs), opens its `connection`
    and `database` when given, pushes, and returns the link at the origin the agent
    reached the server on.
  - **mcp, tab, opens, refused:** a blank `session_name`, a refused connection or a
    refused push leaves no tab and returns the refusal; so does a push that crashes.
- `run_query(session_id, query, limit?=1000, connection?, database?)` returns
  `{ok, database, columns, types, rows, truncated}` to the agent, values typed as
  the driver returns them. Page with your own `LIMIT`/`OFFSET`. `connection` and
  `database` follow a [federated](#federated-drafts) entry's rules.
  - **query, agent, session:** `run_query` runs on the session's connection and
    database.
  - **query, agent, named connection:** `run_query` on a `connection` it names
    leaves the session's own as it is.
  - **query, agent, as written:** `run_query` runs one read-only statement as
    written, so `DESCRIBE`, `SHOW` and `EXPLAIN` work.
  - **query, agent, read only:** `run_query` refuses a statement that writes, a
    file included ([scripts.md](../user_guide/scripts.md#file-writes)).
  - **query, agent, truncated:** `truncated` means rows past `limit` were
    dropped.
  - **query, agent, not connected:** `run_query` fails with `not connected` on a
    disconnected session.
  - **query, agent, unknown session:** `run_query` fails on a session id it does
    not know.
  - **query, agent, time limit:** `run_query` stops after 60 s, server-side too
    ([MySQL: a `SELECT` only](../user_guide/queryview.md#query-timeout)).
  - **query, agent, query id:** a ClickHouse error names the `query_id` to look up
    in `system.query_log`.
- `run_script(session_id, script, connection?, database?)` returns `{ok,
  database, results: [{statement, ok, status, message, columns, types, rows,
  truncated, elapsed_ms}]}` to the agent, on a target chosen as `run_query`'s,
  **writes included** unless the connection is
  [read-only](./overview.md#read-only-connections).
  - **scripts, agent, run, each statement:** `run_script` returns one result per
    statement run; `columns`, `types` and `rows` are null for a statement without
    rows.
  - **scripts, agent, run, stops:** `run_script` stops at the first failure.
  - **scripts, agent, run, refused:** `run_script` fails on a blank script, and with
    `not connected` on a disconnected session.
  - **scripts, agent, run, named connection:** `run_script` on a `connection` it
    names leaves the session's own as it is.
- `push_script(session_id, script, run?=false)` replaces the Scripts editor's
  text and returns `{ok, message, database}`; the browser navigates there and,
  with `run`, runs it all (results stay in the browser).
  - **scripts, agent, push, delivered:** `push_script` puts the script on the armed
    session's channel, `run` with it.
  - **scripts, agent, push, refused:** a push fails for an unknown id, a held lock
    (`blocked, user editing`), or a session whose Scripts page can't open yet
    (`not connected`, `select a database first`).
- `open_explorer(session_id, table?)` —
  send the browser to the session's [Explorer](../user_guide/explorer.md), on
  `table` when given. Returns `{ok, message, database}`.
  - **explorer, agent, missing:** a table the database doesn't list is refused before
    anything is pushed, unless the list was cut at its limit.
  - **explorer, agent, push:** it pushes the table's name, or none, to the armed tab.
- `push_dashboard(session_id, html?, queries?, params?, name?, dir?)` — push a
  dashboard **draft**; the browser navigates to it and renders it. Returns
  `{ok, pushed, message, database}`. See
  [dashboard_authoring.md](../user_guide/dashboard_authoring.md).
  - **dashboard, agent, push, draft:** it stores nothing and carries no connection: the
    draft runs on whichever session views it.
  - **dashboard, agent, name, saved only:** without `name` the push is an unnamed draft;
    `name` selects a saved dashboard to [edit](../user_guide/mcp.md#naming-and-saving),
    one `list_dashboards` returns, and any other is refused.
  - **dashboard, agent, push, not connected:** on a disconnected session it fails with
    `not connected` and pushes nothing, unless the draft is
    [federated](#federated-drafts).
  - **dashboard, agent, folder, own files, refused:** `dir` reads the draft from
    [a folder](../user_guide/dashboard_authoring.md#pushing-from-a-folder) instead of
    `html` and `queries`; a relative path, a folder in the data directory, a symlink
    or a malformed file is refused with the reason.
  - **dashboard, agent, folder, params, inline:** inline `params` win over the folder's,
    an empty list included.
  - **dashboard, agent, folder, name, unknown key:** a `name` in the folder's `meta.yaml` is an
    unknown key, and refused.

  The symlink check runs just before the read, so it does not hold against a
  process on the server's machine that swaps a file for a link in between.
- `run_dashboard(session_id, queries?, params?, values?, dir?, limit?=100,
  connection?, database?)` — run a draft's queries as the page would, returning
  `{ok, database, results, meta, params}` to the agent, `results` in the
  `window.queries` shape. Nothing reaches the browser.
  - **dashboard, agent, run, values:** `values` are substituted into the queries'
    [placeholders](../user_guide/dashboard_authoring.md#dashboard-parameters); a param
    without a value, or with one its options don't offer, takes its default.
  - **dashboard, agent, run, typed:** a number or boolean value is read as its text
    (`2`, `true`); see [why](#why-a-param-value-is-matched-as-the-pages-text).
  - **dashboard, agent, run, params:** a query waiting on a choice is left out, and an
    `each` param's runs once per option.
  - **dashboard, agent, run, limit:** it returns at most `limit` rows a query, 1 to 1000.
  - **dashboard, agent, run, folder:** `dir` reads the queries and params from a folder,
    which needs no HTML; `dir` with `queries` is refused.
  - **dashboard, agent, run, blank:** a blank query is skipped, and a call with none to
    run is refused.
  - **dashboard, agent, run, failed:** it stops at the first failing query, whose name
    opens the `message`, and still returns `params`.
  - **dashboard, agent, run, read only:** a query that writes fails.
  - **dashboard, agent, run, timeout:** a run stops after 60s.
  - **dashboard, agent, run, named connection:** with `connection` an unfederated draft
    runs there, and the session is not switched; a federated one is refused.
- `push_hook(session_id, script?, every?, env?, name?, dir?)` — push a
  [hook](../user_guide/hooks.md) **draft**; the browser navigates to `/hooks`
  and shows it unsaved. Returns `{ok, pushed, message}`.
  - **hooks, agent, new, script:** without `name` it is an unnamed draft and needs a
    `script`.
  - **hooks, agent, change, saved:** `name` selects a saved hook to edit, any other is
    refused, and what the push leaves out keeps the saved value.
  - **hooks, agent, folder:** `dir` reads `hook.py` and an optional `meta.yaml` (`every`,
    `env`) from a folder; inline values win.
  - **hooks, agent, folder, refused:** `dir` with `script`, a relative path, or a folder
    without `hook.py` is refused.
  - **hooks, agent, refused:** a field breaking a hook's rule refuses the push.
- `run_hook(session_id, script?, env?, dir?)` — run a hook once, as **Run
  now** does, returning `{ok, value}` or `{ok: false, message}` to the agent; `dir` as for
  `push_hook`. Nothing reaches the browser.
- `list_dashboards()` — list saved dashboards: `{dashboards: [{name, updated_at}]}`.
- `list_hooks()` — list saved hooks: `{hooks: [{name, every, updated_at}]}`.
  - **hooks, agent, listed:** `list_hooks` lists the session's workspace, without the
    scripts.
- `git_history` / `git_restore` — list and restore a saved dashboard's
  versions in [workspace git](../user_guide/gitsync.md); only the user's Save commits.
  - **gitsync, agent, tools:** these two are the only git tools: none commits.
  - **gitsync, agent, workspace:** they work in the session's workspace, or the fallback
    one without a session.
  - **gitsync, agent, refused:** they serve dashboards only, and fail with the reason in a
    workspace without a remote.

A pushed dashboard's queries run through the browser's own `/api/runqueries`
and `/api/db/query` calls; the push layer never talks to a database.

## Federated drafts

Both dashboard tools take a query as SQL or as a
[federated](../user_guide/dashboard_authoring.md#federated-dashboards)
`{connection, query, database?}` map. A pushed page's script can send
`window.queries` anywhere, so either tool reads data, and a named connection
obeys the agent's [connection rules](#tools).

- **dashboard, agent, federated, malformed:** a malformed entry or a mixed dashboard is
  refused before anything runs.
- **dashboard, agent, federated, run:** a federated `run_dashboard` needs a known session
  but no session connection; it adds `connections` and has a null `database`.
- **dashboard, agent, federated, push:** `push_dashboard` takes a federated draft, from
  `dir` too, on a disconnected session.
- **dashboard, agent, federated, unknown:** a connection `list_connections` does not show
  is `unknown connection "warehouse"`: it fails the query, or refuses the push naming
  the first query or param that names it, whatever its `on_error` or `when`.
- **dashboard, agent, federated, unreachable:** an [unreachable](#agent-file-paths)
  connection is refused the same way.
- **dashboard, agent, federated, unknown session:** a run on an unknown session answers
  `unknown session`, and a push `not connected`.

**Why a push ignores `on_error` and `when`:** the page runs in the user's tab, which
may have unlocked what the agent may not reach.

## Agent file paths

A DuckDB or SQLite connection is **reachable** by the agent only when its file
lies inside an entry of
[`AGENT_FILE_PATHS`](../user_guide/connect.md#agent-file-paths). An unreachable one is
refused with `the agent may use only …`:

- **connect, files, paths, named:** a tool that names it, a dashboard query's `connection`
  included, is refused.
- **connect, files, paths, session:** an armed session that is on it is refused the same
  way: `run_query`, `run_script`, an unfederated `run_dashboard`, `push_script`,
  `push_dashboard` and `open_explorer`, whoever opened the connection.
- **connect, files, paths, session, info:** `session_info` names it, marked
  `reachable: false`, with no databases or tables.
- **connect, files, paths, hook:** a `query()` in a `run_hook` script is refused the same
  way, as an error raised in the script.
- **connect, files, paths, resolved:** a file counts as inside an entry, a folder or the
  file itself, with its symlinks resolved; an unset variable has no entries.
- **connect, files, paths, own data:** a file in QueryView's data folder never is,
  since its `db.sqlite` holds the connections and their locks.
- **connect, files, paths, folder:** a DuckDB folder and `:memory:` never are; every
  other driver always is.
- **connect, files, paths, listed:** the listings show an unreachable connection, marked
  `reachable: false`, without opening it.
- **connect, files, paths, moved:** the check runs at each use, the agent's own
  connections included, so a file moved out of the paths is refused again.
- **connect, files, attach, vacuum:** a SQLite file inside the paths refuses `ATTACH`
  and `VACUUM INTO` in every script.

Nothing reaches past the file: a DuckDB file connection runs with external access
off ([creds.md](../user_guide/creds.md#duckdb)).

**Why a DuckDB folder stays out:** its data files need external file access,
and DuckDB cannot scope that access to the folder.

## Security

**Locked connections keep the agent out.** While a session is on a saved
connection the user [locked](../user_guide/connect.md#locked-connections) behind a
passphrase:

- **connect, lock, agent, tools:** `run_query`, `run_script`, an unfederated
  `run_dashboard`, `push_script`, `push_dashboard`, `open_explorer` and a `new_*`
  tool naming it refuse with `connection is locked`, and name no database.
- **connect, lock, agent, session info:** `session_info` reports only that it is
  locked, with no name, type, database or tables.
- **connect, lock, hidden, lists:** `list_connections` and `list_databases` leave it
  out.
- **connect, lock, hidden, unknown:** a dashboard query naming it reads as `unknown
  connection`, never `locked`, also when it was locked mid-run.

REST calls without the tab's unlock token are refused too, so copying a session id
into `/api/db/query` gets the agent nowhere.

`list_dashboards`, `git_history` and `git_restore` work on the workspace,
never on a connection, so the lock does not reach them.

**Arming is the gate, not the id.**

- **mcp, arm, disarm, refused:** disarming closes the channel, and any later push fails
  with `unknown or inactive session`, as one to an unknown id does.

The id is stable across refreshes
and re-arms, so the command you copy stops changing under you; equally, an id
you have shared stays usable whenever that session is armed.

## The agent channel

When armed, the browser opens an SSE stream
(`GET /api/remote/events?session=<id>`); the backend registers an in-memory
channel **keyed by that session's id** (see [session.md](../user_guide/session.md)).
The push tools enqueue onto that channel; the SSE stream delivers the payload
and the page renders it.

- **mcp, push, delivered:** a push to an armed session's id reaches the page as it was
  sent.
- **mcp, push, database:** the tools read the session's database and workspace from its
  row: the browser reports nothing.
- **mcp, tab, link, queued:** a push to a
  [tab](../user_guide/mcp.md#let-the-agent-open-its-own-tabs) nobody has opened yet
  answers `queued for the tab`, and arming delivers what is queued, in order.
- **mcp, tab, link, dropped:** the queue of a tab that never comes is dropped after a
  minute.
- **query, edit lock, taken:** any push is refused while the human holds the session's
  [edit lock](../user_guide/query.md#co-edit--edit-lock), and only the holder releases
  it.
- **query, edit lock, lapsed:** a lock not refreshed for 30 s no longer blocks, so a
  frozen tab can't hold it forever; an editor refreshes it about every 10 s.
- **query, edit lock, lost post:** a lock request that fails never disturbs the editor,
  and none is sent without a session.

State is in-memory and per-process (like the active-connection session map): a
backend restart drops channels, and the browser reconnects while armed, on the same
id.

## The skill

- **mcp, connect, skill:** the server lists one skill over the MCP Skills extension,
  `skill://queryview/SKILL.md`, serves its text, and names it in its instructions; the
  listed digest matches the text.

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
