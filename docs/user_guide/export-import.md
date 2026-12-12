# YAML export & import

Export a dashboard, a [hook](./hooks.md), a [saved script](./scripts.md), or a whole workspace, as a plain
YAML file and import it back, from the dashboard page (`/dashboard`), the
Hooks (`/hooks`) or Scripts (`/scripts`) page, or the workspace manage panel.
Unlike [git sync](./gitsync.md) this needs no git remote: it is a file you
share or use to copy dashboards between workspaces and instances. Connections
are never exported, since their config holds credentials.

## Move a dashboard as YAML

<!-- req: yaml-export-import -->
You can move a dashboard between instances as YAML.

- Export downloads the dashboard as a YAML file.
- Importing that file saves the dashboard as it was exported, over any copy of
  the same name.

## Export and import

<!-- req: ui -->
Next to the dashboard page's **Restore** button: **Export** downloads the saved DB state as a YAML file;
**Import** picks a YAML file and upserts whatever its `kind` declares. The
workspace manage panel (header dropdown → *Manage workspaces…*) has the same
pair for the whole active workspace.

<!-- req: hook-yaml -->
The Hooks page has the same pair for the hook shown: **Export** downloads it
as a `kind: hook` file, and **Import** overwrites the hook of the file's name.

<!-- req: script-yaml -->
The Scripts page has the same pair for the [saved script](./scripts.md) shown:
**Export** downloads it as a `kind: script` file, and **Import** overwrites the
script of the file's name.

## The file format

Every exported file says what it holds in a top-level `kind`; import goes by
the file's content, never its name.

```yaml
# kind: dashboard — one dashboard
kind: dashboard
name: sales
html: |
  <html>...</html>
queries:
  panel1: SELECT ...
params: # optional selectors, see dashboard.md#dashboard-parameters
  - { name: region, options: [eu, us] }
```

```yaml
# kind: hook — one hook
kind: hook
name: watchlist
script: |
  async def hook():
      return "alpha,beta"
every: 600 # seconds, at least 60
env: [WATCH_REGION] # optional
```

```yaml
# kind: script — one saved script
kind: script
name: load_staging
sql: DELETE FROM staging_orders
```

```yaml
# kind: workspace — everything a workspace owns
kind: workspace
dashboards: # list of dashboard entries (as above, minus kind)
  - { name: ..., html: ..., queries: {} }
hooks: # list of hook entries, only when the workspace has any
  - { name: ..., script: ..., every: 600, env: [] }
scripts: # list of script entries, only when the workspace has any
  - { name: ..., sql: ... }
```

Import overwrites dashboards, hooks and scripts of the same name in the workspace you import into
(as a git-sync restore does) and checks the whole file before writing
anything, so a malformed file changes nothing. A `kind: query` file, or a
bundle carrying a non-empty `queries` list, is refused with
`saved queries are no longer supported`. A bundle names no workspace, so it
imports into whichever one you choose.

A query entry is written as stored: a SQL string, or a
[federated](./dashboard.md#federated-dashboards) map
`{connection, sql, database?}`. A dashboard mixing the two is refused with
`every query and options_sql names a connection, or none does`.

## Related docs

- [gitsync.md](./gitsync.md) — versioned backup/restore of the same entities via git.
- [hooks.md](./hooks.md) — hooks.
- [scripts.md](./scripts.md) — saved scripts.
- [dashboard.md](./dashboard.md) — dashboards.
- [workspace.md](./workspace.md) — workspaces: entity ownership.
- [api.md](../architecture/api.md) — the export and import endpoints.
