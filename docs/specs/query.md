# Queries

How a query is paged, sorted and timed. Writing one is in [query.md](../user_guide/query.md), a
driver's own rules in [neo4j.md](./neo4j.md), [graphql.md](./graphql.md) and [rest.md](./rest.md).

## Cursor paging

`/api/db/query` also takes `cursor`, for a
[cursor-paged](./graphql.md#cursor) query.

- `/api/db/query` returns the page after the `cursor` it is sent, the first page without
  one; `format:"csv"` and `connection` take it the same way.
  <!-- req: query, cursor, sent -->
- The answer to a cursor-paged query adds `cursor_paged: true` and `next_cursor`, the
  value to send for the next page, `null` on the last. <!-- req: query, cursor, next -->
- Any other query's answer carries neither field.
  <!-- req: query, cursor, other queries -->

## Sorting and limits

- A sort column is quoted with the driver's identifier quote and its direction is `ASC`
  unless it says `DESC`, so `order_by` cannot inject SQL.
  <!-- req: query, order, quoted -->
- A sort column whose name holds the driver's quote character, or a backslash where the
  dialect escapes with it, fails the query rather than leaving it unsorted.
  <!-- req: query, order, refused -->
- A request runs within the session's [query
  timeout](../user_guide/queryview.md#query-timeout), the connect probe included.
  <!-- req: query, timeout, applies, session -->
- A stored timeout outside 1–600 counts as 30.
  <!-- req: query, timeout, applies, out of range -->
- ClickHouse, Postgres, SQLite and Neo4j end a request at that limit.
  <!-- req: query, timeout, applies, drivers -->
- In ClickHouse's [timeout message](../user_guide/queryview.md#query-timeout), `<n>` is
  the request's read limit.
  <!-- req: query, timeout, message, clickhouse -->
