# Render

How `queryview render` turns results into one HTML file. What a user runs and
sees is in [render.md](../user_guide/render.md). The command is
`backend/queryview/render.py`, the page `render_page.py` and, in the widget bundle,
`frontend/src/core/dashboard/fileHost.ts`.

## Running

The command opens the same store as the app, updating its schema as a start does, and
reads the [environment connections](./connect.md#environment-connections).

- The connection resolves as a [hook's](./hooks.md) does: saved or from the environment,
  a locked or unknown one refused with a one-line message, exit code 1 and no file.
  <!-- req: render, connection, resolved -->
- Each statement runs through the driver's read-only `run_sql`, so a write is a failed
  statement. <!-- req: render, script, read only -->
- One row past the cap is read, to say there were more.
  <!-- req: render, script, cap -->
- The queries of one run share [held connections](./connect.md#held-connections), as a
  session's do, all closed at its end. <!-- req: render, held -->
- The first failed statement is the page's last section, and the command exits with 1. A
  database that cannot be reached is such a failure. <!-- req: render, script, stop -->
- An existing file is replaced; a path that cannot be written is a one-line message and
  exit code 1. <!-- req: render, out, overwritten -->
- The command ends by naming the file and saying that it holds query results in plain
  text. <!-- req: render, out, report -->

## An Explorer page

- The text is a whole URL or its query string; keys the command does not know are
  ignored. <!-- req: render, explorer, url -->
- `--connection` and `--database` win over the text's `connection` and `db`.
  <!-- req: render, explorer, url, options -->
- No `table` or connection, an `order` without a direction, a `field` or `table` that does
  not exist, or a `where` on GraphQL is a one-line message, exit code 1 and no file.
  <!-- req: render, explorer, url, refused -->
- A REST connection is refused the same way, naming scripts instead.
  <!-- req: render, explorer, rest, refused -->
- The condition joins the browse query as in the Explorer, and runs read-only.
  <!-- req: render, explorer, where -->
- A table the table list gives no `key` gets the grid alone.
  <!-- req: render, explorer, key -->
- **Linked rows** is the rows of [`around`](./explorer.md#rows-as-a-graph) for each row, put
  together, so the widget draws them as it does a Neo4j result.
  <!-- req: render, explorer, linked, rows -->
- The GraphQL cap is low since an API may refuse a larger page. A full page, or one with a
  next cursor, says there may be more. <!-- req: render, explorer, graphql, more -->
- A query the database refuses is shown in the page, and the command exits with 1.
  <!-- req: render, explorer, failed -->

## The page

The file holds, in this order, the rows as JSON, a section per statement, and the
dashboard's widget bundle (`widgets.js`). Each grid is a
`<qv-select-view>` whose `query` names its rows in the JSON.

- Rows and statement text are data: none can close the script that holds it or add
  markup. <!-- req: render, page, escaped -->
- The page's Content-Security-Policy allows inline script and style and no network source.
  <!-- req: render, page, policy -->
- Without a built frontend the command says to run `npm run build` and writes nothing.
  <!-- req: render, page, no bundle -->

In a dashboard the widgets post their requests to the parent page, which runs the query.
In a rendered file the bundle answers them in the page, also inside a frame, with the
dashboard host's own code, from the JSON in place of a server.

- A sort compares a column as numbers when all its values are, infinities and long
  integers and decimals included, else as text; NaN is the largest number and null is last.
  <!-- req: render, script, sort, numbers -->
- A reply says whether its page is the last, which a server does not know.
  <!-- req: render, script, last page, reply -->

**Why the widget bundle:** the grid and the graph are then the app's own, with nothing to
keep in step. Tables and SVG written by the server would be smaller and need no script,
but would be a second grid and a second graph layout. A headless browser would need a
browser engine wherever QueryView runs.

**Why not a dashboard [snapshot](./dashboard.md):** a snapshot is the page a browser has drawn,
frozen: no script runs in it, so nothing sorts or pages. The command has no browser to draw
one, and its file stays live. They share the widgets, not the writing.
