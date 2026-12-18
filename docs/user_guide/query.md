# Querying — results, paging & the grid

How a query runs and how its rows render, wherever the app shows a results
grid: the [`<qv-select-view>`](./dashboard.md#widgets) widget on
[dashboards](./dashboard.md) (ad-hoc SQL is a dashboard's **New query** draft),
the [explorer](./explorer.md), and the [Scripts](./scripts.md) page.

## Run SQL

<!-- req: run-sql -->
You can run SQL, page through the rows, pick columns, and download CSV.

- Running a query shows its rows under its column names.
- A page size splits the rows into pages you step through.
- Hiding a column removes it from the results; showing it brings it back.
- The current page downloads as a CSV file.

## Pagination

<!-- req: pagination -->
The backend paginates by wrapping the query:

```sql
SELECT * FROM (
<your query>
) LIMIT <limit> OFFSET <offset>
```

So pages are stable only if the query defines its own order — include an
`ORDER BY`, or pick **Order by** columns in the grid's **Fields** bar. There is
no total-row count, so **Next** can page past the last row into an empty result.

A query only reads, on this page and in a [dashboard](./dashboard.md): Postgres
and MySQL run it in a read-only transaction, so a function that writes is
refused, and DuckDB refuses SQL that closes the wrapper to add a statement of its own.
Writes go through [Scripts](./scripts.md).

## Cypher on Neo4j

<!-- req: cypher -->
On a Neo4j connection the query is Cypher, and it runs exactly as written:

- Columns are named as Cypher names them (`p.name`); no alias is needed.
- Pages are cut from the result as it streams, so they are stable only when
  the query has its own `ORDER BY`.
- **Order by** has the server sort and page the query as a subquery. Cypher
  then requires every returned column to carry an alias (`RETURN p.name AS
  name`); without one the server's error says so.
- A query cannot write: `CREATE`, `SET`, `DELETE`, index and constraint
  changes are refused (`Writing in read access mode not allowed`), and so is
  `TERMINATE TRANSACTIONS`. Writes go through [Scripts](./scripts.md).
- A node, relationship or path arrives as a structured value, shown by the
  [default views](#default-views-for-complex-types); dates, times, durations
  and points arrive as text. A page holding any opens as a
  [graph](./graph.md), with the table behind a toggle.
- Column types are named after the values (`Node`, `String`, `Integer`, …),
  blank for a column of nulls.

How the driver does it is in [neo4j.md](../architecture/neo4j.md).

## GraphQL

<!-- req: graphql-query -->
On a GraphQL connection the query is a GraphQL query, sent as written:

- The rows are the first list of objects in the answer, a column per field;
  nested objects and lists show as JSON. An answer with no list is one row.
- Only queries run here. A `mutation` or `subscription` is refused before it
  is sent; a mutation runs from [Scripts](./scripts.md).
- The API pages the query when it declares paging variables, which QueryView
  fills from the page shown:

  | The API pages by | Declare | Example |
  | --- | --- | --- |
  | offset | `$limit`, `$offset` | `query ($limit: Int, $offset: Int) { orders(limit: $limit, offset: $offset) { id } }` |
  | page number | `$page`, `$perPage` | `query ($page: Int, $perPage: Int) { orders(page: $page, perPage: $perPage) { id } }` |
  | cursor | `$first`, `$after` | `query ($first: Int, $after: String) { orders(first: $first, after: $after) { pageInfo { endCursor hasNextPage } nodes { id } } }` |

- A cursor query shows only its first page here; the
  [Explorer](./explorer.md) pages through it.
- A query declaring none of them is fetched whole and paged afterwards, so
  give a large list the API's own limit. An answer over 20 MB is refused.
- **Order by** sorts the rows that arrived: one page when the query declares
  a paging variable.

How the driver does it is in [graphql.md](../architecture/graphql.md).

## Fields, selection & ordering

<!-- req: fields -->
**Fields** describes the query's output columns (names and types) without
scanning data, and fills two searchable dropdowns:

- **Select fields** — a toggle per column for what the table shows.
  **Client-side and immediate**; **Download CSV** ignores it. **All** / **None**
  flip every toggle. A column the last **Fields** call didn't cover always
  shows, so a stale list can't blank the table.
- **Order by** — one or more columns, each **ASC** (default) or **DESC**.
  **Server-side**: a change re-runs the query. Column names are quoted and
  directions whitelisted, so the picker can't inject SQL.

## Default views for complex types

<!-- req: default-views -->
Cells whose value is a collection — a ClickHouse **`Array`**, **`Map`**, or
**`Tuple`**, or any JSON array/object another driver returns — get a built-in
**default view** with no cell template: instead of the serialized text
(`["a","b"]`, `{"x":1}`) the cell renders a **plain vertical list**. When a
collection has more than 3 items the cell starts **collapsed**, showing the
first 3 with a `… (+N more)` expander; expanding reveals the rest plus a
`▾ collapse` control.

- **Array** — one element per line.
- **Map** — one `key → value` per line.
- **Tuple** — one `name: value` per line for a **named tuple**
  (`Tuple(id Int32, name String)` → `id: 1`); unnamed tuples use the positional
  index (`0:`, `1:`).
- **`Array(Tuple(...))`** — a list of tuples, **one tuple per line**
  (`id: 1, name: a`), so a list of records stays scannable.
- **`Array(Map(...))`** — a list of maps, **one map per line**
  (`x → 1, y → 2`). The outer array collapses to the first 3 elements.
- Nesting beyond those two cases (e.g. `Array(Array(...))`, a complex `Tuple`
  field) renders that nested piece as **JSON text**.

Values arrive structured (see [Results & CSV](#results--csv)); the column type
from the result's own metadata only decides map (`→`) versus tuple (`:`)
labelling. A [`<template column>`](./dashboard.md#widgets) for a column **takes precedence**
over its default view (and is the way to opt out). Default views apply to the
on-screen table only — **Download CSV** keeps the database's own serialized
value.

## Long values

<!-- req: long-values -->
Each result column fits its header or its widest value on the page, **capped at
50 characters**, so a table of short values fits on screen and one long-text
column can't push the others off-screen. A longer value **scrolls inside its own
cell**.

An overflowing cell gets a button at its **left edge**, outside the scroller so
it stays put as the text moves. It opens the **cell popup** on the whole value,
and its glyph says what that value looks like:

- **`{ }`** — parses as JSON or YAML: the popup opens on a **collapsible tree**
  of the parsed document with a **Raw** toggle. Containers below the top level
  start folded, so a large document opens readable. A value the database sent
  as a collection (a ClickHouse `Map`, `Array`, `Tuple` or `JSON` column, a
  Postgres `jsonb`) is labelled by its column type, full type on hover; only
  text is labelled by the detected format (`json`, `yaml`).
- **`⤢`** — long text that is neither: the popup shows it as wrapped raw text.

Detection is deliberately conservative, because almost any string is valid YAML.
JSON is accepted whenever it parses to an **object or array**; YAML only for text
that **already spans lines** and also yields one — so `status: healthy`, a
Windows path, or a line of prose stay plain text.

The [explorer](./explorer.md) shares this grid, so it behaves identically. A
cell template still decides how a cell *renders*; the popup always shows the
underlying value.

## Results & CSV

<!-- req: results-csv -->
Results come back as `{meta: [{name, type}], data: [[…]]}` — ClickHouse's
`JSONCompact` shape, which the other drivers reproduce from their native rows.
Values are JSON as the database emitted them; 64-bit integers and decimals are
quoted as strings so nothing rounds in the browser, and arrays, maps, and
tuples arrive as JSON arrays and objects (named tuples as objects).
**Download CSV** re-runs the current page as `CSVWithNames` and saves
`query.csv` — current page only, always every column regardless of the
**Select fields** view.

## Co-edit & edit lock

<!-- req: edit-lock -->
An agent (via the `push_dashboard` / `push_script` MCP tools) and a human can
share a live session without clobbering each other, arbitrated by a
**server-side edit lock** on the session (owner: none / human / agent, held in
memory).

- **Human** acquires the lock on **focus** inside the dashboard's
  [SQL panel](./dashboard.md#the-sql-panel) or the [Scripts](./scripts.md)
  editor and releases it on **blur** (a ~10s heartbeat refreshes a 30s TTL, so
  a frozen tab can't hold it forever; a closed tab drops it immediately).
- **Agent** pushes are atomic: a push checks the lock and, if a human holds it,
  is rejected with `blocked, user editing` (the agent backs off and retries).
- When an agent push lands, the browser shows a brief toast so the human
  notices the page changed.
- Pushes never persist — only the human's **Save** writes to the store. An
  agent can't name a new dashboard: it pushes unnamed and the human names it.

The lock and channels live in one process's memory (like the SSE relay), so this
assumes a single backend process; multi-worker deployments would need a shared
backplane.

## Related docs

- [dashboard.md](./dashboard.md) — dashboards, the SQL panel and the widgets.
- [scripts.md](./scripts.md) — the Scripts page: a `;`-separated script run as written, writes included.
- [explorer.md](./explorer.md) — browsing tables with the same grid.
- [api.md](../architecture/api.md) — the full backend JSON API.
