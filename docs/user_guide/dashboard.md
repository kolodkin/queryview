# Dashboards (agent-authored, pushed to a live session)

Open, edit and save dashboards on the dashboard page (`/dashboard`). A
**dashboard** is an HTML layout plus a set of named SQL queries: your agent
authors one and pushes it into your armed tab over [MCP](./mcp.md), and you save
it by name to reopen later. Ad-hoc SQL is a dashboard's **New query** draft
([query.md](./query.md) covers its results grid); a display-only deployment for
viewers is the [viewer server](./viewer_server.md).

The agent never receives query results back: your **browser** runs the queries
on your session's connection and feeds the results into the agent's HTML,
which renders inside an [isolated iframe](../architecture/overview.md#isolation--security). How the
queries run is in [dashboards.md](../architecture/dashboards.md); what an author
writes (queries, widgets, parameters) is in
[dashboard_authoring.md](./dashboard_authoring.md).

## Open a dashboard

- **dashboard, open, live:** opening a saved dashboard runs its queries again, so rows
  added since it was saved appear.
- **dashboard, open, listed:** a dropdown lists the saved dashboards.
- **dashboard, open, link:** the open dashboard is in the URL (`?name=<name>`), which
  opens it again on a reload or as a shared link.
- **dashboard, open, isolated:** the dashboard's HTML cannot read the app's storage or
  call its API.
- **dashboard, open, copy:** the button beside the dropdown copies the open
  dashboard's name.
- **dashboard, federated, side by side:** one dashboard can show data from several
  connections.

## The page (`/dashboard`)

It has:

- a **dropdown** of saved dashboards;
- **Save**, **Rename** and **Delete** ([below](#save-rename-and-delete));
- **Edit queries** — the [SQL panel](#the-sql-panel);
- **Snapshot** — downloads the dashboard as a [static file](#snapshot);
- a **sandboxed iframe** that renders the selected dashboard.

```
+-- /dashboard ------------------------------------------+
| [dashboard v] [Save] ... [Edit queries] ... [Snapshot] |
| +- sandboxed frame (the dashboard HTML) -------------+ |
| | <qv-param>   chart   <qv-select-view query=sales>  | |
| |   +- SQL panel (Edit queries popup) ----------+    | |
| |   | [ sales v ]      [Min][S][M][L][XL][Close]|    | |
| |   | SELECT ...                                |    | |
| |   | [Execute]                                 |    | |
| |   | results table over sales                  |    | |
| |   +-------------------------------------------+    | |
| +----------------------------------------------------+ |
+--------------------------------------------------------+
```

## Save, rename and delete

- **dashboard, save, saved:** **Save** writes the open dashboard to the store, and reads
  **Saved**, disabled, while there is nothing unsaved.
- **dashboard, save, edits:** **Save** keeps the queries as the SQL panel shows them,
  an edit not yet executed included, without running that edit.
- **dashboard, save, rename:** **Rename** asks for the new name and keeps unsaved
  SQL-panel edits.
- **dashboard, save, delete:** **Delete** asks to confirm, then removes the dashboard
  from the store.
- **dashboard, save, name:** a new name
  [its git-sync folder can't hold](./gitsync.md#repository-layout) is refused with
  the reason.

Renaming and deleting are yours: no [MCP tool](./mcp.md#naming-and-saving) does
either.

## New query

- **dashboard, new query, draft:** `/dashboard?new` opens an unsaved dashboard holding
  one [`<qv-select-view>`](./dashboard_authoring.md#widgets) over one query, for
  ad-hoc SQL, with the [SQL panel](#the-sql-panel) open.
- **dashboard, new query, save:** **Save** asks for its name.
- **dashboard, new query, remembered:** the [session](./session.md) remembers the
  draft's SQL, over a reload and a visit to another page.
- **dashboard, new query, back:** the browser's Back leaves a draft opened by link.

Picking a dashboard discards the draft.

## The SQL panel

**Edit queries** opens a popup over the page, outside the frame, with a drop-down
of the dashboard's queries (its `queries.yaml`).

- **dashboard, sql panel, query:** the popup shows the picked query's SQL and its rows,
  in a results table of its own.
- **dashboard, sql panel, execute:** **Execute** runs the edited queries, in the popup's
  table, on the page and in the widgets over them.
- **dashboard, sql panel, state:** **Execute** does not reload the frame, so the page
  keeps its state.
- **dashboard, sql panel, edited only:** **Execute** re-runs only the queries you
  edited, and a page of rows the popup and a widget both show runs once.
- **dashboard, sql panel, every status:** on a
  [federated](./dashboard_authoring.md#federated-dashboards) dashboard **Execute**
  re-runs every query, so the page's statuses cover the whole run.
- **dashboard, sql panel, until executed:** until **Execute**, the page and its widgets
  run the SQL as last executed.
- **dashboard, sql panel, failed:** a page query that fails on **Execute** shows its
  error above the frame, and the page stays up.
- **dashboard, sql panel, federated:** ticking **Federated** lets each query pick its
  connection; unticking it puts the dashboard back on the session's.

With nothing edited, **Execute** re-runs everything, as it does after a change of
kind. Ticking **Federated** gives every query and `options_query` the session's
active connection (else the first saved one); unticking makes every query a
string again and drops the params' `connection` and `database`. A connection the
instance lacks stays listed and selected.

**Close**, Escape or a press outside the popup keeps the edits. Focus in the
panel holds the human [edit lock](./query.md#co-edit--edit-lock).

## Graph results

A page holding Neo4j nodes, relationships or paths opens as a graph; see
[graph.md](./graph.md).

## Snapshot

**Snapshot** downloads the open dashboard as a file. Print the file for a PDF.

- **dashboard, snapshot, file:** it is one static `<name>.html`, the dashboard as it
  stands at the current parameters.
- **dashboard, snapshot, rows:** each widget shows every row it holds, without controls
  or a scroll box, under a caption of its row count, limit and order.
- **dashboard, snapshot, wrap:** a long value wraps between words; a word is broken
  only when it is wider than its cell.
- **dashboard, snapshot, chart:** a canvas chart becomes an image.
- **dashboard, snapshot, dropdown:** a dropdown becomes its chosen value.
- **dashboard, snapshot, loading:** it is refused while the dashboard or a widget is
  still loading.
- **dashboard, snapshot, unknown tag:** a `qv-` tag QueryView does not know does not
  hold it up.
- **dashboard, snapshot, no script:** the file runs no script, whatever the
  dashboard's HTML contains.

What else to know:

- Raise a widget's **Limit** first for more rows.
- Stylesheets, fonts and images from elsewhere are still fetched when the file is
  opened; embedded frames are not.
- A WebGL chart or a canvas holding a cross-origin image comes out blank; a
  password field, empty.
- It holds rendered query results: treat the file as data.
