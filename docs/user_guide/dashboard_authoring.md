# Authoring dashboards

What a dashboard's author writes: the queries and their connections, the HTML
contract, widgets and parameters. Opening, editing and saving one on the
dashboard page (`/dashboard`) is in [dashboard.md](./dashboard.md); the tools an
agent calls are in [mcp.md](./mcp.md).

## The `push_dashboard` MCP tool

Your agent pushes a dashboard **draft** to your [armed](./mcp.md) tab with
[`push_dashboard`](../architecture/mcp.md#tools); the tab navigates to it and
renders it. A push without a name is a new draft, and **Save** asks for its
name; one naming a saved dashboard edits it. Only your **Save** writes to the
store. The agent can test a draft's queries first with `run_dashboard`.

<!-- req: viewing-connection -->
An unfederated dashboard (its queries are plain SQL strings) names no
[connection](./connect.md): it runs on the **viewing** session's connection and
selected database. So it is portable across sessions, instances and git sync;
opened in a disconnected session it asks you to connect, unless nothing in it
queries the database. Select a database first, or fully-qualify tables as
`db.table`.

## Federated dashboards

<!-- req: federated -->
A **federated** dashboard names a connection per query, so one page shows
several databases. A query entry is a SQL string, or a map:

```yaml
orders:
  connection: warehouse    # required: a connection name
  database: sales_reporting  # optional
  query: SELECT day, count(*) AS orders FROM orders GROUP BY day
```

- `connection` and `query` are required; `database`, `on_error` and `when` are
  optional; any other key is malformed. A param with `options_query` may carry `connection` and
  `database` the same way.
- The database is the entry's `database`; else the session's selected one when
  the name is its active connection; else the saved connection's own; else the
  one its config pins.
- A failing lookup fails that query with `orders: unknown connection
  "warehouse"`, `orders: connection "warehouse" is locked` (a locked
  connection runs only in a tab that unlocked it) or `orders: no database
  selected on "warehouse"`.
- Every query, widget queries and `options_query` included, names a connection or
  none does; a mixed dashboard is refused with `every query and options_query
  names a connection, or none does`.
- It needs no connected session. The page's [pill](./queryview.md#whats-on-the-page)
  lists the connections.

### One tenant failing

<!-- req: on-error-report -->
By default one failing query or connection fails the whole run. An entry with
`on_error: report` fails alone instead: the run goes on, and the entry is left
out of `window.queries` with its message in `window.queryStatus`. When its
connection is unknown, locked or has no database, so are the other entries on
it. A run where every query that ran failed still fails as a whole.

### Skipping a query by a parameter

<!-- req: skip-when -->
`when: {param: <name>, has_line: <text>}` runs an entry only while a line of
that param's value is `<text>`, trimmed and ignoring case: `acme` does not match
an `acmecorp` line, and an empty value matches nothing.
A skipped entry opens no connection and cannot fail the run; it is left out of
`window.queries` and reads `skipped` in `window.queryStatus`, and a
[`<qv-select-view>`](#widgets) over it says so. The param must be declared, or
the dashboard is refused.

```yaml
orders_northwind:
  connection: northwind
  on_error: report
  when: {param: workspace.tenants, has_line: northwind}
  query: SELECT day, count(*) AS orders FROM orders GROUP BY day
```

## Pushing from a folder

An agent regenerates inline `html` and `queries` in full on every push. With
`dir`, it writes them once to a folder of its own (its scratchpad) and each
re-push is a short call; the server reads the folder, so both must share a
filesystem.

```
push_dashboard(session_id, dir="/tmp/agent-scratch/sales-overview")

sales-overview/
  dashboard.html
  queries.yaml     {query name: SQL, or {connection, database?, query}}
  meta.yaml        optional: params
```

The layout is a dashboard's folder in [workspace git](./gitsync.md). A pushed
folder is an unnamed draft whatever its name; pass `name` to edit a saved
dashboard. `dir` is an absolute path outside QueryView's data directory; only
these three names are read, and none through a symlink. Inline `params` win
over `meta.yaml`; `dir` together with `html` or `queries` is refused.

## The `window.queries` contract for HTML authors

Before the dashboard HTML runs, the page injects the results as a `window.queries`
global — a **column-oriented** map:

```js
window.queries = {
  <query_name>: { <column_name>: [values, …] },
  …
}
```

So for a query named `sales` selecting a `revenue` column,
`window.queries.sales.revenue` is that column's values. Column order is preserved.
Values are typed as the driver returns them: numbers are numbers, 64-bit
integers and decimals are strings (so nothing rounds), and arrays, maps, and
tuples are JSON arrays and objects.

<!-- req: query-status -->
A federated dashboard also gets two status globals. A failed or skipped query
is never in `window.queries`, so check its status before reading it:

- `window.queryStatus`: `{<query_name>: {status, message?}}`, `status` `ok`,
  `failed` or `skipped`.
- `window.connections`: one `{name, database, status, queries, message?}` per
  connection, `status` `ok`, `failed`, `locked`, `unknown` or `skipped`.

```js
for (const [name, s] of Object.entries(window.queryStatus))
  if (s.status === 'failed') show(`${name}: ${s.message}`)
```

Load any chart library from a CDN inside the HTML. A minimal dashboard:

```html
<canvas id="c"></canvas>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script>
  const { month, revenue } = window.queries.sales
  new Chart(document.getElementById('c'), {
    type: 'bar',
    data: { labels: month, datasets: [{ label: 'Revenue', data: revenue.map(Number) }] },
  })
</script>
```

## Bound values

<!-- req: bound-values -->
Any element with `data-qv-query` shows row 1 of that query's
`data-qv-column` (default: its first column) as text, and follows each
re-run, so a KPI needs no script:

```html
<span class="chip">Revenue <b data-qv-query="totals" data-qv-column="revenue"></b></span>
```

Styling is the page's own. `—` stands for no rows, a NULL, or a query with no
results in `window.queries`: one held back for an unchosen parameter, one
that failed, a misspelt name, or one a [`<qv-select-view>`](#widgets) owns. A
column the query lacks shows `Unknown column “…”`. An element a script adds
later is filled on the next re-run.

## Widgets

Dashboard HTML may use these tags anywhere in its layout; they render in the
frame with the rest of the page.

```html
<qv-param name="region"></qv-param>
<qv-select-view query="sales" limit="100" order-by="day desc" fields="day,revenue">
  <template column="revenue"><strong>{cell}</strong></template>
  <template column="name">
    <a href="https://example.internal/items/{row.id}" target="_blank">{cell}</a>
  </template>
</qv-select-view>
```

<!-- req: select-view -->
- **`<qv-select-view query>`** — a results table over the dashboard query it
  names: **Fields** (the select-fields and order-by pickers), **Limit**,
  **Offset**, **Previous** / **Next** and **Download CSV**, with the
  [default views](./query.md#default-views-for-complex-types) and
  [long-value popup](./query.md#long-values) of every results grid. `limit`
  (1–1000, default 100), `order-by` (`col` or `col desc`, comma-separated) and
  `fields` (the columns shown at first) set how it opens; changes made in the
  widget last for the visit.
  <!-- req: cell-template -->
- **`<template column>`** — designs one column's cells. Its HTML is used per
  row with `{cell}` (this column's value) and `{row.<column>}` (another
  column's) substituted: HTML-escaped, and URL-encoded inside `href` / `src`.
  An unknown `{row.<column>}` is left as written. Use placeholders in text, in
  `href` / `src`, and in the `value` / `total` of a `<qv-coverage>` only: other
  attributes (`style`, `on…`) get no URL encoding.
  A column holding a whole URL can't fill an `href` by itself, since its `://`
  is encoded too; build the link around an id instead.
  <!-- req: qv-param -->
- **`<qv-param name>`** — the selector for one
  [dashboard parameter](#dashboard-parameters): a dropdown, or a checkbox for a
  `dimension`, a text box for a `text`, sent on Enter or on leaving it. A change
  re-runs the dashboard. With `multiline`, or a value with line breaks, the box
  takes several lines, sent on leaving it: `<qv-param name="workspace.tenants"
  multiline>` suits a list a [`when`](#skipping-a-query-by-a-parameter) reads.

  <!-- req: qv-coverage -->
- **`<qv-coverage>`** — how many of a total are filled: a bar, the percentage
  and `311 of 382` under it, right-aligned so cells line up in a column. See
  [Coverage](#coverage).

<!-- req: widget-owns-query -->
A query a `<qv-select-view>` names belongs to that widget: it runs per page, is **not** in `window.queries`, and a failure shows in
the widget, leaving the rest of the dashboard up. A name the dashboard doesn't
declare shows `Unknown query “…”`.

The widget sends the app a query name, never SQL; on a federated query it
pages on that query's connection.

### Coverage

```
[=========---]  81.4%
        311 of 382
```

As a column of a `<qv-select-view>`, or bound to row 1 of a query like a
[bound value](#bound-values); both draw the same cell:

```html
<qv-select-view query="coverage">
  <template column="with_evidence">
    <qv-coverage value="{cell}" total="{row.concluded}"></qv-coverage>
  </template>
</qv-select-view>

<qv-coverage query="totals" value-column="filled" total-column="total"></qv-coverage>
```

| Attribute | |
|---|---|
| `value`, `total` | numbers, or numeric strings |
| `query`, `value-column`, `total-column` | instead of `value` and `total`: row 1 of a query in `window.queries`, followed on each re-run |
| `empty-text` | shown when there is no total; default `no values` |
| `color` | the bar's colour, any CSS colour; default the theme's accent |

- The percentage rounds down: `100.0%` only when the value equals the total
  (`3,102 of 3,103` shows `99.9%`). Above zero but under 0.1% shows `<0.1%`.
- A total of 0 or NULL shows `empty-text`, with no bar. So does a bound query
  with no rows or no results, or a column it lacks.
- A NULL value counts as 0. A value above the total fills the bar, keeps its
  real percentage and logs a console warning.
- The tooltip and `aria-label` read `311 of 382 (81.4%), 71 missing`.
- The text takes the colour around it.

## Dashboard parameters

A dashboard can declare **selectors** whose chosen values are substituted into
its queries, so it re-queries per selection instead of precomputing every
result. They live in its `params` list (`meta.yaml` in
[git sync](./gitsync.md) and [exports](./export_import.md)):

```yaml
params:
  - name: table
    kind: identifier
    default: none
    options_query: SELECT name FROM system.tables WHERE database = currentDatabase()
  - name: field
    kind: identifier
    options_query: SELECT name FROM system.columns WHERE table = {table:literal}
  - name: category
    kind: dimension
```

with a query referencing the placeholders:

```sql
SELECT {field} AS value, {category} AS category, count() AS cnt
FROM {table} GROUP BY value, category
```

| kind | substitutes as | example |
| --- | --- | --- |
| `value` (default) | quoted string literal, single quotes doubled (and backslashes on ClickHouse); on Neo4j a quote is backslash-escaped | `{region}` → `'eu'` |
| `identifier` | a quoted table/column, in the connection's own quoting | `{field}` → `"city"` (`` `city` `` on ClickHouse) |
| `dimension` | a checkbox: its own column when checked, `''` when not | `{category}` → `"category"` / `''` |
| `text` | whatever was typed, as a quoted string literal | `{note}` → `'o''k'` |
| `each` | every option in turn, as a `value` does: see [below](#a-query-run-once-per-value) | `{region}` → `'eu'`, then `'us'` |

A `text` param is free input:

- No options; up to 10,000 characters.
- Opens on its `default` string: empty without one, or with `default: none`.
- An empty one still substitutes, as `''`, so its queries run.
- A `setParams` that leaves it out keeps what was typed.
- Only ever a string: `{note:identifier}` is an error.
- An `options_query` may reference it, so typed text can pick a scope computed
  in SQL.

<!-- req: param-casts -->
A placeholder can override its param's kind in one spot: **`{table:literal}`**
gives a string where the SQL wants one while `FROM {table}` still gets the
identifier. The casts are `literal` and `identifier`; any other `{name:…}` is
left as written, so a Cypher map such as `{name:name}` stays a map.
An identifier containing the quote character, or a backslash on ClickHouse, is
rejected. Write option values as they are stored (`CORP\alice`); never
pre-escape them.

<!-- req: malformed-param -->
Saving refuses a malformed declaration. One already in a stored dashboard
(saved before a rule existed) is left out when it opens, and the dashboard
page names each one above the dashboard.

`options` and `options_query`
are mutually exclusive (a `dimension` needs neither), and the first option is
chosen for you unless the param says **`default: none`** — then the selector
starts empty and every query that needs it is held back until a choice is made.
`options_query` runs on the viewing session's connection and database, and may
reference another param (`{table}`), so a field list can follow the selected
table; params resolve in dependency order, a cycle is an error, and one whose
dependency is still unchosen simply has no options yet.

## A query run once per value

<!-- req: each-param -->
An **`each`** param is a list nobody picks from. A query that names it runs
once per option, up to five at a time, and its result is the rows of every
run, stacked in the list's order. A heavy query over many partitions (a
database per tenant, a table per region) becomes several small ones:

```yaml
params:
  - name: region
    kind: each
    options_query: SELECT DISTINCT region FROM orders ORDER BY region
```

```sql
SELECT {region} AS region, count() AS orders FROM orders WHERE region = {region}
```

- Needs `options` or `options_query`, takes no `default`, and holds no value:
  `<qv-param>` draws nothing for it. At most 100 options; a repeated one runs
  once.
- Its `options_query` may reference other params, never another `each`; no other
  param's `options_query` may reference it. A query names at most one.
- The runs must return the same columns, in name and order.
- A failing run fails the query, named with its value: `sales[eu]: …`. So list
  only the values the query can run on.
- No options: an empty result with no columns.
- The 1,000-row cap applies to each run and to the stacked rows, which keep
  the first 1,000; values past a full cap are not run.
- While its list waits on another param's choice, the query waits too.
- A [widget](#widgets) cannot page such a query.

## Workspace parameters

<!-- req: workspace-param -->
A `text` param named **`workspace.<name>`** belongs to the
[workspace](./workspace.md), not to the dashboard. Its box opens on the value
last typed on any dashboard of the workspace that declares the name, and an
edit is kept for everyone there. Queries read it as `{workspace.<name>}`:

```yaml
params:
  - name: workspace.watchlist
    kind: text
    default: alpha,beta
```

```sql
SELECT name FROM items WHERE name IN splitByChar(',', {workspace.watchlist})
```

- The `default` shows until someone types a value. Clearing the box is an
  edit: everyone then gets the empty value.
- Others get an edit on their next open or re-run.
  <!-- req: workspace-param-readonly -->
- With **`readonly: true`** its box shows the value but takes no typing: only
  [pushing a value](#pushing-a-workspace-value) sets it.
  <!-- req: workspace-param-behind -->
- A page opened before someone else's edit never writes its old text back:
  its next re-run shows the newer value.
- After `workspace.` come letters, digits and `_`, and the kind is `text`.
  Anything else is a [malformed declaration](#dashboard-parameters).
- The value stays in this server's database. [Git sync](./gitsync.md) and
  [exports](./export_import.md) carry the declaration only; see how a
  [viewer server](./viewer_server.md#sync) shows it.
- A QueryView or viewer server without workspace parameters fails each query
  that uses one, so upgrade every install that reads the repo first.

## Pushing a workspace value

<!-- req: workspace-param-push -->
A [hook](./hooks.md) runs a scheduled script inside QueryView. A script
outside QueryView can set a workspace parameter with
[`PUT /api/workspaces/{name}/values/{param}`](../architecture/api.md#workspaces),
`param` being the name after `workspace.`; declare it `readonly: true` so
nobody types over it. Every 10 minutes from cron:

```sh
*/10 * * * * v=$(psql -Atc "SELECT string_agg(name, ',') FROM watch" "$DSN") && curl -fsS -X PUT -H 'Content-Type: application/json' --data "$(jq -n --arg v "$v" '{value:$v}')" http://queryview.example.internal:8312/api/workspaces/sales_reporting/values/watchlist
```

## Changing parameters: `window.params` and `setParams`

The resolved selectors are injected next to the results:

```js
window.params = [{ name, kind, options: [...], value }, …]
```

<!-- req: set-params -->
The page draws its own controls from that list and asks for a re-run with
`window.setParams({ field: 'city', category: true })`. The host posts the
values with the dashboard's **own** queries; the backend substitutes them and
runs the queries on the session's connection, and the host posts the results
back; `window.onQueryResults(queries, params,
message)` then fires with the new `window.queries` and `window.params`
(`message` is set when the run failed; the previous results are then kept, less
the federated queries that failed or were skipped). The iframe isn't reloaded,
so the page keeps its state.

<!-- req: loading-mark -->
While that re-run is in flight the page's `<html>` carries
**`data-qv-loading`**, however it started (`setParams`, a `<qv-param>`,
**Execute**), until the last one queued has answered. A thin bar runs across
the top of the frame, and what is now stale fades to half: each block in the
page's top three levels that holds no control. Inputs, dropdowns, buttons,
their `<label>`s and `<qv-param>`, with whatever wraps them, stay lit; so does
anything marked `data-qv-keep`, the whole page when that is `<body>`. The
dashboard's own CSS overrides the dimming.

The page sends **values only, never SQL**, and the host answers only messages
from the dashboard's own frame — so a dashboard's SQL stays what `queries`
declares, reviewable in `queries.yaml`.
