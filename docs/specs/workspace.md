# Workspaces

A workspace's dashboards, hooks and scripts are files in its folder; one with a
remote syncs to it. See [workspace.md](../user_guide/workspace.md).
Scoped endpoints (dashboards, export/import, `/api/git/*`) accept an optional
`workspace` name, defaulting to the fallback workspace.

- `/api/workspaces` lists, creates, renames, reconfigures and deletes workspaces.
  <!-- req: workspace, manage, routes -->
- An unknown workspace is a `404`. <!-- req: workspace, manage, unknown -->
- A taken workspace name is a `409`; an empty one, or one with a `/`, a `400`.
  <!-- req: workspace, manage, taken, conflict -->
- A workspace's remote is encrypted at rest and listed without its credential.
  <!-- req: workspace, manage, token, stripped -->
- An absent `remote` leaves the workspace's remote unchanged, and a null one clears it.
  <!-- req: workspace, manage, remote kept -->
- A workspace's settings are saved even when the remote can't be reached, with the
  reason in `sync_error`. <!-- req: workspace, manage, unreachable -->
- A workspace's rename carries the sessions on it along.
  <!-- req: workspace, manage, rename, sessions -->
- The fallback workspace is found by age, so renaming `default` keeps it.
  <!-- req: workspace, default, fallback, renamed -->
- Deleting a workspace moves its sessions to the fallback workspace, which the reply
  names. <!-- req: workspace, delete, empty, sessions -->
- A workspace whose folder still holds an item is a `409`. <!-- req: workspace, delete, not empty, refused -->
- Deleting the only workspace is a `409`. <!-- req: workspace, delete, last, refused -->
- A workspace's files are in `{data dir}/gitsync/{workspace id}/`, or in its
  `local_path` when one is set; with a `subfolder`, in that folder below it.
  <!-- req: workspace, folder, where -->
- `POST` and `PATCH` take `local_path` and `subfolder`, the list returns them, and
  a null one clears it. <!-- req: workspace, folder, routes -->
- A `remote` together with a `local_path` is a `400`.
  <!-- req: workspace, folder, remote or path -->
- A `local_path` that is no existing directory, or that is inside a git work tree
  below its top, is a `400`; one git refuses, or any path on a server without git, is a
  `400` with the reason.
  <!-- req: workspace, folder, path, checked -->
- A `local_path` another workspace uses is a `409`, with or without a trailing `/`.
  <!-- req: workspace, folder, path, once -->
- A `subfolder` is a relative path with no `.`, `..` or `.git` segment, else a `400`.
  <!-- req: workspace, folder, subfolder, shape -->
- A `subfolder` that holds anything but `dashboards/`, `hooks/` and `scripts/` is a
  `400`. <!-- req: workspace, folder, subfolder, contents -->
- A `local_path` or `subfolder` change is a `409` while the workspace's folder holds
  items: they would stay behind, unseen. <!-- req: workspace, folder, moved, items -->
- A `local_path` that no longer exists is never created again: a save is a `409` that
  says so, and the [status](./gitsync.md#status) carries it as `error`.
  <!-- req: workspace, folder, gone -->
- `PUT /api/workspaces/{name}/values/{param}` stores the value runs then read, a
  read-only one's included. <!-- req: dashboard, workspace value, push, api -->
- A `param` not of letters, digits and `_`, or a `value` that is no string, cannot be
  stored as text or is over 10,000 characters, is a `400`.
  <!-- req: dashboard, workspace value, push, refused -->

| Method | Path                      | Body                          | Description |
| ------ | ------------------------- | ----------------------------- | ----------- |
| GET    | `/api/workspaces`         | —                             | List workspaces: `{workspaces:[{name, branch, configured, remote, local_path, subfolder}]}`; `configured` says a remote is set, and `remote` has any embedded credential stripped. |
| POST   | `/api/workspaces`         | `{name, remote?, branch?, local_path?, subfolder?}` | Create a workspace. `{ok}`, plus the [sync](./gitsync.md#sync) result (`sync` or `sync_error`) when a remote is given; empty/`/`-containing name → `400`, duplicate → `409`. |
| PATCH  | `/api/workspaces/{name}`  | `{name?, remote?, branch?, local_path?, subfolder?, join?}` | Rename/reconfigure. A null `remote` clears it; an absent key leaves it unchanged. Entering a remote syncs with it: `{ok, sync: {merged, pushed, conflicts}}`, or `{ok, sync_error}` if the repo is unreachable (the settings are saved either way). An unrelated remote is a `409` `{ok: false, join: true}` until sent with `join: true` ([gitsync.md](./gitsync.md#sync)). |
| PUT    | `/api/workspaces/{name}/values/{param}` | `{value}` | Set a [workspace parameter](../user_guide/dashboard_authoring.md#workspace-parameters), `param` without its `workspace.` prefix. `{ok}`; a `param` not of letters, digits and `_`, or a `value` that is not a string or is over 10 000 characters → `400`; unknown workspace → `404`. |
| DELETE | `/api/workspaces/{name}`  | —                             | Delete an empty workspace; its sessions move to the fallback workspace. `{ok, workspace}` (where they moved); unknown → `404`, still owns entities or is the last one → `409`. |
