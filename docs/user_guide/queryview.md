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
  <!-- req: many-connections -->
- **Many connections** — past six, the page reorganizes:
  - the three most recent sit in a **Recent** row; the rest scroll in a
    height-capped **All connections** box, so the page never grows;
  - a **search** box (`/` focuses it) matches every typed term against name,
    driver and last database, with an "N of M" count; arrow keys move a
    highlight across the results and Enter opens the highlighted card;
  - **driver chips** (with counts) narrow to one driver;
  - the new-connection cards are hidden; **+ New** remains.
- **← Connections** — on the form and the picker; back to the cards.
- **Connection status** — the one element that persists across every page: a
  pill in the **top-left** corner. Next to it, an **agent icon** arms remote
  control and copies the agent prompt; see [mcp.md](./mcp.md). Then the
  [**Timeout** chip](#query-timeout). The pill has two forms:
  <!-- req: connection-status -->
  - **Session** — hidden until a database is selected, then 🟢
    `<connection> · <database>`, with a copy icon for the database name.
    Clicking it opens a searchable database switcher; each row's **copy** icon
    copies the name without switching. Below it, the connections (this
    session's own, the agent's badged `agent`, then saved; the active one
    marked) switch on click, and **Disconnect** at the bottom drops the
    connection and goes to `/connect` (a picker-less driver's menu has just
    these two).
  <!-- req: federated-pill -->
  - **Federated** — while `/dashboard` shows a
    [federated dashboard](./dashboard.md#federated-dashboards), in any session
    state: **⛓ Federated · N connections**, whose list has a row per
    connection (status icon, name, database, query count). The session's
    connection is unchanged, and leaving the page restores the session pill.

    ```
    [⛓ Federated · 2 connections ▾]
    | 🟢 analytics · sales_reporting     2 queries |
    | 🔒 warehouse · reporting [Unlock]  1 query   |
    ```

    Statuses: 🟢 ok; 🔴 failed, with the message under the row; 🔒 locked,
    with **Unlock**, which asks for the passphrase and re-runs the dashboard;
    ⚪ "Not a connection here". Before the first reply rows show names only.
- **Narrow windows** — below `md` the cards stack in one column, the session,
  workspace and page links collapse into one **☰ &lt;page&gt;** menu, and
  full-height pages keep a 48rem minimum width, scrolling sideways rather than
  squeezing.
  <!-- req: popovers -->
- **Popovers** — dropdowns and their panels close on a click outside or on
  Escape. Panels holding unsaved input are the exception: the workspace manage
  form once edited, closes through its own buttons.

## Sessions

A **session** is one tab's working state — the page and URL, the connection and
database, the workspace, the query panel — persisted in SQLite and restored on
refresh. One tab holds a session at a time: a new tab resumes your last one, or
starts its own if another tab is already using it. A dropdown in the top-right
nav switches between them. See [session.md](./session.md).

## Landing page

A live connection lands on the **explorer**, not the Connect page — there are tables
to browse (see [explorer.md](./explorer.md)).

<!-- req: landing -->
- **Opening the app** (`/`) waits for the session to attach, then goes where
  that session left off. A session with no remembered URL lands on `/explorer`
  for a ready connection and `/connect` otherwise. Only `/` chooses: a deep link
  to a page is honored as typed, and becomes the session's URL.
- **Connecting** — picking a database (or connecting a picker-less driver)
  navigates from the connect handler itself. Nothing watches the connection, so
  the nav gets back to Scripts, a pill database switch stays put, and an
  agent's push is not pulled away.

## Query timeout

<!-- req: query-timeout -->
The **Timeout** chip beside the connection pill: how long one request to the
database may take, in whole seconds 1–600, 30 by default. It covers queries,
describes, table and database lists and the connect probe; an agent's `run_sql`
and a script run connect within it, then have their own longer limits. Applied
on blur or Enter, remembered with the session and read by the server on each
request. ClickHouse, Postgres, MySQL, Neo4j and SQLite honour it; a DuckDB query runs to
completion. MySQL ends only a `SELECT` on the server at a limit, this one or a
script's or `run_sql`'s; anything else runs on there after QueryView has given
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

## Related docs

- [connect.md](./connect.md) — connections, drivers, locking and reconnecting.
- [session.md](./session.md) — what a session restores.
- [explorer.md](./explorer.md) — the landing page after a database is picked.
- [scripts.md](./scripts.md) — the Scripts page.
- [dashboard.md](./dashboard.md) — dashboards.
- [hooks.md](./hooks.md) — hooks.
- [mcp.md](./mcp.md) — connecting an agent.
