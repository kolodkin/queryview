# Explorer — the classical table navigator

Look through a database's tables and rows without writing SQL. The explorer
(`/explorer`) is where you land once a database is open, next to
[Scripts](./scripts.md) and [dashboards](./dashboard.md) in the corner nav (see
[queryview.md](./queryview.md#landing-page)): a sidebar lists the database's
tables, and clicking one browses its rows. You type no SQL: the page generates
`SELECT * FROM "<table>"` and drives it with the same field select and
order-by select the [dashboard widget](./query.md#fields-selection--ordering) uses,
plus a **Where** box to narrow the rows.

## Browse tables

You can browse tables and page through their rows without typing SQL.

- The sidebar lists the connected database's tables.
  <!-- req: explorer, tables, listed -->
- Each table in the sidebar has its row estimate and size, where the database keeps
  them. <!-- req: explorer, tables, estimates -->
- Picking a table shows its rows and puts the table in the URL.
  <!-- req: explorer, rows, open -->

## What's on the page

```
+------------------------------------------------------------+
| (o) test                       Dashboard Explorer Scripts  |
|                                                            |
| +--------+ +---------------------------------------------+ |
| | Tables | | items (refresh) Limit [100] < Prev Next >   | |
| | events | | +---------------------------------------+   | |
| | items <| | | Fields 2/2 v  Order by v  Where [    ]|   | |
| | users  | | +---------------------------------------+   | |
| |        | |  id | name                                  | |
| |        | |  ...| ...                                   | |
| +--------+ +---------------------------------------------+ |
+------------------------------------------------------------+
```

- Views follow the tables, under a **Views** heading of their own.
  <!-- req: explorer, tables, views -->
- A copy icon copies a table's name without opening the table.
  <!-- req: explorer, tables, copy -->
- The box above the list filters it by part of a name, in any case.
  <!-- req: explorer, sidebar, search -->
- Enter in the filter box opens the first match. <!-- req: explorer, sidebar, enter -->
- A filter that matches no table says so. <!-- req: explorer, sidebar, no match -->
- Dragging the panel's right edge, or ←/→ on it, makes room for long names.
  <!-- req: explorer, sidebar, width -->
- **Reset width** puts the panel back to its default width.
  <!-- req: explorer, sidebar, reset width -->
- The width is kept with the session, over a reload.
  <!-- req: explorer, sidebar, remembered -->
- Panels show *Loading tables…* and *Loading rows…* until the data arrives.
  <!-- req: explorer, rows, loading -->

The sidebar is 256px wide by default and 200–600px when dragged; Home or a
double-click on the edge resets it too. A name that still overflows truncates,
with the full name as a tooltip. The URL (`/explorer?table=<name>`) also holds the
shown columns, sort, condition and graph, so reloads and links land on the same view
([session.md](./session.md#links-carry-the-connection)). A DuckDB folder
connection adds a **Union by name** checkbox beside the heading
([DuckDB folder mode](#duckdb-folder-mode)).

- **Viewport height** — the page fills the window (min 30rem, then the page
  scrolls); the table list and rows grid scroll
  internally, keeping the grid's horizontal scrollbar on screen.
- Without a ready connection the page shows a hint to connect on the Connect
  page first; connection state is shared app-wide (see
  [queryview.md](./queryview.md)).

## Browsing behavior

Selecting a table describes `SELECT * FROM "<table>"` to populate the pickers,
then loads the first page. **Fields** and **Order by** are the query panel's.

- **Fields** hides and shows columns without running the query again.
  <!-- req: explorer, rows, fields -->
- Adding an **Order by** column or flipping its direction re-runs the query at once:
  there is no Run button. <!-- req: explorer, rows, order -->
- **Limit** applies on blur, and **Previous** and **Next** page through the rows.
  <!-- req: explorer, rows, pages -->
- When runs overlap, the rows shown are the newest run's.
  <!-- req: explorer, rows, newest -->
- The ↻ after the table name runs the query again and shows the loader meanwhile.
  <!-- req: explorer, refresh -->
- A re-run keeps the rows on screen, grayed out and not clickable, under a spinner.
  <!-- req: explorer, rows, reload -->
- An open **Order by** menu stays usable during a re-run.
  <!-- req: explorer, rows, reload, menu -->

A refresh stays at the current offset. Columns fit their widest value, capped at 50
characters; longer values scroll inside their cell and get a button opening the
parsed/raw [cell popup](./query.md#long-values).

The **Where** box beside them takes a condition in the connection's own language,
without the word `WHERE`:

- A **Where** condition in SQL (`total > 100`) filters, on Enter, the whole table, not
  just the loaded rows. <!-- req: explorer, where, sql -->
- On Neo4j the **Where** condition is Cypher (`n.source = 'inferred'`), where `n` is the
  node. <!-- req: explorer, where, cypher -->
- The **Where** filter starts at the first page, and paging, **Order by** and
  **Refresh** keep it. <!-- req: explorer, where, kept -->
- Emptying the **Where** box drops its condition. <!-- req: explorer, where, cleared -->
- Picking another table drops the **Where** condition.
  <!-- req: explorer, where, other table -->
- A **Where** condition the database refuses, or one with a line comment (`--`, `//`),
  shows its error, and the earlier rows stay. <!-- req: explorer, where, refused -->
- A filtered page shows its condition, also when its columns fail to load.
  <!-- req: explorer, where, shown -->

A condition from a link [waits for Enter](./session.md#links-carry-the-connection).

The browse SELECT always selects `*`, quoted for the connection's driver; where
each driver's names and estimates come from is in
[specs/explorer.md](../specs/explorer.md#table-listing-per-driver).

## Opened by an agent

- An [agent](./mcp.md) can send an armed tab to the Explorer, onto a table of the
  session's database. <!-- req: explorer, agent -->
- It can open a [linked table](#rows-as-a-graph) on **Graph** or **Side by side**, with a
  row it names already drawn, also one past the first page.
  <!-- req: explorer, agent, graph -->
- **Aggregate view** is yours alone: it is off when an agent opens the page.
  <!-- req: explorer, agent, graph, aggregate view -->
- It can open a [Neo4j label](#neo4j-labels) the same way, naming a node by its id.
  <!-- req: explorer, agent, graph, neo4j -->

Ask for it by what you know: *show me Marco's graph*.

## Neo4j labels

- On a Neo4j connection the sidebar lists the database's node labels, each with its node
  count. <!-- req: explorer, neo4j, labels -->
- Opening a label shows its nodes in a table. <!-- req: explorer, neo4j, nodes -->
- A label page opens with its table on the left and an empty graph on the right, which
  draws a picked node's [neighbourhood](./graph.md#a-nodes-neighbourhood).
  <!-- req: explorer, neo4j, graph -->

The query is ``MATCH (n:`Label`) RETURN n``. Relationship types are not listed;
query them on the [Dashboard page](./query.md#cypher-on-neo4j).

## Rows as a graph

On a Postgres, MySQL or SQLite connection, a table with a primary key that a
foreign key links to another such table, in either direction, shows its rows as
nodes and its foreign keys as relationships, read from the database's catalog:

- A linked table's page opens on **Table**, the usual table, beside **Graph** and **Side
  by side**. <!-- req: explorer, row graph, opens -->
- Once you or an agent chose a view, picking another table or label keeps it.
  <!-- req: explorer, row graph, view kept -->
- Picking a row draws it, the rows it references and the rows that reference it.
  <!-- req: explorer, row graph, pick -->
- Clicking a drawn node adds that row's linked rows the same way, across tables.
  <!-- req: explorer, row graph, click -->
- A row's node is labelled with its table and lists its columns, in the table's order.
  <!-- req: explorer, row graph, node -->
- A relationship points from the referencing row to the referenced one and is named
  after the foreign key constraint. <!-- req: explorer, row graph, relationship -->
- SQLite keeps no foreign key names: a relationship is named after its table and
  columns, `books_author_id_fkey`. <!-- req: explorer, row graph, sqlite name -->
- A table no foreign key links, or without a primary key, keeps the table alone.
  <!-- req: explorer, row graph, table alone -->
- A row that has linked rows, in either direction, carries a small graph icon before its
  first column. <!-- req: explorer, row graph, mark -->
- A row without linked rows has no icon and draws alone.
  <!-- req: explorer, row graph, unlinked -->

A view, and a table whose key is not made of integer or text columns (or uuid on
Postgres), keep the table alone too, and are not drawn as a neighbour either. Only
one schema is read, `public` on Postgres and the selected database on MySQL: a
foreign key to a table elsewhere draws nothing.

The icon appears a moment after the rows; a page whose check fails or times out
shows none. **Aggregate view**, the limits, the note and the errors are those of
[a node's neighbourhood](./graph.md#a-nodes-neighbourhood).

Rows that reference the picked one are found by their foreign key column: on a
large table without an index on it, the fetch runs until it ends or the
[query timeout](./queryview.md#query-timeout) stops it. The shape of what is
fetched is in [specs/explorer.md](../specs/explorer.md#rows-as-a-graph).

## GraphQL fields

- On a GraphQL connection the sidebar lists the API's root query fields.
  <!-- req: explorer, graphql, fields -->
- Picking a field runs a query of its plain values; a field that only wraps a list shows
  the list's rows. <!-- req: explorer, graphql, rows -->
- An API that does not allow introspection shows an error in the sidebar, and its
  queries still run on the [Dashboard page](./query.md#graphql).
  <!-- req: explorer, graphql, refused -->
- A GraphQL field has no **Where** box: GraphQL has no such clause.
  <!-- req: explorer, graphql, no where -->

## REST endpoints

```
+-- Endpoints -----+  +-- /orders ------- Limit [100] < Prev Next > --+
| [Filter 3...   ] |  | region [eu     ] x  sort [newest v] x         |
| /orders        < |  | [+ Add parameter] [Run]                       |
| /orders/{id}     |  | GET /orders?region=eu&sort=ne...      [Copy]  |
| /regions         |  | id  | region | total                          |
+------------------+  +-----------------------------------------------+
```

- On a REST connection the sidebar lists the API's GET endpoints.
  <!-- req: explorer, rest, endpoints -->
- Picking a REST endpoint loads its rows, unless it has a required parameter: then it waits
  for a value and **Run**. <!-- req: explorer, rest, open -->
- **+ Add parameter** lists the endpoint's optional parameters with their types; one with
  allowed values is a dropdown, or suggests them when it takes several.
  <!-- req: explorer, rest, parameters -->
- Where the endpoint has no list of optional parameters, **+ Add parameter** takes a name
  and a value. <!-- req: explorer, rest, parameters, free -->
- **Run** starts again from the first page. <!-- req: explorer, rest, run -->
- **Limit**, **Previous** and **Next** fill the endpoint's paging parameters, and **Next**
  skips no row when the API sends fewer than **Limit**. <!-- req: explorer, rest, paging -->
- An endpoint that pages by cursor shows its first page, with a note and **Next** off.
  <!-- req: explorer, rest, cursor -->
- A column you hide stays hidden on the next pages, and a column first seen there shows.
  <!-- req: explorer, rest, columns -->
- Switching to another connection never sends it the open endpoint's request.
  <!-- req: explorer, rest, switch -->
- **Copy** copies the request, to paste in a dashboard or a script.
  <!-- req: explorer, rest, copy -->
- The address keeps the parameters that ran, so a reload or a link returns to them.
  <!-- req: explorer, rest, link -->
- A REST endpoint has no **Order by** and no **Where** box: both would act on one page
  only. <!-- req: explorer, rest, no where -->

Several values for one parameter are separated by commas.

## Cursor paging

Some GraphQL fields page by cursor: the API hands out an opaque marker for the
next page and cannot jump to a page or go back. On such a result:

- On a cursor-paged result, **Next** fetches the page after this one, and is disabled on
  the last. <!-- req: explorer, cursor, next -->
- On a cursor-paged result, **Previous** is disabled.
  <!-- req: explorer, cursor, previous -->
- On a cursor-paged result, `offset N` reads `cursor …` and the cursor's last 5
  characters, with the whole value on hover; the first page reads `cursor`.
  <!-- req: explorer, cursor, label -->
- On a cursor-paged result, **Refresh**, a new **Limit** and a change of **Order by**
  start again from the first page. <!-- req: explorer, cursor, restart -->
- A field that pages by offset keeps the usual pager.
  <!-- req: explorer, cursor, offset -->

The last 5 characters are the part that changes from page to page.

## DuckDB folder mode

A DuckDB connection whose **Path** is a directory browses the filesystem: the
folders under it are the "databases" (relative paths, `.` being the root) and
the data files in the selected folder are the tables. Connecting lands on the
root; reopening the connection does too.

```
+------------------------------------------------+
| /data/exports/2024                             |  <- full path
| [ Search 3 folders...                        ] |
| [ .. ]                                         |  <- parent, hidden at root
| [ q1 ]                                         |
| [ q2 ]                                         |
| [ archive ]                                    |
| ---------------------------------------------- |
| connections ...  [Disconnect]                  |
+------------------------------------------------+
```

- Connecting to a DuckDB folder lands on the root and lists its files, with no picker.
  <!-- req: explorer, folder, root -->
- The pill reads `<connection> · <folder name>`, with the full path as its tooltip.
  <!-- req: explorer, folder, pill -->
- The pill menu shows the selected folder's full path, its subfolders and, below the
  root, **..**. <!-- req: explorer, folder, menu -->
- Picking a folder in the pill menu enters it. <!-- req: explorer, folder, enter -->
- The sidebar lists the folder's data files, and picking one browses its rows.
  <!-- req: explorer, folder, files -->
- The sidebar is headed **Files** and its filter counts files, not tables.
  <!-- req: explorer, folder, files, wording -->
- Above the files, the sidebar lists the subfolders and, below the root, **..**.
  <!-- req: explorer, folder, sidebar -->
- Picking a folder in the sidebar enters it. <!-- req: explorer, folder, sidebar, enter -->
- A long folder list scrolls by itself, so the files stay in view.
  <!-- req: explorer, folder, sidebar, scroll -->
- The sidebar's filter narrows the subfolders and the files together.
  <!-- req: explorer, folder, sidebar, filter -->
- Beside a selected file's name is its path from the root (`sub/nested.csv.gz`).
  <!-- req: explorer, folder, path -->
- An extension with two or more files also gets a **`*.<ext>`** entry, which browses
  them together. <!-- req: explorer, folder, glob -->
- **Union by name** keeps a column only some of those files have, NULL elsewhere.
  <!-- req: explorer, folder, union -->
- **Max entries** is the most subfolders and files listed per folder, 1000 by default.
  <!-- req: explorer, folder, max entries -->
- A cut list says "More than N files" or "More than N folders".
  <!-- req: explorer, folder, cut list -->
- The **Max entries** limit is kept with the session.
  <!-- req: explorer, folder, max entries, remembered -->
- A dashboard, a link or an agent can select any folder under the root, also one past
  the limit, and none outside it. <!-- req: explorer, folder, reach -->
- A selected folder that is gone falls back to its nearest parent.
  <!-- req: explorer, folder, gone -->
- A root folder that is gone leaves the session disconnected.
  <!-- req: explorer, folder, root gone -->

Data files are named `.parquet`, `.csv`, `.tsv`, `.json`, `.jsonl` or `.ndjson`,
the non-parquet ones also with a `.gz` or `.zst` suffix. The path has a copy
button, for SQL on the query page; a `*.<ext>` entry has none, and a file added
later needs a refresh to join it. **Max entries** takes 1–100000 and ignores a
blank or non-number entry. How files are found and read is in
[specs/explorer.md](../specs/explorer.md#duckdb-folders).

## Why folder mode lists one level at a time

The folder list is read per level, centred on the selected folder, rather than
scanned across the whole tree at connect:

- **The limit trims a view, not reachability.** With a whole-tree scan, a cap
  hides deep folders whenever the tree grows or the cap drops, and a restart
  or a saved dashboard then loses the selected folder. Per level, the selected
  folder is reached by its path, so neither can drop it.
- **Connect costs one directory read** on any root size, instead of a scan
  bounded only by the cap.
- **Checking each step of the path,** not just the final folder, is what keeps
  a symlink partway along (`link` -> `/etc`) from leading outside the root.
- **A missing step stops at the nearest parent** rather than the root, so a
  deleted folder leaves you as close as possible to where you were.
- The cost: the menu re-reads a level on each pick, and an agent listing
  folders without a selection sees only the root's top level.
