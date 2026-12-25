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

- **explorer, tables, listed:** the sidebar lists the connected database's tables.
- **explorer, tables, estimates:** each has its row estimate and size, where the
  database keeps them.
- **explorer, rows, open:** picking a table shows its rows and puts the table in the
  URL.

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

- **explorer, tables, views:** views follow the tables, under a **Views** heading of
  their own.
- **explorer, tables, copy:** a copy icon copies a table's name without opening the
  table.
- **explorer, sidebar, search:** the box above the list filters it by part of a name,
  in any case; Enter opens the first match, and no match says so.
- **explorer, sidebar, width:** dragging the panel's right edge, or ←/→ on it,
  makes room for long names, and **Reset width** goes back to the default.
- **explorer, sidebar, remembered:** the width is kept with the session, over a
  reload.
- **explorer, rows, loading:** panels show *Loading tables…* and *Loading rows…*
  until the data arrives.

The sidebar is 256px wide by default and 200–600px when dragged; Home or a
double-click on the edge resets it too. A name that still overflows truncates,
with the full name as a tooltip. The URL (`/explorer?table=<name>`) also holds the
shown columns, sort and condition, so reloads and links land on the same view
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

- **explorer, rows, fields:** **Fields** hides and shows columns without running the
  query again.
- **explorer, rows, order:** adding an **Order by** column or flipping its direction
  re-runs the query at once: there is no Run button.
- **explorer, rows, pages:** **Limit** applies on blur, and **Previous** and **Next**
  page through the rows.
- **explorer, rows, newest:** when runs overlap, the rows shown are the newest run's.
- **explorer, refresh:** the ↻ after the table name runs the query again and shows
  the loader meanwhile.

A re-run keeps the rows on screen, dimmed, with a spinner by the table name. A
refresh stays at the current offset. Columns fit their widest value, capped at 50
characters; longer values scroll inside their cell and get a button opening the
parsed/raw [cell popup](./query.md#long-values).

The **Where** box beside them takes a condition in the connection's own language,
without the word `WHERE`:

- **explorer, where, sql:** in SQL (`total > 100`), Enter filters the whole table, not just
  the loaded rows.
- **explorer, where, cypher:** on Neo4j it is Cypher (`n.source = 'inferred'`), where `n` is
  the node.
- **explorer, where, kept:** the filter starts at the first page, and paging, **Order by**
  and **Refresh** keep it.
- **explorer, where, cleared:** emptying the box drops the condition.
- **explorer, where, other table:** picking another table drops it.
- **explorer, where, refused:** a condition the database refuses, or one with a line comment
  (`--`, `//`), shows its error, and the earlier rows stay.
- **explorer, where, shown:** a filtered page shows its condition, also when its columns
  fail to load.

A condition from a link [waits for Enter](./session.md#links-carry-the-connection).

The browse SELECT always selects `*`, quoted for the connection's driver; where
each driver's names and estimates come from is in
[overview.md](../architecture/overview.md#table-listing-per-driver).

- **explorer, agent:** an [agent](./mcp.md) can send an armed tab to the Explorer, onto
  a table of the session's database.

## Neo4j labels

- **explorer, neo4j, labels:** on a Neo4j connection the sidebar lists the
  database's node labels, each with its node count.
- **explorer, neo4j, nodes:** opening a label shows its nodes in a table.
- **explorer, neo4j, graph:** a label page opens with its table on the left and an
  empty graph on the right, which draws a picked node's
  [neighbourhood](./graph.md#a-nodes-neighbourhood).

The query is ``MATCH (n:`Label`) RETURN n``. Relationship types are not listed;
query them on the [Dashboard page](./query.md#cypher-on-neo4j).

## Rows as a graph

On a Postgres, MySQL or SQLite connection, a table with a primary key that a
foreign key links to another such table, in either direction, shows its rows as
nodes and its foreign keys as relationships, read from the database's catalog:

- **explorer, row graph, opens:** its page opens on **Table**, the usual table, beside
  **Graph** and **Side by side**.
- **explorer, row graph, pick:** picking a row draws it, the rows it references and the rows
  that reference it.
- **explorer, row graph, click:** clicking a drawn node adds that row's the same way, across
  tables.
- **explorer, row graph, node:** a node is labelled with its table and lists its columns, in
  the table's order.
- **explorer, row graph, relationship:** a relationship points from the referencing row to
  the referenced one and is named after the foreign key constraint.
- **explorer, row graph, sqlite name:** SQLite keeps no foreign key names: a relationship is
  named after its table and columns, `books_author_id_fkey`.
- **explorer, row graph, table alone:** a table no foreign key links, or without a primary
  key, keeps the table alone.
- **explorer, row graph, mark:** a row that has linked rows, in either direction, carries a
  small graph icon before its first column.
- **explorer, row graph, unlinked:** a row without linked rows has no icon and draws alone.

A view, and a table whose key is not made of integer or text columns (or uuid on
Postgres), keep the table alone too, and are not drawn as a neighbour either. Only
one schema is read, `public` on Postgres and the selected database on MySQL: a
foreign key to a table elsewhere draws nothing.

The icon appears a moment after the rows; a page whose check fails or times out
shows none. **Aggregate**, the limits, the note and the errors are those of
[a node's neighbourhood](./graph.md#a-nodes-neighbourhood).

Rows that reference the picked one are found by their foreign key column: on a
large table without an index on it, the fetch runs until it ends or the
[query timeout](./queryview.md#query-timeout) stops it. The shape of what is
fetched is in [api.md](../architecture/api.md#rows-as-a-graph).

## GraphQL fields

- **explorer, graphql, fields:** on a GraphQL connection the sidebar lists the API's
  root query fields.
- **explorer, graphql, rows:** picking a field runs a query of its plain values; a
  field that only wraps a list shows the list's rows.
- **explorer, graphql, refused:** an API that does not allow introspection shows an
  error there, and its queries still run on the
  [Dashboard page](./query.md#graphql).
- **explorer, graphql, no where:** there is no **Where** box: GraphQL has no such clause.

## Cursor paging

Some GraphQL fields page by cursor: the API hands out an opaque marker for the
next page and cannot jump to a page or go back. On such a result:

- **explorer, cursor, next:** **Next** fetches the page after this one, and is
  disabled on the last.
- **explorer, cursor, previous:** **Previous** is disabled.
- **explorer, cursor, label:** `offset N` reads `cursor …` and the cursor's last 5
  characters, with the whole value on hover; the first page reads `cursor`.
- **explorer, cursor, restart:** **Refresh**, a new **Limit** and a change of **Order
  by** start again from the first page.
- **explorer, cursor, offset:** a field that pages by offset keeps the usual pager.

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

- **explorer, folder, root:** connecting lands on the root and lists its files, with
  no picker.
- **explorer, folder, pill:** the pill reads `<connection> · <folder name>`, with the
  full path as its tooltip.
- **explorer, folder, menu:** the pill menu shows the selected folder's full path, its
  subfolders and, below the root, **..**; picking one enters it.
- **explorer, folder, files:** the sidebar lists the folder's data files, and picking
  one browses its rows.
- **explorer, folder, path:** beside a selected file's name is its path from the root
  (`sub/nested.csv.gz`).
- **explorer, folder, glob:** an extension with two or more files also gets a
  **`*.<ext>`** entry, which browses them together.
- **explorer, folder, union:** **Union by name** keeps a column only some of those
  files have, NULL elsewhere.
- **explorer, folder, max entries:** **Max entries** is the most subfolders and files
  listed per folder, 1000 by default; a cut list says "More than N files" or "More
  than N folders".
- **explorer, folder, max entries, remembered:** it is kept with the session.
- **explorer, folder, reach:** a dashboard, a link or an agent can select any folder
  under the root, also one past the limit, and none outside it.
- **explorer, folder, gone:** a selected folder that is gone falls back to its nearest
  parent; a root that is gone leaves the session disconnected.

Data files are named `.parquet`, `.csv`, `.tsv`, `.json`, `.jsonl` or `.ndjson`,
the non-parquet ones also with a `.gz` or `.zst` suffix. The path has a copy
button, for SQL on the query page; a `*.<ext>` entry has none, and a file added
later needs a refresh to join it. **Max entries** takes 1–100000 and ignores a
blank or non-number entry. How files are found and read is in
[overview.md](../architecture/overview.md#duckdb-folders).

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
