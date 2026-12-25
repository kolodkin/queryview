# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
QueryView is still on `0.x.y` versions: a breaking change bumps the minor
version, anything else the patch version.

## [Unreleased]

### Added

- A `/connect?new=<type>&name=…` link opens the new-connection form filled
  in, leaving **Host** and **Password** for you to type; the agent's skill
  tells it to open one when asked.
- GraphQL connections: an API's URL with a header secret or OAuth client
  credentials. The Explorer lists root query fields, queries page by their
  declared variables, and mutations run from Scripts. See
  [graphql.md](./docs/architecture/graphql.md).
- `/api/health` reports the running `version`, on the app and the viewer
  server.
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

### Changed

- A new connection under a name already saved asks before replacing it.
- **Breaking:** a connection the agent adds over MCP belongs to no session:
  every tab lists it, and `new_script`, `new_explorer` and `new_dashboard`
  open a tab on it by name. `add_connection` and
  `remove_connection` take no `session_id`.

### Removed

- **Breaking:** the `new_connection` MCP tool. Call `add_connection`, then a
  `new_*` tool naming the connection.

### Fixed

- A Neo4j graph with many labels lists them in the Explorer in one round trip
  per 500 labels, not one per label.
- A hook that prints more than 1 KB no longer fails: its `print` output is
  dropped, as documented.
- A hook's `fetch` stops after 10 s in all; a server sending its answer slowly
  could hold it until the run's 60 s limit.
- After a change of encryption key, a workspace with a git remote no longer
  answers every request with a 500: it works as one without a remote until you
  enter the remote again.

### Security

- **Breaking:** the agent is held to `AGENT_FILE_PATHS` on an armed session's own
  connection too, not only on one it names. On a DuckDB or SQLite file outside
  the list, a DuckDB folder or `:memory:`, `run_query`, `run_script`,
  `run_dashboard`, `push_script`, `push_dashboard` and `open_explorer` are
  refused, and `session_info` names no tables. Before, a script there could even
  `ATTACH` and create another file. List the file or its folder to let the agent
  work on it. See
  [connect.md](./docs/user_guide/connect.md#agent-file-paths).

## [0.1.0] - 2026-12-21

Query text is named `query` instead of `sql`: on a Neo4j connection it is
Cypher. A `;`-separated script is named `script`, and each statement of its
run `statement`.

### Added

- `python -m queryview.migrations.upgrade_query_keys`: a one-off command, run with
  QueryView stopped, that rewrites stored dashboards under the new keys and,
  in a synced workspace, commits and pushes them as one commit. It skips a dashboard
  edited locally or behind the remote; that one gets the new keys on its next
  Save. See [storage.md](./docs/architecture/storage.md#renamed-keys).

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
  agent's push too. See [storage.md](./docs/architecture/storage.md#strict-yaml).
- Upgrade every QueryView sharing a git-sync repo before rewriting it: an
  older one refuses a dashboard with the new keys.

[unreleased]: https://github.com/kolodkin/queryview/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kolodkin/queryview/compare/v0.0.9...v0.1.0
