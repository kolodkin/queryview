# Connections

How a connection is saved, checked, locked, kept read-only and held open. Adding and opening one
is in [connect.md](../user_guide/connect.md), the store and its encryption in
[storage.md](./storage.md), the endpoints in [api.md](./api.md).

## Saved connections

Saved connections are shared (SQLite). See [session.md](../user_guide/session.md).

- `POST /api/db/connections/save` saves this session's own session connection, or the
  agent's: its config moves into the saved store unchanged and leaves memory, so the
  tabs on it keep working. <!-- req: connect, session only, save, route -->
- Saving a name that is not such a session connection is a `404`.
  <!-- req: connect, session only, save, other name -->
- A failed save keeps the session connection, and of two saves at once one moves it and
  the other finds nothing to save. <!-- req: connect, session only, save, once -->
- `GET /api/db/connections/<name>` returns the config with a blank password, and a
  re-save with a blank password keeps the saved one.
  <!-- req: connect, edit, blank password, route -->
- A name is unique across the saved connections and every session's own.
  <!-- req: connect, names, unique -->
- A failed connect to `localhost` from inside a container adds a hint to try
  `host.docker.internal`. <!-- req: connect, open, localhost -->
- `GET /api/db/connections` lists the most recently used first, with metadata only,
  never the config. <!-- req: connect, cards, listed -->
- Listing a session's databases again keeps the selected one, and keeps the old list
  when the listing fails. <!-- req: connect, open, relist, refresh -->
- Selecting a database not in the cached list lists them once more before it is refused.
  <!-- req: connect, open, relist, miss -->
- `connect` and `test` answer `400` to an unknown `type` or a config the driver refuses.
  <!-- req: connect, add, checked -->
- A `connect` with `new: true` under a saved name, or a blank one already taken, saves
  nothing and answers `exists`. <!-- req: connect, add, replace, new -->
- `picks_database` is false when the config names a **Database**.
  <!-- req: connect, add, named database, reply -->

## What a driver checks

`test`/`connect` resolve the driver from `type` and validate per driver
(ClickHouse/Postgres/MySQL/Neo4j require `host` + `port` `1..65535`, `database` optional;
GraphQL a `url`, `http` or `https`; REST [its own rules](./rest.md#connection); DuckDB takes an optional `path`, SQLite a required file path); every one takes an optional
[`read_only`](#read-only-connections). Validation errors return `400`. ClickHouse queries run over the HTTP interface with HTTP Basic auth,
within the session's [query timeout](../user_guide/queryview.md#query-timeout).

- A config naming a **Database** makes the driver test and list that one alone.
  <!-- req: connect, add, named database, only -->
- **Test** and connecting both refuse a root with a comma, which DuckDB reads as a list.
  <!-- req: connect, folder, comma -->

## Environment connections

Connections also come from [environment variables](../user_guide/connect.md#environment-connections),
read once at startup.

- A variable is `QV_CONNECTION_<n>_<FIELD>`, `<n>` written without a leading zero. The
  variables sharing a number make one connection, gaps in the numbers allowed: `NAME` and
  `TYPE` are its name and driver, and every other field, lower-cased, goes to that
  driver's check as the form's does. <!-- req: connect, env, variables, grouped -->
- `READ_ONLY` takes `true` or `false`, the one value converted from text.
  <!-- req: connect, env, variables, read only -->
- A missing name or type, an unknown type or field, a field the driver refuses, a name used
  twice or a variable not of that form stops the server before it listens, with a message
  that names the variable and never a value. <!-- req: connect, env, invalid, named -->
- An environment connection is registered without being connected to: a database that is
  down does not stop the server. <!-- req: connect, env, unconnected -->
- It lives in memory beside the agent's connections, `created_by: "env"`: every session and
  the agent resolve it, and no row is written. <!-- req: connect, env, shared, memory -->
- A [hook's](./hooks.md) `query` resolves it as it does a saved connection, on its
  `DATABASE`. <!-- req: connect, env, shared, hooks -->
- Deleting it, the agent's `remove_connection`, saving it, locking it and connecting the
  form under its name are refused. <!-- req: connect, env, card, refused -->
- A saved connection of the same name keeps the name: the environment one is not
  registered, the skip is logged, and the saved card carries `env_skipped`, the skipped
  `NAME` variable. <!-- req: connect, env, clash, skipped -->

`queryview export-env <file>` writes the saved connections out as those variables
([creds.md](../user_guide/creds.md#exporting-connections), which says why it is a command
and not a route).

- The file holds one `QV_CONNECTION_<n>_<FIELD>='value'` line per field and loads as the
  `.env` the server reads, every value unchanged. <!-- req: connect, env, export, lines -->
- The file is created with mode 600. <!-- req: connect, env, export, mode -->
- An existing file is left alone, and a path that cannot be created is a one-line
  message; both exit with 1. <!-- req: connect, env, export, existing -->
- With nothing to export, no file is created. <!-- req: connect, env, export, nothing -->
- The command ends by saying that passwords are in plain text, that the saved copies
  remain and how the file is used. <!-- req: connect, env, export, report -->
- A locked connection is left out of the file entirely and named on the terminal.
  <!-- req: connect, env, export, locked -->
- A connection whose saved config no longer decrypts is skipped and named the same way.
  <!-- req: connect, env, export, unreadable -->
- A connection is also skipped and named when one of its values would not survive a
  `.env` file: a value containing `${`, which the loader expands, or a carriage return,
  which it reads as a newline. <!-- req: connect, env, export, changed -->
- The database picked on a connection that lists them all is not exported; the command
  names such a connection. <!-- req: connect, env, export, picked database -->

## Locked connections

A request on a session whose active connection is
[locked](../user_guide/connect.md#locked-connections) must also carry the tab's unlock
token as `X-QV-Token`.

- Without the unlock token, every data route answers `403 {ok:false, message:
  "connection is locked"}`, and so do reading and replacing the connection's config.
  <!-- req: connect, lock, rest, routes -->
- The connection's `lock_hash` is a salted scrypt hash of the passphrase, the only trace
  of it. <!-- req: connect, lock, card, hash -->
- A second wrong guess waits 2 s, the next 4 s, up to 30 s, whoever sends them; a right
  one resets the wait. <!-- req: connect, lock, guesses, backoff -->
- `POST /api/db/unlock` exchanges the passphrase for a token that opens the connection
  to that session alone, one token per session. <!-- req: connect, lock, asks, token -->
- A restart forgets the tokens, never the lock.
  <!-- req: connect, lock, tab, restart -->
- A lock reaches the sessions already on the connection.
  <!-- req: connect, lock, card, others -->

## Read-only connections

- Every driver config carries `read_only`, off unless the body sends JSON `true`.
  <!-- req: connect, read only, config -->
- A `read_only` that is no boolean is refused.
  <!-- req: connect, read only, not boolean -->
- With `read_only` on, the driver's script run hands each statement to its own `run_sql`
  ([mcp.md](./mcp.md)), so it is refused what `run_query` is.
  <!-- req: connect, read only, run sql -->
- On a DuckDB or SQLite file the reads of a read-only script run and its first write is
  refused. <!-- req: connect, read only, refused, file -->
- On DuckDB an `EXPLAIN` of anything but a query is refused as a write: `EXPLAIN ANALYZE`
  runs what it explains. <!-- req: connect, read only, refused, explain -->
- On DuckDB a request for a query's fields refuses text holding a second statement.
  <!-- req: connect, read only, refused, describe -->
- A re-save drops the cached state of every session on the connection, so each rebuilds
  from the saved row. <!-- req: connect, read only, open tabs, re-save -->

Every other driver method is read-only already. What a user sees of it is in
[connect.md](../user_guide/connect.md#read-only-connections). What each `run_sql`
refuses:

- Postgres: `COPY` and `DO`.
- MySQL: `INTO OUTFILE` and `INTO DUMPFILE`.
- Neo4j: `TERMINATE TRANSACTIONS`.
- GraphQL: a `mutation` or `subscription`.
- REST: anything but a `GET`, as on any connection.
- DuckDB: anything but one query-shaped statement.
- ClickHouse: a `SET`, a statement naming its own `FORMAT`, and one longer
  than the server's URI limit, since it travels in the URL.

The split, the row cap and the stop at the first failure stay the script
run's.

## Held connections

A session's requests reuse a connection instead of opening one each
([how](#design-the-holder)). What stays open, idle, between a session's calls:

| Driver | Held | One per | Read and write |
| --- | --- | --- | --- |
| Postgres | one `asyncpg` connection: a socket (TLS when the server offers it) logged in to one database, with its server process | session, database, timeout, and read or script | a script never runs on the connection reads use |
| MySQL | one `aiomysql` connection: a socket logged in on one database, with its server thread | as Postgres | as Postgres |
| Neo4j | the Bolt driver | session and timeout | one driver; each call opens its own Neo4j session, in read or write mode |
| ClickHouse, GraphQL, REST | one HTTP client, which keeps no cookies | process | a read on a connection the server closed is sent again once, a write never |
| DuckDB, SQLite | nothing: a file opens per call | | |

- A session's next call reuses the connection its last one left.
  <!-- req: connect, held, reused -->
- No session uses another's held connection, and a script never runs on the one reads
  use. <!-- req: connect, held, separate -->
- A call outside a session (the agent's) opens and closes its own.
  <!-- req: connect, held, no session -->
- A held connection is reset before its next call: an open transaction is rolled back,
  and temporary tables, session settings, prepared statements and locks are gone, as
  when each call closed its connection. <!-- req: connect, held, reset -->
- A GraphQL mutation opens its own connection. <!-- req: connect, held, mutation -->
- A call that finds its session's connection in use opens its own, so parallel queries
  never wait on each other; one is kept afterwards and the rest closed.
  <!-- req: connect, held, busy -->

A held connection is closed, and the next call opens a fresh one:

- when its call fails or is cancelled. <!-- req: connect, held, closed, error -->
- when the server closed it, or its reset fails, takes over ten seconds or finds an
  unread result. <!-- req: connect, held, closed, reset -->
- after two idle minutes, by the wall clock too, so a machine that slept wakes to none.
  <!-- req: connect, held, closed, idle -->
- when its session disconnects or is deleted, after the call if one is using it.
  <!-- req: connect, held, closed, session -->
- on Postgres, when its session selects another database: an idle connection would keep
  the one just left from being dropped. <!-- req: connect, held, closed, database -->
- when its saved connection is re-saved or removed, for every session on it.
  <!-- req: connect, held, closed, re-save -->
- when its session already holds six idle: the longest idle goes.
  <!-- req: connect, held, closed, cap -->
- at shutdown.

A MySQL connection opened on no database is never held.
<!-- req: connect, held, mysql, no database -->

**Why per session, and why one:** a connection costs TCP, TLS and login round
trips, a second on a slow link, on every query. A pool shared by sessions
would save the same, but carries one session's leftover state into another's
query; per session, a missed reset stays with the tab that caused it. One idle
connection per key, not a pool, bounds what a server holds open, and a
dashboard's burst still runs in parallel. Two idle minutes is under the idle
time after which a load balancer or NAT commonly drops a quiet connection
without a word: that one would look open and hang the next query.

## Design: the holder

Two parts, in `backend/queryview/drivers/held.py`:

- **A description**, written by each driver that holds something (Postgres,
  MySQL, Neo4j): how to open a connection, close it, reset it and tell that
  the server closed it, and which database an idle one keeps from being
  dropped. Its fields are what the "One per" column lists after the session,
  so two calls with equal descriptions share a connection.
- **The holder**, one for the process: it keeps each session's idle
  connections by description. A call takes one out, or opens one, and the
  holder resets it and puts it back after; the idle time, the cap of six and
  every close in the list above are its.

The session layer tells the holder which session a call runs for, and when
one goes; it knows no driver. ClickHouse, GraphQL and REST are outside it: their
shared HTTP client holds nothing of a session.

**Why a description, not a pool per driver:** the rules on when a connection
may be reused are the same for every driver and easy to get wrong, so they
are written once; a driver adds only what differs, its reset.
