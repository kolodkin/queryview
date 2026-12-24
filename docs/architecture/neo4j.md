# Neo4j driver

How a Neo4j connection fits an app built around SQL rows. What a user sees is
in [query.md](../user_guide/query.md) and
[explorer.md](../user_guide/explorer.md).

## Connection

The driver talks Bolt through the official `neo4j` package, one connection per
request.

- **connect, neo4j, bolt:** a connection is `bolt://host:port`; a blank username
  connects without a login.
- **connect, neo4j, databases:** the picker lists the server's databases but
  `system`, or only the named one.
- **connect, neo4j, failed:** a connect that fails is an error result, and the driver
  is closed.

Every request but a script opens its session in read access mode.

## Values

A result is the same `meta` and row-major `data` every driver returns.

- **query, cypher, values, graph:** a node, relationship or path becomes a plain
  JSON object, wherever it sits: in a cell, a list or a map.
- **query, cypher, values, text:** a date, time, duration, point or integer
  beyond 2^53 becomes text, inside properties too.
- **query, cypher, values, labels:** a node's labels are sorted.
- **query, cypher, types, first value:** Cypher columns are untyped, so a
  column's `type` is named after its first non-null value in the page, and is
  blank when every value is null.

| Cypher value | In the rows |
| --- | --- |
| Node | `{"id": <element id>, "labels": [...], "properties": {...}}`, labels sorted |
| Relationship | `{"id", "type", "start": <element id>, "end": <element id>, "properties"}` |
| Path | `{"nodes": [...], "relationships": [...]}` |
| Date, time, duration | ISO text (`2026-01-02`, `P2D`) |
| Point | text (`CartesianPoint(1.0, 2.0)`) |
| Integer beyond 2^53 | text, as for the other drivers |
| List, map | JSON array, object; their members converted the same way |

## The graph

The graph and its table ([graph.md](../user_guide/graph.md)) are built in the
browser from the page of rows.

- **graph, view, once, columns:** nodes and relationships are read only from columns
  typed as a node, relationship, path, list or map, so a JSON column holding a
  node-shaped object draws nothing.
- **graph, view, caption, order:** a node's caption skips a null `name` or `title`, and
  a node with no property shows its label.
- **graph, chips, listed, order:** labels come before relationship types, each in the
  order the page first holds them; a node with two labels counts under both.
- **graph, chips, graph, most linked:** the neighbours linked to the most picked nodes
  are drawn first, up to 300 nodes, with every relationship between drawn nodes.
- **graph, chips, graph, type:** a relationship type draws its relationships and their
  two ends.
- **graph, chips, opening, type:** a large page that holds no label opens on its first
  relationship type.
- **graph, travel, cap, no neighbours:** a chip with more than 300 nodes draws its first
  300 and no neighbours.

## Labels as tables

The Explorer's table list is the database's node labels, sorted.

- **explorer, neo4j, labels, counts:** each label carries its node count, read from
  Neo4j's count store (no scan) in one round trip, and no size.
- **explorer, neo4j, nodes, quoted:** in a label's browse query a backtick is doubled
  and a backslash written as its escape, so no label can end the name.

## Paging

- **query, cypher, paging, as written:** a page without **Order by** runs the
  query exactly as written, reading the result stream only as far as the page's
  last row; the server discards the rest.
- **query, cypher, paging, skip:** the rows before the offset are dropped a
  thousand at a time, never holding more.
- **query, cypher, paging, past the end:** a page past the last row is empty,
  with its columns.

## Order by

A sorted page is paged by the server, by sending the query as a subquery:

```cypher
CALL () {
<the query>
} RETURN `name`, `age` ORDER BY `age` DESC SKIP 100 LIMIT 50
```

- **query, cypher, order, explain:** the column names come from `EXPLAIN
  <query>`, which does not run it.
- **query, cypher, order, columns:** the columns are listed by name, a backtick
  doubled, since `RETURN *` would return them in alphabetical order.
- **query, cypher, order, alias:** a returned column without an alias fails with
  the server's error, which says so.
- **query, cypher, order, backtick:** a sort column whose name holds a backtick
  or a backslash is refused before connecting.
- **query, cypher, order, prefix:** a `CYPHER 5 …` prefix stays in front of the
  whole query, and a final `;` is dropped, also before a trailing comment.

Only a sorted page is wrapped: a subquery needs every column aliased
([query.md](../user_guide/query.md#cypher-on-neo4j)). `CALL () { … }` needs
Neo4j 5.23 or later.

## Read-only

- **query, cypher, read only, access mode:** a query, a CSV export, a dashboard
  query and the MCP `run_query` tool all run in read access mode, where the
  server refuses data writes, index and constraint changes and user
  administration.

Read mode still allows commands that end other users' work, which the driver
refuses itself:

- **query, cypher, read only, terminate:** a query holding `TERMINATE
  TRANSACTIONS` anywhere outside quotes and comments (it can follow `SHOW
  TRANSACTIONS` or a `CYPHER 5` prefix) is refused before connecting.
- **query, cypher, read only, kill:** a query naming `dbms.killConnection` or
  `dbms.killConnections` anywhere is refused before connecting.
- **query, cypher, read only, escapes:** a `\uXXXX` escape is read as its
  character before the driver looks, as Neo4j does: `\u0054ERMINATE` is
  `TERMINATE`, and an escaped quote ends a string.

`LOAD CSV`, which only reads, is allowed, as are the other procedures a read may
call (`db.clearQueryCaches`, the `dbms.list…` family).

## Scripts

A script is split as Cypher ([scripts.md](./scripts.md)).

- **scripts, neo4j, transactions:** a script runs in one write-mode session, each
  statement its own auto-commit transaction, so `CALL { … } IN TRANSACTIONS`
  works.
- **scripts, neo4j, status, counters:** the status names each non-zero server
  counter, in words.
- **scripts, neo4j, rows:** a statement that returns columns shows its rows, cut at
  the cap.

On a [read-only connection](./overview.md#read-only-connections) it runs in
read mode instead.

## Errors

- **query, cypher, error:** a server error is shown as its type and plain message
  (``CypherSyntaxError: Variable `x` not defined``), not the driver's
  `{neo4j_code: …} {gql_status: …}` rendering.
