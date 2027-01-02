# Authoring dashboards

What a dashboard's author writes: the queries and their connections, the HTML
contract, widgets and parameters. Opening, editing and saving one on the
dashboard page (`/dashboard`) is in [dashboard.md](./dashboard.md); the tools an
agent calls are in [mcp.md](./mcp.md).

## The `push_dashboard` MCP tool

Your agent pushes a dashboard **draft** to your [armed](./mcp.md) tab with
[`push_dashboard`](../specs/mcp.md#tools); the tab navigates to it and
renders it.

- A push shows in the armed tab as a draft and saves nothing: only your **Save** writes
  to the store. <!-- req: dashboard, agent, push -->
- A dashboard push without a name is a new draft, and one naming a saved dashboard edits
  it; any other name is refused. <!-- req: dashboard, agent, name -->
- The agent can test a draft's queries with `run_dashboard` before it pushes.
  <!-- req: dashboard, agent, run -->
- An unfederated dashboard (its queries are plain SQL strings) names no
  [connection](./connect.md): it runs on the viewing session's, and asks a disconnected
  session to connect. <!-- req: dashboard, run, viewing connection -->
- When a query fails, an error naming it shows instead of the dashboard.
  <!-- req: dashboard, run, failed -->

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

- A federated entry's `connection` and `query` are required; `database`, `on_error` and
  `when` are optional; any other key is malformed.
  <!-- req: dashboard, federated, entry -->
- A param with `options_query` may carry `connection` and `database` the same way.
  <!-- req: dashboard, federated, param -->
- A federated query's database is the entry's `database`; else the session's selected
  one when the name is its active connection; else the saved connection's own; else the
  one its config pins. <!-- req: dashboard, federated, database -->
- A query whose connection is unknown, is locked or has no database fails with `orders:
  unknown connection "warehouse"`, `orders: connection "warehouse" is locked` or
  `orders: no database selected on "warehouse"`.
  <!-- req: dashboard, federated, lookup -->
- Every query, widget queries and `options_query` included, names a connection or none
  does; a mixed dashboard is refused. <!-- req: dashboard, federated, mixed -->
- A federated dashboard needs no connected session.
  <!-- req: dashboard, federated, no session -->

A locked connection runs only in a tab that unlocked it. The page's
[pill](./queryview.md#whats-on-the-page) lists the connections.

### One tenant failing

By default one failing query or connection fails the whole run.

- An entry with `on_error: report` fails alone: the run goes on, and the entry is left
  out of `window.queries` with its message in `window.queryStatus`.
  <!-- req: dashboard, status, report -->
- A run where every query that ran failed still fails as a whole.
  <!-- req: dashboard, status, report, all failed -->

An entry without it on the same unknown or locked connection still fails the run,
so give it to every entry on that connection.

### Skipping a query by a parameter

`when: {param: <name>, has_line: <text>}` runs an entry only while a line of
that param's value is `<text>`.

- The lines of a `when` value are compared whole, after trimming spaces and ignoring
  case: `acme` does not match an `acmecorp` line, and an empty value matches nothing.
  <!-- req: dashboard, skip, line -->
- A skipped entry is left out of `window.queries` and reads `skipped` in
  `window.queryStatus`. <!-- req: dashboard, skip, status -->
- A [`<qv-select-view>`](#widgets) over a skipped entry says so.
  <!-- req: dashboard, skip, widget -->
- A skipped entry opens no connection and cannot fail the run.
  <!-- req: dashboard, skip, safe -->
- A dashboard whose `when` names an undeclared param is refused.
  <!-- req: dashboard, skip, undeclared -->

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

- A push with `dir` reads the draft from a folder laid out like a dashboard's in
  [workspace git](./gitsync.md). <!-- req: dashboard, agent, folder -->
- A pushed folder is an unnamed draft whatever its name; `name` edits a saved dashboard.
  <!-- req: dashboard, agent, folder, name -->
- Inline `params` win over `meta.yaml`. <!-- req: dashboard, agent, folder, params -->
- `dir` together with `html` or `queries` is refused.
  <!-- req: dashboard, agent, folder alone -->
- `dir` is an absolute path outside QueryView's data directory; only these three names
  are read, and none through a symlink.
  <!-- req: dashboard, agent, folder, own files -->

## The `window.queries` contract for HTML authors

- Before the dashboard HTML runs, the page injects the results as `window.queries`, a
  map of each query to its columns' values. <!-- req: dashboard, run, queries -->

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

- `window.queryStatus` is `{<query_name>: {status, message?}}`, with `status` `ok`,
  `failed` or `skipped`. <!-- req: dashboard, status, queries -->
- `window.connections` has one `{name, database, status, queries, message?}` per
  connection, `status` `ok`, `failed`, `locked`, `unknown` or `skipped`.
  <!-- req: dashboard, status, connections -->

- A re-run that fails takes the earlier rows of the queries that failed or were skipped
  off the page, and keeps the others'. <!-- req: dashboard, status, stale -->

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

- An element with `data-qv-query` shows row 1 of that query's `data-qv-column`, by
  default its first column, as text. <!-- req: dashboard, bound values, column -->
- A bound value's text follows each re-run.
  <!-- req: dashboard, bound values, follows -->
- A bound value of `—` stands for no rows or a query with no results in
  `window.queries`. <!-- req: dashboard, bound values, none -->
- A bound value whose column the query lacks shows `Unknown column “…”`.
  <!-- req: dashboard, bound values, unknown column -->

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

- A `<qv-select-view>`'s `limit`, `order-by` (`col` or `col desc`, comma-separated) and
  `fields` (the columns shown at first) set how it opens.
  <!-- req: dashboard, widget, opens -->
- **Previous**, **Next**, **Limit** and **Offset** page the query; a typed limit or
  offset applies on Enter. <!-- req: dashboard, widget, pages -->
- A slow page never overwrites one asked for later.
  <!-- req: dashboard, widget, newest -->
- **Fields** hides and shows columns, starting from the ones shown.
  <!-- req: dashboard, widget, fields -->
- A failed **Download CSV** says why above the dashboard.
  <!-- req: dashboard, widget, csv failed -->
- A query a widget names is the widget's own: it runs per page and is not in
  `window.queries`. <!-- req: dashboard, widget, owns query -->
- A widget query's failure shows in the widget, leaving the rest of the dashboard up.
  <!-- req: dashboard, widget, own error -->
- A widget query the dashboard doesn't declare shows `Unknown query “…”`.
  <!-- req: dashboard, widget, unknown query -->

`limit` is 1–1000, 100 by default. Changes made in the widget last for the visit.
It sends the app a query name, never SQL; on a federated query it pages on that
query's connection.

**`<template column>`** designs one column's cells. Its HTML is used per row:

- In a column template, `{cell}` is this column's value and `{row.<column>}` another
  column's. <!-- req: dashboard, widget, cell template -->
- Values in a column template are HTML-escaped, and URL-encoded inside `href` / `src`.
  <!-- req: dashboard, widget, cell template, escaped -->
- An unknown `{row.<column>}` is left as written.
  <!-- req: dashboard, widget, cell template, unknown -->

Use placeholders in text, in `href` / `src`, and in the `value` / `total` of a
[`<qv-coverage>`](#coverage) only: other attributes (`style`, `on…`) get no URL
encoding. A column holding a whole URL can't fill an `href` by
itself, since its `://` is encoded too; build the link around an id instead.

**`<qv-param name>`** is the selector for one
[dashboard parameter](#dashboard-parameters): a dropdown, or a checkbox for a
`dimension`, a text box for a `text`, a [search box](#a-selector-that-searches)
with `search: true`.

- Choosing a value re-runs the dashboard with it.
  <!-- req: dashboard, params, selector -->
- A text box sends what is typed on Enter or on leaving it, and keeps it when another
  selector changes. <!-- req: dashboard, params, typed -->
- With `multiline`, or a value with line breaks, a text box takes several lines, sent on
  leaving it. <!-- req: dashboard, params, lines -->

`<qv-param name="workspace.tenants" multiline>` suits a list a
[`when`](#skipping-a-query-by-a-parameter) reads.

### Coverage

```
[=========---]  81.4%
        311 of 382
```

**`<qv-coverage>`** draws how many of a total are filled:

- A `<qv-coverage>` draws a bar, the percentage and `311 of 382` under it, the same as a
  column of a `<qv-select-view>` or bound to row 1 of a query.
  <!-- req: dashboard, coverage, cell -->
- A bound `<qv-coverage>` follows each re-run.
  <!-- req: dashboard, coverage, follows -->
- A `<qv-coverage>` with a total of 0 shows `empty-text`, with no bar.
  <!-- req: dashboard, coverage, no total -->
- A `<qv-coverage>`'s `color` sets its bar's colour.
  <!-- req: dashboard, coverage, color -->
- A `<qv-coverage>`'s tooltip and `aria-label` read `311 of 382 (81.4%), 71 missing`.
  <!-- req: dashboard, coverage, label -->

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

- Each param kind substitutes its value as the table says, quoted for the connection the
  query runs on. <!-- req: dashboard, params, kinds -->

| kind | substitutes as | example |
| --- | --- | --- |
| `value` (default) | quoted string literal, single quotes doubled (and backslashes on ClickHouse); on Neo4j a quote is backslash-escaped | `{region}` → `'eu'` |
| `identifier` | a quoted table/column, in the connection's own quoting | `{field}` → `"city"` (`` `city` `` on ClickHouse) |
| `dimension` | a checkbox: its own column when checked, `''` when not | `{category}` → `"category"` / `''` |
| `text` | whatever was typed, as a quoted string literal | `{note}` → `'o''k'` |
| `each` | every option in turn, as a `value` does: see [below](#a-query-run-once-per-value) | `{region}` → `'eu'`, then `'us'` |

On a [REST](./query.md#rest) connection every kind is its URL-encoded value with no quotes:
`GET /orders?region={region}` → `GET /orders?region=eu`.

- A `text` param is free input that stays one string, so typed SQL is never run.
  <!-- req: dashboard, params, text -->
- A `text` param takes up to 10,000 characters, opens on its `default` string (empty
  without one), and an empty one still substitutes, as `''`.
  <!-- req: dashboard, params, text, limits -->
- A selector lists its `options` or the rows of its `options_query`, and starts on the
  first. <!-- req: dashboard, params, options -->
- With **`default: none`** a selector starts empty, and every query that needs it is
  held back until a choice is made. <!-- req: dashboard, params, default none -->
- An `options_query` may reference another param, so a field list can follow the
  selected table. <!-- req: dashboard, params, depends -->
- Params that reference each other in a cycle are an error.
  <!-- req: dashboard, params, cycle -->
- **`{table:literal}`** and **`{table:identifier}`** override the kind in one spot.
  <!-- req: dashboard, params, casts -->
- Any other `{name:…}` is left as written, so a Cypher map such as `{name:name}` stays a
  map. <!-- req: dashboard, params, not a placeholder -->
- An identifier containing the quote character, or a backslash on ClickHouse, is
  refused. <!-- req: dashboard, params, refused identifier -->
- A stored dashboard's malformed declaration is left out when it opens, and the page
  names it above the dashboard. <!-- req: dashboard, params, malformed -->

`options` and `options_query` are mutually exclusive, and a `dimension` needs
neither. `options_query` runs on the viewing session's connection and database,
or on its own `connection`; a param whose dependency is still unchosen has no
options yet. A `text` is only ever a string: `{note:identifier}` is an error. An
`options_query` may reference it, so typed text can pick a scope computed in
SQL. Write option values as they are stored (`CORP\alice`); never pre-escape
them. Saving refuses a malformed declaration.

## A selector that searches

A dropdown must hold every option. For a list of thousands, `search: true` turns
a `value` param's `<qv-param>` into a box that suggests while you type:

```yaml
params:
  - name: record
    search: true
    options_query: >-
      SELECT id, name FROM t WHERE name ILIKE '%' || {search_text} || '%' ORDER BY name, id
```

- Typing in a search box runs only the param's `options_query`, 250 ms after the last
  key. <!-- req: dashboard, search, typing -->
- Picking a match runs the dashboard's queries once, with its value.
  <!-- req: dashboard, search, pick -->
- An answer to an older text never replaces a newer one's.
  <!-- req: dashboard, search, newest -->
- The first column is an option's value and the second its label, which the box shows; the
  value shows only beside a label that repeats in the list.
  <!-- req: dashboard, search, label -->
- A search lists the first 10 matches, with a note when there are more.
  <!-- req: dashboard, search, top -->
- `limit` on the tag, 1–100, changes how many, as in `<qv-param name="record" limit="20">`;
  any other value means 10.
  <!-- req: dashboard, search, limit -->
- A click or an arrow key opens the list on the first options, before anything is typed.
  <!-- req: dashboard, search, empty text -->
- The arrows move through the matches and Enter picks one.
  <!-- req: dashboard, search, keyboard -->
- Escape or leaving the box brings back the last pick.
  <!-- req: dashboard, search, dismissed -->
- A screen reader meets a search box as a combobox with its list of options.
  <!-- req: dashboard, search, combobox -->
- A search box opens empty, and the queries that need it wait for a pick.
  <!-- req: dashboard, search, opens empty -->
- `setParams` and `run_dashboard` set a search param's value directly, whether or not a
  search would list it. <!-- req: dashboard, search, set -->
- A failed search says why in the list, leaving the dashboard up.
  <!-- req: dashboard, search, own error -->
- The typed text reaches the `options_query` as one string, never as SQL.
  <!-- req: dashboard, search, literal -->
- A dashboard whose `search` param has another kind, or no `{search_text}` in its
  `options_query`, is refused. <!-- req: dashboard, search, declared -->

Leave out a `LIMIT` of your own: it can hide that there are more. Order the
matches, so the same ones come first each time. `%` and `_` keep their `LIKE`
meaning in typed text. No param of the dashboard may be named `search_text`.

- A pick stays when another selector changes, even one its `options_query` reads.
  <!-- req: dashboard, search, kept -->

A value set from outside shows as is, having no label, and one that does not
exist gives empty results.

## A query run once per value

An **`each`** param is a list nobody picks from. A heavy query over many
partitions (a database per tenant, a table per region) becomes several small
ones:

- A query that names an `each` param runs once per option, and its result is the rows of
  every run, stacked in the list's order. <!-- req: dashboard, each, stacked -->

```yaml
params:
  - name: region
    kind: each
    options_query: SELECT DISTINCT region FROM orders ORDER BY region
```

```sql
SELECT {region} AS region, count() AS orders FROM orders WHERE region = {region}
```

- An `each` param needs `options` or `options_query`.
  <!-- req: dashboard, each, options -->
- An `each` param takes at most 100 options. <!-- req: dashboard, each, limit -->
- A repeated option of an `each` param runs once.
  <!-- req: dashboard, each, repeated -->
- A query names at most one `each` param. <!-- req: dashboard, each, alone -->
- No `options_query` may reference an `each` param; an `each` param's own may reference
  the others. <!-- req: dashboard, each, unreferenced -->
- An `each` param's runs must return the same columns, in name and order.
  <!-- req: dashboard, each, columns -->
- A failing run of an `each` param fails the query, named with its value: `sales[eu]:
  …`. <!-- req: dashboard, each, failed -->
- An `each` param with no options gives an empty result with no columns.
  <!-- req: dashboard, each, empty -->
- An `each` param's stacked rows keep the first 1,000, and values past a full cap are
  not run. <!-- req: dashboard, each, cap -->
- While an `each` list waits on another param's choice, the query waits too.
  <!-- req: dashboard, each, waits -->
- A [widget](#widgets) cannot page a query with an `each` param.
  <!-- req: dashboard, each, no widget -->

It takes no `default` and holds no value: `<qv-param>` draws nothing for it. Up to
five values run at a time. List only the values the query can run on.

## Workspace parameters

A `text` param named **`workspace.<name>`** belongs to the
[workspace](./workspace.md), not to the dashboard. Queries read it as
`{workspace.<name>}`:

- A workspace parameter's box opens on the value last typed on any dashboard of the
  workspace that declares the name. <!-- req: dashboard, workspace value, shared -->
- A workspace parameter's `default` shows until someone types a value.
  <!-- req: dashboard, workspace value, default -->
- A page opened before someone else's edit never writes its old text back: its next
  re-run shows the newer value. <!-- req: dashboard, workspace value, behind -->
- With **`readonly: true`** a workspace parameter's box shows the value but takes no
  typing. <!-- req: dashboard, workspace value, read only -->
- A script outside QueryView sets a workspace parameter's value with [`PUT
  /api/workspaces/{name}/values/{param}`](../specs/workspace.md).
  <!-- req: dashboard, workspace value, push -->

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
  [exports](./export_import.md) carry the declaration only.
- A QueryView without workspace parameters fails each query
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

- `window.setParams({ field: 'city', category: true })` re-runs the queries with those
  values and hands the new results to `window.onQueryResults(queries, params, message)`,
  without reloading the frame. <!-- req: dashboard, params, set params -->
- While a re-run is in flight, however it started, the page's `<html>` carries
  **`data-qv-loading`** and a thin bar runs across the top of the frame.
  <!-- req: dashboard, loading, mark -->
- During a re-run, what is now stale fades to half: each block in the page's top three
  levels that holds no control. <!-- req: dashboard, loading, dims -->
- During a re-run, controls, with whatever wraps them, stay lit, and so does anything
  marked `data-qv-keep`. <!-- req: dashboard, loading, keep -->
- The dashboard's own CSS overrides the dimming.
  <!-- req: dashboard, loading, own style -->

`message` is set when the run failed; the previous results are then kept, less the
federated queries that failed or were skipped. Controls
are inputs, dropdowns, buttons, their `<label>`s and `<qv-param>`. Mark `<body>`
with `data-qv-keep` to keep the whole page lit.

The page sends **values only, never SQL**, and the host answers only messages
from the dashboard's own frame — so a dashboard's SQL stays what `queries`
declares, reviewable in `queries.yaml`.
