---
name: queryview
description: Drive a live QueryView browser tab over MCP — open a tab, pick a connection, run SQL with run_script (writes applied once), and push the final script, or a dashboard when asked, for the user to see.
---

# QueryView

## Tabs

Work in a tab of your own unless the user gives you a session id. One call opens a tab
and fills it: `new_script`, `new_dashboard`, `new_hook` or `new_explorer` with a
`session_name` (what the tab is for) and a `connection`/`database`. Each returns a
`session_id` and a `url`; open the url in the user's browser yourself (`open <url>` on
macOS, `xdg-open <url>` on Linux; otherwise give the user the link). One tab per task:
revise it with `push_*` on its `session_id`.

To show how one row is linked ("show me Marco's graph"), find its primary key with
`run_query`, then `new_explorer(..., table="chefs", view="graph", row=2)`.
It needs a table with a `key` in `session_info`, or a Neo4j label, where `row` is the
node's `id`.

## Connections

Every `new_*` tool takes any connection `list_connections` shows as `reachable`, or one
you add: ClickHouse/Postgres/MySQL/Neo4j/GraphQL/REST, or a DuckDB or SQLite file, or a DuckDB folder, inside its
`file_paths`. One you add is always read-only. Asked for an unreachable one, tell the user its file or folder is outside the
operator's AGENT_FILE_PATHS (or that the list is empty). A session you were given may be on one
too (`session_info` shows `reachable: false`): it refuses every query and push. A `query` or `script` argument is SQL,
Cypher on a Neo4j connection, a GraphQL query on a GraphQL one, or `GET /path?name=value` on a REST one; a `<qv-select-view>` over a query that returns nodes, relationships or paths opens as a graph. No tool switches a session's connection: for another
one, open another tab. To read another connection, pass `connection` (and
`database`) to `run_query`, `run_script` or `run_dashboard`; no session changes. A locked
connection (see `session_info`) refuses every push and query with "connection is
locked"; use another one.

When the user asks to enter a connection themselves, or would rather not give you
its password, open `<origin>/connect?new=<type>&name=…&port=…&username=…&database=…`
in their browser (`path=…` for a DuckDB or SQLite file; `<origin>` as in any tab `url`,
the server you reach over MCP). The new-connection form opens filled in and they type
the host and password (a GraphQL or REST API's URLs and secret): the link carries none of
these, so tell them the host or URL. Once they
connect it is saved; use it by name.

## Running SQL

`run_script` is the default for any SQL, reads and writes alike, and returns each
statement's result to you (`run_query` is the read-only alternative). On a
connection the user marked read-only, or one you added, `run_script` refuses writes. Where
`list_connections` or `session_info` shows `read_only: true`, plan reads only,
and tell the user a write needs a connection without it.

1. Explore and apply writes with `run_script` — apply each write once.
2. `push_script` the final SQL with `run=False` — never re-run writes.

If a push fails, reply with the SQL.

Use `push_dashboard` only when the user asks for it.

## Hooks

A hook is a script QueryView runs on a schedule; the string its
`async def hook()` returns becomes `workspace.<name>`. A hook folder:

```
<scratchpad>/watchlist/
  hook.py      the script below
  meta.yaml    optional: every (seconds, default 600), env
```

```python
# hook.py: the function is named hook and takes no arguments
import os


async def hook():
    rows = await query("warehouse", "SELECT name FROM watch")  # a saved connection
    feed = await fetch(
        "https://api.example.internal/watch", headers={"Authorization": f"Bearer {os.getenv('WATCH_API_TOKEN')}"}
    )
    return ",".join(sorted({r[0] for r in rows} | set(feed["names"])))
```

```yaml
# meta.yaml
every: 600
env: [WATCH_API_TOKEN]   # also needs the operator's HOOK_ENV_VARS
```

`query` and `fetch` are built in, no import:

```python
rows = await query("warehouse", "SELECT name FROM watch")  # [["alpha"], ["beta"]]
rows = await query("warehouse", "SELECT name FROM watch", "sales")  # another database
```

`query(connection, query, database=None)` runs one read-only statement on a
saved connection (its own database unless named) and returns at most 1,000
rows as lists; a locked connection is refused.

```python
feed = await fetch(
    "https://api.example.internal/watch",
    params={"region": "eu"},  # ?region=eu
    headers={"Accept": "application/json"},
)  # {"names": [...]}
```

`fetch(url, params=None, headers=None)` sends a GET to a host the operator
lists in `HOOK_FETCH_HOSTS` and returns the parsed JSON, else the text. It
follows no redirect, reads at most 1 MB and waits at most 10 s.

An error in either raises in the script: uncaught, the run fails and the
parameter keeps its last value.

Nothing is passed in: no arguments, no dashboard parameters. `os.getenv` sees
only names in `env` that the operator also lists in `HOOK_ENV_VARS`. Try it with
`run_hook(dir=<folder>)` until it returns what you want, then
`push_hook(dir=<folder>)`; the user names a new hook on Save on the Hooks
page. To edit a saved hook, pass its `name` to `push_hook`.

## Dashboards

To show a text or Markdown file live, add its folder as a DuckDB connection and name
the file by its full path: `SELECT content FROM read_text('/data/notes/STATUS.md')`.

`push_dashboard` renders HTML fed by named queries as an unsaved draft; re-push to revise
it. See the tool's description for the `window.queries` and `params` contract.
Test a draft's queries with `run_dashboard` first: it returns their rows to you.

When the server runs on your machine, keep the dashboard as a folder in your
scratchpad with exactly these file names, and push with `dir=<folder>`: a
revision is a file edit and a short call, not the whole HTML again.

```
<scratchpad>/sales-overview/
  dashboard.html   the HTML document
  queries.yaml     {query_name: SQL}
  meta.yaml        optional: params
```

Files are read strictly. A refusal such as `unknown key 'theme'` or
`sql is now query` names the key to fix: correct the file and push again. When
a folder that used to load is refused after a QueryView upgrade, the format
changed: read the project's `CHANGELOG.md` for the release, apply the renames
it lists to the files (in a git-synced repo, commit them there), and run the
migration command it names when there is one.

A dashboard of one connection per tenant (federated) can let a tenant fail
alone and skip the tenants a param does not list:

```yaml
orders_northwind:
  connection: northwind
  on_error: report                                  # fails alone, not the run
  when: {param: workspace.tenants, has_line: northwind}   # runs only if listed
  query: SELECT day, count(*) AS orders FROM orders GROUP BY day
```

A failed or skipped query is absent from `window.queries`; read why from
`window.queryStatus[name]` (`{status: ok|failed|skipped, message?}`), never
treat its absence as no rows. Draw the list's selector as
`<qv-param name="workspace.tenants" multiline></qv-param>`, one tenant per line.

Two tags save hand-drawing a table or a selector; place them anywhere in the HTML:

```html
<qv-param name="region"></qv-param>
<qv-select-view query="sales" limit="100" order-by="day desc">
  <template column="revenue"><strong>{cell}</strong></template>
</qv-select-view>
```

`<qv-select-view>` pages the named query (it is then not in `window.queries`);
a `<template column>` designs a column with `{cell}` and `{row.<column>}`. Put
placeholders in text, inside `href` / `src`, or in a `<qv-coverage>`'s `value` /
`total` only.

For "how many of the total are filled", `<qv-coverage>` draws the bar, the
percentage (rounded down) and `311 of 382`, as a column or bound to row 1 of a
query; `color` sets the bar's colour:

```html
<qv-select-view query="coverage">
  <template column="with_evidence">
    <qv-coverage value="{cell}" total="{row.concluded}"></qv-coverage>
  </template>
</qv-select-view>
<qv-coverage query="totals" value-column="filled" total-column="total"></qv-coverage>
```

For a KPI, bind any element to row 1 of a column; it updates on every re-run:

```html
<span class="chip">Revenue <b data-qv-query="totals" data-qv-column="revenue"></b></span>
```

While a re-run is in flight, top-level blocks that hold no control fade. Caption
a control with `<label>`, and mark what should stay lit `data-qv-keep`.

For a list too long for a dropdown, a `value` param with `search: true` makes
`<qv-param>` suggest while the user types. Its `options_query` returns the value
and an optional label, and reads the typed text as `{search_text}`; order it and
leave out `LIMIT` (the box shows 10; `limit="20"` on the tag changes it, up to
100). It opens empty; you can pass any value.

```yaml
- name: record
  search: true
  options_query: SELECT id, name FROM t WHERE name ILIKE '%' || {search_text} || '%' ORDER BY name, id
```

A `text` param named `workspace.<name>` holds one value for the whole workspace,
read as `{workspace.<name>}`. Your `run_dashboard` reads it and stores nothing.
One with `readonly: true` is set from outside QueryView: don't pass a value for it.

Never name a new dashboard: push it unnamed and the user names it on Save.
`name` only takes one that is already saved, to edit it.
You cannot save: when asked to, push it and tell the user to click **Save**.

Match QueryView's look — dark liquid glass. The dashboard runs in an iframe, so it paints
its own backdrop (the app's doesn't show through):

```css
body {
  color-scheme: dark; color: #e2e8f0; min-height: 100vh;
  background:
    radial-gradient(820px 620px at 12% 6%, rgba(99,102,241,.3), transparent 62%),
    radial-gradient(760px 580px at 88% 14%, rgba(168,85,247,.24), transparent 60%),
    radial-gradient(900px 720px at 78% 104%, rgba(45,212,191,.16), transparent 60%),
    linear-gradient(160deg, #070a14, #0c1124 52%, #160f2b);
}
.panel {
  border-radius: 1rem; border: 1px solid rgba(255,255,255,.12);
  background: rgba(255,255,255,.025);
  backdrop-filter: blur(22px) saturate(170%); -webkit-backdrop-filter: blur(22px) saturate(170%);
  box-shadow: 0 16px 40px -16px rgba(0,0,0,.7), inset 0 1px 0 rgba(255,255,255,.16);
}
```

- **Chips and selectors:** pill-shaped, e.g. `.chip{display:inline-flex;gap:.5rem;`
  `padding:.25rem .75rem;border-radius:9999px;border:1px solid rgba(255,255,255,.12);`
  `background:rgba(255,255,255,.06)}`; accent indigo (`#818cf8` / `#4f46e5`).
- **Type and charts:** slate text (`#e2e8f0`, muted `#94a3b8`), tabular numbers for KPIs,
  transparent chart backgrounds with faint gridlines (`rgba(255,255,255,.08)`).
- **Layout:** a responsive grid (`repeat(auto-fit,minmax(280px,1fr))`); KPI tiles first,
  then charts, then detail tables.

## Dashboard revisions

When a workspace's folder is a git repo, `git_history(kind="dashboard", name=…)` lists a
saved dashboard's revisions, newest first (names from `list_dashboards`). You cannot
restore one: tell the user which revision they want and that they restore it themselves
on the dashboard page.

A tool the user names wins over this workflow.
