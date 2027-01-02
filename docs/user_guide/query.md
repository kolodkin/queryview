# Querying — results, paging & the grid

How a query runs and how its rows render, wherever the app shows a results
grid: the [`<qv-select-view>`](./dashboard_authoring.md#widgets) widget on
[dashboards](./dashboard.md) (ad-hoc SQL is a dashboard's **New query** draft),
the [explorer](./explorer.md), and the [Scripts](./scripts.md) page.

## Run SQL

You can run SQL, page through the rows, pick columns, and download CSV.

- A query you run shows its rows under its column names. <!-- req: query, run -->

## Pagination

- A page size (**Limit**) splits the rows into pages you step through with **Previous**
  and **Next**. <!-- req: query, paging, step -->
- **Next** can page past the last row into an empty result, since there is no total-row
  count. <!-- req: query, paging, past the end -->

The backend paginates by wrapping the query:

```sql
SELECT * FROM (
<your query>
) LIMIT <limit> OFFSET <offset>
```

So pages are stable only if the query defines its own order — include an
`ORDER BY`, or pick **Order by** columns in the grid's **Fields** bar.

A query only reads, on this page and in a [dashboard](./dashboard.md); writes
go through [Scripts](./scripts.md).

- Postgres and MySQL run a query in a read-only transaction, so a function that writes
  is refused. <!-- req: query, read only, function -->
- SQL that closes the wrapper to add a statement of its own is refused.
  <!-- req: query, read only, wrapper -->

## Cypher on Neo4j

On a Neo4j connection the query is Cypher:

- A Cypher result's columns are named as Cypher names them (`p.name`), with no alias
  needed. <!-- req: query, cypher, columns -->
- A Cypher query runs exactly as written, and pages are cut from its result as it
  streams. <!-- req: query, cypher, paging -->
- **Order by** has the server sort and page a Cypher query as a subquery.
  <!-- req: query, cypher, order -->
- A Cypher query cannot write: `CREATE`, `SET`, `DELETE`, index and constraint changes
  are refused (`Writing in read access mode not allowed`), and so is `TERMINATE
  TRANSACTIONS`. <!-- req: query, cypher, read only -->
- A node, relationship or path in a Cypher result arrives as a structured value, shown
  by the [default views](#default-views-for-complex-types).
  <!-- req: query, cypher, values -->
- Dates, times, durations and points in a Cypher result arrive as text.
  <!-- req: query, cypher, text values -->
- A Cypher result's column types are named after the values (`Node`, `String`,
  `Integer`, …), blank for a column of nulls. <!-- req: query, cypher, types -->

Pages are stable only when the query has its own `ORDER BY`. **Order by** needs
every returned column to carry an alias (`RETURN p.name AS name`), which Cypher
requires of a subquery. Writes go through [Scripts](./scripts.md). A page holding
a node, relationship or path opens as a [graph](./graph.md), with the table
behind a toggle.

How the driver does it is in [specs/neo4j.md](../specs/neo4j.md).

## GraphQL

On a GraphQL connection the query is a GraphQL query, sent as written.

- A GraphQL query's rows are the first list of objects in the answer, a column per
  field, nested objects and lists showing as JSON; an answer with no list is one row.
  <!-- req: query, graphql, rows -->
- Only GraphQL queries run here: a `mutation` or `subscription` is refused before it is
  sent. <!-- req: query, graphql, read only -->
- The API pages a GraphQL query when it declares paging variables, which QueryView fills
  from the page shown. <!-- req: query, graphql, paging -->
- A cursor query shows only its first page here; the [Explorer](./explorer.md) pages
  through it. <!-- req: query, graphql, paging, cursor -->
- A GraphQL query declaring no paging variable is fetched whole and paged afterwards.
  <!-- req: query, graphql, paging, response -->
- A GraphQL answer over 20 MB is refused. <!-- req: query, graphql, size -->
- On GraphQL, **Order by** sorts the rows that arrived: one page when the query declares
  a paging variable. <!-- req: query, graphql, order -->

| The API pages by | Declare | Example |
| --- | --- | --- |
| offset | `$limit`, `$offset` | `query ($limit: Int, $offset: Int) { orders(limit: $limit, offset: $offset) { id } }` |
| page number | `$page`, `$perPage` | `query ($page: Int, $perPage: Int) { orders(page: $page, perPage: $perPage) { id } }` |
| cursor | `$first`, `$after` | `query ($first: Int, $after: String) { orders(first: $first, after: $after) { pageInfo { endCursor hasNextPage } nodes { id } } }` |

A mutation runs from [Scripts](./scripts.md). Give a large list the API's own
limit.

How the driver does it is in [specs/graphql.md](../specs/graphql.md).

## REST

On a REST connection the query is a request line: `GET`, the path, and its parameters. The
[Explorer](./explorer.md#rest-endpoints) writes one for you to copy.

```
GET /orders?status=open&limit=$limit&offset=$offset
```

- A request's rows are the list of objects in the answer, a column per field; a single item is
  one row, and an empty list none. <!-- req: query, rest, rows -->
- Only `GET` runs, and only on the connection's own API. <!-- req: query, rest, request -->
- The API pages a request whose parameters are `$limit` with `$offset` or `$page`, filled
  from the page shown; any other is fetched whole and paged afterwards.
  <!-- req: query, rest, paging -->
- A refused, redirected, non-JSON or over 20 MB answer shows as an error saying which.
  <!-- req: query, rest, error -->

A value's `&`, `=`, `#`, `;`, `%` and `+` must be URL-encoded.

How the driver does it is in [specs/rest.md](../specs/rest.md).

## Fields, selection & ordering

**Fields** describes the query without scanning data, and fills two searchable
dropdowns, **Select fields** and **Order by**.

- **Fields** lists the query's output columns, names and types.
  <!-- req: query, columns, describe -->
- **Select fields** toggles which columns the table shows, at once and without
  re-running the query. <!-- req: query, columns, pick -->
- **All** and **None** flip every column's toggle.
  <!-- req: query, columns, all or none -->
- A column the last **Fields** call didn't cover always shows, so a stale list can't
  blank the table. <!-- req: query, columns, new column -->
- **Order by** sorts by one or more columns, each **ASC** (default) or **DESC**, on the
  server: a change re-runs the query. <!-- req: query, order -->

## Default views for complex types

Cells whose value is a collection — a ClickHouse **`Array`**, **`Map`**, or
**`Tuple`**, or any JSON array/object another driver returns — get a built-in
**default view** with no cell template: instead of the serialized text
(`["a","b"]`, `{"x":1}`) the cell renders a **plain vertical list**.

- A collection of more than 3 items starts collapsed, showing the first 3 with a `… (+N
  more)` expander. <!-- req: query, values, collapse -->
- Expanding a collection reveals the rest plus a `▾ collapse` control.
  <!-- req: query, values, expand -->
- An array shows one element per line. <!-- req: query, values, array -->
- A map shows one `key → value` per line. <!-- req: query, values, map -->
- A tuple shows one `name: value` per line for a named tuple (`Tuple(id Int32, name
  String)` → `id: 1`), the positional index (`0:`, `1:`) for an unnamed one.
  <!-- req: query, values, tuple -->
- An `Array(Tuple(...))` shows one tuple per line (`id: 1, name: a`), so a list of
  records stays scannable. <!-- req: query, values, array of tuples -->
- An `Array(Map(...))` shows one map per line (`x → 1, y → 2`).
  <!-- req: query, values, array of maps -->
- Nesting beyond those two cases (`Array(Array(...))`, a complex `Tuple` field) shows
  the nested piece as JSON text. <!-- req: query, values, nested -->
- A JSON array or object another driver returns, such as a Postgres `jsonb`, gets the
  same views. <!-- req: query, values, json -->
- A [`<template column>`](./dashboard_authoring.md#widgets) for a column takes
  precedence over its default view, and is the way to opt out.
  <!-- req: query, values, template -->

Values arrive structured (see [Results & CSV](#results--csv)); the column type
from the result's own metadata only decides map (`→`) versus tuple (`:`)
labelling.

## Long values

A table of short values fits on screen, and one long-text column can't push the
others off-screen.

- Each result column fits its header or its widest value on the page, capped at 50
  characters. <!-- req: query, long values, width -->
- A longer value scrolls inside its own cell, and the button at the cell's left edge
  stays put. <!-- req: query, long values, scroll -->
- The button at a cell's left edge opens the **cell popup** on the whole value.
  <!-- req: query, long values, popup -->
- A value that parses as JSON or YAML has the button `{ }`, and its popup opens on a
  collapsible tree, containers below the top level folded, with a **Raw** toggle.
  <!-- req: query, long values, tree -->
- The popup labels a value the database sent as a collection by its column type, full
  type on hover, and text by the detected format (`json`, `yaml`).
  <!-- req: query, long values, label -->
- Long text that is neither has the button `⤢`, and its popup shows it as wrapped raw
  text. <!-- req: query, long values, raw -->
- JSON counts only when it parses to an object or array, YAML only when the text already
  spans lines and yields one. <!-- req: query, long values, detection -->
- The popup of a cell with a template shows the underlying value.
  <!-- req: query, long values, template -->

**Why so conservative:** almost any string is valid YAML, so `status: healthy`,
a Windows path, or a line of prose must stay plain text.

The [explorer](./explorer.md) shares this grid, so it behaves identically.

## Results & CSV

Results come back as `{meta: [{name, type}], data: [[…]]}` — ClickHouse's
`JSONCompact` shape, which the other drivers reproduce from their native rows.
Values are JSON as the database emitted them: arrays, maps, and tuples arrive as
JSON arrays and objects (named tuples as objects).

- 64-bit integers and decimals show every digit, nothing rounded in the browser.
  <!-- req: query, values, exact -->
- **Download CSV** saves the current page only, as `query.csv`.
  <!-- req: query, csv, page -->
- The CSV holds every column, whatever **Select fields** hides.
  <!-- req: query, csv, every column -->
- The CSV keeps the database's own serialized value of a collection.
  <!-- req: query, csv, collections -->

## Co-edit & edit lock

An agent (via the [push tools](./mcp.md#let-an-agent-drive-the-tab)) and a human can
share a live session without clobbering each other, arbitrated by an **edit lock** on
the session.

- While the focus is in a dashboard's [SQL panel](./dashboard.md#the-sql-panel), an
  agent's push is refused with `blocked, user editing`, and your text is kept.
  <!-- req: query, edit lock -->
- Leaving the SQL panel lets the agent's pushes through again.
  <!-- req: query, edit lock released -->
- The [Scripts](./scripts.md) editor and the [Hooks](./hooks.md) page lock the same way;
  their pages say so.

The lock and channels live in one process's memory (like the SSE relay), so this
assumes a single backend process; multi-worker deployments would need a shared
backplane.
