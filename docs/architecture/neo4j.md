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
doubled. The database list leaves out `system`.
