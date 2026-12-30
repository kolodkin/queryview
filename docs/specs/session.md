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

- Connecting and disconnecting write the session's row, and its state is rebuilt from
  there after a restart. <!-- req: session, store, durable -->
- Each session resolves its own row, so two can be on two connections.
  <!-- req: session, store, own connection -->
- A rebuild keeps the row's database even when it is no longer listed.
  <!-- req: session, store, unlisted database -->
- `last_visited` keeps the database and table per connection; another database forgets
  the table. <!-- req: session, store, last visited -->
- Opening a connection selects its last database if still listed, and offers its table
  back. <!-- req: session, store, last visited, reopen -->
- Deleting a connection removes its entry from every session.
  <!-- req: session, store, last visited, forgotten -->
- An unreadable entry reads as nothing remembered.
  <!-- req: session, store, last visited, malformed -->
- A write to `ui` merges into its view's keys and keeps the others.
  <!-- req: session, store, ui -->
- A new session has the next `seq`, no connection, the fallback workspace, and opens on
  `/connect`. <!-- req: session, store, defaults -->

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

- View changes queued together go out as one write.
  <!-- req: session, store, coalesced -->
- A failed write never surfaces as an error. <!-- req: session, store, lost write -->
- A reply to an older write, or to one for a session the tab has left, is dropped, so it
  cannot undo a newer switch. <!-- req: session, store, late reply -->
- A change made before the tab's session is known, such as a workspace picked while the
  page loads, is kept and written once the session attaches.
  <!-- req: session, store, early -->
- `pagehide` sends what is still pending with the release, and the server saves it
  before freeing the claim. <!-- req: session, store, release -->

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

A beacon that lands after the `attach` still saves its edits, but the page has
already read the row without them.

The `/api/sessions/*` shapes are in [api.md](./api.md). Connection and database
are not among them — `/api/db/connect`, `/open` and `/database` write those
through, so connection changes keep one path.

## Claims and the heartbeat

What a user sees of this is in
[session.md](../user_guide/session.md#refresh-new-tabs-and-the-claim).

The terms this page uses:

- **Claim**: a tab's hold on a session; one tab holds a session at a time.
- **Tab token**: the id a tab mints for itself; a claim names it.
- **Attach**: the request by which a tab asks for its session and claims it.
- **Heartbeat**: the attach a tab repeats to keep its claim fresh.
- **Release**: the request by which a tab gives its claim up.
- **Beacon**: a request the browser still delivers after its page is gone; a closing or
  reloading page sends its release as one, on `pagehide`.
- **Page load**: one loading of the app in a tab; a reload is a new page load in the same
  tab, with the same tab token.

Each tab keeps `qv_tab` (a token it mints) and `qv_session` (what it is attached
to) in `sessionStorage`. Both survive a refresh, neither crosses to a new tab —
so **a tab that already has an id is refreshing, a tab without one is new.**

Tabs re-attach every 10 seconds, which doubles as the heartbeat, and beacon a
release when they close. The 90-second hold is well past a minute because
browsers throttle a hidden tab's timers to about one run a minute.

`POST /api/sessions/attach` decides in one server-side pass, so two tabs opening
at once cannot race:

- A tab gets back the session id it already has, when that is free or already its own.
  <!-- req: session, claim, attach, own -->
- An id a different live tab holds is not taken over: duplicating a tab copies its
  `sessionStorage`, and the copy must not hijack the original.
  <!-- req: session, claim, attach, copied -->
- A tab without a session id resumes the most recently active named session, if no tab
  holds it. <!-- req: session, claim, attach, named -->
- When another tab holds the most recently active named session, or there is none, the
  tab gets a new session: a held last one is not passed over for an older one.
  <!-- req: session, claim, attach, new -->
- A missing `tab` is a `400`. <!-- req: session, claim, attach, tab token -->
- A claim not heard from for 90 seconds is free to take.
  <!-- req: session, claim, stale -->
- Releasing, or switching to another session, frees the claim at once.
  <!-- req: session, claim, released -->
- The release a page beacons as it closes frees nothing once the tab has reloaded: a
  reload's beacon can land after the new page's attach. Both name their page load in `page`.
  <!-- req: session, claim, late release -->
- An unnamed session is never resumed, and is deleted, its in-memory connections too,
  once released and idle for 90 seconds. <!-- req: session, claim, swept -->
- A lapsed claim that was never released keeps its session.
  <!-- req: session, claim, not swept -->

**A late release, over time.** A tab's release from before its reload, arriving after its
claim from after the reload, does not free that claim.

Left to right; `R` is a release, `A` an attach, `H` a
heartbeat, and the digit is the row that sent it. A request sits on its sender's row when
sent and on the server row when it arrives; the dots are `R0` in transit.

```
time                    --------------------------------------->

0 tab A, before reload  ==R0.................
1 tab A, after reload          A1========================H1=====
2 tab B                                             A2==========
  server                -------A1------------R0-----A2---H1-----
```

- `A1`: tab A, reloaded, reclaims its session X, "Q3 report".
- `R0`: tab A's release of X from before the reload, arriving late. It is ignored, so X
  stays claimed.
- `A2`: tab B gets a new session Y. Were `R0` honored, tab B would take X: by carrying X's
  id (a duplicate of tab A), or because X is the latest named session (a new tab).
- `H1`: tab A still holds X.

- A tab whose claim lapsed learns it on its next heartbeat (sent with `keep`, see
  [api.md](./api.md)), which gets a `409` and stops the tab's writes.
  <!-- req: session, claim, taken -->
- `select` with `force` takes a held session over; without it a held one is refused.
  <!-- req: session, claim, forced -->
- A switch the tab makes itself waits out a beat in flight and holds the next, and a
  beat that straddles one is ignored. <!-- req: session, claim, heartbeat -->
- `select` without an `id` makes a new session, never a released one.
  <!-- req: session, switch, new, fresh -->
- Deleting a held session is refused. <!-- req: session, switch, delete, refused -->
- Deleting a session removes its row and in-memory state.
  <!-- req: session, switch, delete, removed -->
- `GET /api/sessions` gives each session's shown label, and whether it is pinned and
  held. <!-- req: session, switch, listed, api -->
- The shown label is the pinned one, else `Session <n>`, whatever the connection.
  <!-- req: session, name, label -->
- An empty label unpins the session's name. <!-- req: session, name, unpinned -->
- A session's own `Session <n>` changes nothing, and any other, in any letter case, is a
  `400` that writes nothing. <!-- req: session, name, reserved, own -->
- With `sessionStorage` blocked, the tab's identity is kept in memory.
  <!-- req: session, tab storage -->

The row is also the truth for the connection and its database:

- Every row the tab adopts is checked against the connection it shows.
  <!-- req: session, switch, row -->

## An agent's tab

A [tab](../user_guide/session.md#tabs) an agent opens is a session with `tab` set.

- An agent's tab is unnamed and labelled `Agent › <tab>`; a pinned name wins.
  <!-- req: mcp, tab, named, label -->
- An agent's tab is never resumed by a new tab, and is swept like any unnamed session
  once its browser tab has gone. <!-- req: mcp, tab, link, swept -->
- `/?session=<id>` attaches the page to that session and drops the parameter from the
  URL. <!-- req: mcp, tab, link, claimed -->
- A page opened on another session's link takes a new tab token, since a window opened
  by a tab starts with a copy of its storage; one re-opened on its own session keeps it.
  <!-- req: mcp, tab, link, own token -->
