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
- **One run per page.** A dashboard loads through one request for its params
  and own queries, then one or more per table widget, and a widget's request
  does not check the sent values against the params' options. One call would
  run everything the page asks for, check the values, and return which params
  each query uses, so a param change re-runs only what depends on it. It would
  also cover the query of a widget a script creates, which today runs up front.
- **Script-created widgets.** The widget bundle loads only when a `<qv-*>`
  tag is written in the HTML: a widget a script creates never loads.
- **Snapshots for agents.** An agent building a report from one or more
  dashboards needs their [snapshots](./user_guide/dashboard.md#snapshot) as files. The
  server would render them in a headless browser of its own (the same snapshot
  code, written to a file whose path the tool returns) so no user tab is in
  the loop and reports can be batched or scheduled. Open: a browser engine in
  the server image, and which connection a session with no user behind it
  runs on. [`queryview render`](./user_guide/render.md) does this today for a
  script's results or a table. Asking a user's armed tab for its snapshot was
  considered and dropped: the HTML is too large to return inline, and it needs
  that tab open.

## Git sync

- **Format version in committed files.** Stamp each committed item (a
  dashboard folder, a hook, an export document) with the format version that
  wrote it, so a reader can tell a file from an older QueryView from a broken
  one and name the upgrade it needs.

## What a link may do

To discuss, as one rule for every place that reads a URL. Today each decides alone:

- **Running on open.** A link switches the connection and database, and opens a table or a
  dashboard, at once; only an Explorer link's `where`
  [waits for Enter](./user_guide/session.md#links-carry-the-connection). Should a link
  from elsewhere ask before it queries anything?
- **`render --explorer`.** It [runs the `where`](./user_guide/render.md#an-explorer-page) at
  once, with a warning in the guide. A flag to allow it was dropped: it gets in the way of
  your own URLs, and an agent would just pass it.
- **What the URL gives away.** A `where` puts data values in the address, so they stay in the
  browser history and go wherever the link is pasted. A short id for a stored view would
  carry none, but works only on the server that stored it.
- **The database's own reach.** Cypher's `LOAD CSV` can send rows to any address the Neo4j server
  reaches. Limiting that on the server covers every link, script and agent; the guide could
  say how.

## Deferred

Out of scope by design, not planned yet.

- **MariaDB.** The MySQL driver targets MySQL only. MariaDB speaks the same
  protocol but lacks `max_execution_time` (it has `max_statement_time`, in
  seconds), so the MySQL driver's connect step fails there. Support would set
  the timeout per server.
