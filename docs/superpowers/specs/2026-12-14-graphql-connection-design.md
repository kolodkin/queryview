# GraphQL connection — design

## Intent

Query a GraphQL API from QueryView like any other connection: browse what it
offers, run queries, build dashboards, let the agent read it. A connection is
the endpoint plus its auth credentials.

## Goals

- A **GraphQL** connection type: a **URL** and one of two ways to sign in.
  - **Header**: a name (default `Authorization`) and a secret **Value**
    (e.g. `Bearer …`); a blank value sends no header.
  - **OAuth client credentials**: **Token URL**, **Client ID**, secret
    **Client secret**, optional **Scope** and **Audience**. QueryView
    exchanges them for an access token and sends it as a bearer token. The
    token lives in memory only, is reused until it expires, and is fetched
    again on a 401. It is never saved and no tool returns it.
- **Explorer**, modelled on Neo4j's labels: the root query fields that need
  no arguments, sorted, no counts or sizes. Picking one runs a generated
  query of its scalar fields.
  - Introspection asks shallowly: the root field list first, one type when
    a field is picked, never the whole schema.
  - When the API refuses introspection the Explorer says so; queries still
    run.
- **Results** in the shared `meta`/`data` shape. Rows are the first list of
  objects in the response, searched from the root through single objects
  (so `characters { results }`, `Page { media }`, `posts { data }` and
  Relay `edges` give a row per item); a column per key. A response holding
  no such list gives one row, a column per root field. Nested values stay
  JSON in the cell. A column's type is named after its first non-null
  value, as Neo4j.
- **Paging** by the API, through variables the query declares; QueryView
  fills them from the page being shown:

  | Style | Variables | Filled with |
  | --- | --- | --- |
  | Offset | `$limit`, `$offset` | page size, rows to skip |
  | Page number | `$page`, `$perPage` | page number from 1, page size |
  | Cursor | `$first`, `$after` | page size, the previous page's `endCursor` |

  - **Auto-detect**: the Explorer's generated query picks the style from
    the field's own arguments (`limit`/`take` with `offset`/`skip`;
    `page` with `perPage`/`pageSize`/`limit`; `first` with `after`).
  - **Or else**: a hand-written query opts in by declaring the variables,
    wherever the API wants them (also nested, `options: {paginate: {page:
    $page}}`).
  - A cursor API cannot jump or go back, so a cursor-paged result offers
    only **Limit** and **Next**; **Previous** is greyed out, and the
    `offset N` label reads `cursor <value>`: the cursor the page was
    fetched after, blank on the first page, cut to `…` and its last 5
    characters (the start repeats from page to page), the whole value on
    hover. Each page's
    answer carries its `pageInfo.endCursor`, and **Next** sends it back as
    `$after`: one request per page, no walking. **Next** greys out when the
    API reports no next page. Changing **Limit**, sorting, refreshing or
    reloading starts again from the first page.
  - A query declaring none of them is paged on the response after it
    arrives.
- **Size cap**: a response over a fixed size stops downloading, with an
  error naming the API's limit argument as the fix.
- **Order by** sorts the rows that arrived: the whole result when paged on
  the response, one page when the API paged it.
- **Read-only**: a query, CSV export, dashboard query and the agent's
  `run_sql` refuse a `mutation` or `subscription` before sending. Scripts
  send the text as one document, mutations allowed, no `;` split.
- GraphQL `errors` show as the request's error, whatever the HTTP status.
- The agent may add a GraphQL connection (`add_connection`).

## Non-goals

- Graph view: results are trees without node ids.
- Root fields with required arguments in the Explorer: write the query.
- Auto-detecting paging arguments nested inside an input object, or under
  other names: declare the variables in the query.
- A paging-style setting on the connection or in the UI.
- OAuth user login (authorization code), signed-JWT client auth.
- User-set variables, multiple headers, subscriptions, schema-aware
  autocomplete.

## Anti-goals

- Presenting response-side paging as cheap: without `$limit` the list is
  fetched whole, up to the cap.

## Approaches

- **A. Neo4j-like** (picked): one flat list from introspection, untyped
  nested values, paging outside the query. Matches what GraphQL can do.
- **B. Postgres-like:** types as tables with typed columns and a wrapped
  `LIMIT`/`ORDER BY`. GraphQL has no generic wrap, and its fields nest.
- **C. Schema browser:** list every type, not data. Nothing to run on click.

## Checked against public APIs

Eight live endpoints, introspection plus the generated browse queries:

- Lists wrapped in one object on four of them, hence the row rule.
- Introspection refused on one and depth-limited on another, hence the
  shallow, per-type requests.
- One click returned 10.6 MB and 23,919 rows from an API with no limit
  argument, hence the cap.
- A schema of 327 root fields and 2 MB, hence no whole-schema fetch.
- `$limit`/`$offset` returned exactly the page asked for.
- A bad query answers HTTP 200 with `errors`; a `mutation` writes over the
  same endpoint.

- Cursors on five cursor-paged APIs ran 23 to 46 characters, longer when
  the query sorts, hence the cut label.

Not checked: an authenticated endpoint, OAuth against a real provider.

## Left to the builder

- No new runtime dependency: `httpx` is already installed.
- How the operation type is read for the read-only check (comments and
  strings blanked first, as `mask_sql` does for the other dialects).
- The cap's size (20 MB proposed).
- How the cursor travels: an optional field on the query request and its
  answer, and on the driver's `run_query` and result, ignored by the other
  drivers (as DuckDB's folder-mode arguments are).
- Builder's call: no database picker (`requires_database = False`).
- Tests run against a live mock GraphQL server, started like the other
  backing services (CI and `claudeai/run.sh`); a real small server from a
  test-only dependency, so introspection is genuine, with a token endpoint
  for the OAuth mode. Layers per `vmodel`; one e2e spec: connect, browse a
  field, run a query, mutation refused.
- Docs of record: `docs/architecture/graphql.md`, plus the GraphQL parts of
  `connect.md`, `creds.md`, `explorer.md`, `query.md`, `scripts.md`,
  `mcp.md`.
