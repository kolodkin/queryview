# Dashboard query runs

How a dashboard's queries run and which connection each runs on. Building a
dashboard is in [dashboard_authoring.md](../user_guide/dashboard_authoring.md)
and using one in [dashboard.md](../user_guide/dashboard.md); the request
and reply are in [api.md](./api.md).

## Running the queries: `/api/runqueries`

The browser POSTs `{queries, params, values}` to `/api/runqueries`: the
dashboard's queries as written, its `params` declaration and the chosen
values.

- The reply is column-oriented results and the resolved selectors.
  <!-- req: dashboard, run, columns -->
- Up to five queries run at once, across connections, and the results keep the
  dashboard's order. <!-- req: dashboard, run, together -->
- `queries` may be empty when there are `params`, so a page of selectors alone resolves
  them. <!-- req: dashboard, run, no queries -->
- Without `params` a placeholder is left as written.
  <!-- req: dashboard, run, as written -->

Each query is wrapped in a paginated subselect capped at 1000 rows. Switching the
connection or database re-runs them.

A [federated](../user_guide/dashboard_authoring.md#federated-dashboards) dashboard's queries and
`options_query` each run on the connection they name instead, with no session
gate: it runs in a disconnected session, or one on a locked connection.

- A session on a locked connection runs a federated dashboard that names others.
  <!-- req: dashboard, federated, no session, locked -->
- A mixed body is a `400`: `every query and options_query names a connection, or none
  does`. <!-- req: dashboard, federated, mixed, body -->
- The reply, failed or not, carries `connections`, one entry per named connection in
  first-use order: `{name, database, status, queries, message?}`.
  <!-- req: dashboard, status, connections, reply -->
- A failing query or `options_query` marks only its own connection `failed`.
  <!-- req: dashboard, status, connections, own failure -->
- The reply carries `query_status`, `{name: {status, message?}}` per query.
  <!-- req: dashboard, status, queries, reply -->
- A failed run's `query_status` names only the queries that failed or were skipped.
  <!-- req: dashboard, status, queries, failed run -->

A connection is `skipped` when every query on it was skipped and no param uses
it, and `failed` also when it has no database. A query waiting on a choice is in
no `query_status`.

A run is **fail-fast**:

- When any query fails, the whole request is an HTTP error.
  <!-- req: dashboard, run, failed, whole -->
- A failed run's message is prefixed with the query's name (`churn: Unknown table …`).
  <!-- req: dashboard, run, failed, named -->
- A failing query cancels the ones still running.
  <!-- req: dashboard, run, failed, cancelled -->
- A failing query's reply still carries the resolved selectors, so the page keeps its
  controls. <!-- req: dashboard, run, failed, selectors -->
- A session that is not connected, or has no database selected, is a `409`, unless
  nothing in the run needs the database.
  <!-- req: dashboard, run, failed, no session -->

When several fail, the first in the dashboard's order is the one reported.

An entry with [`on_error: report`](../user_guide/dashboard_authoring.md#one-tenant-failing)
is the exception:

- The entry's failed lookup or query is recorded in `query_status` and on its
  connection, it is left out of `results` and `meta`, and the run replies `ok`.
  <!-- req: dashboard, status, report, reply -->
- An entry without `on_error: report` on the same failed connection still fails the run.
  <!-- req: dashboard, status, report, plain entry -->
- Another query on the failed entry's connection still runs.
  <!-- req: dashboard, status, report, sibling -->
- When no query that ran succeeded, the run fails with the first failure.
  <!-- req: dashboard, status, report, all failed, reply -->

Its fan-out values stop at the first failing one.

**Why per entry:** a must-have query stays fatal beside tenants that may fail,
and a saved dashboard behaves the same whoever runs it. A dashboard-wide field
would need carrying through the store, git sync, exports and every push.

- Both sides of a `when` are trimmed and compared without case, and a blank line matches
  nothing. <!-- req: dashboard, skip, line, compare -->
- A `when` naming a param `params` does not declare is malformed.
  <!-- req: dashboard, skip, undeclared, refused -->
- A run resolves the params first, then drops each entry whose
  [`when`](../user_guide/dashboard_authoring.md#skipping-a-query-by-a-parameter) is
  false, and only then looks up the rest of the connections.
  <!-- req: dashboard, skip, safe, order -->
- A widget's query follows the same order: a false `when` is a `400` before its
  connection is looked up. <!-- req: dashboard, skip, widget, order -->

A param error still fails the run.

## Which connection, which database

Each `(connection, database)` a federated run names is looked up before any query
runs, on the requesting session:

- A federated entry with an unknown key, or without its `connection` or `query`, is
  malformed. <!-- req: dashboard, federated, entry, checked -->
- Each connection and database is looked up once per run.
  <!-- req: dashboard, federated, lookup, once -->
- A connection name resolves to this session's session connection or one the agent
  added, else the saved one, from any session.
  <!-- req: dashboard, federated, lookup, name -->
- A locked saved connection needs this tab's unlock token.
  <!-- req: dashboard, federated, lookup, locked -->
- Naming the session's active connection uses its selected database.
  <!-- req: dashboard, federated, database, session -->
- The entry's `database` wins over every other.
  <!-- req: dashboard, federated, database, entry -->
- A connection whose config pins a database runs on it.
  <!-- req: dashboard, federated, database, pinned -->
- A driver that needs a database and has none fails the query.
  <!-- req: dashboard, federated, database, none -->
- An `options_query` runs on its param's connection, in the run's lookup of the same
  rules. <!-- req: dashboard, federated, param, own connection -->
- A query on its own database runs under the session's query timeout.
  <!-- req: dashboard, federated, timeout -->
- Placeholders are quoted in the dialect of the connection the query runs on.
  <!-- req: dashboard, params, kinds, dialect -->
- A [widget](../user_guide/dashboard_authoring.md#widgets) over a federated query sends
  `connection` and `database` to `/api/db/query` and `/api/db/describe`, which apply the
  same lookup. <!-- req: dashboard, widget, federated -->

A failed lookup fails the query (`reason: query`), or for an `options_query`,
its params (`reason: params`).

## Cell templates

A widget fills its [`<template column>`](../user_guide/dashboard_authoring.md#widgets)
in the browser:

- A value is HTML-escaped in text and URL-encoded in an `href` or `src`, whichever
  quotes or case the attribute has.
  <!-- req: dashboard, widget, cell template, escaped, values -->
- Substitution runs once, so a placeholder inside a value stays text, as does one naming
  no column. <!-- req: dashboard, widget, cell template, unknown, single pass -->

## Substituting parameters

The backend resolves each selector's options and value, then substitutes them.

- A `value` or `text` becomes a string literal with its quotes escaped as the dialect
  does, so it cannot end the string. <!-- req: dashboard, params, kinds, literal -->
- In a REST request every kind is its URL-encoded value, unquoted, and an unchecked
  `dimension` is empty. <!-- req: dashboard, params, kinds, rest -->
- An `identifier` is quoted as the dialect quotes names.
  <!-- req: dashboard, params, kinds, identifier -->
- A `dimension` is its own column when checked and an empty string when not.
  <!-- req: dashboard, params, kinds, dimension -->
- An `each` becomes one query per option. <!-- req: dashboard, params, kinds, each -->
- The dialect's quote character, or a backslash where the dialect escapes with it,
  refuses an identifier. <!-- req: dashboard, params, refused identifier, characters -->
- A `text` cast to an identifier is a `400`.
  <!-- req: dashboard, params, text, literal only -->
- A text over 10,000 characters is cut there; an empty one is a value.
  <!-- req: dashboard, params, text, limits, cap -->
- A cast substitutes in its own spot only; the same param elsewhere keeps its kind.
  <!-- req: dashboard, params, casts, one spot -->
- A placeholder that names no param, or no known cast, is left as written.
  <!-- req: dashboard, params, not a placeholder, unknown -->
- A sent value the options don't offer gives way to the default, the first option unless
  the param opts out; a [`search`](#searching-parameters) param's is not compared. <!-- req: dashboard, params, options, offered -->
- A failing `options_query` fails the run with `reason: params`.
  <!-- req: dashboard, params, options, failed -->
- A query waiting on a choice is left out of the results, and a widget's request for one
  is a `400`. <!-- req: dashboard, params, default none, waits -->
- Params resolve in dependency order, not the declared one.
  <!-- req: dashboard, params, depends, order -->
- A dependency cycle is an error naming a param in it: `params dependency cycle at a`.
  <!-- req: dashboard, params, cycle, named -->
- Each malformed declaration is left out and named in the reply's `warning`, on a
  failing run too. <!-- req: dashboard, params, malformed, warning -->
- `/api/db/query` and `/api/db/describe` substitute the `values` sent with a widget's
  request. <!-- req: dashboard, params, widget -->

An [`each`](../user_guide/dashboard_authoring.md#a-query-run-once-per-value)
param's runs are stacked here:

- The stacked rows follow the list's order, whichever run answers first.
  <!-- req: dashboard, each, stacked, order -->
- An `each` declaration without options is malformed.
  <!-- req: dashboard, each, options, malformed -->
- An `each` param with more than 100 options is an error: `n: more than 100 values`.
  <!-- req: dashboard, each, limit, refused -->
- A repeated `each` option is dropped from the resolved list.
  <!-- req: dashboard, each, repeated, dropped -->
- A query naming two `each` params is an error: `sales: one each param per query`.
  <!-- req: dashboard, each, alone, refused -->
- An `options_query` naming an `each` param is an error.
  <!-- req: dashboard, each, unreferenced, refused -->
- An `each` param's runs whose columns differ fail the query: `sales: columns differ
  between values`. <!-- req: dashboard, each, columns, checked -->
- The message of a failing run of an `each` param opens with `sales[<value>]`.
  <!-- req: dashboard, each, failed, named -->
- An `each` list with no values answers `{}` with an empty `meta`.
  <!-- req: dashboard, each, empty, reply -->
- An `each` param's runs are read in order until 1,000 rows are stacked; the ones after
  are not waited for. <!-- req: dashboard, each, cap, rows -->
- A query is left out while its `each` list has no choice to read from.
  <!-- req: dashboard, each, waits, list -->
- A widget's request for a query with an `each` param fails with `a widget cannot page a
  query run per value`. <!-- req: dashboard, each, no widget, refused -->

## Searching parameters

A [`search`](../user_guide/dashboard_authoring.md#a-selector-that-searches)
param's `options_query` is run by its widget, never by a run of the dashboard:

- The frame posts the param's name, the typed text and its `limit`, never SQL, and the page
  asks for one row more than that. <!-- req: dashboard, search, typing, channel -->
- The page sends the param's `options_query` to `/api/db/query` with the text as a `text`
  param named `search_text`, so it is substituted as a string literal.
  <!-- req: dashboard, search, literal, substituted -->
- A run does not look up a `search` param's connection, so one that is gone fails only the
  search. <!-- req: dashboard, search, own error, connection -->
- A run takes a `search` param's value as sent, and its reply marks the param `search:
  true` with no `options`. <!-- req: dashboard, search, set, unchecked -->
- `search` needs kind `value` and an `options_query` with `{search_text}`, and no param of
  the dashboard may then be named `search_text`.
  <!-- req: dashboard, search, declared, checked -->

**Why unchecked:** a search lists a few of many, so a value it does not list may
still exist.

## Workspace parameters

A run for a session settles each declared
[workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters) from
the session's workspace before the other params resolve.

- A run that carries a value for a workspace parameter uses that value; one that does
  not uses the [stored](./storage.md#workspace-values) one, else the `default`.
  <!-- req: dashboard, workspace value, run -->
- Only the app page's `/api/runqueries` stores what it carries.
  <!-- req: dashboard, workspace value, stores -->
- A workspace parameter's value stays in its workspace.
  <!-- req: dashboard, workspace value, own workspace -->
- A run ignores a value it carries for a read-only workspace parameter, whoever sends
  it, and takes the stored one, else the `default`.
  <!-- req: dashboard, workspace value, read only, run -->
- The app's host leaves out a workspace value equal to the one the page was last given,
  so a page that is behind sends nothing for it.
  <!-- req: dashboard, workspace value, behind, host -->
- A run of some queries only (**Execute** in the SQL panel) runs them all when a
  workspace value is declared, since a newer value would leave the other blocks on the
  older one. <!-- req: dashboard, workspace value, behind, whole run -->

Only [`PUT /api/workspaces/{name}/values/{param}`](./workspace.md) writes a
read-only one.

| Caller | Sends a value | Stored |
|---|---|---|
| The app's dashboard page | only an edit | yes |
| A widget's request | the last run's values | no |
| The agent's `run_dashboard` tool | when the agent passes one | no |

**Why:** sent as is, a page opened before someone else's edit would write its
old text back on its next re-run of any other selector.

## Saving a dashboard

- `/api/dashboards` saves, lists, reads, renames and deletes a workspace's dashboards by
  name, the list ordered by name and without their payload.
  <!-- req: dashboard, save, api, routes -->
- A missing `name` or `html` is a `400`, an unknown dashboard a `404`, a taken name a
  `409`. <!-- req: dashboard, save, api, refused -->
- Federated entries, `when` included, are stored and read back as sent.
  <!-- req: dashboard, save, api, entries -->
- A malformed federated entry is left out of the saved dashboard.
  <!-- req: dashboard, save, api, malformed -->
- Saving a mixed dashboard, or a `when` naming an undeclared param, is a `400`.
  <!-- req: dashboard, save, api, mixed -->
- With `session_id` a save also pushes the dashboard to that live session.
  <!-- req: dashboard, save, api, push -->
- Two workspaces can each hold a dashboard of the same name.
  <!-- req: dashboard, save, api, workspace -->
- A new name or a rename too long for its folder is a `400`, one differing from
  another's only by case a `409`. <!-- req: dashboard, save, name, folder -->
- `list_dashboards` lists the dashboards of the session's workspace.
  <!-- req: dashboard, agent, list -->

## Isolation & security

A dashboard's HTML renders in
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>`
**without** `allow-same-origin`, giving it an opaque origin: it can run JS and load CDN
assets, but has neither the session id nor any credential. A link the page opens with
`target="_blank"` lands in a normal tab. The page cannot print or download;
[Snapshot](../user_guide/dashboard.md#snapshot) is the way out. Data reaches the page only
through the injected `window.queries` and the
[widget](../user_guide/dashboard_authoring.md#widgets) replies.

- The `window.queries` JSON has `<` escaped, so result data containing `</script>` can't
  break out of the prologue. <!-- req: dashboard, run, queries, escaped -->
- A federated run's statuses are injected with the results, as `window.queryStatus` and
  `window.connections`. <!-- req: dashboard, status, queries, prologue -->
- The host puts a script-blocking policy ahead of the frame's text and neutralizes every
  `http-equiv` the frame sent. <!-- req: dashboard, snapshot, no script, policy -->
- The widget bundle loads only for dashboards that use a tag.
  <!-- req: dashboard, widget, only when used -->

Persisted dashboards are shared via SQLite and keyed by name within their
[workspace](../user_guide/workspace.md). The agent HTML
is untrusted and confined to the sandbox; it never sees connection secrets or
the session id.
