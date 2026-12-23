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

<!-- req: live-dashboard -->
You can open a saved dashboard that re-runs its queries against live data.

- A saved dashboard is listed and opens by its link.
- Opening it shows its queries' results as they are now: rows added since it
  was saved appear.

<!-- req: dashboard-many-connections -->
You can open one dashboard that shows data from several connections side
by side, and see which connections it uses and whether each answered.

## The page (`/dashboard`)

It has:

<!-- req: picker -->
- a **dropdown** of saved dashboards — selecting one sets `?name=<name>`, so the
  URL is shareable and the back button works; the button beside it copies the
  open dashboard's name;
- **Save** — writes the open dashboard to the store; reads **Saved**, disabled,
  while the open dashboard is the store's copy (no draft, agent push or
  SQL-panel edit);
  <!-- req: rename-delete -->
- **Rename** and **Delete** — for a saved dashboard; Rename asks for the new
  name and keeps unsaved SQL-panel edits, Delete asks to confirm. Both are
  yours: no [MCP tool](./mcp.md#naming-and-saving) does either. A new
  name [its git-sync folder can't hold](./gitsync.md#repository-layout) is
  refused with the reason, on Save too;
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

<!-- req: reopen-by-name -->
Open one from the corner nav or by URL (`?name=<name>`); a reload or a shared
link re-runs its queries, so it always shows live data.

<!-- req: new-query-draft -->
`/dashboard?new` opens a **New query** draft: an unsaved dashboard holding one
[`<qv-select-view>`](./dashboard_authoring.md#widgets) over one query, for ad-hoc SQL, with the
[SQL panel](#the-sql-panel) open. **Save** asks for its name. The
[session](./session.md) remembers the draft's SQL across a reload; picking a
dashboard discards it.

## The SQL panel

**Edit queries** opens a popup over the page, outside the frame:

- a drop-down of the dashboard's queries (its `queries.yaml`);
- the picked query's SQL;
- on a federated dashboard, the query's connection;
- its rows, in a results table like a [`<qv-select-view>`](./dashboard_authoring.md#widgets),
  whatever the dashboard's HTML does with that query.

<!-- req: execute -->
**Execute** re-runs the queries you edited (everything, when nothing was
edited or the dashboard is
[federated](./dashboard_authoring.md#federated-dashboards)): in the popup's
table, on the page and in the widgets over them. A page of rows the popup and a
widget both show runs once. The frame is not reloaded, so the page keeps its
state; a failing page query shows its error above the frame. Until **Execute**,
everything runs the SQL as last executed.

<!-- req: sql-panel-connection -->
A **Federated** checkbox sets the dashboard's kind. Ticking it gives every
query and `options_query` the session's active connection (else the first saved
one); unticking makes every query a string again and drops the params'
`connection` and `database`. While federated, a drop-down beside the query
picks its connection; a name the instance lacks stays listed and selected.
Editing the text changes only `query`. **Execute** after a kind change re-runs
everything.

<!-- req: save-edits -->
**Close**, Escape or a press outside the popup keeps the edits; **Save**
persists the edited dashboard.

Focus in the panel holds the human [edit lock](./query.md#co-edit--edit-lock):
an agent push is refused with `blocked, user editing` while you type.

## Graph results

A page holding Neo4j nodes, relationships or paths opens as a graph; see
[graph.md](./graph.md).

## Snapshot

<!-- req: snapshot -->
**Snapshot** downloads the open dashboard as one static `<name>.html`, as it
stands at the current parameters. Print the file for a PDF.

- Each widget shows every row it holds, without controls or a scroll box,
  under a caption of its row count, limit, offset and order. Raise its
  **Limit** first for more rows. A long value wraps between words; a word
  is broken only when it is wider than its cell.
- A canvas chart becomes an image; a dropdown, its chosen value.
- A [graph](./graph.md#graph-results) becomes an image as it was drawn; the details of
  what was clicked stay under it.
- Refused while the dashboard or a widget is still loading.
- The file runs no script and redirects nowhere, whatever the dashboard's
  HTML contains. Stylesheets, fonts and images from elsewhere are still
  fetched when it is opened; embedded frames are not.
- A WebGL chart or a canvas holding a cross-origin image comes out blank; a
  password field, empty.
- It holds rendered query results: treat the file as data.
