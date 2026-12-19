# Postgres rows as a graph — design

## Intent

Browse a Postgres database the way the Explorer browses Neo4j: a row is a
node, a foreign key is a relationship, and picking a row draws the rows linked
to it. The graph view already exists
([graph.md](../../user_guide/graph.md#a-nodes-neighbourhood)); this feeds it
from Postgres.

## What the user sees

On a Postgres connection, an Explorer table page whose table has a primary key
behaves like a Neo4j label page:

- It has the same three views as a Neo4j page, **Table**, **Graph** and
  **Side by side**, with the same toggle. It opens on **Table** (a Neo4j page
  opens **Side by side**); the graph is empty until a row is picked.
- **Picking a row** draws that row, the rows it references and the rows that
  reference it, fetched from Postgres: up to 300 relationships, with the same
  "there may be more" note at 300.
- **Clicking a drawn node** adds that row's linked rows the same way, across
  tables.
- A node is labelled with its table and captioned by the existing rule (`name`,
  else `title`, else its first column). Its properties are its columns.
- A relationship points from the referencing row to the referenced row and is
  typed with the foreign key's constraint name.
- Errors, clearing and the uncapped drawing follow "A node's neighbourhood".

A table without a primary key, and a view, keeps today's table-only page.

## Goals, non-goals

- Goal: Postgres only, Explorer only, `public` schema only (what the sidebar
  lists).
- Non-goal: graphs for arbitrary SQL on the Dashboard or Scripts pages; a
  result does not say which table a row came from.
- Non-goal: a schema diagram (tables as nodes).
- Non-goal: collapsing a join table into one relationship; it is drawn as a
  node between its two ends.
- Non-goal: MySQL, SQLite, DuckDB. The driver method is optional so they can
  add it later.

## Approaches

1. **The server builds the neighbourhood (picked).** A driver method reads the
   key catalog, fetches both sides of each foreign key and returns nodes and
   relationships in the shape the Neo4j driver already returns. Quoting stays
   in the driver; testable against a real Postgres.
2. The browser builds the SQL through `/api/db/query`. No backend change, but
   SQL generation and quoting move into TypeScript, and the guard that keeps a
   JSON column from reading as a graph must be loosened.
3. One catalog-driven query inside Postgres. Needs dynamic SQL, which a
   read-only transaction should not run.

Picked 1, by the user, for the reasons above.

## Design

- **Node id**: a JSON array of the table name and the key values as text, in
  key order: `["orders","42"]`. The browser builds the same id for a page row
  from the table's key columns, so a picked row and a fetched node are one
  node.
- **Relationship id**: constraint name plus the two node ids.
- **`GET /api/db/tables`** adds `key` to each Postgres table: its primary key
  column names, absent when it has none. The Explorer turns the page's rows
  into nodes with it.
- **`POST /api/db/around`** `{id, limit}` returns `{ok, meta, data}` with
  columns `n`, `r`, `m` typed `Node`, `Relationship`, `Node`, one row per
  relationship (a row with nulls for a node with none): the same rows the
  Explorer's Cypher returns, so `extractGraph` reads them unchanged. A driver
  without the method answers `{ok:false}`.
- **Driver**: `PostgresDriver.around` parses the id, checks the table and its
  key against the catalog (`pg_constraint`, `public` only), and runs one
  read-only statement: a `UNION ALL` of one `SELECT` per foreign key, out and
  in, each returning the other row as `to_jsonb`, with `LIMIT`. Identifiers
  are quoted; key values are bound parameters cast to the column's type.
- **Explorer**: the neighbourhood hook calls `/api/db/around` for Postgres and
  keeps the Cypher query for Neo4j; everything after the fetch is shared.

## Constraints

- Read-only transaction and the connection's query timeout, as every query.
  An incoming foreign key whose column has no index scans the referencing
  table; the timeout is the bound.
- A row that references a parent with a NULL key column has no relationship.

## Docs and tests (V-model)

- User: `docs/user_guide/explorer.md` gets a Postgres section with its own
  ID, linking to "A node's neighbourhood"; proved in a Postgres e2e spec with
  a seeded parent/child pair.
- Architecture: `docs/architecture/api.md` gets the route and the `key` field,
  and a short page section states the node and relationship shape; proved in
  `drivers/test_postgres.py` and `test_api_db.py`.
- Unit: the browser's row-to-node id, beside its module.

## Left to the builder

- Where the row-to-node conversion lives (`core/graph` or the Explorer).
- The exact SQL, and whether the catalog read and the fetch share a
  connection.
- Text form of unusual key types (timestamps, numerics): the server's
  `::text` is the reference; the browser must match it or the page falls back
  to table-only for that table.
