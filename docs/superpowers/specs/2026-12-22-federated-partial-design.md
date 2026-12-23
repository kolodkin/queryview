# Federated dashboards: isolate a failing connection, skip queries by parameter

## Why

A federated dashboard shows several tenants side by side, one connection each,
listed by a text param (`workspace.tenants`, one per line). Today one bad
connection fails the whole run, even for a tenant nobody listed, and every
unlisted tenant's queries still open a connection and take one of the 5 run
slots to return nothing.

## Goals, non-goals, anti-goals

- Goal A: a dashboard that opts in gets the queries that worked, plus a status
  for each connection and each query, so it can print "NORTHWIND: connection not
  found".
- Goal B: a query entry can be skipped by a param's value, before any lookup.
- Non-goal: an expression language; reusing Neo4j connections (its own change).
- Anti-goals: a saved dashboard changing behavior without opting in; a failed
  or skipped query that looks like an empty result.

## Approaches for the opt-in (A)

1. **Per query entry (recommended):** `on_error: report` on a federated entry.
   That entry's failure, or its connection's failed lookup, is reported and the
   run goes on. It touches only `QueryEntry`, like `when`: no store column, no
   `meta.yaml` field, no new push or API argument. An entry without it stays
   fail-fast, so a dashboard can keep a must-have query fatal. Cost: it repeats
   on each entry (3 per tenant).
2. **Per dashboard:** `partial: true` beside `params`. One line, but a new
   dashboard field everywhere a dashboard travels: the store, git-sync
   `meta.yaml`, YAML import/export, `push_dashboard`, `/api/dashboards`, the
   viewer server. Every one of those also needs the older-server refusal note.
3. **Asked by the page at run time** (`/api/runqueries` flag). Rejected: a
   saved dashboard's behavior would then depend on whoever calls it, so
   `run_dashboard` over MCP and the page could disagree.

## Design (with approach 1)

### Entry shape

```yaml
coverage_northwind:
  connection: northwind
  query: MATCH ...
  on_error: report                                   # optional; default: fail
  when: {param: workspace.tenants, has_line: northwind}   # optional
```

- Both keys are federated-only, because a string entry has no keys. `on_error`
  takes only `report`.
- `when` holds exactly `param` and `has_line`. `has_line` is true when a line of
  the param's value equals the text, after trimming spaces and ignoring case.
  An empty value, or a value of only empty lines, matches nothing. `acme` does
  not match `acmecorp`.
- `when.param` must be a declared param. This is refused at push, at YAML
  import and in git-sync reads (strict, `queries_error` given the params), and
  on Save.

### Run order (`run_dashboard_on`)

1. Resolve the params: look up only the params' own connections, as today. A
   param error still fails the run.
2. Skip: drop every entry whose `when` is false. A skipped query is never
   looked up, takes no slot and can't fail anything.
3. Look up the connections of the remaining entries.
4. Run. An entry without `on_error: report` is fail-fast exactly as today. A
   reporting entry's failed lookup or failed query is recorded and the rest go
   on.
5. If no query ran without failing (all reporting entries failed, none
   skipped-only), the run fails as today with the first failure's message.

**Open question:** you wrote that a failure "fails only its own connection's
queries", but one of your tests expects "one query fails while another on the
same connection succeeds". I propose per query: a failed query is left out
alone, and a failed lookup leaves out every query on that connection.

### Reply and page

- `results` and `meta` hold only the queries that succeeded. A failed or
  skipped query is absent from `window.queries`, never `[]`.
- New `query_status`: `{name: {status: ok|failed|skipped, message?}}`, exposed
  to the page as `window.queryStatus`.
- `connections` (exists) gains `skipped` when all of a connection's queries
  were skipped. It is exposed as `window.connections`, and the pill and its
  `FederatedConnection` type learn `skipped`.
- `ok` is true for a partial run. `message` stays empty, so the page shows no
  dashboard-level banner.
- `onQueryResults(queries, params, error)` keeps its signature. A page reads
  the two new globals.

### Unchanged

Unfederated dashboards, `each` (a skipped entry fans out to nothing),
`<qv-select-view>` (its own run, which honors `when` and `on_error` the same
way), `run_dashboard` and `push_dashboard`, git sync, export, the viewer server
(same runner).

## Docs, tests, changelog

- **Docs:**
  - `architecture/dashboards.md`: `fail-fast` is reworded to name the opt-in.
    New IDs: `isolated-failure`, `skip-when`, `query-status`.
  - `user_guide/dashboard_authoring.md`: the two keys, `window.queryStatus`
    and `window.connections`.
  - The queryview skill: a short example.
- **Backend:**
  - One of two connections unknown, locked or refused. With `on_error` the
    other shows; without it the run fails.
  - One query fails while its sibling on the same connection succeeds.
  - Every connection fails.
  - A skipped entry on an unknown connection: the run succeeds, and the lookup
    is asserted never to have been called for it.
  - `has_line` cases: spaces, capitals, empty lines, an empty value, and `acme`
    against `acmecorp`.
  - An undeclared `when.param` is refused.
- **e2e:** edit the workspace param in the page, and the run re-runs with the
  new set: a skipped tenant disappears and a listed one shows.
- **CHANGELOG:**
  - **Added:** the two keys.
  - **Changed:** an older server refuses an entry carrying them
    (`unknown key 'when'`), so upgrade every server sharing a git-sync repo
    first.
