# GraphQL connection — design

## Intent

Query a GraphQL API from QueryView like any other connection: browse what it
offers, run queries, build dashboards, let the agent read it. A connection is
the endpoint plus its auth credentials.

## Goals

- A **GraphQL** connection type: **URL**, **Header** (default
  `Authorization`) and a secret **Value** (e.g. `Bearer …`); blank value
  sends no header.
- **Explorer**, modelled on Neo4j's labels: introspection lists the root
  query fields that need no arguments, sorted, no counts or sizes. Picking
  one runs a generated query of its scalar fields.
- **Results** in the shared `meta`/`data` shape: a query whose one root field
  is a list of objects gives a row per item and a column per key; anything
  else gives one row, a column per root field. Nested values stay JSON in the
  cell. A column's type is named after its first non-null value, as Neo4j.
- **Paging and Order by** apply to the response after it arrives.
- **Read-only**: a query, CSV export, dashboard query and the agent's
  `run_sql` refuse a `mutation` or `subscription` before sending. Scripts
  send the text as one document, mutations allowed, no `;` split.
- GraphQL `errors` show as the request's error.
- The agent may add a GraphQL connection (`add_connection`).

## Non-goals

- Graph view: results are trees without node ids.
- Root fields with required arguments in the Explorer: write the query.
- Variables, multiple headers, subscriptions, server-side paging (Relay
  cursors), schema-aware autocomplete.

## Anti-goals

- Presenting the response-side paging as cheap: a huge list is fetched whole.

## Approaches

- **A. Neo4j-like** (picked): one flat list from introspection, untyped
  nested values, paging outside the query. Matches what GraphQL can do.
- **B. Postgres-like:** types as tables with typed columns and a wrapped
  `LIMIT`/`ORDER BY`. GraphQL has no generic wrap, and its fields nest.
- **C. Schema browser:** list every type, not data. Nothing to run on click.

## Left to the builder

- No new runtime dependency: `httpx` is already installed.
- How the operation type is read for the read-only check (comments and
  strings blanked first, as `mask_sql` does for the other dialects).
- Builder's call: no database picker (`requires_database = False`).
- Tests run against a live mock GraphQL server, started like the other
  backing services (CI and `claudeai/run.sh`); a real small server from a
  test-only dependency, so introspection is genuine. Layers per `vmodel`;
  one e2e spec: connect, browse a field, run a query, mutation refused.
- Docs of record: `docs/architecture/graphql.md`, plus the GraphQL parts of
  `connect.md`, `explorer.md`, `query.md`, `scripts.md`, `mcp.md`.
