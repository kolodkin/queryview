# Session storage

How a session is stored and how a tab claims one. What a session is to a user is in [session.md](../user_guide/session.md).

## How it is stored

One row per session in SQLite (`sessions`), alongside connections and workspaces
— see [storage.md](./storage.md#storage--migrations).

```sql
id              TEXT PRIMARY KEY  -- also the agent channel id
seq             INTEGER           -- stable ordinal behind "Session 3"
label           TEXT              -- NULL = Session <n>; set = pinned by you
connection_name TEXT              -- NULL is the durable "disconnected" state
database        TEXT
workspace       TEXT
url             TEXT              -- path + query string
ui              TEXT              -- JSON, namespaced by view
last_visited    TEXT              -- JSON {connection: {database, table}}
claimed_by      TEXT              -- the tab token holding it
claim_seen_at   INTEGER           -- unix ms; stale after 90s
last_active_at  INTEGER           -- unix ms
tab             TEXT              -- set on an agent's tab: what it opened it for
```

`ui` is a blob rather than columns for the same reason a connection's config is:
a view can remember a new setting without a migration.

```json
{"query": {"sql": "…", "limit": 100, "visibleCols": [], "orderBy": []},
 "scripts": {"sql": "…"},
 "explorer": {"sidebarWidth": 256}}
```

Every `/api/*` request names its session with an `X-QV-Session` header. There is
no session cookie — a session is named by its id, not by the browser it is open
in, which is what lets two tabs sit on two different databases. The one
exception is the remote-control SSE stream, which takes `?session=` because
`EventSource` cannot send headers.

Only the live driver state — the decrypted config and the database list — is
held in memory, as a cache.

- **session, store, durable:** connecting and disconnecting write the session's row, and
  its state is rebuilt from there after a restart.
- **session, store, own connection:** each session resolves its own row, so two can be
  on two connections.
- **session, store, unlisted database:** a rebuild keeps the row's database even when it
  is no longer listed.
- **session, store, last visited:** `last_visited` keeps the database and table per
  connection; another database forgets the table.
- **session, store, last visited, reopen:** opening a connection selects its last
  database if still listed, and offers its table back.
- **session, store, last visited, forgotten:** deleting a connection removes its entry
  from every session.
- **session, store, last visited, malformed:** an unreadable entry reads as nothing
  remembered.
- **session, store, ui:** a write to `ui` merges into its view's keys and keeps the
  others.
- **session, store, defaults:** a new session has the next `seq`, no connection, the
  fallback workspace, and opens on `/connect`.

**Nothing is written while you are still typing.** Leaving the query panel is
what "done editing" means, so that is when its state is written — the same
focus-out signal the [edit lock](../user_guide/mcp.md) uses, so both agree on when you
have finished. Discrete acts (a navigation, a workspace switch, a rename) write
at once.

Everything else rides two backstops: `pagehide` beacons whatever is still
pending, covering a reload, a close or a navigation away, and a 5s idle timer,
so a tab that dies mid-edit loses at most what was typed since its last pause.
The explorer's sidebar width has no focus to leave, so it is written by those
alone.

Writes are fire-and-forget — the page never waits on one, and a lost patch costs
a remembered preference, never your work in the live tab.

- **session, store, coalesced:** view changes queued together go out as one write.
- **session, store, lost write:** a failed write never surfaces as an error.
- **session, store, late reply:** a reply to an older write, or to one for a session the
  tab has left, is dropped, so it cannot undo a newer switch.
- **session, store, release:** `pagehide` sends what is still pending with the release,
  and the server saves it before freeing the claim.

**A reload keeps what you typed just before it.** A reload sends the server two
requests for the same session, milliseconds apart: the old page's `pagehide`
beacon with its unsaved edits, then the new page's `attach`, which reads the
session back. If `attach` read the row before the beacon's write was committed,
the page would come back without those last edits. Session writes therefore run
one at a time (the `_writes` lock in `sessions.py`), so `attach` waits for the
beacon:

```mermaid
sequenceDiagram
    participant Old as Old page
    participant New as Reloaded page
    participant Srv as Server
    Old->>Srv: pagehide beacon (unsaved edits)
    New->>Srv: attach
    Note over Srv: _writes: one session write at a time
    Srv->>Srv: beacon: save edits, release, commit
    Srv->>Srv: attach: read row (edits included), claim
    Srv-->>New: session state with your last edits
```

The `/api/sessions/*` shapes are in [api.md](./api.md). Connection and database
are not among them — `/api/db/connect`, `/open` and `/database` write those
through, so connection changes keep one path.

## Claims and the heartbeat

What a user sees of this is in
[session.md](../user_guide/session.md#refresh-new-tabs-and-the-claim).

Each tab keeps `qv_tab` (a token it mints) and `qv_session` (what it is attached
to) in `sessionStorage`. Both survive a refresh, neither crosses to a new tab —
so **a tab that already has an id is refreshing, a tab without one is new.**

Tabs re-attach every 10 seconds, which doubles as the heartbeat, and beacon a
release when they close. The 90-second hold is well past a minute because
browsers throttle a hidden tab's timers to about one run a minute.

`POST /api/sessions/attach` decides in one server-side pass, so two tabs opening
at once cannot race:

- **session, claim, attach, own:** a tab gets back the session id it already has, when
  that is free or already its own.
- **session, claim, attach, copied:** an id a different live tab holds is not taken
  over: duplicating a tab copies its `sessionStorage`, and the copy must not hijack
  the original.
- **session, claim, attach, named:** a tab without one resumes the most recently active
  named session, if no tab holds it.
- **session, claim, attach, new:** otherwise it gets a new session: a held last one is
  not passed over for an older one.
- **session, claim, attach, tab token:** a missing `tab` is a `400`.
- **session, claim, stale:** a claim not heard from for 90 seconds is free to take.
- **session, claim, released:** releasing, or switching to another session, frees the
  claim at once.
- **session, claim, swept:** an unnamed session is never resumed, and is deleted, its
  in-memory connections too, once released and idle for 90 seconds.
- **session, claim, not swept:** a lapsed claim that was never released keeps its
  session.

The 90 seconds before an unnamed session is swept are the reload grace: a
reload's release beacon can land after its re-attach, and the next heartbeat
re-claims the session well within it.

- **session, claim, taken:** a tab whose claim lapsed learns it on its next heartbeat
  (sent with `keep`, see [api.md](./api.md)), which gets a `409` and stops the tab's
  writes.
- **session, claim, forced:** `select` with `force` takes a held session over; without
  it a held one is refused.
- **session, claim, heartbeat:** a switch the tab makes itself waits out a beat in
  flight and holds the next, and a beat that straddles one is ignored.
- **session, switch, new, fresh:** `select` without an `id` makes a new session, never a
  released one.
- **session, switch, delete, refused:** deleting a held session is refused; deleting
  another removes its row and in-memory state.
- **session, switch, listed, api:** `GET /api/sessions` gives each session's shown label,
  and whether it is pinned and held.
- **session, name, label:** the shown label is the pinned one, else `Session <n>`,
  whatever the connection; an empty label unpins.
- **session, name, reserved, own:** a session's own `Session <n>` changes nothing, and
  any other, in any letter case, is a `400` that writes nothing.
- **session, tab storage:** with `sessionStorage` blocked, the tab's identity is kept in
  memory.

The row is also the truth for the connection and its database:

- **session, switch, row:** every row the tab adopts is checked against the connection
  it shows.

## An agent's tab

A [tab](../user_guide/session.md#tabs) an agent opens is a session with `tab` set.

- **mcp, tab, named, label:** it is unnamed and labelled `Agent › <tab>`; a pinned name
  wins.
- **mcp, tab, link, swept:** it is never resumed by a new tab, and is swept like any
  unnamed session once its browser tab has gone.
- **mcp, tab, link, claimed:** `/?session=<id>` attaches the page to that session and
  drops the parameter from the URL.
- **mcp, tab, link, own token:** a page opened on another session's link takes a new tab
  token, since a window opened by a tab starts with a copy of its storage; one
  re-opened on its own session keeps it.
