# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
QueryView is still on `0.x.y` versions: a breaking change bumps the minor
version, anything else the patch version.

## [Unreleased]

## [0.2.0] - 2026-12-29

### Added

- Workspaces: **Local path** and **Subfolder** keep a workspace's dashboards,
  hooks and scripts in a folder of yours, such as your project's git repo.
- Next to the workspace switcher, `↑3` counts unpushed commits, and **⚠** opens
  the notice of a sync left in conflict, with **Cancel sync**.
- Setting a remote that shares no history with a workspace's items asks before
  joining the two.
- A dashboard, hook or script whose files cannot be read stays in its list,
  with the reason.
- Connections from environment variables, `QV_CONNECTION_<n>_<FIELD>`, read at
  startup and kept in memory only. See
  [connect.md](./docs/user_guide/connect.md#environment-connections).
- `queryview export-env <file>` writes the saved, unlocked connections as
  `QV_CONNECTION_` variables, passwords in plain text. See
  [creds.md](./docs/user_guide/creds.md#exporting-connections).
- Explorer: a **Where** box filters a table's rows by a condition you type; the
  URL carries it. See
  [explorer.md](./docs/user_guide/explorer.md#browsing-behavior).
- Explorer: a Postgres, MySQL or SQLite table linked by foreign keys shows its
  rows as a graph, in **Table**, **Graph** and **Side by side** views. See
  [explorer.md](./docs/user_guide/explorer.md#rows-as-a-graph).
- Graph: **Fit**, captions that keep their size at any zoom, an **Aggregate**
  switch on a neighbourhood graph, and node colors that skip a label every
  node has. See [graph.md](./docs/user_guide/graph.md#zoom-and-fit).
- GraphQL connections: an API's URL with a header secret or OAuth client
  credentials. See [specs/graphql.md](./docs/specs/graphql.md).
- `<qv-coverage>`: a dashboard tag drawing how many of a total are filled.
- `<qv-param name multiline>` draws a `text` param as a multi-line box.
- A federated query entry takes `on_error: report` and `when: {param,
  has_line}`, and the page reads statuses from `window.queryStatus` and
  `window.connections`. An older QueryView refuses such a dashboard: upgrade
  every QueryView sharing a git-sync repo first. See
  [dashboard_authoring.md](./docs/user_guide/dashboard_authoring.md#one-tenant-failing).
- A `/connect?new=<type>&name=…` link opens the new-connection form filled in.
- **Save** (💾) on a session connection's card keeps it as a saved connection.
- `/api/health` reports the running `version`.

### Changed

- **Breaking:** dashboards, hooks and saved scripts are files in the
  workspace's folder, no longer rows in the database. Export each workspace
  before upgrading and import it after: the upgrade drops the rows. See
  `docs/user_guide/export_import.md`, "Upgrading to 0.2.0".
- **Breaking:** **Save**, **Rename** and **Delete** commit in a workspace whose
  folder is a git repo and no longer push. A save of an item changed on disk
  since the page loaded it is refused with `changed on disk, reload`.
- **Breaking:** **Sync** fetches, merges and pushes the whole workspace. A
  conflict leaves the git merge open in the folder, to resolve there or end
  with **Cancel sync**; the per-dashboard conflict list is gone.
- **Breaking:** a connection the agent adds over MCP belongs to no session:
  every tab lists it, and `add_connection` and `remove_connection` take no
  `session_id`.
- **Restore** writes the chosen revision into the dashboard's files and makes
  no commit; the next **Save** commits it.
- The dashboard picker's `not in git` mark is now `not committed`.
- Postgres, MySQL and Neo4j queries reuse a connection held per session, and
  GraphQL requests share one HTTP client. See
  [connect.md](./docs/specs/connect.md#held-connections).
- Graph: nodes are drawn with a gradient of their color, and a relationship
  fades from one end's color to the other's.
- Explorer: picking a row of a neighbourhood graph replaces what was drawn;
  **Aggregate** adds to it, as before.
- **Execute** on a federated dashboard re-runs every query.
- A new connection under a name already saved asks before replacing it.

### Removed

- **Breaking:** the `new_connection` MCP tool. Call `add_connection`, then a
  `new_*` tool naming the connection.

### Fixed

- A tab duplicated, or opened on a named session, right after a reload no
  longer takes the reloaded tab's session.
- A workspace or page picked while the app is still loading is kept.
- Explorer: picking a row on a remote Postgres fetches every linked row in one
  statement, and a Neo4j graph's labels are listed 500 per round trip.
- A hook that prints more than 1 KB no longer fails, and its `fetch` stops
  after 10 s in all.
- After a change of encryption key, a workspace with a git remote no longer
  answers every request with a 500.
- A `<qv-param>` on a text value with line breaks shows a multi-line box.
- A SQLite file that fails to open no longer ends with "Event loop is closed".

### Security

- **Breaking:** the agent is held to `AGENT_FILE_PATHS` on an armed session's
  own connection too. On a DuckDB or SQLite file outside the list, its query,
  script, dashboard and explorer tools are refused. See
  [connect.md](./docs/user_guide/connect.md#agent-file-paths).
- The agent's `run_hook` no longer reads DuckDB and SQLite files outside
  `AGENT_FILE_PATHS`. See [specs/mcp.md](./docs/specs/mcp.md#agent-file-paths).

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

[unreleased]: https://github.com/kolodkin/queryview/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/kolodkin/queryview/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/kolodkin/queryview/compare/v0.0.9...v0.1.0
