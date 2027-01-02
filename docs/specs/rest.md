# REST driver

How a REST API fits an app built around SQL rows: each GET endpoint is a table, and the
text QueryView stores and runs is a request line. What a user sees is in
[query.md](../user_guide/query.md#rest) and [explorer.md](../user_guide/explorer.md).

```
GET /v4/articles/?search=nasa&limit=$limit&offset=$offset
```

## Connection

A connection names a [**Schema URL**](#schema), or a **Base URL** and its **Endpoints**, one
path a line. The **Header**,
**Secret** and OAuth fields work as on a [GraphQL connection](./graphql.md#connection), and there is
no database picker.

- A REST connection with no URL, with one that is not `http` or `https`, or with a **Base
  URL** but no endpoint is refused. <!-- req: connect, rest, config, refused -->
- A REST connection's secret, or the token its OAuth sign-in returns, is sent with each
  request. <!-- req: connect, rest, config, signed in -->
- Connecting without a schema fetches the first endpoint that needs no parameter; when every one does, any
  HTTP answer from the **Base URL** will do. <!-- req: connect, rest, config, checked -->
- A typed endpoint is listed under its path without the paging part, and each `{name}` in it
  is a required parameter. <!-- req: explorer, rest, endpoints, typed -->

## Schema

The **Schema URL** is an OpenAPI 3.0 or 3.1, or Swagger 2.0, document, in JSON or YAML.

- Every GET endpoint is listed by path, except one whose success answer is described and not
  JSON, or that requires a header or cookie parameter.
  <!-- req: explorer, rest, endpoints, schema -->
- The API's address is the schema's first server, read against the schema's own URL, which
  stands in when none is named; a typed **Base URL** wins.
  <!-- req: connect, rest, schema, base url -->
- Number parameters named `page`, or `offset`, `skip` or `start`, and `limit`, `per_page`,
  `page_size`, `size` or `rows`, in any case, become [paging variables](#paging) and are not
  offered. <!-- req: explorer, rest, endpoints, paging -->
- An endpoint that pages only by a `cursor`, `after` or `starting_after` parameter, not one
  that takes a date, is marked so: only its first page is read. <!-- req: explorer, rest, endpoints, cursor -->
- Each other parameter carries its type, its allowed values, whether it is required, and
  whether a list is sent repeated or joined by commas.
  <!-- req: explorer, rest, endpoints, parameters -->
- A URL that answers with a web page or any other document is refused, saying so, as is a
  schema with no endpoint to list. <!-- req: connect, rest, schema, refused -->
- The endpoints are kept in process memory for 10 minutes per connection's settings;
  connecting reads them afresh. <!-- req: connect, rest, schema, kept -->

Only references inside the document are followed. `drivers/openapi.py` reads the
document and does no networking.

### Where a secret goes

- A secret or OAuth token goes only to the API's own host, and an OAuth client secret to the
  **Token URL**. <!-- req: connect, rest, secret, host -->
- A schema naming an API on another host than its own is refused when the connection signs
  in, until that address is typed as **Base URL**.
  <!-- req: connect, rest, secret, other host -->
- The schema is downloaded with the credentials only when the typed **Base URL** is on the
  schema's host. <!-- req: connect, rest, secret, schema -->

**Why ask:** the schema is a file someone else can change, and it would otherwise choose where
the secret goes. The check runs each time the schema is read, not only on connecting.

## Request line

- A request that is not one `GET`, whose path does not start with a single `/`, or that
  climbs with `..` is refused before anything is sent.
  <!-- req: query, rest, request, refused -->
- A `{name}` still in the request when it runs is an error naming it.
  <!-- req: query, rest, request, unfilled -->
- The request reaches the API as written: percent-encoding is kept, and a `$` is only a
  paging variable as a parameter's whole value. <!-- req: query, rest, request, as written -->

The path is appended to the base URL as text, so no request line can name another host.

## Rows

The first rule that fits gives the rows.

- A top-level list of objects is a row each. <!-- req: query, rest, rows, list -->
- An object with an `id` is one row, whatever lists it holds.
  <!-- req: query, rest, rows, single -->
- Otherwise the rows are the first list of objects, outermost first, not looking inside an
  object that has an `id`. <!-- req: query, rest, rows, envelope -->
- An empty list is no rows beside a row count of 0 (`count`, `totalResults`, `numFound`),
  a paging key (`offset`, `page`, `next`, `has_more`) or in a `FeatureCollection`.
  <!-- req: query, rest, rows, empty -->
- An answer whose row count is 0 has no rows, whatever lists of facets it holds further in.
  <!-- req: query, rest, rows, empty, facets -->
- Anything else is one row; a list or a plain value goes in a `value` column.
  <!-- req: query, rest, rows, other -->

**Why the `id` rule:** a single item often holds lists of its own, such as an article's
authors, and the search for a list alone shows those in the item's place. A single item
with no `id` still can.

**Why the counting rule:** a search with no match answers `{"count": 0, "results": []}`,
which would otherwise show as one row. An empty list with no such key beside it
(`{"data": [], "success": true}`) still does, since it looks like an item's own.

## Paging

| A parameter's whole value | Sent as |
| --- | --- |
| `$limit` | the page size |
| `$offset` | the rows to skip |
| `$page` | the page number, from 1 |

- The paging variables are filled from the page asked for.
  <!-- req: query, rest, paging, variables -->
- A request with neither `$offset` nor `$page` is paged on the answer: `$limit`, when there, is
  sent as the page's last row number, and the rows before the page are dropped.
  <!-- req: query, rest, paging, answer -->

Sorting a dashboard's query is as on [GraphQL](./graphql.md#order-by): the rows that arrived.

## Errors

- A status outside 200-299 reads `HTTP <status>:` and the answer's first 200 characters; a
  `Retry-After` adds when to try again. <!-- req: query, rest, error, status -->
- A redirect is not followed: the error names the new address.
  <!-- req: query, rest, error, redirect -->
- An answer that is empty or not JSON reads `the answer is not JSON`.
  <!-- req: query, rest, error, not json -->
- An answer over 20 MB is abandoned. <!-- req: query, rest, error, size -->

## Scripts

- Only `GET` runs in a script too, on any connection. <!-- req: scripts, rest, get only -->
- In a script `$limit` is filled with 100, the script row cap, and a full page is marked
  truncated. <!-- req: scripts, rest, limit -->
- After a shorter page of a request with `$page` or `$offset`, one more request asks whether
  rows follow, and the statement is marked truncated when they do: an API may cap its pages.
  <!-- req: scripts, rest, short page -->

A request with neither variable gives no such mark.

## Related docs

- [graphql.md](./graphql.md): the driver this one shares its HTTP code with.
- [scripts.md](./scripts.md): how a script is split and run.
