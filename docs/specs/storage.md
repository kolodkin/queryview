# Storage

Where connections and workspace items live and how they are kept: the SQLite data directory, migrations, the `connections` table, config encryption and the workspace folder. Connecting from the app is in [connect.md](../user_guide/connect.md).

## Storage & migrations

- QueryView's state lives in one data directory, `DATA_DIR`, `~/.queryview` when unset,
  which is created if missing. <!-- req: storage, data dir, default -->
- The data directory holds the SQLite file `db.sqlite`, the key file `encryption.key`
  and the workspaces' own folders under `gitsync`. <!-- req: storage, data dir, files -->

The backend is **single-process** — SQLite is single-writer, so one process owns
the file, and no cross-process migration lock is needed. The schema is owned by
**Alembic**: on startup the FastAPI lifespan runs `alembic upgrade head` (via
`connect._ensure_schema()`) before serving any request, so an Alembic-managed DB
is migrated forward in place rather than rebuilt. Migrations ship inside the
package (`backend/queryview/migrations/`).

- A fresh DB is built by the migrations up to the latest revision, not from the models.
  <!-- req: storage, schema, head -->
- A migration that changes a column carries the rows' data over to the new shape.
  <!-- req: storage, schema, data kept -->
- A table or column no longer used is dropped, and a downgrade restores a dropped table.
  <!-- req: storage, schema, dropped -->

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

The `workspaces` table holds each workspace's `local_path` and `subfolder`,
both nullable text, stored plain. <!-- req: storage, workspaces, folder columns -->

## Config encryption

Storing the entire config (not just a password field) keeps the storage layer
secret-agnostic. The key is resolved once and memoized on first use.

- A connection's whole `config` blob is encrypted at rest with AES-256-GCM, as
  `base64(iv ‖ ciphertext)`, never plaintext, and reads back as saved.
  <!-- req: storage, encryption, config -->
- `DB_ENCRYPTION_KEY`, base64 of 32 bytes, is the encryption key when set (use this in
  CI/shared envs). <!-- req: storage, encryption, key, env -->
- Without `DB_ENCRYPTION_KEY`, a key is generated and written to `encryption.key` in the
  data dir, mode `600`, and reused. <!-- req: storage, encryption, key, file -->
- A connection saved under another key can't be read: a session on it reads as
  disconnected, and connecting again stores it under the current key.
  <!-- req: storage, encryption, key, changed -->

A [workspace](../user_guide/workspace.md)'s git remote URL, which may embed a
token, is encrypted with the same key.

- A workspace whose remote was saved under another key works as one without a remote,
  and entering the remote again connects it.
  <!-- req: storage, encryption, key, changed, remote -->

Its folder stays a repo, so its saves still commit; only Sync waits until then.

## Workspace values

- A [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters)'s
  value is one row of `workspace_values`: `workspace_id`, `name` (without the
  `workspace.` prefix) and `value`, one row per workspace and name.
  <!-- req: dashboard, workspace value, stored -->
- Two first writes of one value at once both succeed.
  <!-- req: dashboard, workspace value, stored, at once -->
- Workspace values follow a renamed workspace, are deleted with it, and do not keep it
  from being deleted. <!-- req: dashboard, workspace value, stored, deleted -->

## Workspace folder

A workspace's dashboards, hooks and saved scripts are files in its
[folder](./workspace.md), and the database holds none of them.

| Kind | Folder | Files |
|---|---|---|
| Dashboard | `dashboards/{name}/`, the name percent-encoded where a folder cannot hold it | `dashboard.html`, `queries.yaml`, and `meta.yaml` when it declares params |
| Hook | `hooks/{name}/` | `hook.py`, `meta.yaml` (`every`, `env`) |
| Saved script | `scripts/{name}/` | `script.sql` |

- An item is its folder's files: a save writes them, and nothing else holds a copy.
  <!-- req: storage, folder, files -->
- An item is read from its files each time, so an edit made on disk is what a list or
  an open returns next. <!-- req: storage, folder, disk -->
- An item whose files cannot be read as one is listed with why in `error`, and opening
  it is a `422` with that text. <!-- req: storage, folder, broken -->
- A name that differs from another item's of its kind only by letter case is refused.
  <!-- req: storage, folder, case -->
- A name that is not one folder name (empty, `..` or a path) names no item: a read
  finds nothing, and a rename or delete is a `404`. <!-- req: storage, folder, name -->
- A dashboard folder whose name is not the one QueryView writes for it is listed with
  the folder name it needs in `error`. <!-- req: storage, folder, dashboard name -->
- A save, rename or delete the disk refuses is a `409` with the system's reason.
  <!-- req: storage, folder, disk refused -->
- A save writes the item's own files and leaves any other file in its folder; a delete
  removes them, and the folder only when nothing else is in it.
  <!-- req: storage, folder, own files -->
- A folder that holds none of an item's file names is not an item: it is not listed,
  not counted, and a rename or delete of it is a `404`. <!-- req: storage, folder, not an item -->
- A save of text holding git's conflict marker lines is a `409` that writes nothing: it
  would read back as in conflict. <!-- req: storage, folder, marker text -->
- An item's `updated_at` is when the newest of its files last changed.
- A hook is the folder `hooks/{name}/`: `hook.py` is its script, and `meta.yaml` holds
  `every` (seconds) and `env` (a list of variable names). <!-- req: hooks, store, row -->
- The schedule reads the hooks of every workspace, each with its workspace's name.
  <!-- req: hooks, store, all -->
- Hooks follow a renamed workspace and, like dashboards, keep it from being deleted.
  <!-- req: hooks, store, workspace -->
- A saved script is the folder `scripts/{name}/` holding `script.sql`.
  <!-- req: scripts, save, row -->
- Scripts follow a renamed workspace. <!-- req: scripts, save, row, renamed -->
- A script, like a dashboard or a hook, keeps its workspace from being deleted.
  <!-- req: scripts, save, row, kept -->

## Strict YAML

Every YAML file QueryView reads holds only the keys it uses. Any other key
refuses the file by name, `unknown key 'theme'`:

- An unknown key is refused in an import document, each entry of a workspace document,
  and a dashboard's params. <!-- req: storage, files, strict, import -->
- An unknown key is refused in an item's `queries.yaml` and `meta.yaml`, also in a
  folder an agent passes as `dir`: the item is [listed with the error](#workspace-folder).
  <!-- req: storage, files, strict, folder -->

A dashboard's `meta.yaml` holds `params` only, a hook's `every` and `env`.

**Why strict:** a typo that is silently dropped shows up later as a missing
selector or a default nobody chose. A refusal names the key where it was
written, which an agent can fix in one step.

## Renamed keys

Query text is `query`, a `;`-separated script is `script`, and each statement
of a script run is `statement`.

A dashboard's old keys are a query entry's `sql` (now `query`) and a param's
`options_sql` (now `options_query`).

- A dashboard's files and what a browser saves or runs still load with the old keys,
  which read as the new ones. <!-- req: storage, upgrade, old keys, read -->
- A restore reads them the same way from the repo, at any commit. <!-- req: storage, upgrade, old keys, repo -->
- A YAML import and an agent's tool arguments, a folder passed as `dir` included, take
  the new names only (`sql is now query`).
  <!-- req: storage, upgrade, old keys, refused -->

`python -m queryview.migrations.upgrade_query_keys`, run once with QueryView
stopped, rewrites each dashboard that has an old key and prints each one's outcome
per workspace: `rewritten` or why its files cannot be read.

- The upgrade rewrites the dashboard's files under the new keys and makes no commit:
  the next Save commits them. <!-- req: storage, upgrade, script, files -->
- A dashboard without old keys is left as it is.
  <!-- req: storage, upgrade, script, untouched -->

**Why a one-off script:** an older QueryView reading the same repo refuses the new
keys, so the operator chooses when it runs.
