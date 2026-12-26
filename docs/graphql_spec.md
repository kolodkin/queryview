# GraphQL driver

How a GraphQL API fits an app built around SQL rows. It follows the
[Neo4j driver](./neo4j_spec.md): untyped nested values, nothing wrapped around the
query. What a user sees is in [query.md](./user_guide/query.md#graphql) and
[explorer.md](./user_guide/explorer.md).

## Connection

The driver posts `{query, variables}` as JSON to the connection's URL with
`httpx`, one request per page, under the session's query timeout. There is no
database picker.

- A connection with a **Secret** sends it as the value of its **Header**
  (`Authorization` unless named otherwise); a blank secret sends no header.
  <!-- req: connect, graphql, header, sent -->
- A GraphQL connection's URL, and the **Token URL**, must be `http` or `https`.
  <!-- req: connect, graphql, url -->

A connection with a **Token URL** signs in with OAuth client credentials: the
driver posts `grant_type=client_credentials`, the client ID, the **Secret** as
`client_secret`, and `scope` and `audience` when set, and sends the token it gets
as `Authorization: Bearer …`.

- The access token is held in process memory and reused until 30 seconds before it
  expires (an hour when the answer names no lifetime).
  <!-- req: connect, graphql, oauth, reused -->
- An access token serves only the client, secret, scope and audience that got it.
  <!-- req: connect, graphql, oauth, own secret -->
- A `401` from the API fetches a fresh token, once.
  <!-- req: connect, graphql, oauth, 401 -->
- A failed sign-in reads `token request failed: HTTP <status>`.
  <!-- req: connect, graphql, oauth, failed -->

## Root fields as tables

The Explorer's table list is the root query fields, sorted, with no counts or
sizes. Each carries the query that browses it.

- A field returning a scalar is left out, as is one whose argument is required and is
  not a paging argument. <!-- req: explorer, graphql, fields, left out -->
- Introspection asks for the query type's fields, then only the types the list needs, 50
  to a request, shallow enough for an API that limits query depth.
  <!-- req: explorer, graphql, fields, introspection -->
- A field's browse query selects the scalar fields of the type the field returns; a type
  with none (`itemPage { info results }`) selects each object field's scalars, one level
  down. <!-- req: explorer, graphql, rows, scalars -->
- A Relay connection selects `pageInfo { endCursor hasNextPage }` and its `nodes`, or
  its `edges { node }`. <!-- req: explorer, graphql, rows, connection -->
- Paging arguments become [paging variables](#paging), declared with the argument's own
  type. <!-- req: explorer, graphql, rows, paging -->
- An API that refuses introspection gives an error quoting its refusal; queries still
  run. <!-- req: explorer, graphql, refused, message -->

The first match wins: `first` with `after`; `page` with `perPage`, `pageSize` or
`limit`; `limit` or `take` with `offset` or `skip`.

## Values

A result is the same `meta` and row-major `data` every driver returns.

- A GraphQL query's rows are the first non-empty list of objects in the response's
  `data`, searched breadth-first from the root through single objects, so `itemPage {
  results }` gives a row per result. <!-- req: query, graphql, rows, list -->
- A Relay `edges` list gives a row per `node`. <!-- req: query, graphql, rows, edges -->
- A response holding no list of objects is one row, a column per root field.
  <!-- req: query, graphql, rows, single -->
- A response is no rows when it holds an empty `edges` or `nodes`, an empty list beside
  `pageInfo`, or one with no plain value beside it.
  <!-- req: query, graphql, rows, empty -->
- Nested objects and lists stay JSON in the cell, and are JSON text in a CSV.
  <!-- req: query, graphql, rows, nested -->
- Each key of a row object is a column, in first-seen order.
  <!-- req: query, graphql, rows, columns -->
- A GraphQL column's `type` is named after its first non-null value in the page
  (`String`, `Integer`, `Float`, `Boolean`, `List`, `Map`), blank when every value is
  null. <!-- req: query, graphql, rows, types -->
- Describing a query runs it for one row. <!-- req: query, graphql, rows, describe -->

## Errors

- A response carrying `errors` fails with `GraphQLError:` and its messages, whatever
  `data` came with it. <!-- req: query, graphql, error, errors -->
- A response that is not a GraphQL answer fails with `HTTP <status>:` and its first 200
  characters. <!-- req: query, graphql, error, not graphql -->
- Connecting sends `{ __typename }`, so an endpoint that does not answer it is not
  saved. <!-- req: query, graphql, error, connect -->

## Size cap

- A response is read as it arrives and abandoned past 20 MB, with an error naming the
  fix: the API's limit argument, or the paging variables below.
  <!-- req: query, graphql, size, abandoned -->

## Paging

The API pages a query that declares paging variables.

- The driver fills each paging variable it finds declared.
  <!-- req: query, graphql, paging, variables -->
- A variable counts as declared only in the operation's variable list, not in a string,
  a comment or an argument. <!-- req: query, graphql, paging, declared -->

| Variable | Filled with |
| --- | --- |
| `$limit`, `$perPage`, `$first` | the page size |
| `$offset` | the rows to skip |
| `$page` | the page number, from 1 |
| `$after` | the cursor, null on the first page |

- A query declaring none of `$offset`, `$page` and `$after` is paged on the response: a
  size variable it does declare is filled with the page's last row number, and the rows
  before the page are dropped. <!-- req: query, graphql, paging, response, start -->
- A page past the last row is empty.
  <!-- req: query, graphql, paging, response, past the end -->

## Cursor

- The result of a query declaring `$after` is marked cursor-paged and carries the next
  cursor, `pageInfo.endCursor` of the object holding the rows, when
  `pageInfo.hasNextPage` is true and the page has rows; otherwise none.
  <!-- req: query, graphql, paging, cursor, next -->
- A cursor that is not a string is passed on as one.
  <!-- req: query, graphql, paging, cursor, text -->
- A page past the first asked for by offset, with no cursor, is an error: the first page
  is not repeated. <!-- req: query, graphql, paging, cursor, offset -->

The cursor for a page reaches the driver beside the request, not in its
arguments (`page_cursor` in `drivers/base.py`), so no other driver changes.

## Order by

- **Order by** sorts the whole result when the query declares no paging variable,
  otherwise one page. <!-- req: query, graphql, order, arrived -->
- Numbers sort as numbers, other values by their JSON text, nulls last in both
  directions. <!-- req: query, graphql, order, nulls -->
- A sort column whose name holds a double quote or a backslash is refused before the
  request. <!-- req: query, graphql, order, refused -->

## Read-only

- A query, a CSV export, a dashboard query and the MCP `run_query` tool refuse a
  document holding a `mutation` or `subscription` operation before the request.
  <!-- req: query, graphql, read only, refused -->
- Only the word opening a definition counts: comments and strings are blanked first, and
  a field, operation, variable, fragment or directive may bear the name.
  <!-- req: query, graphql, read only, definition -->

## Scripts

A script is split at `;` like any other ([scripts_spec.md](./scripts_spec.md#one-split-twice)).

- Each statement is sent as one GraphQL document, as written, with no variables.
  <!-- req: scripts, graphql, document, sent -->
- A mutation's result shows as rows, capped like any script statement's.
  <!-- req: scripts, graphql, mutation, result -->
- A [read-only connection](./connect_spec.md#read-only-connections) refuses a script's
  `mutation` before it is sent. <!-- req: scripts, graphql, read only -->

## Dashboard values

A text value is substituted as a GraphQL string: double-quoted, a `"` or `\`
inside it backslash-escaped (the driver's `string_quote`).

## Related docs

- [neo4j_spec.md](./neo4j_spec.md): the driver this one is modelled on.
- [scripts_spec.md](./scripts_spec.md): how a script is split and run.
- [api_spec.md](./api_spec.md): the query endpoint and its cursor.
- [query.md](./user_guide/query.md#graphql): writing a GraphQL query.
