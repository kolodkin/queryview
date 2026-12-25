# Dashboard query runs

How a dashboard's queries run and which connection each runs on. Building a
dashboard is in [dashboard_authoring.md](../user_guide/dashboard_authoring.md)
and using one in [dashboard.md](../user_guide/dashboard.md); the request
and reply are in [api.md](./api.md).

## Running the queries: `/api/runqueries`

The browser POSTs `{queries, params, values}` to `/api/runqueries`: the
dashboard's queries as written, its `params` declaration and the chosen
values.

- **dashboard, run, columns:** the reply is column-oriented results and the resolved
  selectors.
- **dashboard, run, together:** up to five queries run at once, across connections, and
  the results keep the dashboard's order.
- **dashboard, run, no queries:** `queries` may be empty when there are `params`, so a
  page of selectors alone resolves them.
- **dashboard, run, as written:** without `params` a placeholder is left as written.

Each query is wrapped in a paginated subselect capped at 1000 rows. Switching the
connection or database re-runs them.

A [federated](../user_guide/dashboard_authoring.md#federated-dashboards) dashboard's queries and
`options_query` each run on the connection they name instead, with no session
gate: it runs in a disconnected session, or one on a locked connection.

- **dashboard, federated, no session, locked:** a session on a locked connection runs a
  federated dashboard that names others.
- **dashboard, federated, mixed, body:** a mixed body is a `400`: `every query and
  options_query names a connection, or none does`.
- **dashboard, status, connections, reply:** the reply, failed or not, carries
  `connections`, one entry per named connection in first-use order: `{name,
  database, status, queries, message?}`.
- **dashboard, status, connections, own failure:** a failing query or `options_query`
  marks only its own connection `failed`.
- **dashboard, status, queries, reply:** the reply carries `query_status`, `{name:
  {status, message?}}` per query.
- **dashboard, status, queries, failed run:** a failed run's `query_status` names only the
  queries that failed or were skipped.

A connection is `skipped` when every query on it was skipped and no param uses
it, and `failed` also when it has no database. A query waiting on a choice is in
no `query_status`.

A run is **fail-fast**:

- **dashboard, run, failed, whole:** when any query fails, the whole request is an HTTP
  error; the message is prefixed with the query's name (`churn: Unknown table …`),
  and the ones still running are cancelled.
- **dashboard, run, failed, selectors:** a failing query's reply still carries the
  resolved selectors, so the page keeps its controls.
- **dashboard, run, failed, no session:** a session that is not connected, or has no
  database selected, is a `409`, unless nothing in the run needs the database.

When several fail, the first in the dashboard's order is the one reported.

An entry with [`on_error: report`](../user_guide/dashboard_authoring.md#one-tenant-failing)
is the exception:

- **dashboard, status, report, reply:** its failed lookup or query is recorded in
  `query_status` and on its connection, it is left out of `results` and `meta`, and
  the run replies `ok`.
- **dashboard, status, report, plain entry:** an entry without it on the same failed
  connection still fails the run.
- **dashboard, status, report, sibling:** another query on the same connection still
  runs.
- **dashboard, status, report, all failed, reply:** when no query that ran succeeded,
  the run fails with the first failure.

Its fan-out values stop at the first failing one.

**Why per entry:** a must-have query stays fatal beside tenants that may fail,
and a saved dashboard behaves the same whoever runs it. A dashboard-wide field
would need carrying through the store, git sync, exports and every push.

- **dashboard, skip, line, compare:** both sides are trimmed and compared without case,
  and a blank line matches nothing.
- **dashboard, skip, undeclared, refused:** a `when` naming a param `params` does not
  declare is malformed.
- **dashboard, skip, safe, order:** a run resolves the params first, then drops each
  entry whose [`when`](../user_guide/dashboard_authoring.md#skipping-a-query-by-a-parameter)
  is false, and only then looks up the rest of the connections.
- **dashboard, skip, widget, order:** a widget's query follows the same order: a false
  `when` is a `400` before its connection is looked up.

A param error still fails the run.

## Which connection, which database

Each `(connection, database)` a federated run names is looked up before any query
runs, on the requesting session:

- **dashboard, federated, entry, checked:** an entry with an unknown key, or without its
  `connection` or `query`, is malformed.
- **dashboard, federated, lookup, once:** each is looked up once per run.
- **dashboard, federated, lookup, name:** the name resolves to this session's session
  connection or one the agent added, else the saved one, from any session.
- **dashboard, federated, lookup, locked:** a locked saved connection needs this tab's
  unlock token.
- **dashboard, federated, database, session:** naming the session's active connection
  uses its selected database.
- **dashboard, federated, database, entry:** the entry's `database` wins over every
  other.
- **dashboard, federated, database, pinned:** a connection whose config pins a database
  runs on it.
- **dashboard, federated, database, none:** a driver that needs a database and has none
  fails the query.
- **dashboard, federated, param, own connection:** an `options_query` runs on its
  param's connection, in the run's lookup of the same rules.
- **dashboard, federated, timeout:** a query on its own database runs under the
  session's query timeout.
- **dashboard, params, kinds, dialect:** placeholders are quoted in the dialect of the
  connection the query runs on.
- **dashboard, widget, federated:** a [widget](../user_guide/dashboard_authoring.md#widgets)
  over a federated query sends `connection` and `database` to `/api/db/query` and
  `/api/db/describe`, which apply the same lookup.

A failed lookup fails the query (`reason: query`), or for an `options_query`,
its params (`reason: params`).

## Cell templates

A widget fills its [`<template column>`](../user_guide/dashboard_authoring.md#widgets)
in the browser:

- **dashboard, widget, cell template, escaped, values:** a value is HTML-escaped in text
  and URL-encoded in an `href` or `src`, whichever quotes or case the attribute has.
- **dashboard, widget, cell template, unknown, single pass:** substitution runs once, so
  a placeholder inside a value stays text, as does one naming no column.

## Substituting parameters

The backend resolves each selector's options and value, then substitutes them.

- **dashboard, params, kinds, literal:** a `value` or `text` becomes a string literal
  with its quotes escaped as the dialect does, so it cannot end the string.
- **dashboard, params, kinds, identifier:** an `identifier` is quoted as the dialect
  quotes names.
- **dashboard, params, kinds, dimension:** a `dimension` is its own column when checked
  and an empty string when not.
- **dashboard, params, kinds, each:** an `each` becomes one query per option.
- **dashboard, params, refused identifier, characters:** the dialect's quote character,
  or a backslash where the dialect escapes with it, refuses an identifier.
- **dashboard, params, text, literal only:** a `text` cast to an identifier is a `400`.
- **dashboard, params, text, limits, cap:** a text over 10,000 characters is cut there;
  an empty one is a value.
- **dashboard, params, casts, as written:** a placeholder that names no param, or no known
  cast, is left as written.
- **dashboard, params, options, offered:** a sent value the options don't offer gives way
  to the default, the first option unless the param opts out.
- **dashboard, params, options, failed:** a failing `options_query` fails the run with
  `reason: params`.
- **dashboard, params, default none, waits:** a query waiting on a choice is left out of
  the results, and a widget's request for one is a `400`.
- **dashboard, params, depends, order:** params resolve in dependency order, not the
  declared one; a cycle is an error.
- **dashboard, params, malformed, warning:** each malformed declaration is left out and
  named in the reply's `warning`, on a failing run too.
- **dashboard, params, widget:** `/api/db/query` and `/api/db/describe` substitute the
  `values` sent with a widget's request.

An [`each`](../user_guide/dashboard_authoring.md#a-query-run-once-per-value)
param's runs are stacked here:

- **dashboard, each, stacked, order:** the rows follow the list's order, whichever run
  answers first.
- **dashboard, each, options, count:** a declaration without options is malformed, a
  repeated option runs once, and more than 100 is an error.
- **dashboard, each, alone, refused:** a query naming two, or another param's
  `options_query` naming one, is an error.
- **dashboard, each, columns, checked:** runs whose columns differ fail the query:
  `sales: columns differ between values`.
- **dashboard, each, failed, named:** a failing run's message opens with
  `sales[<value>]`.
- **dashboard, each, empty, reply:** a list with no values answers `{}` with an empty
  `meta`.
- **dashboard, each, cap, rows:** runs are read in order until 1,000 rows are stacked;
  the ones after are not waited for.
- **dashboard, each, waits, list:** a query is left out while its list has no choice to
  read from.
- **dashboard, each, no widget, refused:** a widget's request for one fails with `a widget
  cannot page a query run per value`.

## Workspace parameters

A run for a session settles each declared
[workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters) from
the session's workspace before the other params resolve.

- **dashboard, workspace value, run:** a run that carries a value for it uses that
  value; one that does not uses the [stored](./storage.md#workspace-values) one, else
  the `default`.
- **dashboard, workspace value, stores:** only the app page's `/api/runqueries` stores
  what it carries.
- **dashboard, workspace value, own workspace:** a value stays in its workspace.
- **dashboard, workspace value, read only, run:** a run ignores a value it carries for a
  read-only one, whoever sends it, and takes the stored one, else the `default`.
- **dashboard, workspace value, behind, host:** the app's host leaves out a workspace
  value equal to the one the page was last given, so a page that is behind sends
  nothing for it.
- **dashboard, workspace value, behind, whole run:** a run of some queries only
  (**Execute** in the SQL panel) runs them all when a workspace value is declared,
  since a newer value would leave the other blocks on the older one.

Only [`PUT /api/workspaces/{name}/values/{param}`](./api.md#workspaces) writes a
read-only one.

| Caller | Sends a value | Stored |
|---|---|---|
| The app's dashboard page | only an edit | yes |
| A widget's request | the last run's values | no |
| The agent's `run_dashboard` tool | when the agent passes one | no |

**Why:** sent as is, a page opened before someone else's edit would write its
old text back on its next re-run of any other selector.
