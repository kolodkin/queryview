# Sessions

A **session** is one browser tab's working state: the page you are on and its
URL, the connection and database you are querying, your workspace, and the
per-view settings a reload should bring back. It lives in SQLite, so it survives
a browser refresh *and* a backend restart. You switch sessions from the
dropdown in the header on every page; letting an agent into one is in
[mcp.md](./mcp.md).

One tab holds a session at a time. A **named** session outlives the tab that
held it: close the tab and the next one you open picks it back up. An unnamed
one (`Session <n>`) is scratch — it lives only while a tab shows it, and is
deleted once that tab has closed or switched away from it.

> **`sessionStorage` holds identity. The server holds state.** The app uses no
> `localStorage` at all.

## What a session remembers

- A refresh, a restart of QueryView or a return to the session brings back its
  connection and selected database. <!-- req: session, remember, connection -->
- A refresh keeps the page you were on. <!-- req: session, remember, page -->

| | |
| --- | --- |
| Route and URL | `/explorer?table=events`, `/dashboard?name=sales` |
| Connection | the connection this session is on, and its selected database |
| Last visited | per connection, the database (or DuckDB folder) and table it was last on |
| Workspace | which workspace scopes its dashboards and git sync |
| Dashboard | the unsaved **New query** draft: its SQL |
| Scripts | the script text and the saved script shown |
| Explorer | the Tables sidebar width |

**Results are not remembered** — a reload restores the SQL you were writing,
never the rows, so reopening a tab cannot re-fire an expensive query. Neither is
the page you were on: an offset is a cursor into a result set that no longer
exists, and restoring one would point a fresh query at nothing. The explorer is
the exception only because it is URL-driven — a restored `?table=` re-loads that
table exactly as following the link would.

Transient state is never written: open popovers, filter text, a drag in
progress, fetched rows.

## Last visited

- Reopening a connection in the same session goes straight back to the database (or
  DuckDB folder) and table it was last on there, skipping the picker.
  <!-- req: session, remember, last visited -->

That holds for its card on the Connect page, the pill menu and `?connection=`:

- **Database** — restored if still listed. A DuckDB folder is checked by path
  and falls back to its nearest parent (see
  [explorer.md](./explorer.md#duckdb-folder-mode)); a database no longer
  listed lands on the picker.
- **Table** — the Explorer opens it if it is still in that database. Picking
  another database forgets it. SQLite and a DuckDB file have no database, so
  their entry is the table alone.

Deleting a connection forgets every session's entry for it, so a new
connection reusing the name starts fresh. The record is the session's, not
the connection's: a new session opens a
Postgres or ClickHouse connection on its picker, with the last database used
anywhere highlighted.

## Links carry the connection

- Every page but Connect keeps the session's connection and database in its URL,
  `?connection=<name>&db=<database>`, updated on every switch.
  <!-- req: session, link, url -->
- `db` is there only when you pick the database: a connection with a
  [**Database**](./connect.md) set, or a file, has none.
  <!-- req: session, link, no db -->
- The Explorer adds the table, one `field=<column>` per shown column (none while all are
  shown), the sort as `order=<column>:asc|desc`, in order, and the
  [**Where**](./explorer.md#browsing-behavior) condition as `where=<condition>`.
  <!-- req: session, link, explorer -->
- On a page with a [graph](./explorer.md#rows-as-a-graph) it adds the view you chose,
  `view=table|graph|both`, `aggregate=true` while **Aggregate view** is on, and the last
  row or node drawn, `row=<node id>`: a reload or a link opens on them.
  <!-- req: session, link, graph -->
- Loading other rows (a page, a sort, a condition, a refresh, another database) clears
  the drawing, and `row` with it. <!-- req: session, link, graph, cleared -->

```
/explorer?table=orders&field=id&field=total&order=total:desc&where=total+%3E+100&connection=sales&db=reporting
```

- Opening a link to a page opens that connection and database on that page, with those
  columns and sort. <!-- req: session, link, open -->
- `/?connection=<name>` lands on the Explorer. <!-- req: session, link, bare -->
- A connection that fails to open lands on Connect with a toast.
  <!-- req: session, link, failed -->
- A database that fails to open shows a toast and keeps the connection's own.
  <!-- req: session, link, failed database -->

An unknown column in `order` shows the query error. Of a drawing built up with
**Aggregate view**, only the last pick is in the URL.

- A link's `where` fills the box and waits for **Enter**, the rows unfiltered until
  then. <!-- req: session, link, where -->
- A reload of the tab that ran the condition applies it at once.
  <!-- req: session, link, where ran -->

**Why:** a condition can do more than filter (Cypher's `LOAD CSV` sends data to any
address), so a link someone else made must not run one unseen.

## Refresh, new tabs, and the claim

- A refresh keeps the tab on its session. <!-- req: session, refresh, same -->
- A new tab opens on the most recently active named session.
  <!-- req: session, refresh, new tab -->
- When another tab holds the most recently active named session, or there is none, the
  new tab starts a new `Session <n>`. <!-- req: session, refresh, own -->

A session is **held** while its tab has been heard from within 90 seconds; a
crashed tab simply stops being heard and frees its session.

An unnamed session is swept 90 seconds after it is both unheld and idle. A
session whose tab still holds its claim but stopped heartbeating (a crash, a
sleeping laptop) is kept — it may wake.

A running tab is never moved silently. A sleeping laptop or a frozen tab can
still let a claim lapse and another tab take its session.

- A tab whose session was taken greys out and stops writing.
  <!-- req: session, claim, greyed out -->
- **Use it here** takes the session back; the other tab then greys out.
  <!-- req: session, claim, take back -->
- **New session** moves the greyed-out tab to a new one.
  <!-- req: session, claim, new session -->
- A switch of connection or database made elsewhere (another tab, an API caller) reaches
  the tab within a beat, and every view follows.
  <!-- req: session, switch, elsewhere -->

How tabs claim, heartbeat and release a session is in
[specs/session.md](../specs/session.md#claims-and-the-heartbeat).

## The session dropdown

The top-right dropdown shows this tab's session highlighted, with a ✓ and **this
tab**.

- The session dropdown lists every session, most recently active first, each with its
  connection and database. <!-- req: session, switch, listed -->
- A session held by another live tab is shown but not selectable: two tabs on one
  session would overwrite each other's state. <!-- req: session, switch, held -->
- Picking a session moves this tab to it, on its connection.
  <!-- req: session, switch, pick -->
- **New session** starts a fresh one in this tab. <!-- req: session, switch, new -->
- **×** deletes a session; one a live tab holds, this tab's included, has none.
  <!-- req: session, switch, delete -->
- The pencil on this tab's row edits its name in place: Enter or leaving the box saves,
  Escape cancels. <!-- req: session, name, rename -->
- A name stays over a refresh. <!-- req: session, name, pinned -->
- Leaving the box unchanged does not pin the automatic name.
  <!-- req: session, name, unchanged -->
- A `Session <n>` name is refused: they belong to unnamed sessions.
  <!-- req: session, name, reserved -->

A name pins the session, so it survives its tab; clearing it unpins.

An unpinned label is `Session <n>`, with `n` a stable ordinal, so a name never
changes under you when you switch databases.

Named sessions never expire, so the list grows until you prune it — the cost of
sessions being durable and nameable rather than a capped history.

## Sessions and the agent

The id in the agent prompt **is** the session id, and an agent pointed at it
acts on that session's connection, database and workspace, read straight from
the row. Arming is still the gate: disarming closes the channel and later pushes
fail with `unknown or inactive session`. Unlike the old per-arm id this one is
stable, so the command you copy stops changing under you. See
[mcp.md](./mcp.md).

## Tabs

A session an agent opened for itself with a `new_*` tool
([mcp.md](./mcp.md#let-the-agent-open-its-own-tabs)): an unnamed session whose `tab` names the
work, listed as **Agent › orders** until you pin a name on it. Scratch like
any unnamed session: swept once its browser tab has been closed for a claim
TTL, never resumed by a new tab. It has no connection until the agent opens
one on it.

A tab starts from its link, `/?session=<id>`: the browser tab takes that
session as the switcher would (one held elsewhere or gone shows a toast, and
the tab attaches as any new tab does) and drops the parameter from the URL. A
tab session arms itself whenever a browser tab loads it. Any unheld session
opens from such a link.
