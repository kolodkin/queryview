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

<!-- req: browse-tables -->
You can browse tables and page through their rows without typing SQL.

- The connected database's tables are listed, with row estimates where the
  database keeps them.
- Picking a table shows its rows.
- The rows can be ordered by a column, a column hidden, and the rows paged.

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

<!-- req: sidebar -->
- **Sidebar** — the tables of the session's selected database. A DuckDB folder connection adds a **Union by name**
  checkbox beside the heading (see [DuckDB folder mode](#duckdb-folder-mode)).
  ClickHouse, Postgres and MySQL views (materialized ones included) follow
  the tables under a **Views** heading; other drivers list views among the tables.
  Each entry shows the engine's row-count and size estimates under the name
  (e.g. `1.2K rows · 3.4MB`), and a **copy** icon
  that copies the name without opening the table. Row counts abbreviate with K/M/G/T/P at each power of
  1000, byte sizes with KB/MB/GB/TB/PB at each power of 1024; an estimate the
  engine doesn't track (views, a never-analyzed Postgres table) is simply
  omitted. The list refreshes when the active database changes (via the
  connection pill); a selected table that no longer exists is deselected.
  <!-- req: table-search -->
- **Table search** — the box above the list filters it by case-insensitive
  substring of the name; Enter opens the first match.
  <!-- req: sidebar-width -->
- **Sidebar width** — drag the panel's right edge for names too long to fit the
  256px default (200–600px); ←/→ nudge it, Home or a double-click resets, as
  does a **Reset width** button beside the *Tables* heading. A name that still
  overflows truncates, with the full name as a tooltip. The width persists
  with the session.
- **Rows panel** — the selected table's rows. The selection lives in the URL
  (`/explorer?table=<name>`), with the shown columns, sort and condition, so
  reloads and links land on the same view (see
  [session.md](./session.md#links-carry-the-connection)).
- **Viewport height** — the page fills the window (min 30rem, then the page
  scrolls); the table list and rows grid scroll
  internally, keeping the grid's horizontal scrollbar on screen.
  <!-- req: loading -->
- **Loading** — panels show *Loading tables…* / *Loading rows…* rather than
  sitting empty. Re-running a loaded table (paging, a new order-by) keeps its
  rows on screen, dimmed, with a spinner by the table name.
- Without a ready connection the page shows a hint to connect on the Connect
  page first; connection state is shared app-wide (see
  [queryview.md](./queryview.md)).

## Browsing behavior

<!-- req: browse -->
Selecting a table describes `SELECT * FROM "<table>"` to populate the pickers,
then loads the first page. **Fields** and **Order by** are the query panel's,
with the same semantics:

- **Select fields** — client-side column visibility only; no re-run.
- **Order by** — server-side `ORDER BY`; toggling a column or flipping its
  ASC/DESC direction re-runs the query immediately (browsing wants instant
  feedback, so unlike the query panel there is no separate Run button).
  <!-- req: where -->
- **Where** — a condition in the connection's own language, without the word
  `WHERE`: `total > 100` in SQL, `n.source = 'inferred'` in Cypher, where `n` is
  the node. Enter filters the whole table, not just the loaded rows, from the
  first page; paging, **Order by** and **Refresh** keep the condition, and
  emptying the box or picking another table drops it. A condition the database
  refuses shows its error, and the earlier rows stay; one with a line comment
  (`--`, `//`) is refused too. A condition from a link
  [waits for Enter](./session.md#links-carry-the-connection).
  <!-- req: refresh -->
- **Refresh** — the ↻ after the table name re-runs the browse query at the
  current offset; the row loader shows meanwhile.
- **Pagination** — Limit (applies on blur) plus Previous/Next.
- **Long values** — columns fit their widest value, capped at 50 characters;
  longer values scroll inside their cell and get a button opening the
  parsed/raw [cell popup](./query.md#long-values).

The browse SELECT always selects `*`, quoted for the connection's driver; where
each driver's names and estimates come from is in
[overview.md](../architecture/overview.md#table-listing-per-driver).

## Neo4j labels

<!-- req: neo4j-labels -->
On a Neo4j connection the sidebar lists the database's node labels, each with
its node count. Opening a label browses its nodes with
``MATCH (n:`Label`) RETURN n``. Relationship types are not listed; query them
on the [Dashboard page](./query.md#cypher-on-neo4j).

<!-- req: neo4j-graph -->
A label page opens with its table on the left and an empty graph on the
right; picking a node draws its neighbourhood
([graph.md](./graph.md#a-nodes-neighbourhood)).

## Rows as a graph

<!-- req: row-graph -->
On a Postgres, MySQL or SQLite connection, a table with a primary key that a
foreign key links to another such table, in either direction, shows its rows as
nodes and its foreign keys as relationships, read from the database's catalog:

- The page has the **Table**, **Graph** and **Side by side** views of a
  [graph page](./graph.md#graph-results) and opens on **Table**, the usual
  table with **Fields** and **Order by**.
- **Picking a row** draws it, the rows it references and the rows that
  reference it; **clicking a drawn node** adds that row's the same way, across
  tables. **Aggregate** keeps the rows already drawn, as on a
  [label page](./graph.md#a-nodes-neighbourhood). The limits, the note and the errors are those of
  [a node's neighbourhood](./graph.md#a-nodes-neighbourhood).
- A node is labelled with its table and lists its columns. A relationship
  points from the referencing row to the referenced one and is named after the
  foreign key constraint.
- A table no foreign key links, a table without a primary key, a view, and a
  table whose key is not made of integer or text columns (or uuid on Postgres)
  keep the table alone; such a table is not drawn as a neighbour either.
- Only one schema is read, `public` on Postgres and the selected database on
  MySQL: a foreign key to a table elsewhere draws nothing.
- SQLite keeps no foreign key names: a relationship is named after its table
  and columns, `books_author_id_fkey`.

<!-- req: row-graph-mark -->
A row that has linked rows, in either direction, carries a small graph icon
before its first column; it appears a moment after the rows. A row without
one draws alone, and a page whose check fails or times out shows none.

Rows that reference the picked one are found by their foreign key column: on a
large table without an index on it, the fetch runs until it ends or the
[query timeout](./queryview.md#query-timeout) stops it. The shape of what is
fetched is in [api.md](../architecture/api.md#rows-as-a-graph).

## GraphQL fields

<!-- req: graphql-fields -->
On a GraphQL connection the sidebar lists the API's root query fields. Picking
one runs a query of that field's plain values; a field that only wraps a list
shows the list's rows. An API that does not allow introspection shows an error
there, and its queries still run on the [Dashboard page](./query.md#graphql).
There is no **Where** box: GraphQL has no such clause.

## Cursor paging

<!-- req: cursor-paging -->
Some GraphQL fields page by cursor: the API hands out an opaque marker for the
next page and cannot jump to a page or go back. On such a result:

- **Next →** fetches the page after this one, and is disabled on the last.
- **← Previous** is disabled.
- `offset N` reads `cursor …` and the cursor's last 5 characters, the part
  that changes from page to page; hover it for the whole value. The first page
  reads `cursor`.
- **Refresh**, a new **Limit** and a change of **Order by** start again from
  the first page.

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

<!-- req: folder-navigation -->
- **Pill menu** — one level at a time: the selected folder's full path, then
  its subfolders and **..**; picking one enters it, which lists its files in
  the sidebar. The pill reads `<connection> · <folder name>` with the full path
  as its tooltip. Only the selected folder's own subfolders are read, at connect,
  on each pick and when the menu opens; hidden entries and symlinks are skipped.
- **Tables** — files named `.parquet`, `.csv`, `.tsv`, `.json`, `.jsonl` or
  `.ndjson`, the non-parquet ones also with a `.gz` or `.zst` suffix. The
  browse query is the matching reader, e.g. `SELECT * FROM read_csv('items.csv')`.
  An extension with two or more files also gets a **`*.<ext>`** entry (`*.csv`,
  `*.csv.gz`) whose query lists those files, so a file added later needs a
  refresh. Hidden files, symlinks and names with `*`, `?` or `[` are skipped.
- **Path** — beside the selected file's name, its path from the root in small
  type (`sub/nested.csv.gz`) with a copy button, for SQL on the query page.
  A `*.<ext>` entry has none.
  <!-- req: folder-max-entries -->
- **Max entries** — the most subfolders and files listed per folder, default
  1000 (1–100000); a blank or non-number entry is ignored. A cut list says so:
  "More than N files" above the sidebar (its `*.<ext>` entries then read only
  the listed files), "More than N folders" in the pill menu. It only trims
  what a level shows: a folder past it stays reachable by path. Remembered with
  the sidebar width; the server reads it from the session.
- **Selecting by path** — a saved dashboard, an agent or a backend restart can
  select any folder under the root, checked one step at a time: a step that is
  hidden, `.`/`..` or empty refuses the path; one that is missing or a symlink
  ends it there, so a folder that is gone falls back to its nearest parent.
  <!-- req: folder-union-by-name -->
- **Union by name** — adds `union_by_name = true` to `*.<ext>` queries, so a
  column only some files have is kept (NULL elsewhere) rather than dropped.
  Remembered with the sidebar width.
- **Paths** — folder mode opens `:memory:` with `file_search_path` set to the
  root, and queries name files by their path from it, so SQL reads the same
  file whichever folder is selected. Only folders under the root can be
  selected (see **Selecting by path**). **Test** and connecting both refuse a
  root with a comma (DuckDB reads it as a list) or one that cannot be listed;
  after a backend restart, a root that is gone leaves the session disconnected.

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
