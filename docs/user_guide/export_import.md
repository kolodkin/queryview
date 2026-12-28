# YAML export & import

Export a dashboard, a [hook](./hooks.md), a [saved script](./scripts.md), or a whole workspace, as a plain
YAML file and import it back, from the dashboard page (`/dashboard`), the
Hooks (`/hooks`) or Scripts (`/scripts`) page, or the workspace manage panel.
Unlike [git sync](./gitsync.md) this needs no git remote: it is a file you
share or use to copy dashboards between workspaces and instances. Connections
are never exported, since their config holds credentials.

## Export and import

- **Export**, next to the dashboard page's **Restore**, downloads the saved dashboard as
  a YAML file. <!-- req: export, dashboard -->
- **Import** saves the file's dashboard as it was exported, over any copy of the same
  name. <!-- req: export, dashboard, import -->
- The workspace manage panel (header dropdown → *Manage workspaces…*) has the same
  **Export** and **Import** for the whole active workspace.
  <!-- req: export, workspace -->
- The Hooks page has the same **Export** and **Import** for the hook shown.
  <!-- req: export, hook -->
- The Scripts page has the same **Export** and **Import** for the [saved
  script](./scripts.md) shown. <!-- req: export, script -->

## Upgrading to 0.2.0

From 0.2.0 a workspace's dashboards, hooks and scripts are
[files in its folder](./workspace.md#keep-a-workspace-in-a-folder-of-yours), and the
upgrade drops the database rows that held them. To carry them over:

1. On the old version, export each workspace from its manage panel.
2. Upgrade and start QueryView.
3. Import each file into its workspace.
4. In a workspace with a git remote, open and **Save** each imported item to commit
   it, then **Sync**.

## The file format

- Every exported file says what it holds in a top-level `kind`, and import goes by the
  file's content, never its name. <!-- req: export, format, kind -->

```yaml
# kind: dashboard — one dashboard
kind: dashboard
name: sales
html: |
  <html>...</html>
queries:
  panel1: SELECT ...
params: # optional selectors, see dashboard_authoring.md#dashboard-parameters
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
script: DELETE FROM staging_orders
```

```yaml
# kind: workspace — everything a workspace owns
kind: workspace
dashboards: # list of dashboard entries (as above, minus kind)
  - { name: ..., html: ..., queries: {} }
hooks: # list of hook entries, only when the workspace has any
  - { name: ..., script: ..., every: 600, env: [] }
scripts: # list of script entries, only when the workspace has any
  - { name: ..., script: ... }
```

Import overwrites dashboards, hooks and scripts of the same name in the workspace you
import into. A workspace document names no workspace, so it imports into whichever
one you choose.

- The whole file is checked before anything is written, so a malformed file changes
  nothing. <!-- req: export, format, all or nothing -->
- A file carrying saved queries is refused with `saved queries are no longer supported`.
  <!-- req: export, format, saved queries -->
- A new name its [git-sync folder](./gitsync.md#repository-layout) can't hold is
  refused. <!-- req: export, format, new name -->

A query entry is written as stored: a SQL string, or a
[federated](./dashboard_authoring.md#federated-dashboards) map
`{connection, query, database?}`. A dashboard mixing the two is refused with
`every query and options_query names a connection, or none does`.
