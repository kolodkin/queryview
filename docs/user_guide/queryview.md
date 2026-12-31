# QueryView — the Connect page

Start here: the Connect page (`/connect`) is where you land with no connection
open, with a card per saved connection and a "new connection" card per driver
([connect.md](./connect.md) walks through them). Once a database is open, you
move between the other pages from the corner nav:
`/scripts` (the SQL scratchpad, see [scripts.md](./scripts.md); redirects here
until a database is selected), `/explorer` (see [explorer.md](./explorer.md))
`/dashboard` (see [dashboard.md](./dashboard.md)) and `/hooks` (see
[hooks.md](./hooks.md)).

## What's on the page

```
+----------------------------------------------------------+
| (o) default              <- connection status            |
|                                                          |
|                        QueryView                         |
|                   Choose a connection                    |
|  SAVED CONNECTIONS                          [Filter...]  |
|  +---------------+ +---------------+ +---------------+   |
|  | CH prod-ch (o)| | PG warehouse  | | DK local      |   |
|  | default   2 h | | sales    3 d  | | -        just |   |
|  +---------------+ +---------------+ +---------------+   |
|  NEW CONNECTION                                          |
|  [CH ClickHouse +] [PG Postgres +] [DK DuckDB +]         |
|  [SQ SQLite +]                                           |
+----------------------------------------------------------+
```

- **Saved connections** — most recent first: driver monogram, name, last
  database, last used; the active one has a green dot. Clicking opens it on the
  database and table this session last visited there (see
  [session.md](./session.md#last-visited)); otherwise the database picker
  (last-used database highlighted), or the explorer for a picker-less driver
  (a DuckDB file, SQLite; a DuckDB folder lands on its root — see
  [explorer.md](./explorer.md#duckdb-folder-mode)). Each card edits (✎), deletes (✕) and locks (🔒)
  its connection (see [connect.md](./connect.md)).
- **New connection** — a card per driver, and the same entries in the **+ New**
  menu; either opens that driver's form in place (see
  [connect.md](./connect.md)).
- **Many connections** — past six, the page reorganizes and hides the
  new-connection cards:
  - The three most recent connections sit in a **Recent** row; the rest scroll in a
    height-capped **All connections** box. <!-- req: connect, cards, recent -->
  - A **search** box (`/` focuses it) matches a connection's name, driver and last
    database, with an "N of M" count. <!-- req: connect, cards, search -->
  - Arrow keys move a highlight across the results and Enter opens the highlighted card.
    <!-- req: connect, cards, keyboard -->
  - Driver chips narrow the cards to one driver. <!-- req: connect, cards, drivers -->
  - **+ New** is where a new connection starts. <!-- req: connect, cards, new -->
- **← Connections** — on the form and the picker; back to the cards.
- **Connection status** — the one element that persists across every page: a
  pill in the **top-left** corner. Next to it, an **agent icon** arms remote
  control and copies the agent prompt; see [mcp.md](./mcp.md). Then the
  [**Timeout** chip](#query-timeout). The pill has two forms:
  - **Session** — 🟢 `<connection> · <database>`, with a copy icon for the database
    name:
    - The connection pill is hidden until a database is selected, and again after a
      disconnect. <!-- req: app, pill, hidden -->
    - Clicking the connection pill opens a searchable list of databases, and picking one
      switches the session to it. <!-- req: app, pill, database -->
    - A switch in the pill re-runs what is on screen, as last executed: a dashboard's
      queries, and the options of its parameters. <!-- req: app, pill, re-run -->
    - The **copy** icon on each row of the pill's list, and the pill's own, copy the
      name without switching. <!-- req: app, pill, copy -->
    - Below the databases, the pill's menu lists the connections, this session's own
      first and the active one marked, and a click switches.
      <!-- req: app, pill, connections -->
    - **Disconnect** drops the connection and goes to `/connect`, and a reload stays
      disconnected. <!-- req: app, pill, disconnect -->

    A driver without databases to pick has just the last two.
  - **Federated** — while `/dashboard` shows a
    [federated dashboard](./dashboard_authoring.md#federated-dashboards), in any session
    state:
    - **⛓ Federated · N connections** stands in for the session's pill, with a row per
      connection: status icon, name, database, query count.
      <!-- req: dashboard, federated, pill -->
    - A locked connection's row has **Unlock**, which asks for the passphrase and
      re-runs the dashboard. <!-- req: dashboard, federated, unlock -->
    - A connection this instance lacks reads ⚪ "Not a connection here".
      <!-- req: dashboard, federated, unknown -->
    - The session's connection is unchanged, and closing the dashboard or leaving the
      page restores its pill. <!-- req: dashboard, federated, leaving -->

    ```
    [⛓ Federated · 2 connections ▾]
    | 🟢 analytics · sales_reporting     2 queries |
    | 🔒 warehouse · reporting [Unlock]  1 query   |
    ```

    Statuses: 🟢 ok; 🔴 failed, with the message under the row; 🔒 locked; ⚪
    unknown. Before the first reply rows show names only.
- **Narrow windows** — below `md` full-height pages keep a 48rem minimum width,
  scrolling sideways rather than squeezing:
  - On a narrow screen, the session, workspace and page links collapse into one **☰
    &lt;page&gt;** menu. <!-- req: app, narrow, menu -->
  - On a narrow screen, the connection cards stack in one column.
    <!-- req: app, narrow, cards -->
- **Popovers** — dropdowns and their panels:
  - Popovers close on a click outside or on Escape. <!-- req: app, popovers, close -->
  - The workspace manage form, once edited, closes only through its own buttons.
    <!-- req: app, popovers, unsaved -->

## Sessions

A **session** is one tab's working state — the page and URL, the connection and
database, the workspace, the query panel — persisted in SQLite and restored on
refresh. One tab holds a session at a time: a new tab resumes your last one, or
starts its own if another tab is already using it. A dropdown in the top-right
nav switches between them. See [session.md](./session.md).

## Landing page

Opening the app (`/`) goes where the tab's session left off. One with no remembered
URL:

- A ready connection lands on the [explorer](./explorer.md), since there are tables to
  browse. <!-- req: app, landing, connected -->
- Without a connection, the app lands on `/connect`, where **Scripts** leads too.
  <!-- req: app, landing, disconnected -->
- A page you pick while the app is still opening is kept.
  <!-- req: app, landing, picked -->

Only `/` chooses: a deep link to a page is honored as typed, and becomes the session's
URL.

- **Connecting** — picking a database (or connecting a picker-less driver)
  navigates from the connect handler itself. Nothing watches the connection, so
  the nav gets back to Scripts, a pill database switch stays put, and an
  agent's push is not pulled away.

## Query timeout

The **Timeout** chip beside the connection pill says how long one request to the
database may take.

- The chip takes whole seconds from 1 to 600, 30 by default, on blur or Enter.
  <!-- req: query, timeout, range -->
- The chip's value is remembered with the session.
  <!-- req: query, timeout, remembered -->
- The limit covers queries, describes, table and database lists and the connect probe,
  on every database but DuckDB, where a query runs to completion.
  <!-- req: query, timeout, applies -->
- On ClickHouse, a query with no answer in time fails with `query timed out after
  <n>s`, and a server that does not answer the connect with `connection timed out`.
  <!-- req: query, timeout, message -->

An agent's `run_query` and a script run connect within it, then have their own
longer limits. MySQL ends only a `SELECT` on the server at a limit, this one or a
script's or `run_query`'s; anything else runs on there after QueryView has given
up on it.

## Why

The app follows four design principles:

- **Click, don't type.** Every connection is a card; nothing needs a name
  remembered or a command learned.
- **One thing at a time.** The cards, a form or a picker — never two at once.
- **State is visible.** Once a database is selected, the top-left indicator
  makes the active connection and database obvious from anywhere.
- **Resumable.** A session restores where you left off — page, connection and
  query — so a refresh costs nothing and the common case needs no typing at all.
