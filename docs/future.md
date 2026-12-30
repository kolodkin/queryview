# Future

Planned work, highest priority first. Each entry is a proposal, not yet
implemented — the spec lives here until it ships, then moves into the relevant
doc.

## DuckDB file mode: schema picker

A DuckDB connection whose `path` is a `.duckdb` file should navigate like
Postgres: the picker lists the file's schemas (`duckdb_schemas()`, `main`
first, internal ones hidden) as the "databases", and the explorer lists the
tables and views of the picked schema with the estimates the driver already
computes. Same driver and same picker as folder mode (see
[explorer.md](./user_guide/explorer.md)); the `path` decides the mode. Today file mode has
no picker and lists only what `SHOW TABLES` returns.

## Dashboards

- **Unsaved edits survive a reload.** A **New query** draft is kept in the
  [session](./user_guide/session.md); [SQL panel](./user_guide/dashboard.md#the-sql-panel) edits to
  a saved dashboard are not, and are lost on leaving it.
- **Driver scope.** A dashboard's SQL is written for one driver, yet every
  dashboard lists for every connection. An optional driver on the dashboard
  would hide it from sessions on another.
- **Script-created widgets.** The widget bundle loads, and a widget's query is
  kept out of the up-front run, only when the tag is written in the HTML: one
  a script creates is not seen.
- **Snapshots for agents.** An agent building a report from one or more
  dashboards needs their [snapshots](./user_guide/dashboard.md#snapshot) as files. The
  server would render them in a headless browser of its own (the same snapshot
  code, written to a file whose path the tool returns) so no user tab is in
  the loop and reports can be batched or scheduled. Open: a browser engine in
  the server image, and which connection a session with no user behind it
  runs on. Asking a user's armed tab for its snapshot was considered and
  dropped: the HTML is too large to return inline, and it needs that tab open.
- **Tabs that work in a snapshot.** A dashboard's own tabs switch by script,
  so a snapshot freezes on the tab that was open. A built-in `<qv-tabs>`
  that switches without script would work in the file; authors can get the
  same today with radio inputs and `:checked`.

## Git sync

- **Format version in committed files.** Stamp each committed item (a
  dashboard folder, a hook, an export document) with the format version that
  wrote it, so a reader can tell a file from an older QueryView from a broken
  one and name the upgrade it needs.

## Workspace folder code

Refactors that change no behavior beyond error wording.

- **One save, rename and delete for every kind.** `gitsync` holds nine
  functions, three per kind, that differ only in folder, file names and label.
  A per-kind record in `itemfiles` would leave three.
- **One error family for the stores.** The stores raise `KeyError`,
  `ValueError` and `OSError`, and each caller picks its own status, so a broken
  item is a 422, 409 or 502 by route. Errors that carry their status would be
  translated once.
- **One git runner.** `workspaces` runs git by itself to find a local path's
  top folder, without `gitsync`'s timeout or its "git is not installed"
  message. A small module both import would hold the runner.
- **Dashboards on the shared name checks.** `dashboards` repeats the case-twin
  and rename checks that `itemfiles` holds for hooks and scripts. Sharing them
  changes the wording of the errors.

## Deferred

Out of scope by design, not planned yet.

- **Multi-user git sync.** Git sync assumes a single user syncs each
  workspace; multi-user sync needs git pulling or a webhook first.
- **MariaDB.** The MySQL driver targets MySQL only. MariaDB speaks the same
  protocol but lacks `max_execution_time` (it has `max_statement_time`, in
  seconds), so the MySQL driver's connect step fails there. Support would set
  the timeout per server.
