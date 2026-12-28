# Viewer server (display-only deployment)

`queryview-server` is a second way to run QueryView: a shared, display-only
server whose one page (`/`) shows the dashboards of a git repo on database
connections from a config file. It renders them as the app's
[dashboard page](dashboard.md) does. Viewers pick a connection and a
dashboard; they cannot edit, connect or run SQL of their own.
[viewer_server_docker.md](./viewer_server_docker.md) runs it,
[specs/viewer_server.md](../specs/viewer_server.md) lists its
endpoints. For how dashboards reach the repo see [gitsync.md](gitsync.md).

```
+-- queryview-server ------------------------------------+
| [connection v] [dashboard v]              [Snapshot]   |
| +- sandboxed frame (the dashboard HTML) -------------+ |
| | <qv-param>   chart   <qv-select-view query=sales>  | |
| +----------------------------------------------------+ |
+--------------------------------------------------------+
```

Dashboards render as in the app:

- Picking a [parameter](dashboard_authoring.md#dashboard-parameters) re-runs the
  dashboard's queries. <!-- req: viewer, render, params -->
- A [widget](dashboard_authoring.md#widgets) loads its rows a page at a time from the
  server, which [sorts them and exports
  CSV](../specs/viewer_server.md#running) too.
  <!-- req: viewer, render, widgets -->
- [**Snapshot**](dashboard.md#snapshot) downloads the dashboard as a static file.
  <!-- req: viewer, render, snapshot -->
- A dashboard that is not in the repo, or that leaves it while open, says **Dashboard
  “…” not found.** <!-- req: viewer, render, not found -->
- Leaving a dashboard while it loads clears its loading line.
  <!-- req: viewer, render, loading -->

A [workspace parameter](dashboard_authoring.md#workspace-parameters) is the exception: the
server keeps no workspace values, so its box opens on `default` and an edit lasts the
visit (a read-only one takes none).

What the page shows is in its link:

- `?connection=<name>&name=<dashboard>` opens a dashboard on a connection.
  <!-- req: viewer, link, open -->
- Without those parameters, the page reopens the browser's last pick, else the first
  connection. <!-- req: viewer, link, last pick -->

Which database a dashboard runs on:

- A [federated dashboard](./dashboard_authoring.md#federated-dashboards) names its
  connections from the config file's `connections`, so the connection picker is hidden
  and the page lists them (without **Unlock**; there are no locks).
  <!-- req: viewer, federated -->
- **An unfederated dashboard runs on the picked connection.** It names none, as
  in the app, so one written for another database fails with that database's
  error.

## The config file

```yaml
git:
  remote: https://x-access-token:<token>@github.com/example/dashboards.git
  branch: main          # default
  subfolder: queryview  # where in the repo dashboards/ is; the top when unset
  sync_interval: 60     # seconds between fetches, default
connections:
  - name: sales
    type: postgres
    host: db.example.internal
    port: 5432
    username: viewer
    password: <password>
    database: sales_reporting
  - name: local
    type: sqlite
    path: /data/reporting.sqlite
```

- `git.remote` takes the [workspace remote](gitsync.md) URL form, token
  included.
- `git.subfolder` is the workspace's
  [Subfolder](./workspace.md#keep-a-workspace-in-a-folder-of-yours), for a repo that
  keeps its dashboards beside other files.
- A connection is a `name` and `type` plus that driver's
  [connection fields](connect.md#drivers). `database` is the one database it runs
  on, required for ClickHouse, Postgres, MySQL and Neo4j: there is no picker.
- A key the file does not list here is
  [refused](../specs/storage.md#strict-yaml) at startup, and so is a DuckDB
  connection on a [folder](../specs/viewer_server.md#the-config-file): its SQL
  could read any file on the server, this config included.

## Sync

The server shows the repo's latest commit and never merges, commits or pushes. It shows
dashboards only: the repo's [hooks](./hooks.md) never run here.

- What a QueryView app saves to the repo appears within `sync_interval`, with nothing to
  click. <!-- req: viewer, sync -->
- A failed fetch or a broken dashboard
  [does not stop the others](../specs/viewer_server.md#sync).
- A folder is one dashboard, [named by the folder](gitsync.md#repository-layout):
  a copied folder shows as its own dashboard, and one with a non-standard
  name is skipped and logged.
- A page already open keeps what it loaded; a reload or a new pick shows the
  change.

## Security

- **No login.** Anyone who can reach the server sees every dashboard's data on
  every configured connection. Put a reverse proxy or your platform's
  single sign-on in front, and keep the port private otherwise.
- **Display only by construction.** The server is a separate app:
  - The viewer page has nothing to edit, connect or run SQL with.
    <!-- req: viewer, display only, page -->
  - The routes that save, connect or run SQL, and the [MCP](mcp.md) endpoint, don't
    exist on the viewer server. <!-- req: viewer, display only, api -->
  - The browser sends dashboard, query and connection names plus parameter values; the
    SQL never leaves the server. <!-- req: viewer, display only, no sql -->
- **Values are checked.** A parameter value the dashboard's options don't
  offer falls back to the default and never reaches the SQL. A `text`
  parameter is free input by design: what a viewer types reaches the SQL only
  as a quoted string, at most 10,000 characters.
- **The repo decides the SQL.** Whoever can push to it chooses what runs, so
  give each connection a read-only database login without file privileges
  (see [scripts.md](./scripts.md#file-writes)).
