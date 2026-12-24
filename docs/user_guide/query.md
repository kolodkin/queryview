# Querying — results, paging & the grid

How a query runs and how its rows render, wherever the app shows a results
grid: the [`<qv-select-view>`](./dashboard_authoring.md#widgets) widget on
[dashboards](./dashboard.md) (ad-hoc SQL is a dashboard's **New query** draft),
the [explorer](./explorer.md), and the [Scripts](./scripts.md) page.

## Run SQL

You can run SQL, page through the rows, pick columns, and download CSV.

- **query, run:** a query you run shows its rows under its column names.

## Pagination

- **query, paging, step:** a page size (**Limit**) splits the rows into pages
  you step through with **Previous** and **Next**.
- **query, paging, past the end:** **Next** can page past the last row into an
  empty result, since there is no total-row count.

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

- **query, read only, function:** Postgres and MySQL run a query in a read-only
  transaction, so a function that writes is refused.
- **query, read only, wrapper:** SQL that closes the wrapper to add a statement
  of its own is refused.

## Cypher on Neo4j

On a Neo4j connection the query is Cypher:

- **query, cypher, columns:** columns are named as Cypher names them
  (`p.name`), with no alias needed.
- **query, cypher, paging:** the query runs exactly as written, and pages are
  cut from its result as it streams.
- **query, cypher, order:** **Order by** has the server sort and page the query
  as a subquery.
- **query, cypher, read only:** a query cannot write: `CREATE`, `SET`,
  `DELETE`, index and constraint changes are refused (`Writing in read access
  mode not allowed`), and so is `TERMINATE TRANSACTIONS`.
- **query, cypher, values:** a node, relationship or path arrives as a
  structured value, shown by the
  [default views](#default-views-for-complex-types); dates, times, durations
  and points arrive as text.
- **query, cypher, types:** column types are named after the values (`Node`,
  `String`, `Integer`, …), blank for a column of nulls.

Pages are stable only when the query has its own `ORDER BY`. **Order by** needs
every returned column to carry an alias (`RETURN p.name AS name`), which Cypher
requires of a subquery. Writes go through [Scripts](./scripts.md). A page holding
a node, relationship or path opens as a [graph](./graph.md), with the table
behind a toggle.

How the driver does it is in [neo4j.md](../architecture/neo4j.md).

## GraphQL

On a GraphQL connection the query is a GraphQL query, sent as written.

- **query, graphql, rows:** the rows are the first list of objects in the
  answer, a column per field, nested objects and lists showing as JSON; an
  answer with no list is one row.
- **query, graphql, read only:** only queries run here: a `mutation` or
  `subscription` is refused before it is sent.
- **query, graphql, paging:** the API pages the query when it declares paging
  variables, which QueryView fills from the page shown.
- **query, graphql, paging, cursor:** a cursor query shows only its first page
  here; the [Explorer](./explorer.md) pages through it.
- **query, graphql, paging, response:** a query declaring no paging variable is
  fetched whole and paged afterwards.
- **query, graphql, size:** an answer over 20 MB is refused.
- **query, graphql, order:** **Order by** sorts the rows that arrived: one page
  when the query declares a paging variable.

| The API pages by | Declare | Example |
| --- | --- | --- |
| offset | `$limit`, `$offset` | `query ($limit: Int, $offset: Int) { orders(limit: $limit, offset: $offset) { id } }` |
| page number | `$page`, `$perPage` | `query ($page: Int, $perPage: Int) { orders(page: $page, perPage: $perPage) { id } }` |
| cursor | `$first`, `$after` | `query ($first: Int, $after: String) { orders(first: $first, after: $after) { pageInfo { endCursor hasNextPage } nodes { id } } }` |

A mutation runs from [Scripts](./scripts.md). Give a large list the API's own
limit.

How the driver does it is in [graphql.md](../architecture/graphql.md).

## Fields, selection & ordering

**Fields** describes the query without scanning data, and fills two searchable
dropdowns, **Select fields** and **Order by**.

- **query, columns, describe:** **Fields** lists the query's output columns,
  names and types.
- **query, columns, pick:** **Select fields** toggles which columns the table
  shows, at once and without re-running the query; **All** and **None** flip
  every toggle.
- **query, columns, new column:** a column the last **Fields** call didn't cover
  always shows, so a stale list can't blank the table.
- **query, order:** **Order by** sorts by one or more columns, each **ASC**
  (default) or **DESC**, on the server: a change re-runs the query.

## Default views for complex types

Cells whose value is a collection — a ClickHouse **`Array`**, **`Map`**, or
**`Tuple`**, or any JSON array/object another driver returns — get a built-in
**default view** with no cell template: instead of the serialized text
(`["a","b"]`, `{"x":1}`) the cell renders a **plain vertical list**.

- **query, values, collapse:** a collection of more than 3 items starts
  collapsed, showing the first 3 with a `… (+N more)` expander; expanding
  reveals the rest plus a `▾ collapse` control.
- **query, values, array:** an array shows one element per line.
- **query, values, map:** a map shows one `key → value` per line.
- **query, values, tuple:** a tuple shows one `name: value` per line for a named
  tuple (`Tuple(id Int32, name String)` → `id: 1`), the positional index (`0:`,
  `1:`) for an unnamed one.
- **query, values, array of tuples:** an `Array(Tuple(...))` shows one tuple per
  line (`id: 1, name: a`), so a list of records stays scannable.
- **query, values, array of maps:** an `Array(Map(...))` shows one map per line
  (`x → 1, y → 2`).
- **query, values, nested:** nesting beyond those two cases (`Array(Array(...))`,
  a complex `Tuple` field) shows the nested piece as JSON text.
- **query, values, json:** a JSON array or object another driver returns, such as
  a Postgres `jsonb`, gets the same views.
- **query, values, template:** a
  [`<template column>`](./dashboard_authoring.md#widgets) for a column takes
  precedence over its default view, and is the way to opt out.

Values arrive structured (see [Results & CSV](#results--csv)); the column type
from the result's own metadata only decides map (`→`) versus tuple (`:`)
labelling.

## Long values

A table of short values fits on screen, and one long-text column can't push the
others off-screen.

- **query, long values, width:** each result column fits its header or its widest
  value on the page, capped at 50 characters.
- **query, long values, scroll:** a longer value scrolls inside its own cell, and
  the button at the cell's left edge stays put.
- **query, long values, popup:** that button opens the **cell popup** on the
  whole value.
- **query, long values, tree:** a value that parses as JSON or YAML has the
  button `{ }`, and its popup opens on a collapsible tree, containers below the
  top level folded, with a **Raw** toggle.
- **query, long values, label:** the popup labels a value the database sent as a
  collection by its column type, full type on hover, and text by the detected
  format (`json`, `yaml`).
- **query, long values, raw:** long text that is neither has the button `⤢`, and
  its popup shows it as wrapped raw text.
- **query, long values, detection:** JSON counts only when it parses to an
  object or array, YAML only when the text already spans lines and yields one.
- **query, long values, template:** the popup of a cell with a template shows
  the underlying value.

**Why so conservative:** almost any string is valid YAML, so `status: healthy`,
a Windows path, or a line of prose must stay plain text.

The [explorer](./explorer.md) shares this grid, so it behaves identically.

## Results & CSV

Results come back as `{meta: [{name, type}], data: [[…]]}` — ClickHouse's
`JSONCompact` shape, which the other drivers reproduce from their native rows.
Values are JSON as the database emitted them: arrays, maps, and tuples arrive as
JSON arrays and objects (named tuples as objects).

- **query, values, exact:** 64-bit integers and decimals show every digit,
  nothing rounded in the browser.
- **query, csv, page:** **Download CSV** saves the current page only, as
  `query.csv`.
- **query, csv, every column:** the CSV holds every column, whatever **Select
  fields** hides.
- **query, csv, collections:** the CSV keeps the database's own serialized value
  of a collection.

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
