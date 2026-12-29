# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
QueryView is still on `0.x.y` versions: a breaking change bumps the minor
version, anything else the patch version.

## [Unreleased]

### Added

- Explorer: on a DuckDB folder connection the sidebar lists **..** and the
  subfolders above the files, so you can walk folders without the pill menu; the
  sidebar filter narrows folders and files together. See
  [explorer.md](./docs/user_guide/explorer.md#duckdb-folder-mode).
- Workspaces: **Local path** and **Subfolder** in the manage panel keep a
  workspace's dashboards, hooks and scripts in a folder of yours, such as your
  project's git repo; the panel shows the folder in use under **Files**.
- Next to the workspace switcher, `↑3` counts the commits a **Sync** has yet
  to push, and a **⚠** opens the notice of a sync left in conflict, with
  **Cancel sync**.
- Workspaces: setting a remote that shares no history with a workspace that
  already has items asks before joining the two; declined, the remote is not
  set.
- A dashboard or hook whose files cannot be read stays in its list with the
  reason; a script stays in its list and gives the reason when opened.
- Connections from environment variables: `QV_CONNECTION_<n>_<FIELD>`
  (`QV_CONNECTION_0_NAME`, `QV_CONNECTION_0_TYPE`, `QV_CONNECTION_0_HOST`, …) define
  connections read at startup and kept in memory only. See
  [connect.md](./docs/user_guide/connect.md#environment-connections).
- `queryview export-env <file>` writes the saved, unlocked connections to a new
  owner-only file as `QV_CONNECTION_` variables, passwords in plain text. See
  [creds.md](./docs/user_guide/creds.md#exporting-connections).
- Explorer: a **Where** box beside **Order by** filters the table's rows by a
  condition you type (`total > 100`, or `n.source = 'inferred'` on Neo4j). The
  URL carries it; opened from a link, it waits for Enter. See
  [explorer.md](./docs/user_guide/explorer.md#browsing-behavior).
- Graph: **Fit** brings the drawing back into view, and captions keep their
  size on screen at any zoom; relationship labels hide below 60% zoom. A
  neighbourhood graph gets an **Aggregate** switch beside the view buttons and
  says **Loading…** while a fetch runs. A node's color skips a label every
  drawn node has, so Neo4j nodes that all carry `Node` differ by type. See
  [graph.md](./docs/user_guide/graph.md#zoom-and-fit).
- `<qv-coverage>`: a dashboard tag drawing how many of a total are filled (a
  bar, the percentage and `311 of 382`), as a `<qv-select-view>` column or
  bound to row 1 of a query. `color` sets the bar's colour.
- A `/connect?new=<type>&name=…` link opens the new-connection form filled
  in, leaving **Host** and **Password** for you to type; the agent's skill
  tells it to open one when asked.
- GraphQL connections: an API's URL with a header secret or OAuth client
  credentials. The Explorer lists root query fields, queries page by their
  declared variables, and mutations run from Scripts. See
  [specs/graphql.md](./docs/specs/graphql.md).
- `/api/health` reports the running `version`, on the app and the viewer
  server.
- Explorer: a Postgres, MySQL or SQLite table whose primary key a foreign key
  links to another table shows its rows as a graph, with **Table**, **Graph**
  and **Side by side** views, and marks the rows that have linked rows. See
  [explorer.md](./docs/user_guide/explorer.md#rows-as-a-graph).
- **Save** (💾) on a session connection's card, an agent's included, keeps it
  as a saved connection under the same name and config
  (`POST /api/db/connections/save`).
- A federated query entry takes `on_error: report`: its failed query or
  connection fails it alone, and the run goes on. It also takes `when: {param,
  has_line}`, which skips it, with no connection opened, unless a line of that
  param's value is the text. The page reads each query's and connection's
  status from `window.queryStatus` and `window.connections`. See
  [dashboard_authoring.md](./docs/user_guide/dashboard_authoring.md#one-tenant-failing).
  An older QueryView refuses a dashboard using them (`unknown key 'when'`):
  upgrade every QueryView sharing a git-sync repo first.
- `<qv-param name multiline>` draws a `text` param as a multi-line box: Enter
  adds a line, and leaving it sends.

### Changed

- **Breaking:** dashboards, hooks and saved scripts are files in the
  workspace's folder, `{data dir}/gitsync/{workspace id}/` or a folder of
  yours set as the workspace's **Local path**, and no longer rows in the
  database. Export each workspace before upgrading and import it after: the
  upgrade drops the rows (steps in `docs/user_guide/export_import.md`,
  "Upgrading to 0.2.0").
- **Breaking:** **Save**, **Rename** and **Delete** commit in a workspace
  whose folder is a git repo and no longer push. A save of an item whose files
  changed on disk since the page loaded it is refused with
  `changed on disk, reload`.
- **Breaking:** **Sync** fetches, merges and pushes the whole workspace. An
  item changed on both sides leaves the git merge open in the workspace's
  folder, to resolve there or to end with **Cancel sync**; the per-dashboard
  conflict list is gone. Changing or clearing a workspace's remote keeps its
  files and history.
- **Restore** writes the chosen revision into the dashboard's files and makes
  no commit; the next **Save** commits it. It also works in a workspace on a
  local path, and no longer fetches.
- The dashboard picker's `not in git` mark is now `not committed`, and
  **Restore** is hidden in a workspace whose folder is no git repo.
- Postgres, MySQL and Neo4j queries reuse a connection held per session
  instead of opening one each, and GraphQL requests share one HTTP client: a
  query no longer pays the connect and TLS round trips. Reads and scripts hold
  separate connections, and nothing a call left behind survives to the next.
  See [connect.md](./docs/specs/connect.md#held-connections).
- Graph: nodes are drawn with a diagonal gradient of their color, and a
  relationship fades from the color of one end to that of the other, on a
  dark gray wash over the page's color.
- Explorer: picking a row of a neighbourhood graph draws its neighbourhood in
  place of what was drawn; turn on **Aggregate** to add to it, as before.
- **Execute** on a federated dashboard re-runs every query, not only the edited
  ones, so the page's statuses cover the whole run.
- A new connection under a name already saved asks before replacing it.
- **Breaking:** a connection the agent adds over MCP belongs to no session:
  every tab lists it, and `new_script`, `new_explorer` and `new_dashboard`
  open a tab on it by name. `add_connection` and
  `remove_connection` take no `session_id`.

### Removed

- **Breaking:** the `new_connection` MCP tool. Call `add_connection`, then a
  `new_*` tool naming the connection.

### Fixed

- Sessions: a tab duplicated, or opened on a named session, right after a
  reload no longer takes the reloaded tab's session.
- A workspace picked while the page is still loading is kept, not reset to the
  session's previous one.
- Explorer: picking a row on a remote Postgres no longer takes a round trip
  per foreign key: every linked row comes back in one statement.
- A page picked in the nav just as the app finished opening is kept, not
  replaced by the landing page.
- A Neo4j graph with many labels lists them in the Explorer in one round trip
  per 500 labels, not one per label.
- A hook that prints more than 1 KB no longer fails: its `print` output is
  dropped, as documented.
- A hook's `fetch` stops after 10 s in all; a server sending its answer slowly
  could hold it until the run's 60 s limit.
- After a change of encryption key, a workspace with a git remote no longer
  answers every request with a 500: it works as one without a remote until you
  enter the remote again.
- A `<qv-param>` on a text value with line breaks shows a multi-line box.
  Leaving the one-line box joined the lines and stored the result.
- A SQLite file that fails to open no longer leaves aiosqlite's worker thread
  to die with "Event loop is closed".

### Security

- **Breaking:** the agent is held to `AGENT_FILE_PATHS` on an armed session's own
  connection too, not only on one it names. On a DuckDB or SQLite file outside
  the list, a DuckDB folder or `:memory:`, `run_query`, `run_script`,
  `run_dashboard`, `push_script`, `push_dashboard` and `open_explorer` are
  refused, and `session_info` names no tables. Before, a script there could even
  `ATTACH` and create another file. List the file or its folder to let the agent
  work on it. See
  [connect.md](./docs/user_guide/connect.md#agent-file-paths).
- The agent's `run_hook` no longer reads DuckDB and SQLite files outside
  `AGENT_FILE_PATHS`: a script's `query()` on such a saved connection is now
  refused, on every one when the variable is unset. **Run now** and scheduled
  hooks still use any saved connection. See
  [specs/mcp.md](./docs/specs/mcp.md#agent-file-paths).

## [0.1.0] - 2026-12-21

Query text is named `query` instead of `sql`: on a Neo4j connection it is
Cypher. A `;`-separated script is named `script`, and each statement of its
run `statement`.

### Added

- `python -m queryview.migrations.upgrade_query_keys`: a one-off command, run with
  QueryView stopped, that rewrites stored dashboards under the new keys and,
  in a synced workspace, commits and pushes them as one commit. It skips a dashboard
  edited locally or behind the remote; that one gets the new keys on its next
  Save. See [specs/storage.md](./docs/specs/storage.md#renamed-keys).

### Changed

- **Breaking:** the MCP tool `run_sql` is renamed `run_query`.
- **Breaking:** `run_query` takes `query` instead of `sql`; `run_script`,
  `push_script` and `new_script` take `script`, and `run_script` results carry
  `statement` per statement. The old names are not accepted: update agents and
  prompts.
- **Breaking:** a federated dashboard query entry is
  `{connection, query, database?}`, and a param's `options_sql` is
  `options_query`. Dashboards saved with the old keys still load, from the
  workspace and from its git-sync repo; a YAML import and an agent's push
  (arguments or a `dir` folder) with them are refused by name.
- **Breaking:** `/api/db/execute` takes `{script}` and its results carry
  `statement`; `/api/scripts` takes and returns `{name, script}`.
- **Breaking:** the hook function is `query(connection, query, database=None)`;
  a call passing `sql=` by keyword must pass `query=`.
- Script YAML exports write `script:`; a file with `sql:` is refused by name.
- **Breaking:** every YAML file QueryView reads is strict: an import
  document, a git-sync folder's `queries.yaml` and `meta.yaml`, a dashboard's
  params and the viewer server's config refuse a key QueryView does not use,
  as `unknown key 'theme'`. A `name` in a `meta.yaml` and a dashboard
  document's top-level `connection`, ignored before, are refused: remove
  them. A param with an unknown key is refused on **Save** and in an
  agent's push too. See [specs/storage.md](./docs/specs/storage.md#strict-yaml).
- Upgrade every QueryView sharing a git-sync repo before rewriting it: an
  older one refuses a dashboard with the new keys.

[unreleased]: https://github.com/kolodkin/queryview/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kolodkin/queryview/compare/v0.0.9...v0.1.0
