# Read-only connections — design

## Intent

Neo4j Community has no read-only users, so a Neo4j login can always write.
A connection-wide **Read-only** setting makes everything run on that
connection read-only, on every database, as a guard against slips: a script
run on the wrong connection, an agent script that writes by mistake. It does
not replace a read-only login, and the docs say so.

## Goals

- A **Read-only** checkbox on the connection form, for every database,
  saved with the connection; unchecked by default, so existing connections
  keep writing.
- With it on, a Scripts run (and the agent's `run_script`) runs each
  statement the way the agent's read-only `run_sql` runs one: the database
  refuses writes, QueryView refuses what `run_sql` refuses, and nothing is
  written. Queries, the Explorer and dashboards already run read-only, so
  the whole connection then is.
- The agent's `add_connection` accepts `read_only` in `config`, like any
  other field.
- `connect.md` states what it blocks, how it can be got round, and that it
  is no substitute for read-only credentials.

## Non-goals

- No new statement parsing in QueryView: only the refusals `run_sql` already
  has.
- No badge in the pill or on the card.

## Anti-goals

- Presenting it as a security boundary.

## Approaches

- **A. Each statement through the driver's `run_sql`** (picked): one
  read-only path per driver, already written and tested, with its refusals;
  a statement cannot switch the mode back, because each runs on its own
  connection.
- **B. A read-only mode on the script's own connection:** statements keep
  sharing a session, but Postgres and MySQL scripts can undo it with a `SET`,
  server file writes stay open, and six drivers each grow a second mode.
- **C. QueryView classifies statements and refuses writes:** it misses
  writes in CTEs and side-effecting functions, and refuses some harmless
  reads.

## What a read-only script gives up

It runs under `run_sql`'s rules, not the script run's:

- Each statement runs on its own connection: `SET`, `USE`, `BEGIN … COMMIT`
  and temporary tables do not carry to the next statement.
- A statement may run 60 seconds, not 10 minutes.
- A statement `run_sql` refuses is refused: `COPY` and `DO` on Postgres,
  `INTO OUTFILE` and `INTO DUMPFILE` on MySQL, `TERMINATE TRANSACTIONS` on
  Neo4j, anything but one query-shaped statement on DuckDB.

The row cap, the stop at the first failure and the split are the script
run's, unchanged. Every DuckDB mode works, folder and `:memory:` included.

## Tests

One integration test of the shared path over every driver; a real write
refused and a read allowed on the file drivers; one acceptance test in
Scripts.
