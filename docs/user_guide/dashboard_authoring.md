# Authoring dashboards

What a dashboard's author writes: the queries and their connections, the HTML
contract, widgets and parameters. Opening, editing and saving one on the
dashboard page (`/dashboard`) is in [dashboard.md](./dashboard.md); the tools an
agent calls are in [mcp.md](./mcp.md).

## The `push_dashboard` MCP tool

Your agent pushes a dashboard **draft** to your [armed](./mcp.md) tab with
[`push_dashboard`](../architecture/mcp.md#tools); the tab navigates to it and
renders it.

- **dashboard, agent, push:** a push shows in the armed tab as a draft and saves
  nothing: only your **Save** writes to the store.
- **dashboard, agent, name:** a push without a name is a new draft, and one naming a
  saved dashboard edits it; any other name is refused.
- **dashboard, agent, run:** the agent can test a draft's queries with
  `run_dashboard` before it pushes.
- **dashboard, run, viewing connection:** an unfederated dashboard (its queries are
  plain SQL strings) names no [connection](./connect.md): it runs on the viewing
  session's, and asks a disconnected session to connect.
- **dashboard, run, failed:** when a query fails, an error naming it shows instead of
  the dashboard.

So a dashboard is portable across sessions, instances and git sync. Select a
database first, or fully-qualify tables as `db.table`.

## Federated dashboards

A **federated** dashboard names a connection per query, so one page shows
several databases. A query entry is a SQL string, or a map:

```yaml
orders:
  connection: warehouse    # required: a connection name
  database: sales_reporting  # optional
  query: SELECT day, count(*) AS orders FROM orders GROUP BY day
```

- **dashboard, federated, entry:** `connection` and `query` are required; `database`,
  `on_error` and `when` are optional; any other key is malformed.
- **dashboard, federated, param:** a param with `options_query` may carry `connection`
  and `database` the same way.
- **dashboard, federated, database:** the database is the entry's `database`; else the
  session's selected one when the name is its active connection; else the saved
  connection's own; else the one its config pins.
- **dashboard, federated, lookup:** a query whose connection is unknown, is locked or
  has no database fails with `orders: unknown connection "warehouse"`, `orders:
  connection "warehouse" is locked` or `orders: no database selected on "warehouse"`.
- **dashboard, federated, mixed:** every query, widget queries and `options_query`
  included, names a connection or none does; a mixed dashboard is refused.
- **dashboard, federated, no session:** it needs no connected session.

A locked connection runs only in a tab that unlocked it. The page's
[pill](./queryview.md#whats-on-the-page) lists the connections.

### One tenant failing

By default one failing query or connection fails the whole run.

- **dashboard, status, report:** an entry with `on_error: report` fails alone: the run
  goes on, and the entry is left out of `window.queries` with its message in
  `window.queryStatus`.
- **dashboard, status, report, all failed:** a run where every query that ran failed
  still fails as a whole.

An entry without it on the same unknown or locked connection still fails the run,
so give it to every entry on that connection.

### Skipping a query by a parameter

`when: {param: <name>, has_line: <text>}` runs an entry only while a line of
that param's value is `<text>`.

- **dashboard, skip, line:** lines are compared whole, after trimming spaces and
  ignoring case: `acme` does not match an `acmecorp` line, and an empty value
  matches nothing.
- **dashboard, skip, status:** a skipped entry is left out of `window.queries` and reads
  `skipped` in `window.queryStatus`.
- **dashboard, skip, widget:** a [`<qv-select-view>`](#widgets) over a skipped entry says
  so.
- **dashboard, skip, safe:** a skipped entry opens no connection and cannot fail the
  run.
- **dashboard, skip, undeclared:** a dashboard whose `when` names an undeclared param is
  refused.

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

- **dashboard, agent, folder:** a push with `dir` reads the draft from a folder laid out
  like a dashboard's in [workspace git](./gitsync.md).
- **dashboard, agent, folder, name:** a pushed folder is an unnamed draft whatever its
  name; `name` edits a saved dashboard.
- **dashboard, agent, folder, params:** inline `params` win over `meta.yaml`; `dir`
  together with `html` or `queries` is refused.
- **dashboard, agent, folder, own files:** `dir` is an absolute path outside
  QueryView's data directory; only these three names are read, and none through a
  symlink.

## The `window.queries` contract for HTML authors

- **dashboard, run, queries:** before the dashboard HTML runs, the page injects the
  results as `window.queries`, a map of each query to its columns' values.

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

A federated dashboard also gets two more:

- **dashboard, status, queries:** `window.queryStatus` is `{<query_name>: {status,
  message?}}`, with `status` `ok`, `failed` or `skipped`.
- **dashboard, status, connections:** `window.connections` has one `{name, database,
  status, queries, message?}` per connection, `status` `ok`, `failed`, `locked`,
  `unknown` or `skipped`.

- **dashboard, status, stale:** a re-run that fails takes the earlier rows of the queries
  that failed or were skipped off the page, and keeps the others'.

A failed or skipped query is never in `window.queries`, so check its status
before reading it:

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

An element can show one value of a query, so a KPI needs no script:

- **dashboard, bound values, column:** an element with `data-qv-query` shows row 1 of
  that query's `data-qv-column`, by default its first column, as text.
- **dashboard, bound values, follows:** the text follows each re-run.
- **dashboard, bound values, none:** `—` stands for no rows or a query with no results
  in `window.queries`.
- **dashboard, bound values, unknown column:** a column the query lacks shows `Unknown
  column “…”`.

```html
<span class="chip">Revenue <b data-qv-query="totals" data-qv-column="revenue"></b></span>
```

Styling is the page's own. `—` also stands for a NULL, and for a query held back
for an unchosen parameter, one that failed, a misspelt name, or one a
[`<qv-select-view>`](#widgets) owns. An element a script adds later is filled on
the next re-run.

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

**`<qv-select-view query>`** is a results table over the dashboard query it
names: **Fields** (the select-fields and order-by pickers), **Limit**,
**Offset**, **Previous** / **Next** and **Download CSV**, with the
[default views](./query.md#default-views-for-complex-types) and
[long-value popup](./query.md#long-values) of every results grid.

- **dashboard, widget, opens:** its `limit`, `order-by` (`col` or `col desc`,
  comma-separated) and `fields` (the columns shown at first) set how it opens.
- **dashboard, widget, pages:** **Previous**, **Next**, **Limit** and **Offset** page the
  query; a typed limit or offset applies on Enter.
- **dashboard, widget, newest:** a slow page never overwrites one asked for later.
- **dashboard, widget, fields:** **Fields** hides and shows columns, starting from the
  ones shown.
- **dashboard, widget, csv failed:** a failed **Download CSV** says why above the
  dashboard.
- **dashboard, widget, owns query:** a query the widget names is its own: it runs per
  page and is not in `window.queries`.
- **dashboard, widget, own error:** its query's failure shows in the widget, leaving
  the rest of the dashboard up.
- **dashboard, widget, unknown query:** a name the dashboard doesn't declare shows
  `Unknown query “…”`.

`limit` is 1–1000, 100 by default. Changes made in the widget last for the visit.
It sends the app a query name, never SQL; on a federated query it pages on that
query's connection.

**`<template column>`** designs one column's cells. Its HTML is used per row:

- **dashboard, widget, cell template:** `{cell}` is this column's value and
  `{row.<column>}` another column's.
- **dashboard, widget, cell template, escaped:** values are HTML-escaped, and
  URL-encoded inside `href` / `src`.
- **dashboard, widget, cell template, unknown:** an unknown `{row.<column>}` is left as
  written.

Use placeholders in text, in `href` / `src`, and in the `value` / `total` of a
[`<qv-coverage>`](#coverage) only: other attributes (`style`, `on…`) get no URL
encoding. A column holding a whole URL can't fill an `href` by
itself, since its `://` is encoded too; build the link around an id instead.

**`<qv-param name>`** is the selector for one
[dashboard parameter](#dashboard-parameters): a dropdown, or a checkbox for a
`dimension`, a text box for a `text`.

- **dashboard, params, selector:** choosing a value re-runs the dashboard with it.
- **dashboard, params, typed:** a text box sends what is typed on Enter or on leaving
  it, and keeps it when another selector changes.
- **dashboard, params, lines:** with `multiline`, or a value with line breaks, a text box
  takes several lines, sent on leaving it.

`<qv-param name="workspace.tenants" multiline>` suits a list a
[`when`](#skipping-a-query-by-a-parameter) reads.

### Coverage

```
[=========---]  81.4%
        311 of 382
```

**`<qv-coverage>`** draws how many of a total are filled:

- **dashboard, coverage, cell:** a bar, the percentage and `311 of 382` under it, the same
  as a column of a `<qv-select-view>` or bound to row 1 of a query.
- **dashboard, coverage, follows:** a bound one follows each re-run.
- **dashboard, coverage, no total:** a total of 0 shows `empty-text`, with no bar.
- **dashboard, coverage, color:** `color` sets the bar's colour.
- **dashboard, coverage, label:** the tooltip and `aria-label` read `311 of 382 (81.4%),
  71 missing`.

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
| `query`, `value-column`, `total-column` | instead of `value` and `total`: row 1 of a query in `window.queries`, like a [bound value](#bound-values) |
| `empty-text` | shown when there is no total; default `no values` |
| `color` | the bar's colour, any CSS colour; default the theme's accent |

- The percentage rounds down: `100.0%` only when the value equals the total
  (`3,102 of 3,103` shows `99.9%`). Above zero but under 0.1% shows `<0.1%`.
- A NULL total shows `empty-text` too, and so does a bound query with no rows or no
  results, or a column it lacks.
- A NULL value counts as 0. A value above the total fills the bar, keeps its
  real percentage and logs a console warning.
- The text takes the colour around it, right-aligned so cells line up in a column.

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

- **dashboard, params, kinds:** each kind substitutes its value as the table says,
  quoted for the connection the query runs on.

| kind | substitutes as | example |
| --- | --- | --- |
| `value` (default) | quoted string literal, single quotes doubled (and backslashes on ClickHouse); on Neo4j a quote is backslash-escaped | `{region}` → `'eu'` |
| `identifier` | a quoted table/column, in the connection's own quoting | `{field}` → `"city"` (`` `city` `` on ClickHouse) |
| `dimension` | a checkbox: its own column when checked, `''` when not | `{category}` → `"category"` / `''` |
| `text` | whatever was typed, as a quoted string literal | `{note}` → `'o''k'` |
| `each` | every option in turn, as a `value` does: see [below](#a-query-run-once-per-value) | `{region}` → `'eu'`, then `'us'` |

- **dashboard, params, text:** a `text` param is free input that stays one string, so
  typed SQL is never run.
- **dashboard, params, text, limits:** it takes up to 10,000 characters, opens on its
  `default` string (empty without one), and an empty one still substitutes, as `''`.
- **dashboard, params, options:** a selector lists its `options` or the rows of its
  `options_query`, and starts on the first.
- **dashboard, params, default none:** with **`default: none`** a selector starts empty,
  and every query that needs it is held back until a choice is made.
- **dashboard, params, depends:** an `options_query` may reference another param, so a
  field list can follow the selected table; a cycle is an error.
- **dashboard, params, casts:** **`{table:literal}`** and **`{table:identifier}`** override
  the kind in one spot; any other `{name:…}` is left as written, so a Cypher map
  such as `{name:name}` stays a map.
- **dashboard, params, refused identifier:** an identifier containing the quote
  character, or a backslash on ClickHouse, is refused.
- **dashboard, params, malformed:** a stored dashboard's malformed declaration is left
  out when it opens, and the page names it above the dashboard.

`options` and `options_query` are mutually exclusive, and a `dimension` needs
neither. `options_query` runs on the viewing session's connection and database,
or on its own `connection`; a param whose dependency is still unchosen has no
options yet. A `text` is only ever a string: `{note:identifier}` is an error. An
`options_query` may reference it, so typed text can pick a scope computed in
SQL. Write option values as they are stored (`CORP\alice`); never pre-escape
them. Saving refuses a malformed declaration.

## A query run once per value

An **`each`** param is a list nobody picks from. A heavy query over many
partitions (a database per tenant, a table per region) becomes several small
ones:

- **dashboard, each, stacked:** a query that names an `each` param runs once per option,
  and its result is the rows of every run, stacked in the list's order.

```yaml
params:
  - name: region
    kind: each
    options_query: SELECT DISTINCT region FROM orders ORDER BY region
```

```sql
SELECT {region} AS region, count() AS orders FROM orders WHERE region = {region}
```

- **dashboard, each, options:** it needs `options` or `options_query`; at most 100
  options, and a repeated one runs once.
- **dashboard, each, alone:** its `options_query` may reference other params, never
  another `each`; no other param's `options_query` may reference it, and a query
  names at most one.
- **dashboard, each, columns:** the runs must return the same columns, in name and
  order.
- **dashboard, each, failed:** a failing run fails the query, named with its value:
  `sales[eu]: …`.
- **dashboard, each, empty:** no options give an empty result with no columns.
- **dashboard, each, cap:** the stacked rows keep the first 1,000, and values past a
  full cap are not run.
- **dashboard, each, waits:** while its list waits on another param's choice, the query
  waits too.
- **dashboard, each, no widget:** a [widget](#widgets) cannot page such a query.

It takes no `default` and holds no value: `<qv-param>` draws nothing for it. Up to
five values run at a time. List only the values the query can run on.

## Workspace parameters

A `text` param named **`workspace.<name>`** belongs to the
[workspace](./workspace.md), not to the dashboard. Queries read it as
`{workspace.<name>}`:

- **dashboard, workspace value, shared:** its box opens on the value last typed on any
  dashboard of the workspace that declares the name.
- **dashboard, workspace value, default:** its `default` shows until someone types a
  value.
- **dashboard, workspace value, behind:** a page opened before someone else's edit
  never writes its old text back: its next re-run shows the newer value.
- **dashboard, workspace value, read only:** with **`readonly: true`** its box shows the
  value but takes no typing.
- **dashboard, workspace value, push:** a script outside QueryView sets the value with
  [`PUT /api/workspaces/{name}/values/{param}`](../architecture/api.md#workspaces).

```yaml
params:
  - name: workspace.watchlist
    kind: text
    default: alpha,beta
```

```sql
SELECT name FROM items WHERE name IN splitByChar(',', {workspace.watchlist})
```

- Clearing the box is an edit: everyone then gets the empty value.
- Others get an edit on their next open or re-run.
- After `workspace.` come letters, digits and `_`, and the kind is `text`.
  Anything else is a [malformed declaration](#dashboard-parameters).
- The value stays in this server's database. [Git sync](./gitsync.md) and
  [exports](./export_import.md) carry the declaration only; see how a
  [viewer server](./viewer_server.md#sync) shows it.
- A QueryView or viewer server without workspace parameters fails each query
  that uses one, so upgrade every install that reads the repo first.

## Pushing a workspace value

A [hook](./hooks.md) runs a scheduled script inside QueryView. A script outside
it calls the `PUT` above, `param` being the name after `workspace.`; declare it
`readonly: true` so nobody types over it. Every 10 minutes from cron:

```sh
*/10 * * * * v=$(psql -Atc "SELECT string_agg(name, ',') FROM watch" "$DSN") && curl -fsS -X PUT -H 'Content-Type: application/json' --data "$(jq -n --arg v "$v" '{value:$v}')" http://queryview.example.internal:8312/api/workspaces/sales_reporting/values/watchlist
```

## Changing parameters: `window.params` and `setParams`

The resolved selectors are injected next to the results:

```js
window.params = [{ name, kind, options: [...], value }, …]
```

- **dashboard, params, set params:** `window.setParams({ field: 'city', category: true
  })` re-runs the queries with those values and hands the new results to
  `window.onQueryResults(queries, params, message)`, without reloading the frame.
- **dashboard, loading, mark:** while a re-run is in flight, however it started, the
  page's `<html>` carries **`data-qv-loading`** and a thin bar runs across the top of
  the frame.
- **dashboard, loading, dims:** what is now stale fades to half: each block in the
  page's top three levels that holds no control.
- **dashboard, loading, keep:** controls, with whatever wraps them, stay lit, and so
  does anything marked `data-qv-keep`.
- **dashboard, loading, own style:** the dashboard's own CSS overrides the dimming.

`message` is set when the run failed; the previous results are then kept, less the
federated queries that failed or were skipped. Controls
are inputs, dropdowns, buttons, their `<label>`s and `<qv-param>`. Mark `<body>`
with `data-qv-keep` to keep the whole page lit.

The page sends **values only, never SQL**, and the host answers only messages
from the dashboard's own frame — so a dashboard's SQL stays what `queries`
declares, reviewable in `queries.yaml`.
