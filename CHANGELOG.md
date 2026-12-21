# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
QueryView is still on `0.x.y` versions: a breaking change bumps the minor
version, anything else the patch version.

## [Unreleased]

## [0.1.0] - 2026-12-21

Query text is named `query` instead of `sql`: on a Neo4j connection it is
Cypher.

### Added

- `python -m queryview.upgrade_query_keys`: a one-off command, run with
  QueryView stopped, that rewrites stored dashboards under the new keys and,
  in a synced workspace, commits and pushes each rewrite. It skips a dashboard
  edited locally or behind the remote; that one gets the new keys on its next
  Save. See [storage.md](./docs/architecture/storage.md#renamed-keys).

### Changed

- **Breaking:** the MCP tool `run_sql` is renamed `run_query`.
- **Breaking:** `run_query`, `run_script`, `push_script` and `new_script` take
  `query` instead of `sql`, and `run_script` results carry `query` per
  statement. The old names are not accepted: update agents and prompts.
- **Breaking:** a federated dashboard query entry is
  `{connection, query, database?}`, and a param's `options_sql` is
  `options_query`. Dashboards saved with the old keys still load.
- **Breaking:** `/api/db/execute` takes `{query}` and its results carry
  `query`; `/api/scripts` takes and returns `{name, query}`.
- **Breaking:** the hook function is `query(connection, query, database=None)`;
  a call passing `sql=` by keyword must pass `query=`.
- Script YAML exports write `query:`; a file with `sql:` still imports.
- Upgrade every QueryView sharing a git-sync repo before rewriting it: an
  older one refuses a dashboard with the new keys.

[unreleased]: https://github.com/kolodkin/queryview/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kolodkin/queryview/compare/v0.0.9...v0.1.0
