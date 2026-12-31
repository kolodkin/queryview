# Neo4j driver

How a Neo4j connection fits an app built around SQL rows. What a user sees is
in [query.md](../user_guide/query.md) and
[explorer.md](../user_guide/explorer.md).

## Connection

The driver talks Bolt through the official `neo4j` package, its driver
[held per session](./connect.md#held-connections).

- A Neo4j connection is `bolt://host:port`. <!-- req: connect, neo4j, bolt -->
- A blank Neo4j username connects without a login.
  <!-- req: connect, neo4j, no login -->
- A Neo4j connection's database picker lists the server's databases but `system`, or
  only the named one. <!-- req: connect, neo4j, databases -->
- A Neo4j connect that fails is an error result, and the driver is closed.
  <!-- req: connect, neo4j, failed -->

Every request but a script opens its session in read access mode.

## Values

A result is the same `meta` and row-major `data` every driver returns.

- A node, relationship or path becomes a plain JSON object, wherever it sits: in a cell,
  a list or a map. <!-- req: query, cypher, values, graph -->
- A date, time, duration, point or integer beyond 2^53 becomes text, inside properties
  too. <!-- req: query, cypher, text values, converted -->
- A node's labels are sorted. <!-- req: query, cypher, values, labels -->
- Cypher columns are untyped, so a column's `type` is named after its first non-null
  value in the page, and is blank when every value is null.
  <!-- req: query, cypher, types, first value -->

| Cypher value | In the rows |
| --- | --- |
| Node | `{"id": <element id>, "labels": [...], "properties": {...}}`, labels sorted |
| Relationship | `{"id", "type", "start": <element id>, "end": <element id>, "properties"}` |
| Path | `{"nodes": [...], "relationships": [...]}` |
| Date, time, duration | ISO text (`2026-01-02`, `P2D`) |
| Point | text (`CartesianPoint(1.0, 2.0)`) |
| Integer beyond 2^53 | text, as for the other drivers |
| List, map | JSON array, object; their members converted the same way |

### On the wire

- A node or relationship that repeats in a reply of `/api/db/query`, `/api/db/around`,
  `/api/db/execute` or `/api/runqueries` is sent once, in a top-level `shared` list, with
  `{"$ref": <its place in the list>}` wherever it stood.
  <!-- req: query, cypher, values, once -->
- The browser puts the objects back before anything reads the rows.
  <!-- req: query, cypher, values, once, browser -->
- MCP results and CSV carry every node in full. <!-- req: query, cypher, values, once, mcp -->

A reply with nothing repeated has no `shared`, nor has one whose data holds a
`$ref` key of its own.

**Why not compress the reply:** gzip looks back 32 KB, and a node with long text
repeats further apart than that: 12.8 MB of paths became 8 MB, against 0.9 MB this way.

**Why not load properties on a click:** **Rows** and **Table** show them at once.

## The graph

The graph and its table ([graph.md](../user_guide/graph.md)) are built in the
browser from the page of rows.

- Nodes and relationships are read only from columns typed as a node, relationship,
  path, list or map, so a JSON column holding a node-shaped object draws nothing.
  <!-- req: graph, view, once, columns -->
- A node's caption skips a null `name` or `title`, and a node with no property shows its
  label. <!-- req: graph, view, caption, order -->
- Labels come before relationship types, each in the order the page first holds them; a
  node with two labels counts under both. <!-- req: graph, chips, listed, order -->
- The neighbours linked to the most picked nodes are drawn first, up to 300 nodes, with
  every relationship between drawn nodes. <!-- req: graph, chips, graph, most linked -->
- A relationship type draws its relationships and their two ends.
  <!-- req: graph, chips, graph, type -->
- A large page that holds no label opens on its first relationship type.
  <!-- req: graph, chips, opening, type -->
- A chip with more than 300 nodes draws its first 300 and no neighbours.
  <!-- req: graph, travel, cap, no neighbours -->

## Labels as tables

The Explorer's table list is the database's node labels, sorted.

- Each node label carries its node count, read from Neo4j's count store (no scan) in one
  round trip, and no size. <!-- req: explorer, neo4j, labels, counts -->
- In a label's browse query a backtick is doubled and a backslash written as its escape,
  so no label can end the name. <!-- req: explorer, neo4j, nodes, quoted -->

## Paging

- A Cypher page without **Order by** runs the query exactly as written, reading the
  result stream only as far as the page's last row; the server discards the rest.
  <!-- req: query, cypher, paging, as written -->
- A Cypher page's rows before the offset are dropped a thousand at a time, never holding
  more. <!-- req: query, cypher, paging, skip -->
- A Cypher page past the last row is empty, with its columns.
  <!-- req: query, cypher, paging, past the end -->

## Order by

A sorted page is paged by the server, by sending the query as a subquery:

```cypher
CALL () {
<the query>
} RETURN `name`, `age` ORDER BY `age` DESC SKIP 100 LIMIT 50
```

- A sorted Cypher query's column names come from `EXPLAIN <query>`, which does not run
  it. <!-- req: query, cypher, order, explain -->
- A sorted Cypher query lists its columns by name, a backtick doubled, since `RETURN *`
  would return them in alphabetical order. <!-- req: query, cypher, order, columns -->
- A returned column without an alias fails with the server's error, which says so.
  <!-- req: query, cypher, order, alias -->
- A sort column whose name holds a backtick or a backslash is refused before connecting.
  <!-- req: query, cypher, order, backtick -->
- A `CYPHER 5 …` prefix stays in front of the whole query, and a final `;` is dropped,
  also before a trailing comment. <!-- req: query, cypher, order, prefix -->

Only a sorted page is wrapped: a subquery needs every column aliased
([query.md](../user_guide/query.md#cypher-on-neo4j)). `CALL () { … }` needs
Neo4j 5.23 or later.

## Read-only

- A Cypher query, a CSV export, a dashboard query and the MCP `run_query` tool all run
  in read access mode, where the server refuses data writes, index and constraint
  changes and user administration. <!-- req: query, cypher, read only, access mode -->

Read mode still allows commands that end other users' work, which the driver
refuses itself:

- A query holding `TERMINATE TRANSACTIONS` anywhere outside quotes and comments (it can
  follow `SHOW TRANSACTIONS` or a `CYPHER 5` prefix) is refused before connecting.
  <!-- req: query, cypher, read only, terminate -->
- A query naming `dbms.killConnection` or `dbms.killConnections` anywhere is refused
  before connecting. <!-- req: query, cypher, read only, kill -->
- A `\uXXXX` escape is read as its character before the driver looks, as Neo4j does:
  `\u0054ERMINATE` is `TERMINATE`, and an escaped quote ends a string.
  <!-- req: query, cypher, read only, escapes -->

`LOAD CSV`, which only reads, is allowed, as are the other procedures a read may
call (`db.clearQueryCaches`, the `dbms.list…` family).

## Scripts

A script is split as Cypher ([scripts.md](./scripts.md)).

- A script runs in one write-mode session, each statement its own auto-commit
  transaction, so `CALL { … } IN TRANSACTIONS` works.
  <!-- req: scripts, neo4j, transactions -->
- The status names each non-zero server counter, in words.
  <!-- req: scripts, neo4j, status, counters -->
- A statement that returns columns shows its rows, cut at the cap.
  <!-- req: scripts, neo4j, rows -->

On a [read-only connection](./connect.md#read-only-connections) it runs in
read mode instead.

## Errors

- A server error is shown as its type and plain message (``CypherSyntaxError: Variable
  `x` not defined``), not the driver's `{neo4j_code: …} {gql_status: …}` rendering.
  <!-- req: query, cypher, error -->
