# Neo4j support

## Intent

QueryView connects to SQL databases only. This adds Neo4j as a sixth
connection type, so a graph database can be queried, browsed, scripted and put
on dashboards like the others, and so a result that holds nodes and
relationships can be seen as a graph, not only as rows.

Tests and evaluation run against the latest Neo4j Community release.

## Goals

- A **Neo4j** connection on the Connect page: host, port, username, password,
  optional database.
- Cypher runs everywhere SQL runs today: a dashboard's queries and **New
  query** drafts, the Explorer, Scripts, the agent's MCP tools and the viewer
  server.
- The select view (`<qv-select-view>`) shows a result that holds graph values
  as a **Graph** or a **Table**, with a **Node type** drop-down.
  *(Requested by the user.)*
- Clicking a node or a relationship in the graph shows its details.
  *(Requested by the user.)*
- The graph is drawn with Cytoscape.js. *(Approved by the user, see
  Approaches.)*
- CI and the cloud container run a real Neo4j Community server for the
  browser suite.

## Non-goals

- No graph view in the Explorer or on the Scripts page: they keep the plain
  grid. Only the select view gets it.
- No TLS (`bolt+s`), no cluster routing (`neo4j://`), no Aura-specific
  handling. Plain `bolt://host:port`, like the other network drivers, none of
  which offers TLS.
- No relationship types in the Explorer's list: it lists node labels.
- No expanding a node's neighbours from the graph: the select view never holds
  the query, so it shows what the current page returned.
- No new widget attributes (for example to open on **Table**).
- No renaming of SQL-named things (`run_sql`, `/api/db/query`, `sql` fields).

## Anti-goals

- A query, a dashboard or the agent's `run_sql` never writes: on Neo4j too,
  writes go through Scripts only.
- The select view for the five SQL drivers does not change: no toggle, no
  drop-down, same requests.
- The dashboard frame loads no script from another origin: Cytoscape.js is
  bundled into `widgets.js`.
- No tenant data in tests, fixtures or docs: sample graphs use invented names.

## Constraints

- `<qv-select-view>` runs inside the sandboxed dashboard frame from one IIFE
  script and asks the host for rows by query name. A dashboard **Snapshot**
  serializes the frame's DOM and turns canvases into images.
- Cypher is not SQL (all checked on Neo4j Community 2026.11.0):
  - A query cannot be wrapped for paging the way SQL is. `CALL () { … }
    RETURN *` refuses a column that has no alias (`RETURN a.name`) and returns
    the columns in alphabetical order.
  - `''` does not escape a quote inside a string; `\'` does. Identifiers are
    backtick-quoted, a backtick doubled.
  - `--` is a relationship pattern, not a comment. Comments are `//` and
    `/* */`.
  - `EXPLAIN <query>` returns the column names without running the query.
  - A session in read access mode refuses writes on the server
    (`Writing in read access mode not allowed`): data, indexes and
    constraints, users, write procedures, `CALL { … } IN TRANSACTIONS`. It
    still runs `TERMINATE TRANSACTIONS` and `LOAD CSV`.
  - Results stream: reading a few rows and discarding the rest stops the
    query early.
- The NVL library from Neo4j may only be used with Aura or Neo4j's commercial
  products, so it cannot draw graphs for Community.
- Cytoscape.js 3.35.1 was run in the real dashboard frame with a throwaway
  widget before this design was approved: it bundles into the IIFE, draws
  inside the widget's shadow root under the frame's sandbox, takes clicks on
  nodes and edges and a node drag, and a Snapshot reproduces the graph as
  three stacked images. `widgets.js` grows from 85 to 224 kB gzipped.

## Approaches

**Talking to Neo4j**

1. **Bolt, with the official `neo4j` Python driver (async).** *(Picked.)*
   Streams rows, so a page is "skip `offset`, take `limit`" with the query run
   as written. Gives typed nodes, relationships and paths, a read access mode
   and a per-query timeout. Costs one new dependency (Apache-2.0, pure
   Python). Port 7687 is the one Neo4j users expect to give.
2. The HTTP Query API (`:7474/db/<db>/query/v2`) with the `httpx` already
   installed. No new dependency, but a reply is one JSON body: no streaming,
   so paging would need the wrapper Cypher cannot take, and a script
   statement could not be capped at 100 rows without reading them all.
3. Wrapping every query in `CALL () { … }` like the SQL drivers. Breaks any
   query with an unaliased column, which is most hand-written Cypher.

**Drawing the graph**

1. **Cytoscape.js.** *(Approved by the user.)* MIT, no dependencies, canvas 2D
   (which Snapshot already captures), click, selection, pan, zoom, drag,
   arrows and edge labels built in. Adds about 139 kB gzipped to
   `widgets.js`.
2. d3-force with our own SVG. 6 kB, but the renderer, pan, zoom, drag, edge
   hit areas and click-versus-drag are ours to write and keep (118 lines
   against 30 in the side-by-side demo).
3. Sigma.js, vis-network, force-graph, NVL: WebGL risks a blank snapshot and
   targets far larger graphs; more open issues; hand-drawn labels; a license
   that excludes Community.

**When the graph view appears**

1. **By what the rows hold.** *(Picked.)* The view offers **Graph** when a
   value in the page is a node, a relationship or a path. No driver type
   crosses the widget channel, and `RETURN a.name, count(*)` stays a plain
   table.
2. By connection type. The widget would need to be told the driver, and a
   scalar-only Cypher result would get an empty graph.

## Design

### Connection

- Type `neo4j`, label **Neo4j**. Fields as for the other network drivers:
  **Name**, **Host** (`localhost`), **Port** (`7687`), **Username**
  (`neo4j`), **Password**, **Database** (blank lists all).
- The driver opens `bolt://host:port` for each request and closes it after,
  like the other drivers. A blank username connects without authentication.
- The database picker lists `SHOW DATABASES` without `system`. A database is
  required before a query, as for ClickHouse, Postgres and MySQL.
- The agent may add, use and remove Neo4j connections, as for the other
  network drivers.
- Neo4j 5.23 or later *(my call)*: the Order-by wrapper's `CALL () { … }`
  needs it, and nothing branches on the server version. Only the latest
  Community release is tested.

### Running a query

Applies to the select view, a dashboard's page queries, the Explorer and the
agent's `run_sql`.

- Runs in read access mode with the session's query timeout as the
  transaction timeout (`run_sql`: its own 60 s).
- A statement that begins with `TERMINATE` is refused by the driver before it
  reaches the server *(my call)*: read access mode lets it through, and it
  ends other people's queries. This follows Postgres refusing `COPY`/`DO` and
  MySQL `INTO OUTFILE`. `LOAD CSV` stays allowed: it only reads.
- **Paging.** The query runs as written; the driver skips `offset` rows and
  returns the next `limit`. Stable pages need the query's own `ORDER BY`, as
  with SQL.
- **Order by** (the Fields bar). Only then is the query wrapped:
  `CALL () { <query> } RETURN <columns> ORDER BY … SKIP … LIMIT …`, the
  columns named in their original order from `EXPLAIN`. A query with an
  unaliased column then fails with Neo4j's own message, which says to add
  `AS`. A column name holding a backtick is refused, as the other drivers
  refuse their quote character.
- **Fields.** Column names from `EXPLAIN`, no data read. Types are blank:
  Cypher does not declare them.
- **Download CSV.** The same page; a node, relationship or path is written as
  JSON text.

### Values

| Cypher value | In the rows (JSON) |
|---|---|
| Node | `{"id": <element id>, "labels": [...], "properties": {...}}` |
| Relationship | `{"id", "type", "start": <element id>, "end": <element id>, "properties"}` |
| Path | `{"nodes": [...], "relationships": [...]}` |
| Date, time, duration, point | text |
| Integer beyond 2^53 | text, as for the other drivers |
| List, map | JSON array, object |

A column's `type` in the result is named after its first non-null value in
the page (`Node`, `Relationship`, `Path`, `String`, `Integer`, `List`, …),
blank when every value is null.

### Explorer

- The table list is the database's node labels, each with its node count
  (Neo4j keeps these counts; no scan). Size is blank.
- Browsing a label runs ``MATCH (n:`Label`) RETURN n``, built by the driver.

### Scripts

- The script is split on `;` reading Cypher's comments and strings: `//` and
  `/* */` are comments, `--` and `#` are not, `'…'` and `"…"` take backslash
  escapes, backticks quote names. The backend and the frontend split the same
  way, checked by `split_cases.json` as today.
- Each statement runs as written in its own auto-commit transaction, in write
  mode, on one connection, under the script timeout. So
  `CALL { … } IN TRANSACTIONS` works; a multi-statement transaction does not
  exist.
- A statement that returns rows shows at most 100, as for the other drivers.
  One that returns none shows what it changed, from Neo4j's counters
  (`2 nodes created, 1 relationship created`), or `OK`.

### Dashboard params

Neo4j's dialect for param substitution: identifiers in backticks, a string's
quote escaped with a backslash, backslashes doubled. The other dialects keep
their current output.

### Select view: graph and table

```
+--------------------------------------------------------------------+
| [Graph | Table]  Node type [All v]   Fields  Limit  Offset  < >  CSV |
+--------------------------------------------------------------------+
|                                                                    |
|        (Ada)---KNOWS--->(Ben)                                      |
|          \                 \                                       |
|        WORKS_AT          WORKS_AT                                  |
|            \               /                                       |
|           (Northwind Labs)                                         |
|                                                                    |
+--------------------------------------------------------------------+
| Person  Ada                                                        |
| name  Ada                                                          |
| age   34                                                           |
+--------------------------------------------------------------------+
```

- **When.** The toggle and the drop-down appear when the current page holds a
  node, a relationship or a path, at any depth: a cell, inside a list, inside
  a path. A value counts by its shape (the keys in the table above), and only
  in a column whose result type is `Node`, `Relationship`, `Path`, `List` or
  `Map` *(my call)*: only the Neo4j driver gives those names, so a SQL JSON
  cell that happens to look like a node stays a table cell. Otherwise the
  view is exactly today's.
- **Graph** is the view it opens on. Every distinct node and relationship in
  the page is drawn once, by `id`.
  - A node is a circle colored by its first label (sorted), captioned with
    its `name`, else `title`, else its first property, else its label.
  - A relationship is an arrow labelled with its type.
  - A relationship whose end is not in the page gets a small grey node with
    no caption for that end.
  - Drag a node, drag the background to pan, scroll to zoom.
- **Details.** Clicking a node or a relationship outlines it and shows a box
  under the graph: a node's labels and properties; a relationship's type, its
  two ends by caption, and its properties. Clicking the background clears it.
- **Node type** lists **All** and each label in the page.
  - In **Graph**, a label narrows the graph to nodes with it and the
    relationships between them.
  - In **Table**, **All** shows the result as returned (today's grid). A
    label shows one row per distinct node with it and one column per
    property, the union across those nodes.
- **Limit**, **Offset**, **Previous**, **Next** page the query as today; the
  graph shows the current page. **Fields**, **Order by** and **Download CSV**
  act on the result as returned, in both views.
- **Snapshot.** The graph is captured as an image by the existing canvas
  path; the toggle and drop-down are chrome, the details box stays.
- The viewer server shares the widget, so it gets the same view.

### Tests, CI and the cloud container

- **CI** (`ci.yml`, `publish.yaml`): a `neo4j:community` service on `:7687`
  with `NEO4J_AUTH=none`. That tag follows the latest Community release
  (2026.11.0 today), and no-password matches the Postgres and MySQL services.
- **Cloud container**: `claudeai/setup_neo4j.sh`, in the shape of
  `setup_mysql.sh`: the Community tarball from `dist.neo4j.org` into
  `.cache/`, authentication off, bound to loopback, started and stopped by
  `claudeai/run.sh`. `dist.neo4j.org` has no "latest" link, so the script
  pins `NEO4J_VERSION` (default 2026.11.0, override by env). It needs Java
  21, which the container has.
- **Backend**: a `SAMPLES` entry in `drivers/test_contract.py`; unit tests
  beside the driver for value conversion, the sorted wrapper, the status
  text and the Cypher split. As for the other drivers, no backend test needs
  a live server.
- **Browser**: `e2e/neo4j.spec.ts` with its own seed graph (invented names).
  Neo4j does not join `CASES`: those loops run SQL. It covers connect, a
  Cypher query in the select view, the toggle, **Node type** in both views,
  details on click, paging, the Explorer's labels, a script, and a refused
  write from a query.
- **Evaluation**: the feature is exercised in the running app against the
  same Community server, with screenshots.

### Docs

Each behavior above is stated once in its doc of record, with an ID and a
test, per the project's `vmodel` skill: `user_guide/connect.md`, `query.md`,
`dashboard.md` (the widget), `explorer.md`, `scripts.md`, `queryview.md`
(timeout), `architecture/` for the driver contract, API, storage and script
split. The driver lists in `README.md`, `pyproject.toml`, the MCP tool
descriptions, the agent skill, `CONTRIBUTING.md` and the `claudeai-run` skill
gain Neo4j, and the agent skill says a Neo4j connection takes Cypher.

## Left to the builder

- How label counts are fetched (one query per label or one for all), as long
  as none scans.
- The Cytoscape layout and its tuning, the palette, and the exact styling of
  the details box, within the app's dark theme.
- Whether the script split takes a dialect name in place of today's `mysql`
  flag.
- Test IDs, file names inside the frontend, and how the Cytoscape instance is
  reached from a browser test.
- The wording of status text and error messages.
