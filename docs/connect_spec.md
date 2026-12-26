# Connections

How a connection is saved, checked, locked and kept read-only. Adding and opening one
is in [connect.md](./user_guide/connect.md), the store and its encryption in
[storage_spec.md](./storage_spec.md), the endpoints in [api_spec.md](./api_spec.md).

## Saved connections

Saved connections are shared (SQLite). See [session.md](./user_guide/session.md).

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
GraphQL a `url`, `http` or `https`; DuckDB takes an optional `path`, SQLite a required file path); every one takes an optional
[`read_only`](#read-only-connections). Validation errors return `400`. ClickHouse queries run over the HTTP interface with HTTP Basic auth,
within the session's [query timeout](./user_guide/queryview.md#query-timeout).

- A config naming a **Database** makes the driver test and list that one alone.
  <!-- req: connect, add, named database, only -->
- **Test** and connecting both refuse a root with a comma, which DuckDB reads as a list.
  <!-- req: connect, folder, comma -->

## Locked connections

A request on a session whose active connection is
[locked](./user_guide/connect.md#locked-connections) must also carry the tab's unlock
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
  ([mcp_spec.md](./mcp_spec.md)), so it is refused what `run_query` is.
  <!-- req: connect, read only, run sql -->
- On a DuckDB or SQLite file the reads of a read-only script run and its first write is
  refused. <!-- req: connect, read only, refused, file -->
- A re-save drops the cached state of every session on the connection, so each rebuilds
  from the saved row. <!-- req: connect, read only, open tabs, re-save -->

Every other driver method is read-only already. What a user sees of it is in
[connect.md](./user_guide/connect.md#read-only-connections). What each `run_sql`
refuses:

- Postgres: `COPY` and `DO`.
- MySQL: `INTO OUTFILE` and `INTO DUMPFILE`.
- Neo4j: `TERMINATE TRANSACTIONS`.
- GraphQL: a `mutation` or `subscription`.
- DuckDB: anything but one query-shaped statement.
- ClickHouse: a `SET`, a statement naming its own `FORMAT`, and one longer
  than the server's URI limit, since it travels in the URL.

The split, the row cap and the stop at the first failure stay the script
run's.
