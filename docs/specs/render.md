# Render

How `queryview render` turns results into one HTML file. What a user runs and
sees is in [render.md](../user_guide/render.md). The command is
`backend/queryview/render.py`, the page `render_page.py` and `render_host.js`.

## Running

The command opens the same store as the app, updating its schema as a start does, and
reads the [environment connections](./connect.md#environment-connections).

- The connection resolves as a [hook's](./hooks.md) does: saved or from the environment,
  a locked or unknown one refused with a one-line message, exit code 1 and no file.
  <!-- req: render, connection, resolved -->
- Each statement runs through the driver's read-only `run_sql`, so a write is a failed
  statement. <!-- req: render, script, read only -->
- A statement keeps 1,000 rows, and one more is read to say there were more.
  <!-- req: render, script, cap -->
- The first failed statement is the page's last section, and the command exits with 1. A
  database that cannot be reached is such a failure. <!-- req: render, script, stop -->
- An existing file is replaced; a path that cannot be written is a one-line message and
  exit code 1. <!-- req: render, out, overwritten -->
- The command ends by naming the file and saying that it holds query results in plain
  text. <!-- req: render, out, report -->

## The page

The file holds, in this order, the rows as JSON, `render_host.js`, a section per
statement, and the dashboard's widget bundle (`widgets.js`). Each grid is a
`<qv-select-view>` whose `query` names its rows in the JSON.

- Rows and statement text are data: none can close the script that holds it or add
  markup. <!-- req: render, page, escaped -->
- The page's Content-Security-Policy allows inline script and style and no network source.
  <!-- req: render, page, policy -->
- Without a built frontend the command says to run `npm run build` and writes nothing.
  <!-- req: render, page, no bundle -->

In a dashboard the widgets post their requests to the parent page, which runs the query.
`render_host.js` makes this page its own parent, also inside a frame, and answers
them from the JSON. It stops each request there: the widget listens on the same window and would take its own
request for the reply.

**Why the widget bundle:** the grid and the graph are then the app's own, with nothing to
keep in step. Tables and SVG written by the server would be smaller and need no script,
but would be a second grid and a second graph layout. A headless browser would need a
browser engine wherever QueryView runs.
