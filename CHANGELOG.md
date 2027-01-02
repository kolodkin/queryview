# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
QueryView is still on `0.x.y` versions: a breaking change bumps the minor
version, anything else the patch version.

## [Unreleased]

### Added

- REST APIs: a **REST API** connection makes each GET endpoint a table. Give it
  the API's OpenAPI or Swagger schema URL, or a base URL and the endpoints to
  list. In the Explorer you fill in the endpoint's parameters instead of writing
  a query, and **Copy** gives the request to paste in a dashboard or a script.
  See [explorer.md](./docs/user_guide/explorer.md#rest-endpoints).
- The agent can open the Explorer on the graph: `open_explorer` and
  `new_explorer` take `view` (`table`, `graph` or `both`) and `row` (the primary
  key of the row to draw first, or a Neo4j node id). See
  [explorer.md](./docs/user_guide/explorer.md#opened-by-an-agent).
- The Explorer's URL holds the graph's view, **Aggregate view** and the last row
  drawn, so a reload or a link opens on them. See
  [session.md](./docs/user_guide/session.md#links-carry-the-connection).

### Changed

- Explorer: picking another table keeps the graph's view you chose, instead of
  going back to **Table**. See [explorer.md](./docs/user_guide/explorer.md#rows-as-a-graph).

## [0.3.0] - 2027-01-01

### Added

- `queryview render` runs a script read-only and writes its results to one HTML
  file that opens without a server, with the app's own grid and graph: an agent
  can show a result inside a chat. `--explorer` takes an Explorer URL instead and
  adds the rows its foreign keys link. See [render.md](./docs/user_guide/render.md).
- Dashboards: `search: true` on a `value` param makes its `<qv-param>` a box
  that suggests matches while you type, for lists too long for a dropdown. It
  shows 10 matches, or the tag's `limit`. An
  older QueryView leaves such a param out, so upgrade every install that reads
  the repo first. See
  [dashboard_authoring.md](./docs/user_guide/dashboard_authoring.md#a-selector-that-searches).
- Graph: a **Rearrange** button beside **Fit** lays out every drawn node afresh.
  See [graph.md](./docs/user_guide/graph.md#graph-results).
- Graph: a **Legend** switch above the legend, on by default, hides and shows
  it. See [graph.md](./docs/user_guide/graph.md#graph-results).
- The agent can add and query a DuckDB folder inside `AGENT_FILE_PATHS`, for
  example to show a Markdown file live in a dashboard. See
  [connect.md](./docs/user_guide/connect.md#agent-file-paths).

### Changed

- **Breaking:** a DuckDB folder inside `AGENT_FILE_PATHS` reaches only its own
  files, in your queries too, and takes full paths: change
  `read_csv('items.csv')` to `read_csv('/data/sales/items.csv')`. Other folders
  are unchanged.
- **Breaking:** a connection the agent adds is always read-only. To let it
  write, give it a connection of yours without **Read-only**.
- **Breaking:** a graph node or relationship that repeats in a REST reply is
  sent once, so a page of paths costs about its distinct nodes. See
  [specs/neo4j.md](./docs/specs/neo4j.md#on-the-wire).
- Graph: a long name no longer widens the legend past 40% of the graph; it is cut,
  and shown whole on hover.
- Explorer: while rows or a picked node's graph reload, what is on screen is
  grayed out and not clickable, under a centered spinner.
- Explorer graph: the **Aggregate** switch is now **Aggregate view**, and decides
  clicks on a drawn node as it does row picks: on adds to the drawing, off
  replaces it. It is grayed out in the **Table** view, where picks follow it as
  it was left.
- Graph: scrolling zooms only after you click the graph; until then it scrolls
  the page. See [graph.md](./docs/user_guide/graph.md#graph-results).
- Graph: a mouse wheel and a trackpad zoom at the same speed, about 15% a mouse
  notch. The wheel was slower, and a trackpad swipe ran to the zoom limit. See
  [graph.md](./docs/user_guide/graph.md#zoom-and-fit).

### Fixed

- Graph: a node no longer opens under the legend, where it could not be clicked.
- Graph: the drawing no longer blanks and jumps for a moment at every click.
- Graph: a click or a pick leaves the nodes that remain where they are, and in the
  Explorer a label keeps its color as other labels come in. See
  [graph.md](./docs/user_guide/graph.md#a-nodes-neighbourhood).
- A read-only DuckDB folder connection, and `run_query`, no longer write a file
  through `EXPLAIN ANALYZE COPY ... TO`, nor does listing a query's fields through a
  statement after the query.
- A script on a DuckDB file no longer crashes the server by logging to a file,
  which is now refused; DuckDB's in-memory log still works. See
  [scripts.md](./docs/specs/scripts.md#duckdb-logging).
- Postgres: a statement that returns rows now works after a script's own
  `BEGIN`; it failed with `cursor cannot be created outside of a transaction`.

### Removed

- **Breaking:** the MCP tool `git_restore`. An agent can still list a
  dashboard's revisions with `git_history`; restore one yourself on the
  dashboard page.

## [0.2.0] - 2026-12-30

### Added

- Workspaces: **Local path** and **Subfolder** keep a workspace's dashboards,
  hooks and scripts in a folder of yours, such as your project's git repo.
- Connections from environment variables, `QV_CONNECTION_<n>_<FIELD>`, read at
  startup and kept in memory only. See
  [connect.md](./docs/user_guide/connect.md#environment-connections).
- `queryview export-env <file>` writes the saved, unlocked connections as
  `QV_CONNECTION_` variables, passwords in plain text. See
  [creds.md](./docs/user_guide/creds.md#exporting-connections).
- GraphQL connections: an API's URL with a header secret or OAuth client
  credentials. See [specs/graphql.md](./docs/specs/graphql.md).
- Explorer: a Postgres, MySQL or SQLite table linked by foreign keys shows its
  rows as a graph, in **Table**, **Graph** and **Side by side** views. See
  [explorer.md](./docs/user_guide/explorer.md#rows-as-a-graph).
- Explorer: a **Where** box filters a table's rows by a condition you type; the
  URL carries it. See
  [explorer.md](./docs/user_guide/explorer.md#browsing-behavior).
- Graph: a legend under **Fit** names the label of each color. See
  [graph.md](./docs/user_guide/graph.md#graph-results).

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

### Removed

- **Breaking:** the `new_connection` MCP tool. Call `add_connection`, then a
  `new_*` tool naming the connection.

### Security

- **Breaking:** the agent is held to `AGENT_FILE_PATHS` on an armed session's
  own connection too. On a DuckDB or SQLite file outside the list, its query,
  script, dashboard and explorer tools are refused. See
  [connect.md](./docs/user_guide/connect.md#agent-file-paths).
- The agent's `run_hook` no longer reads DuckDB and SQLite files outside
  `AGENT_FILE_PATHS`. See [specs/mcp.md](./docs/specs/mcp.md#agent-file-paths).

### Fixed

- ClickHouse: a query that runs past **Timeout** says `query timed out after
  <n>s`, no longer `connection timed out`.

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

[unreleased]: https://github.com/kolodkin/queryview/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/kolodkin/queryview/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/kolodkin/queryview/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/kolodkin/queryview/compare/v0.0.9...v0.1.0
