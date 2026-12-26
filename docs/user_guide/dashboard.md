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

- Opening a saved dashboard runs its queries again, so rows added since it was saved
  appear. <!-- req: dashboard, open, live -->
- A dropdown lists the saved dashboards. <!-- req: dashboard, open, listed -->
- The open dashboard is in the URL (`?name=<name>`), which opens it again on a reload or
  as a shared link. <!-- req: dashboard, open, link -->
- The dashboard's HTML cannot read the app's storage or call its API.
  <!-- req: dashboard, open, isolated -->
- The button beside the dropdown copies the open dashboard's name.
  <!-- req: dashboard, open, copy -->
- One dashboard can show data from several connections.
  <!-- req: dashboard, federated, side by side -->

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

- **Save** writes the open dashboard to the store, and reads **Saved**, disabled, while
  there is nothing unsaved. <!-- req: dashboard, save, saved -->
- **Save** keeps the queries as the SQL panel shows them, an edit not yet executed
  included, without running that edit. <!-- req: dashboard, save, edits -->
- **Rename** asks for the new name and keeps unsaved SQL-panel edits.
  <!-- req: dashboard, save, rename -->
- **Delete** asks to confirm, then removes the dashboard from the store.
  <!-- req: dashboard, save, delete -->
- A new name [its git-sync folder can't hold](./gitsync.md#repository-layout) is refused
  with the reason. <!-- req: dashboard, save, name -->

Renaming and deleting are yours: no [MCP tool](./mcp.md#naming-and-saving) does
either.

## New query

- `/dashboard?new` opens an unsaved dashboard holding one
  [`<qv-select-view>`](./dashboard_authoring.md#widgets) over one query, for ad-hoc SQL,
  with the [SQL panel](#the-sql-panel) open. <!-- req: dashboard, new query, draft -->
- **Save** asks for the new query's name. <!-- req: dashboard, new query, save -->
- The [session](./session.md) remembers the draft's SQL, over a reload and a visit to
  another page. <!-- req: dashboard, new query, remembered -->
- The browser's Back leaves a draft opened by link.
  <!-- req: dashboard, new query, back -->

Picking a dashboard discards the draft.

## The SQL panel

**Edit queries** opens a popup over the page, outside the frame, with a drop-down
of the dashboard's queries (its `queries.yaml`).

- The popup shows the picked query's SQL and its rows, in a results table of its own.
  <!-- req: dashboard, sql panel, query -->
- **Execute** runs the edited queries, in the popup's table, on the page and in the
  widgets over them. <!-- req: dashboard, sql panel, execute -->
- **Execute** does not reload the frame, so the page keeps its state.
  <!-- req: dashboard, sql panel, state -->
- **Execute** re-runs only the queries you edited, and a page of rows the popup and a
  widget both show runs once. <!-- req: dashboard, sql panel, edited only -->
- On a [federated](./dashboard_authoring.md#federated-dashboards) dashboard **Execute**
  re-runs every query, so the page's statuses cover the whole run.
  <!-- req: dashboard, sql panel, every status -->
- Until **Execute**, the page and its widgets run the SQL as last executed.
  <!-- req: dashboard, sql panel, until executed -->
- A page query that fails on **Execute** shows its error above the frame, and the page
  stays up. <!-- req: dashboard, sql panel, failed -->
- Ticking **Federated** lets each query pick its connection; unticking it puts the
  dashboard back on the session's. <!-- req: dashboard, sql panel, federated -->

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

- A snapshot is one static `<name>.html`, the dashboard as it stands at the current
  parameters. <!-- req: dashboard, snapshot, file -->
- Each widget in a snapshot shows every row it holds, without controls or a scroll box,
  under a caption of its row count, limit and order.
  <!-- req: dashboard, snapshot, rows -->
- A long value in a snapshot wraps between words; a word is broken only when it is wider
  than its cell. <!-- req: dashboard, snapshot, wrap -->
- A canvas chart becomes an image in a snapshot.
  <!-- req: dashboard, snapshot, chart -->
- A dropdown becomes its chosen value in a snapshot.
  <!-- req: dashboard, snapshot, dropdown -->
- A snapshot is refused while the dashboard or a widget is still loading.
  <!-- req: dashboard, snapshot, loading -->
- A `qv-` tag QueryView does not know does not hold a snapshot up.
  <!-- req: dashboard, snapshot, unknown tag -->
- A snapshot file runs no script, whatever the dashboard's HTML contains.
  <!-- req: dashboard, snapshot, no script -->

What else to know:

- Raise a widget's **Limit** first for more rows.
- Stylesheets, fonts and images from elsewhere are still fetched when the file is
  opened; embedded frames are not.
- A WebGL chart or a canvas holding a cross-origin image comes out blank; a
  password field, empty.
- It holds rendered query results: treat the file as data.
