# Dashboard query runs

How a dashboard's queries run and which connection each runs on. Building a
dashboard is in [dashboard_authoring.md](../user_guide/dashboard_authoring.md)
and using one in [dashboard.md](../user_guide/dashboard.md); the request
and reply are in [api.md](./api.md).

## Running the queries: `/api/runqueries`

<!-- req: runqueries -->
The browser POSTs `{queries, params, values}` to `/api/runqueries`: the
dashboard's queries as written, its `params` declaration and the chosen
values. The backend resolves each selector's options and value, substitutes
them into the queries, and runs each one on the session's connection and
selected database (wrapped in a paginated subselect capped at 1000 rows). It
returns column-oriented results and the resolved selectors. Up to five queries
run at once, across connections. Switching the connection or database re-runs
them.

A [federated](../user_guide/dashboard_authoring.md#federated-dashboards) dashboard's queries and
`options_query` each run on the connection they name instead, with no session
gate: it runs in a disconnected session, or one on a locked connection. Its
reply, failed or not, carries `connections`, one entry per named connection
in first-use order: `{name, database, status, queries, message?}`, `status`
being `ok`, `failed` (a query or `options_query` on it failed, or it has no
database), `locked`, `unknown` or `skipped` (every query on it was skipped,
and no param uses it). It also carries `query_status`, `{name: {status,
message?}}`; a failed run's names only the queries that failed or were skipped,
and a query waiting on a choice is in neither. A mixed body is a `400`:
`every query and options_query names a connection, or none does`.

<!-- req: fail-fast -->
It is **fail-fast**: if any query fails, or the session is not connected or has
no database selected, the whole request returns an HTTP error and the page shows a
dashboard-level error banner instead of partial panels. On success every named
query is present in `window.queries`. A failing query's message is prefixed with
its panel name (e.g. `churn: Unknown table …`) so it's clear which one to fix. When
several fail, the first in the dashboard's order is the one reported.

<!-- req: isolated-failure -->
An entry with [`on_error: report`](../user_guide/dashboard_authoring.md#one-tenant-failing)
is the exception: its failed lookup or query is recorded in `query_status`
and on its connection, it is left out of `results` and `meta`, and the run
replies `ok`. Its fan-out values stop at the first failing one, and the
other queries are not cancelled. When no query that ran succeeded, the run
fails as above with the first failure.

**Why per entry:** a must-have query stays fatal beside tenants that may fail,
and a saved dashboard behaves the same whoever runs it. A dashboard-wide field
would need carrying through the store, git sync, exports and every push.

<!-- req: skip-when-order -->
A run resolves the params first, looking up only their connections. It
then drops each entry whose [`when`](../user_guide/dashboard_authoring.md#skipping-a-query-by-a-parameter)
is false, and only then looks up the rest. A param error still fails the run.
A widget's query follows the same order: a false `when` is a `400` before its
connection is looked up.

## Which connection, which database

<!-- req: named-connection -->
Each `(connection, database)` a federated run names is looked up once, before
any query runs, on the requesting session:

1. The name resolves to this session's session connection or one the agent
   added, else the saved one. None: `orders: unknown connection "warehouse"`.
2. A locked saved connection needs this tab's unlock token. Without it:
   `orders: connection "warehouse" is locked`.
3. The database is the entry's `database`; else the session's selected one
   when the name is its active connection; else the saved connection's
   stored one; else the one its config pins. None on a driver that needs one:
   `orders: no database selected on "warehouse"`.

A failed lookup fails the query (`reason: query`), or for an `options_query`,
its params (`reason: params`). Placeholders are quoted in the dialect of the
connection the SQL runs on. A [widget](../user_guide/dashboard_authoring.md#widgets) over a
federated query sends `connection` and `database` to `/api/db/query` and
`/api/db/describe`, which apply the same lookup.

## Workspace parameters

<!-- req: workspace-param-run -->
A run for a session settles each declared
[workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters) from
the session's workspace before the other params resolve. A run that carries a
value for it uses that value; one that does not uses the
[stored](./storage.md#workspace-values) one, else the `default`.
Only the app page's `/api/runqueries` stores what it carries:

| Caller | Sends a value | Stored |
|---|---|---|
| The app's dashboard page | only an edit | yes |
| A widget's request | the last run's values | no |
| The agent's `run_dashboard` tool | when the agent passes one | no |

<!-- req: workspace-param-readonly-run -->
A run ignores a value it carries for a read-only workspace parameter, whoever
sends it, and takes the stored one, else the `default`: only
[`PUT /api/workspaces/{name}/values/{param}`](./api.md#workspaces)
writes it.

<!-- req: workspace-param-host -->
The app's host keeps typed text and sends it with every re-run, so it leaves
out a workspace value equal to the one the page was last given. A page that is
behind then sends nothing for it, and the run returns the stored value. A run
of some queries only (**Execute** in the SQL panel) runs them all instead,
since a newer value would leave the other blocks on the older one.

**Why:** sent as is, a page opened before someone else's edit would write its
old text back on its next re-run of any other selector.
