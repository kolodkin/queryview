# `queryview render` design

## Intent

An agent can show a query's result inside a chat: one command writes a
self-contained HTML page that looks like QueryView, and the agent publishes it
(for example as an artifact). No server, tab or session is involved.

```
uvx queryview render --script "select ..." --connection sales [--database db] --out result.html
uvx queryview render --explorer "table=books&connection=sales&where=price > 10&order=price:desc&field=title&field=price" --out books.html
```

`--explorer` was added after `--script` was approved, and is the plan's last feature
task, so it can be dropped without touching the rest.

## Behavior

- **Arguments:** exactly one of `--script` and `--explorer`, and `--out`. `--connection` is
  required unless the `--explorer` string names one; `--database` is optional.
- **The `--explorer` string** is what the Explorer's own URL holds after `?`, or that whole
  URL pasted: `table`, `connection`, `db`, `where`, `order` (`column:asc` or `column:desc`,
  repeatable) and `field` (repeatable). `--connection` and `--database` win over it. Other
  keys are ignored.
- **Connection:** a saved one or a `QV_CONNECTION_` one, by name, on `--database`, else
  the one a hook would use. A locked connection is refused.
- **`--script`:** each statement is a heading with its text, then its grid, its status or
  its error. Neo4j nodes and relationships open on **Graph**.
- **`--explorer`:** the table's first rows as a grid, filtered and sorted by the database
  and holding only the `field` columns, if any. On Postgres, MySQL and SQLite, when a
  foreign key links the table, **Linked rows** follows: the first 50 of those rows, with
  all their columns and up to 20 linked rows each, as a graph. Clicking a node does not fetch more.
- **Read-only:** every statement runs read-only; there is no flag to allow writes.
- **Rows:** at most 1,000 per statement or table, with a note when there were more.
  Paging, sorting and **Download CSV** work on the rows in the file.
- **Failures:** the script stops at its first failed statement, the file is still written,
  and the exit code is 1. A bad connection, table, `field` or `order`, or a path that cannot be written, is a one-line
  message and exit code 1, with no file written. A usage error exits with 2.
- **`--out`** is overwritten, so an agent can render again.
- **Ending:** the command prints the path, the size, and that the file holds query results
  in plain text.

## Constraints

- The page makes no network request. A Content-Security-Policy meta tag enforces it.
- Query results and statement text are untrusted: neither can add markup or script.
- No new dependency and no change to the frontend or its build.

## Approaches

- **Inline the widget bundle (picked by the user).** The page holds `widgets.js`, the rows
  as JSON, and a short script that answers the widgets from those rows. The grid and graph
  are the app's own. Cost: about 780 KB a file, and the page runs script.
- **Static HTML and SVG from Python.** Small and script-free, but a second grid and a second
  graph layout to keep in step with the app.
- **Separate `--where`, `--order-by` and `--fields` flags** for `--explorer`. Easier to type,
  but a second spelling of what the Explorer's URL already says. The URL form lets a person
  paste the page they are looking at.
- **A headless browser in the server** (`docs/future.md`, "Snapshots for agents"). Exact, but
  needs a browser engine wherever QueryView runs. It stays the idea for dashboards.

## What the prototype showed

Checked with made-up data in Chromium, opened from disk: grid, paging, **Side by side**, the
foreign-key graph, CSV, a cell holding `</script>`, and the policy, with no console error
and no frontend change. Three findings shape the build:

- The page is its own parent frame, so a widget hears its own request and takes it for the
  reply. The answering script must run first and stop each request from going further.
- The widget's table is only about 5 rows tall on a plain page. The page adds a style to
  each widget's shadow root to let it grow to the widget's limit.
- Scripts cap rows at 100, so `render` passes its own cap of 1,000.

Not checked: the file opened as a published artifact (script, and the CSV download
in its sandbox), and sorting.

## Non-goals

Publishing the file, rendering dashboards, writes, and SQL script results as a graph. The last
is built on its own branch. It sends a plan beside the rows, which the page turns into a
graph, so `render` needs a follow-up that does the same once both are on `main`.

## Risk

The command opens the same store as the app and brings its schema up to date, as
`export-env` does. A newer `uvx` version can therefore upgrade the store under an older running
server.

## Left to the builder

Page colors and spacing, and the exact wording of notes the plan does not fix.
