# Neo4j driver

How a Neo4j connection fits an app built around SQL rows. What a user sees is
in [query.md](../user_guide/query.md) and
[explorer.md](../user_guide/explorer.md).

## Connection

The driver talks Bolt through the official `neo4j` package: `bolt://host:port`,
one connection per request, closed after. A blank username connects without a
login. Every request but a script opens its session in read access mode.

## Values

<!-- req: values -->
A result is the same `meta` and row-major `data` every driver returns. Graph
values become plain JSON objects:

| Cypher value | In the rows |
| --- | --- |
| Node | `{"id": <element id>, "labels": [...], "properties": {...}}`, labels sorted |
| Relationship | `{"id", "type", "start": <element id>, "end": <element id>, "properties"}` |
| Path | `{"nodes": [...], "relationships": [...]}` |
| Date, time, duration | ISO text (`2026-01-02`, `P2D`) |
| Point | text (`CartesianPoint(1.0, 2.0)`) |
| Integer beyond 2^53 | text, as for the other drivers |
| List, map | JSON array, object; their members converted the same way |

Cypher columns are untyped, so a column's `type` is named after its first
non-null value in the page (`Node`, `Relationship`, `Path`, `String`,
`Integer`, `List`, `Map`, `Date`, …) and is blank when every value is null.

## Labels as tables

<!-- req: browse -->
The Explorer's table list is the database's node labels, sorted. Each carries
its node count, read from Neo4j's count store (no scan), no size, and the
query that browses it: ``MATCH (n:`Label`) RETURN n``, a backtick in the label
doubled and a backslash written as its escape, so no label can end the name. The database list leaves out `system`.

## Paging

<!-- req: paging -->
A page without **Order by** runs the query exactly as written. The driver
reads the result stream as far as the page's last row, drops the rows before
the offset a thousand at a time (never holding more), and has the server
discard the rest. A page past the last row is
empty, with its columns.

## Order by

<!-- req: order-by -->
A sorted page is paged by the server. The driver takes the column names from
`EXPLAIN <query>`, which does not run it, then sends:

```cypher
CALL () {
<the query>
} RETURN `name`, `age` ORDER BY `age` DESC SKIP 100 LIMIT 50
```

- The columns are listed by name, a backtick doubled: `RETURN *` would return
  them in alphabetical order.
- Only a sorted page is wrapped: a subquery needs every column aliased
  ([query.md](../user_guide/query.md#cypher-on-neo4j)).
- A sort column whose name holds a backtick or a backslash is refused before
  connecting.
- A `CYPHER 5 …` prefix stays in front of the whole query, and a final `;`
  is dropped, also before a trailing comment.
- `CALL () { … }` needs Neo4j 5.23 or later.

## Read-only

<!-- req: read-only -->
A query, a CSV export, a dashboard query and the MCP `run_sql` tool all run in
read access mode: the server refuses data writes, index and constraint
changes and user administration (`Writing in read access mode not allowed`).
Read mode still allows:

- `TERMINATE TRANSACTIONS`, which ends other users' transactions. The driver
  refuses a query holding that command anywhere outside quotes and comments
  (it can follow `SHOW TRANSACTIONS` or a `CYPHER 5` prefix), before
  connecting.
- `dbms.killConnection` and `dbms.killConnections`, which end other users'
  connections. The driver refuses a query naming either, anywhere.
- `LOAD CSV`, which only reads, into a query that cannot write. It is allowed,
  as are the other procedures a read may call (`db.clearQueryCaches`, the
  `dbms.list…` family).

Neo4j reads a `\uXXXX` escape as its character before anything else, so the
driver does too before it looks: `\u0054ERMINATE` is `TERMINATE`, and an
escaped quote ends a string.

## Scripts

<!-- req: script -->
A script is split as Cypher ([scripts.md](./scripts.md)) and runs in one
write-mode session, each statement its own auto-commit transaction, so
`CALL { … } IN TRANSACTIONS` works. A statement that returns columns shows its
rows; any other shows what it changed, from the server's counters
(`2 nodes created, 1 relationship created`), or `OK`.

On a [read-only connection](./overview.md#read-only-connections) it runs in
read mode instead.

## Errors

A server error is shown as its type and plain message
(``CypherSyntaxError: Variable `x` not defined``), not the driver's
`{neo4j_code: …} {gql_status: …}` rendering.

## Related docs

- [overview.md](./overview.md) — the driver contract and read-only connections.
- [scripts.md](./scripts.md) — how a script is split into statements.
- [query.md](../user_guide/query.md) — what a user sees of a Cypher result.
- [explorer.md](../user_guide/explorer.md) — labels in the Explorer.
