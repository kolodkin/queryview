# Explorer

What the Explorer reads from a database. Browsing is in
[explorer.md](../user_guide/explorer.md).

## Table listing per driver

[`GET /api/db/tables`](./api.md) lists tables through the driver's
`list_tables`.

- The session layer attaches each entry's `query`, the browse SELECT quoted with the
  driver's own identifier quote, so the frontend never guesses dialect quoting.
  <!-- req: explorer, tables, listed, query -->
- A driver with a database picker answers `no-database` until one is selected.
  <!-- req: explorer, tables, listed, no database -->
- Each driver's table names and estimates come from the source in the table below.
  <!-- req: explorer, tables, estimates, drivers -->

Rows and bytes are cheap engine estimates, never a `COUNT(*)` scan, and null
when the engine doesn't track them:

| Driver     | Names                                                       | Estimates |
| ---------- | ----------------------------------------------------------- | --------- |
| ClickHouse | `system.tables` for the selected database (same set as `SHOW TABLES`); `view: true` for the `View`, `MaterializedView`, `LiveView` and `WindowView` engines | `total_rows` / `total_bytes` (null for views) <!-- req: explorer, tables, estimates, drivers, clickhouse --> |
| Postgres   | `pg_class` for the `public` schema, tables and views — what an unqualified name resolves to under the default `search_path`; `view: true` for `relkind` `v`/`m`; other schemas need explicit SQL on the query page | planner's `reltuples` (null until first ANALYZE/VACUUM) / `pg_total_relation_size` <!-- req: explorer, tables, estimates, drivers, postgres --> |
| MySQL      | `information_schema.TABLES` for the selected database; `view: true` for `TABLE_TYPE` `VIEW` / `SYSTEM VIEW` | `TABLE_ROWS` (estimate, null for views) / `DATA_LENGTH + INDEX_LENGTH` <!-- req: explorer, tables, estimates, drivers, mysql --> |
| Neo4j      | the selected database's node labels (`CALL db.labels()`) | node count from the count store, no scan; no size <!-- req: explorer, tables, estimates, drivers, neo4j --> |
| GraphQL    | the API's root query fields that need no argument (no database picker) | none (both null) <!-- req: explorer, tables, estimates, drivers, graphql --> |
| REST       | the GET endpoints of the schema, or those typed (no database picker); each with its `params`, `paging` and `max_limit` ([rest.md](./rest.md#schema)) | none (both null) |
| DuckDB file | `SHOW TABLES` against the file (no database picker)         | `duckdb_tables()`'s `estimated_size` rows; bytes = distinct `pragma_storage_info` blocks × block size (null for views / `:memory:`) <!-- req: explorer, tables, estimates, drivers, duckdb file --> |
| DuckDB folder | the selected folder's data files and `*.<ext>` globs ([folder mode](../user_guide/explorer.md#duckdb-folder-mode)) | rows null (never scanned); bytes = file size, summed for a glob <!-- req: explorer, tables, estimates, drivers, duckdb folder --> |
| SQLite     | `sqlite_master` tables and views (no database picker)        | none — SQLite keeps no estimates (both null) <!-- req: explorer, tables, estimates, drivers, sqlite --> |

## REST requests

- The Explorer builds the request line from the form: values URL-encoded, blank optional
  ones left out, before the paging parameters. <!-- req: explorer, rest, request -->
- A list value is split at its commas and sent as the schema says.
  <!-- req: explorer, rest, request, list -->
- The URL holds each value as `p.<name>=<value>`. <!-- req: explorer, rest, link, url -->

The columns come from the rows: no separate describe request, since an API may count
requests. **Limit** opens at the endpoint's stated maximum when that is under 100.

## DuckDB folders

A DuckDB connection on a folder opens `:memory:` with `file_search_path` set to
the root ([folder mode](../user_guide/explorer.md#duckdb-folder-mode)). One inside
[`AGENT_FILE_PATHS`](./mcp.md#agent-file-paths) sets `allowed_directories` to the root
instead, then turns external access off.

- A listing holds the selected folder, its parents and its own subfolders, never the
  whole tree; hidden entries and symlinks are skipped.
  <!-- req: explorer, folder, menu, one level -->
- A file's browse query is the matching reader, e.g. `SELECT * FROM
  read_csv('items.csv')`, with the compression named.
  <!-- req: explorer, folder, files, reader -->
- Queries name a file by its path from the root, so SQL reads the same file whichever
  folder is selected. <!-- req: explorer, folder, files, from root -->
- In a folder inside `AGENT_FILE_PATHS` they name it by its full path.
  <!-- req: explorer, folder, files, full path -->
- Hidden files, symlinks and names with `*`, `?` or `[` are not listed.
  <!-- req: explorer, folder, files, skipped -->
- A `*.<ext>` entry's query names the listed files one by one, so it never reads a
  skipped or cut one. <!-- req: explorer, folder, glob, named files -->
- The union flag changes only the `*.<ext>` queries.
  <!-- req: explorer, folder, union, globs only -->
- The **Max entries** limit, read from the session, cuts the level shown, never the path
  to the selected folder. <!-- req: explorer, folder, max entries, level -->
- A path is checked one step at a time: a hidden, `..` or empty step refuses it, and a
  symlink or a missing one ends it there. <!-- req: explorer, folder, reach, checked -->
- A rebuilt session whose folder is gone stops at the nearest parent, and its row is
  updated to match. <!-- req: explorer, folder, gone, nearest -->
- A root that is gone is an error, never a new database file in its place.
  <!-- req: explorer, folder, root gone, no file -->

**Why full paths there:** with external access off, DuckDB checks a relative path
before it applies `file_search_path`, and allowing `.` would open the server's
working folder.

## Rows as a graph

What the Explorer draws is in
[explorer.md](../user_guide/explorer.md#rows-as-a-graph).

`POST /api/db/around` answers with columns `n`, `r`, `m`: the shape a Neo4j result
has ([neo4j.md](./neo4j.md)).

- `n` is the row `id` names, and each result row adds one relationship `r` and the row
  `m` at its other end, typed `Node`, `Relationship`, `Node`.
  <!-- req: explorer, row graph, around, shape -->
- A row with no relationship is a single `[n, null, null]`.
  <!-- req: explorer, row graph, around, alone -->
- A node is `{id, labels: [table], properties}`, its properties the row's columns in the
  table's order. <!-- req: explorer, row graph, around, node -->
- A node's `id` is a compact JSON array of the table name and the key values as text, in
  key order, as the row holds them: `["orders","42"]`, also when asked for as `"042"`.
  <!-- req: explorer, row graph, around, node id -->
- A relationship is `{id, type, start, end, properties: {}}`: `type` is the foreign
  key's constraint name, `start` the referencing row, `end` the referenced one.
  <!-- req: explorer, row graph, around, relationship -->
- A foreign key to its own table draws both the row referenced and the rows referencing.
  <!-- req: explorer, row graph, around, self -->
- Every column of a composite key takes part, in the picked row and in its links.
  <!-- req: explorer, row graph, around, composite -->
- Property values are written as `/api/db/query` writes a row's.
  <!-- req: explorer, row graph, around, values -->
- The statements run read-only with identifiers quoted, and no key value is written into
  them as sent. <!-- req: explorer, row graph, around, quoted -->
- `limit` is clamped to 1..300, 300 by default.
  <!-- req: explorer, row graph, around, limit -->
- `{ok:false}` says `invalid node id` (not a JSON array of two or more strings), `no
  such table or key`, `row not found`, or `this connection has no row graph` on any
  other driver; no `id` is a `400`. <!-- req: explorer, row graph, around, refused -->

Only a table with a usable key is a node: a primary key whose columns are all of
the driver's key types.

- `/api/db/tables` gives a table with a usable key its `key` when a foreign key links it
  to another. <!-- req: explorer, row graph, key, listed -->
- A foreign key to or from a table without a usable key is left out.
  <!-- req: explorer, row graph, key, unusable -->
- A partitioned table's foreign key is read once, on the table itself.
  <!-- req: explorer, row graph, key, partitioned -->
- A SQLite file with a virtual table whose module is missing still lists its tables and
  their keys. <!-- req: explorer, row graph, key, virtual -->

Per driver:

- Postgres reads `pg_constraint`; key types `int2`, `int4`, `int8`, `text`,
  `varchar`, `uuid`. A partition's own page draws its rows without relationships.
- MySQL reads `information_schema`; key types the integer ones, signed or
  unsigned, `char` and `varchar`.
- SQLite reads `pragma_table_info` and `pragma_foreign_key_list`, skipping
  virtual tables; key columns of INTEGER or TEXT affinity. A foreign key
  naming no parent column references the parent's primary key.
- Postgres fetches the picked row, then every row one foreign key away in a single
  statement, each as its `row_to_json`: there a number other than an integer
  comes as text and `bytea` as its `\x` hex.
- Postgres and SQLite bind key values. MySQL writes them as hex literals
  (`_utf8mb4 X'31'`): no server setting such as `NO_BACKSLASH_ESCAPES` reads them
  differently, and they take the key column's own collation. An integer key
  matches a whole number only, though MySQL's cast would read `2abc` as 2.

`POST /api/db/linked` takes the node ids of one table's rows:

- The reply holds the ids that `around` would give a relationship, asked in one
  statement however many foreign keys there are.
  <!-- req: explorer, row graph, linked, page -->
- Every column of a composite key is matched.
  <!-- req: explorer, row graph, linked, composite -->
- At most 1000 ids are read. <!-- req: explorer, row graph, linked, cap -->
- No ids, or a table no foreign key links, asks the database nothing.
  <!-- req: explorer, row graph, linked, none -->
- Ids of two tables are an `invalid node id`; the other messages are `around`'s, and no
  `ids` is a `400`. <!-- req: explorer, row graph, linked, refused -->

The page is bound once, with a `UNION` branch per foreign key end.

- The keys are read from the catalog once per database and kept in the server's memory;
  `around` and `linked` use what was kept until the table list (`/api/db/tables`) is
  loaded again. <!-- req: explorer, row graph, catalog -->

A database is its host, port, user and name, or a SQLite file's path.

**Why the keys are cached:** they change only when the schema does, yet every
row click and every page would otherwise read them again, two catalog queries
each time. Reloading the table list, by reopening the Explorer or pressing its
refresh, is when a changed schema is expected to show. Until then a dropped or
altered table can fail the next click with the database's own error.

**Memory:** one entry per database (or SQLite file) opened since the server
started. An entry holds only names: each key's table,
columns and types, and each foreign key's constraint, tables and columns, about
100 to 200 bytes apiece. A database with a thousand tables and as many foreign
keys stays under half a megabyte.

**Why text keys of a few types:** the browser builds the same id from the page
it already shows, so the id must not depend on how the database prints a type.
