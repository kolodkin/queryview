# Storage

Where connections live and how they are kept: the SQLite data directory, migrations, the `connections` table and config encryption. Connecting from the app is in [connect.md](../user_guide/connect.md).

## Storage & migrations

<!-- req: data-dir -->
State lives in one data directory (`DATA_DIR`, defaulting to `~/.queryview`),
whose SQLite file is `db.sqlite`.

<!-- req: alembic-schema -->
The backend is **single-process** — SQLite is single-writer, so one process owns
the file, and no cross-process migration lock is needed. The schema is owned by
**Alembic**: on startup the FastAPI lifespan runs `alembic upgrade head` (via
`connect._ensure_schema()`) before serving any request, so an Alembic-managed DB
is migrated forward in place rather than rebuilt. Migrations ship inside the
package (`backend/queryview/migrations/`). To author a new revision after
changing a model, from `backend/`:

```
DATA_DIR=/tmp/qv-dev uv run alembic revision --autogenerate -m "describe change"
```

Review the generated script (column changes use batch mode for SQLite) and
commit it; the app applies it on next start.

> A DB predating Alembic (created by the old `create_all`, so it has no
> `alembic_version` table) is not upgraded automatically — delete it and let the
> app recreate it on next start.

## Persistence (SQLite)

Connection details are stored via SQLModel in the SQLite database (see
[Storage & migrations](#storage--migrations)). Schema (the `connections` table):

```sql
CREATE TABLE connections (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL UNIQUE,
  type           TEXT NOT NULL,   -- selects the driver (clickhouse | postgres | mysql | neo4j | duckdb | sqlite)
  config         TEXT NOT NULL,   -- base64(AES-GCM(json.dumps(driver config)))
  database       TEXT,            -- last selected database (nullable)
  last_active_at INTEGER NOT NULL -- unix ms; when it was last opened
);
```

- **Connect** upserts the row by `name` and bumps `last_active_at`.
- **Selecting a database** updates `database` for that row.
- `last_active_at` orders the saved cards, most recent first.

Driver-specific fields (host/port/user/pass for ClickHouse, Postgres, MySQL and Neo4j, a file
path for DuckDB) are not columns — each driver serializes its own config to a
dict that is JSON-encoded and stored encrypted in `config`. Adding a future
driver needs no schema change.

## Config encryption

<!-- req: config-encrypted -->
The whole `config` blob is **encrypted at rest** with AES-256-GCM; the stored
value is `base64(iv ‖ ciphertext)` (AES-GCM appends its 16-byte tag to the
ciphertext), never plaintext. Storing the entire config (not just a password
field) keeps the storage layer secret-agnostic. The key is resolved once and
memoized on first use:

- `DB_ENCRYPTION_KEY` — base64 of 32 bytes, if set (use this in CI/shared envs);
- otherwise a key is generated and written to `encryption.key` in the data dir
  (gitignored, mode `600`).

If the key changes (or a row predates encryption) the value can't be decrypted;
a session on that connection reads as disconnected and the user reconnects,
which re-encrypts it with the current key.

A [workspace](../user_guide/workspace.md)'s git remote URL, which may embed a
token, is encrypted with the same key, so a changed key also loses saved remote
tokens until each remote is entered again.

## Workspace values

<!-- req: workspace-values -->
A [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters)'s
value is one row of `workspace_values`: `workspace_id`, `name` (without the
`workspace.` prefix) and `value`, one row per workspace and name. The rows
follow a renamed workspace, are deleted with it, and are not among the
entities that keep it from being deleted.

<!-- req: hooks -->
A hook is one row of `hooks`: `workspace_id`, `name`, `script`, `every`
(seconds), `env` (a JSON list of variable names) and `updated_at`, unique per
workspace and name. The rows follow a renamed workspace and, like dashboards,
keep it from being deleted.

<!-- req: scripts -->
A saved script is one row of `scripts`: `workspace_id`, `name`, `sql` and
`updated_at`, unique per workspace and name. The rows follow a renamed
workspace and, like dashboards and hooks, keep it from being deleted.

## Renamed keys

Query text is named `query`, not `sql`, since on Neo4j it is Cypher; a
`;`-separated script is `script` and each statement of its run `statement`.
The `scripts.sql` column keeps its name: the API maps it to `script`.

<!-- req: legacy-sql-keys -->
A dashboard written before the rename still loads: a query entry's `sql` key
reads as `query` and a param's `options_sql` as `options_query`, from a stored
row, a git-sync folder (the viewer server's too), a YAML import, and a
browser's `/api/runqueries` or Save body. A script YAML file's `sql` reads as
`script`. An agent's tool call takes the new names only.

<!-- req: upgrade-query-keys -->
`python -m queryview.migrations.upgrade_query_keys`, run once with QueryView stopped,
rewrites each dashboard that still has an old key, in its row or in its repo
files, under the new ones and prints each one's outcome per workspace:
`rewritten`, `skipped` or the git error. Without a remote it rewrites the row. With one, it rewrites only a
dashboard whose row holds the remote's latest commit of it, after a merge-in,
as one commit `dashboard <name>: rename sql keys to query` and a push. One
edited locally since, or behind the remote, is `skipped`: it gets the new
keys on its next Save.

**Why a one-off script:** the rewrite commits to the user's remote, and an
older QueryView reading that repo refuses the new keys, so it runs when the
operator chooses, not at every startup. Checking for the latest commit keeps
it from overwriting another instance's newer work.
