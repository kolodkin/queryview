# GraphQL driver

How a GraphQL API fits an app built around SQL rows. It follows the
[Neo4j driver](./neo4j.md): untyped nested values, nothing wrapped around the
query. What a user sees is in [query.md](../user_guide/query.md#graphql) and
[explorer.md](../user_guide/explorer.md).

## Connection

The driver posts `{query, variables}` as JSON to the connection's URL with
`httpx`, one request per page, under the session's query timeout. There is no
database picker.

<!-- req: auth-header -->
A connection with a **Secret** sends it as the value of its **Header**
(`Authorization` unless named otherwise); a blank secret sends no header.

<!-- req: oauth -->
A connection with a **Token URL** signs in with OAuth client credentials
instead: the driver posts `grant_type=client_credentials`, the client ID, the
**Secret** as `client_secret`, and `scope` and `audience` when set, and sends
the access token it gets as `Authorization: Bearer …`. The token is held in
process memory only, for the client, secret, scope and audience that got it,
reused until 30 seconds before it expires (an hour when
the answer names no lifetime), and fetched afresh, once, when the API answers
401. A failed sign-in reads `token request failed: HTTP <status>`.

## Root fields as tables

<!-- req: browse -->
The Explorer's table list is the root query fields, sorted, with no counts or
sizes. Each carries the query that browses it: the field with the scalar
fields of the type it returns.

- A field returning a scalar is left out, as is one whose argument is required
  and is not a paging argument.
- A type with no scalar fields of its own (`itemPage { info results }`)
  selects each object field's scalars, one level down.
- A Relay connection selects `pageInfo { endCursor hasNextPage }` and its
  `nodes`, or its `edges { node }`.
- Paging arguments become [paging variables](#paging), declared with the
  argument's own type. The first match wins: `first` with `after`; `page` with
  `perPage`, `pageSize` or `limit`; `limit` or `take` with `offset` or `skip`.

Introspection never asks for the whole schema: the query type's name, its
fields, then only the types the list needs, 50 to a request, each request
shallow enough for an API that limits query depth. An API that refuses
introspection gives an error quoting its refusal; queries still run.

## Values

<!-- req: values -->
A result is the same `meta` and row-major `data` every driver returns. The
rows are the first non-empty list of objects in the response's `data`,
searched breadth-first from the root through single objects, so
`itemPage { results }` gives a row per result. A Relay `edges` list gives a
row per `node`. Each key is a column, in first-seen order. A response holding
no such list is one row, a column per root field; or no rows, when it holds an
empty `edges` or `nodes`, an empty list beside `pageInfo`, or one with no
plain value beside it.

Nested objects and lists stay JSON in the cell, and as JSON text in a CSV. A
column's `type` is named after its first non-null value in the page (`String`,
`Integer`, `Float`, `Boolean`, `List`, `Map`) and is blank when every value is
null. Describing a query runs it for one row.

## Errors

<!-- req: errors -->
A response carrying `errors` fails with `GraphQLError:` and its messages,
whatever the HTTP status and whatever `data` came with it. A response that is
not a GraphQL answer fails with `HTTP <status>:` and its first 200 characters.
Connecting sends `{ __typename }`, so an endpoint that does not answer it is
not saved.

## Size cap

<!-- req: size-cap -->
A response is read as it arrives and abandoned past 20 MB, with an error
naming the fix: the API's limit argument, or the paging variables below.

## Paging

<!-- req: paging -->
The API pages a query that declares paging variables; the driver fills each
one it finds declared:

| Variable | Filled with |
| --- | --- |
| `$limit`, `$perPage`, `$first` | the page size |
| `$offset` | the rows to skip |
| `$page` | the page number, from 1 |
| `$after` | the cursor, null on the first page |

A query declaring none of `$offset`, `$page` and `$after` cannot be told where
to start, so it is paged on the response: a size variable it does declare is
filled with the page's last row number, and the rows before the page are
dropped.

## Cursor

<!-- req: cursor -->
A query declaring `$after` is cursor-paged: the page's result is marked so and
carries the next cursor, `pageInfo.endCursor` of the object holding the rows,
when `pageInfo.hasNextPage` is true and the page has rows; otherwise none. The
cursor for a page reaches the driver beside the request, not in its arguments
(`page_cursor` in `drivers/base.py`), so no other driver changes. A cursor
that is not a string is passed on as one. A page past
the first asked for by offset, with no cursor, is an error: the first page is
not repeated.

## Order by

<!-- req: order-by -->
**Order by** sorts the rows that arrived: the whole result when the query
declares no paging variable, otherwise one page. Numbers sort as numbers, other
values by their JSON text, nulls last in both directions. A sort column whose
name holds a double quote or a backslash is refused before the request.

## Read-only

<!-- req: read-only -->
A query, a CSV export, a dashboard query and the MCP `run_query` tool send only
queries: a document holding a `mutation` or `subscription` operation is
refused before the request. Only the word opening a definition counts:
comments and strings are blanked first, and a field, operation, variable,
fragment or directive may bear the name.

## Scripts

<!-- req: script -->
A script is split at `;` like any other
([scripts.md](./scripts.md#one-split-twice)), and each statement is sent as
one GraphQL document, as written, with no variables. A `mutation` runs here
and nowhere else, and not on a
[read-only connection](./connections.md#read-only-connections). A document's result shows as rows, capped like any script
statement's.

## Dashboard values

A text value is substituted as a GraphQL string: double-quoted, a `"` or `\`
inside it backslash-escaped (the driver's `string_quote`).

## Related docs

- [neo4j.md](./neo4j.md): the driver this one is modelled on.
- [scripts.md](./scripts.md): how a script is split and run.
- [api.md](./api.md): the query endpoint and its cursor.
- [query.md](../user_guide/query.md#graphql): writing a GraphQL query.
