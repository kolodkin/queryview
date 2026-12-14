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
- With it on, a Scripts run (and the agent's `run_script`) asks the database
  itself to refuse writes; the database's own error shows as the statement's
  error, and nothing is written. Queries, the Explorer and dashboards already
  run read-only, so the whole connection then is.
- The agent's `add_connection` accepts `read_only` in `config`, like any
  other field.
- `connect.md` states what it blocks, how it can be got round, and that it
  is no substitute for read-only credentials.

## Non-goals

- No statement parsing in QueryView.
- No badge in the pill or on the card.

## Anti-goals

- Presenting it as a security boundary.

## Approaches

- **A. Each database's own read-only mode** (picked): the database enforces
  it, its message reaches the user, nothing to keep in sync.
- **B. QueryView classifies statements and refuses writes:** uniform
  messages, but it misses writes in CTEs and side-effecting functions, and
  refuses some harmless reads.

## How, per database

| Database | Scripts with the setting on | Can a script undo it? |
|---|---|---|
| Neo4j | read access mode, as every other page | no |
| ClickHouse | `readonly=2` on each request (1 would refuse the run's own settings) | no |
| DuckDB file | file opened `read_only`, external access off as today | no |
| DuckDB `:memory:` | unchanged: nothing is kept, no file is reachable | — |
| DuckDB folder | the run is refused: `COPY … TO` would write files and an in-memory database cannot be read-only | no |
| SQLite | file opened `mode=ro`, `ATTACH` refused, as every other page | no |
| Postgres | `SET default_transaction_read_only = on` for the run's session | yes, `SET … = off` |
| MySQL | `SET SESSION TRANSACTION READ ONLY` for the run's session | yes, `SET SESSION TRANSACTION READ WRITE` |

Server file writes that a database allows in a read-only transaction
(`docs/user_guide/scripts.md`, "File writes") stay possible.

## Tests

Per driver, a write refused with the setting on and allowed with it off, at
the integration layer; one acceptance test in Scripts.
