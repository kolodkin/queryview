# GraphQL driver

How a GraphQL API fits an app built around SQL rows. It follows the
[Neo4j driver](./neo4j.md): untyped nested values, nothing wrapped around the
query. What a user sees is in [query.md](../user_guide/query.md#graphql) and
[explorer.md](../user_guide/explorer.md).

## Connection

The driver posts `{query, variables}` as JSON to the connection's URL with
`httpx`, one request per page, under the session's query timeout. There is no
database picker.

- **connect, graphql, header, sent:** a connection with a **Secret** sends it as the
  value of its **Header** (`Authorization` unless named otherwise); a blank secret
  sends no header.
- **connect, graphql, url:** the URL, and the **Token URL**, must be `http` or
  `https`.

A connection with a **Token URL** signs in with OAuth client credentials: the
driver posts `grant_type=client_credentials`, the client ID, the **Secret** as
`client_secret`, and `scope` and `audience` when set, and sends the token it gets
as `Authorization: Bearer …`.

- **connect, graphql, oauth, reused:** the token is held in process memory and reused
  until 30 seconds before it expires (an hour when the answer names no lifetime).
- **connect, graphql, oauth, own secret:** a token serves only the client, secret,
  scope and audience that got it.
- **connect, graphql, oauth, 401:** a `401` from the API fetches a fresh token, once.
- **connect, graphql, oauth, failed:** a failed sign-in reads `token request failed:
  HTTP <status>`.

## Root fields as tables

The Explorer's table list is the root query fields, sorted, with no counts or
sizes. Each carries the query that browses it.

- **explorer, graphql, fields, left out:** a field returning a scalar is left out, as
  is one whose argument is required and is not a paging argument.
- **explorer, graphql, fields, introspection:** introspection asks for the query type's
  fields, then only the types the list needs, 50 to a request, shallow enough for
  an API that limits query depth.
- **explorer, graphql, rows, scalars:** the query selects the scalar fields of the type
  the field returns; a type with none (`itemPage { info results }`) selects each
  object field's scalars, one level down.
- **explorer, graphql, rows, connection:** a Relay connection selects `pageInfo {
  endCursor hasNextPage }` and its `nodes`, or its `edges { node }`.
- **explorer, graphql, rows, paging:** paging arguments become
  [paging variables](#paging), declared with the argument's own type.
- **explorer, graphql, refused, message:** an API that refuses introspection gives an
  error quoting its refusal; queries still run.

The first match wins: `first` with `after`; `page` with `perPage`, `pageSize` or
`limit`; `limit` or `take` with `offset` or `skip`.

## Values

A result is the same `meta` and row-major `data` every driver returns.

- **query, graphql, rows, list:** the rows are the first non-empty list of
  objects in the response's `data`, searched breadth-first from the root through
  single objects, so `itemPage { results }` gives a row per result.
- **query, graphql, rows, edges:** a Relay `edges` list gives a row per `node`.
- **query, graphql, rows, single:** a response holding no such list is one row, a
  column per root field.
- **query, graphql, rows, empty:** a response is no rows when it holds an empty
  `edges` or `nodes`, an empty list beside `pageInfo`, or one with no plain value
  beside it.
- **query, graphql, rows, nested:** nested objects and lists stay JSON in the
  cell, and are JSON text in a CSV.
- **query, graphql, rows, types:** each key is a column, in first-seen order, its
  `type` named after its first non-null value in the page (`String`, `Integer`,
  `Float`, `Boolean`, `List`, `Map`), blank when every value is null.
- **query, graphql, rows, describe:** describing a query runs it for one row.

## Errors

- **query, graphql, error, errors:** a response carrying `errors` fails with
  `GraphQLError:` and its messages, whatever `data` came with it.
- **query, graphql, error, not graphql:** a response that is not a GraphQL answer
  fails with `HTTP <status>:` and its first 200 characters.
- **query, graphql, error, connect:** connecting sends `{ __typename }`, so an
  endpoint that does not answer it is not saved.

## Size cap

- **query, graphql, size, abandoned:** a response is read as it arrives and
  abandoned past 20 MB, with an error naming the fix: the API's limit argument,
  or the paging variables below.

## Paging

The API pages a query that declares paging variables.

- **query, graphql, paging, variables:** the driver fills each paging variable it
  finds declared.
- **query, graphql, paging, declared:** a variable counts as declared only in the
  operation's variable list, not in a string, a comment or an argument.

| Variable | Filled with |
| --- | --- |
| `$limit`, `$perPage`, `$first` | the page size |
| `$offset` | the rows to skip |
| `$page` | the page number, from 1 |
| `$after` | the cursor, null on the first page |

- **query, graphql, paging, response, start:** a query declaring none of
  `$offset`, `$page` and `$after` is paged on the response: a size variable it
  does declare is filled with the page's last row number, and the rows before the
  page are dropped.
- **query, graphql, paging, response, past the end:** a page past the last row is
  empty.

## Cursor

- **query, graphql, paging, cursor, next:** the result of a query declaring
  `$after` is marked cursor-paged and carries the next cursor,
  `pageInfo.endCursor` of the object holding the rows, when
  `pageInfo.hasNextPage` is true and the page has rows; otherwise none.
- **query, graphql, paging, cursor, text:** a cursor that is not a string is
  passed on as one.
- **query, graphql, paging, cursor, offset:** a page past the first asked for by
  offset, with no cursor, is an error: the first page is not repeated.

The cursor for a page reaches the driver beside the request, not in its
arguments (`page_cursor` in `drivers/base.py`), so no other driver changes.

## Order by

- **query, graphql, order, arrived:** **Order by** sorts the whole result when the
  query declares no paging variable, otherwise one page.
- **query, graphql, order, nulls:** numbers sort as numbers, other values by their
  JSON text, nulls last in both directions.
- **query, graphql, order, refused:** a sort column whose name holds a double
  quote or a backslash is refused before the request.

## Read-only

- **query, graphql, read only, refused:** a query, a CSV export, a dashboard query
  and the MCP `run_query` tool refuse a document holding a `mutation` or
  `subscription` operation before the request.
- **query, graphql, read only, definition:** only the word opening a definition
  counts: comments and strings are blanked first, and a field, operation,
  variable, fragment or directive may bear the name.

## Scripts

A script is split at `;` like any other ([scripts.md](./scripts.md#one-split-twice)).

- **scripts, graphql, document, sent:** each statement is sent as one GraphQL
  document, as written, with no variables.
- **scripts, graphql, mutation, result:** a mutation's result shows as rows, capped
  like any script statement's.
- **scripts, graphql, read only:** a
  [read-only connection](./overview.md#read-only-connections) refuses a script's
  `mutation` before it is sent.

## Dashboard values

A text value is substituted as a GraphQL string: double-quoted, a `"` or `\`
inside it backslash-escaped (the driver's `string_quote`).

## Related docs

- [neo4j.md](./neo4j.md): the driver this one is modelled on.
- [scripts.md](./scripts.md): how a script is split and run.
- [api.md](./api.md): the query endpoint and its cursor.
- [query.md](../user_guide/query.md#graphql): writing a GraphQL query.
