# Read-only connections — design

## Intent

Neo4j Community has no read-only users, so a Neo4j login can always write.
A **Read-only** flag on a connection makes Scripts refuse writes too, on
every database, as a guard against slips: a script run on the wrong
connection, an agent script that writes by mistake. It does not replace a
read-only login, and the docs say so.

## Goals

- A **Read-only** checkbox on the connection form, for every database,
  saved with the connection; unchecked by default, so existing connections
  keep writing.
- With it on, a Scripts run (and the agent's `run_script`) asks the database
  itself to refuse writes; the database's own error shows as the statement's
  error, and nothing is written.
- The agent's `add_connection` accepts it in `config`, like any other field.
- `connect.md` states what it blocks, how it can be got round, and that it
  is no substitute for read-only credentials.

## Non-goals

- No statement parsing in QueryView.
- No badge in the pill or on the card.
- Queries, the Explorer and dashboards are unchanged: they already run
  read-only.

## Anti-goals

- Presenting it as a security boundary.

## Approaches

- **A. Each database's own read-only mode** (picked): the database enforces
  it, its message reaches the user, nothing to keep in sync.
- **B. QueryView classifies statements and refuses writes:** uniform
  messages, but it misses writes in CTEs and side-effecting functions, and
  refuses some harmless reads.

## How, per database

| Database | Scripts with the flag on | Can a script undo it? |
|---|---|---|
| Neo4j | read transactions (`READ_ACCESS`) | no |
| ClickHouse | `readonly` on each request | no |
| DuckDB | file opened `read_only` | `ATTACH` may open another file writable |
| SQLite | file opened read-only | `ATTACH` may open another file writable |
| Postgres | read-only transactions for the session | yes, `SET … READ WRITE` |
| MySQL | read-only transactions for the session | yes, `SET … READ WRITE` |

## Left to the builder

- The `readonly` level on ClickHouse (1 or 2), and the exact session
  statement on Postgres and MySQL.
- Builder's call: in-memory DuckDB holds nothing to protect, so the box is
  not offered there.
- Tests: per driver, a write refused with the flag on and allowed with it
  off, at the layer `vmodel` places it; one e2e test in Scripts.
