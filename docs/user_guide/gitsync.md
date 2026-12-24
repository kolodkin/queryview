# Git sync — backup & restore

Back your dashboards, [hooks](./hooks.md) and [scripts](./scripts.md) up to a git
repository (e.g. GitHub) and restore any past revision of a dashboard, from the
dashboard page (`/dashboard`) and the workspace manage panel. Each
[workspace](./workspace.md) has its own remote; to copy dashboards as a file
instead, see [export_import.md](./export_import.md). Connections are never written
to the repo (their config holds credentials). How the clone and the merge work is in
[architecture/gitsync.md](../architecture/gitsync.md).

## Configuration

Set a workspace's remote URL and branch in its
[manage panel](./workspace.md#set-a-git-remote). There is no environment-variable
fallback, and new workspaces start on branch `main`.

- **gitsync, remote, none:** without a remote git sync is off: **Restore** is disabled,
  and nothing is committed.
- **gitsync, remote, own:** a workspace commits to its own remote only.

A remote URL may embed a credential (`https://x-access-token:<token>@host/...`). Git
never asks for one: a missing credential, a key passphrase or an unknown host fails
instead, which is why a container wants a token rather than a key it cannot unlock.
Mounting for that case is in [docker.md](./docker.md#git-sync).

## Committing

Only your actions on the [dashboard](./dashboard.md#the-page-dashboard),
[Hooks](./hooks.md) and [Scripts](./scripts.md#save-a-script) pages commit;
agent pushes, Import and Restore never do. In a workspace with a
remote, each is one commit and push:

| Action | Commit |
| --- | --- |
| **Save** | `store dashboard <name>`: the dashboard as saved |
| **Rename** | `rename dashboard <old> → <new>`: `git mv` of its folder |
| **Delete** | `delete dashboard <name>`: `git rm` of its folder |

A hook's or a script's commits read `store hook <name>`, `store script <name>` and so
on.

- **gitsync, commit, dashboard:** each **Save** of a changed dashboard is one commit on
  the workspace's remote.
- **gitsync, commit, rename:** **Rename** moves its folder in one commit.
- **gitsync, commit, delete:** **Delete** removes its folder in one commit.
- **gitsync, commit, failed:** when the remote can't be reached or refuses the push,
  the error shows and nothing changes locally either.
- **gitsync, commit, raced:** a push another instance beat is tried again on top of
  theirs.
- **gitsync, hooks, commit:** **Save** and **Delete** on the Hooks page commit the hook
  the same way.
- **gitsync, scripts, commit:** **Save** and **Delete** on the Scripts page commit the
  script the same way.

A script the repo lacks reaches it on its next **Save**.

## Back up and restore from the app

**Restore**, next to the dashboard page's **Save**, opens the dashboard's
revision list (10 at a time, scroll for more). Hooks and scripts have none.

- **gitsync, restore, list:** the list holds the dashboard's commits, newest first.
- **gitsync, restore, pick:** picking a revision asks, then overwrites the local copy
  with it.
- **gitsync, restore, current:** an arrow marks the revision the local copy holds; none
  is marked while it is `not in git`.
- **gitsync, status, not in git:** with a remote, the dashboard picker marks a dashboard
  no commit holds as `<name> · not in git`, until a **Save** or a **Restore**.

## Merge-in

A sync fetches the repo and merges its head into the workspace. It runs:

- when a remote is saved (re-entering the same URL counts);
- on **Save**, **Rename**, **Delete**, **Restore**, and opening a revision list;
- on **Sync from repo** in the workspace panel (header dropdown → *Manage
  workspaces…*), to pick up what was committed elsewhere.

Opening or refreshing the app never syncs. The merge only adds, never overwrites:

- **gitsync, sync, imported:** what the repo has and the workspace lacks is imported.
- **gitsync, sync, removed here:** what was removed here stays removed while the repo's
  copy is unchanged.
- **gitsync, sync, local edit:** a dashboard you edited locally is an uncommitted
  change, not a conflict, while the repo's copy is unchanged.
- **gitsync, conflict, kept:** a dashboard changed both here and in the repo keeps the
  local copy, and is listed under a **⚠** next to the workspace switcher.
- **gitsync, conflict, settled:** **Save** (push yours) or **Restore** (take the repo's)
  takes it off that list.
- **gitsync, hooks, sync:** a hook the workspace lacks is imported; one you have is
  never overwritten or listed as a conflict.
- **gitsync, scripts, sync:** a script the workspace lacks is imported; one you have is
  never overwritten or listed as a conflict.

## Repository layout

```
dashboards/{name}/dashboard.html   # the HTML, verbatim
dashboards/{name}/queries.yaml     # {query_name: SQL or {connection, query, database?}}
dashboards/{name}/meta.yaml        # params, only when declared
hooks/{name}/hook.py               # the script, verbatim
hooks/{name}/meta.yaml             # every, env
scripts/{name}/script.sql          # the text, verbatim
```

`queries.yaml` holds each entry as written, a SQL string or a
[federated](./dashboard_authoring.md#federated-dashboards) map, so an untouched repo
produces no diff. A folder mixing the two is refused.

- **gitsync, layout, folder name:** the folder is the name, percent-encoded where
  needed, and names what it holds.
- **gitsync, layout, broken folder:** a folder that misses a required file, or holds a
  key QueryView [does not use](../architecture/storage.md#strict-yaml), is skipped by a
  sync, and a **Restore** of it says what is missing.
- **gitsync, layout, too long:** a new name over 255 bytes once encoded is refused.
- **gitsync, layout, case twin:** a new name differing only by letter case from another
  dashboard's, or from a folder the repo holds, is refused: the two would share a
  folder on a case-insensitive disk.

Both refusals hold with or without a remote.

Every QueryView on one repo, [viewer servers](./viewer_server.md)
included, must read this layout: one that expects the name in `meta.yaml`
skips dashboard folders. An older QueryView, or a viewer server, ignores
`scripts/`.

Dashboards saved before query text was renamed from `sql` to `query` still
load; to rewrite them in the repo too, run
`python -m queryview.migrations.upgrade_query_keys` once
([storage.md](../architecture/storage.md#renamed-keys)).
