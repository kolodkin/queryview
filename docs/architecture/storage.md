# Storage

Where connections live and how they are kept: the SQLite data directory, migrations, the `connections` table and config encryption. Connecting from the app is in [connect.md](../user_guide/connect.md).

## Storage & migrations

- **storage, data dir, default:** state lives in one data directory, `DATA_DIR`,
  `~/.queryview` when unset, which is created if missing.
- **storage, data dir, files:** it holds the SQLite file `db.sqlite`, the key file
  `encryption.key` and the git clones under `gitsync`.

The backend is **single-process** — SQLite is single-writer, so one process owns
the file, and no cross-process migration lock is needed. The schema is owned by
**Alembic**: on startup the FastAPI lifespan runs `alembic upgrade head` (via
`connect._ensure_schema()`) before serving any request, so an Alembic-managed DB
is migrated forward in place rather than rebuilt. Migrations ship inside the
package (`backend/queryview/migrations/`).

- **storage, schema, head:** a fresh DB is built by the migrations up to the latest
  revision, not from the models.
- **storage, schema, data kept:** a migration that changes a column carries the rows'
  data over to the new shape.
- **storage, schema, dropped:** a table or column no longer used is dropped, and a
  downgrade restores a dropped table.

To author a new revision after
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

Storing the entire config (not just a password field) keeps the storage layer
secret-agnostic. The key is resolved once and memoized on first use.

- **storage, encryption, config:** the whole `config` blob is encrypted at rest with
  AES-256-GCM, as `base64(iv ‖ ciphertext)`, never plaintext, and reads back as saved.
- **storage, encryption, key, env:** `DB_ENCRYPTION_KEY`, base64 of 32 bytes, is the key
  when set (use this in CI/shared envs).
- **storage, encryption, key, file:** otherwise a key is generated and written to
  `encryption.key` in the data dir, mode `600`, and reused.
- **storage, encryption, key, changed:** a connection saved under another key can't be
  read: a session on it reads as disconnected, and connecting again stores it under the
  current key.

A [workspace](../user_guide/workspace.md)'s git remote URL, which may embed a
token, is encrypted with the same key.

- **storage, encryption, key, changed, remote:** a workspace whose remote was saved under
  another key works as one without a remote, and entering the remote again connects it.

Its saves commit nothing until then.

## Workspace values

- **dashboard, workspace value, stored:** a
  [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters)'s
  value is one row of `workspace_values`: `workspace_id`, `name` (without the
  `workspace.` prefix) and `value`, one row per workspace and name.
- **dashboard, workspace value, stored, at once:** two first writes of one value at once
  both succeed.
- **dashboard, workspace value, stored, deleted:** the rows follow a renamed workspace,
  are deleted with it, and do not keep it from being deleted.

- **hooks, store, row:** a hook is one row of `hooks`: `workspace_id`, `name`, `script`,
  `every` (seconds), `env` (a JSON list of variable names) and `updated_at`, unique per
  workspace and name.
- **hooks, store, all:** the schedule reads the hooks of every workspace, each with its
  workspace's name.
- **hooks, store, workspace:** the rows follow a renamed workspace and, like dashboards,
  keep it from being deleted.
- **scripts, save, row:** a saved script is one row of `scripts`: `workspace_id`,
  `name`, `sql` and `updated_at`, unique per workspace and name.
- **scripts, save, row, renamed:** the rows follow a renamed workspace.
- **scripts, save, row, kept:** a script, like a dashboard or a hook, keeps
  its workspace from being deleted.

## Strict YAML

Every YAML file QueryView reads holds only the keys it uses. Any other key
refuses the file by name, `unknown key 'theme'`:

- **storage, files, strict, import:** in an import document, each entry of a workspace
  document, and a dashboard's params.
- **storage, files, strict, folder:** in a git-sync folder's `queries.yaml` and
  `meta.yaml`, also in a folder an agent passes as `dir`; a sync skips the folder.
- **storage, files, strict, server config:** in the viewer server's config: its top
  level, `git`, and each connection; the server does not start.

A dashboard's `meta.yaml` holds `params` only, a hook's `every` and `env`.

**Why strict:** a typo that is silently dropped shows up later as a missing
selector or a default nobody chose. A refusal names the key where it was
written, which an agent can fix in one step.

## Renamed keys

Query text is `query`, a `;`-separated script is `script`, and each statement
of a script run is `statement`. The `scripts.sql` column maps to `script` in
the API.

A dashboard's old keys are a query entry's `sql` (now `query`) and a param's
`options_sql` (now `options_query`).

- **storage, upgrade, old keys, read:** a stored row and what a browser saves or runs
  still load with the old keys, which read as the new ones.
- **storage, upgrade, old keys, repo:** a workspace's git-sync repo, the viewer server's
  too, reads them the same way, at any commit.
- **storage, upgrade, old keys, refused:** a YAML import and an agent's tool arguments,
  a folder passed as `dir` included, take the new names only (`sql is now query`).

`python -m queryview.migrations.upgrade_query_keys`, run once with QueryView
stopped, rewrites each dashboard that has an old key and prints each one's outcome
per workspace: `rewritten`, `skipped` or the git error.

- **storage, upgrade, script, row:** without a remote it rewrites the row.
- **storage, upgrade, script, repo:** with one, after a merge-in, it rewrites the row
  and the repo files, all in one commit `dashboards: rename sql keys to query` and one
  push.
- **storage, upgrade, script, skipped:** a dashboard edited locally, or behind the
  remote, is `skipped`: it gets the new keys on its next Save.
- **storage, upgrade, script, untouched:** a dashboard without old keys stays as
  written.

**Why a one-off script:** the rewrite commits to the user's remote, and an
older QueryView reading that repo refuses the new keys, so the operator
chooses when it runs. The latest-commit check keeps it from overwriting
another instance's newer work.
