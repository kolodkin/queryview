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

- Without a remote git sync is off: **Restore** is disabled, and nothing is committed.
  <!-- req: gitsync, remote, none -->
- A workspace commits to its own remote only. <!-- req: gitsync, remote, own -->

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

- Each **Save** of a changed dashboard is one commit on the workspace's remote.
  <!-- req: gitsync, commit, dashboard -->
- **Rename** moves the dashboard's folder in one commit.
  <!-- req: gitsync, commit, rename -->
- **Delete** removes the dashboard's folder in one commit.
  <!-- req: gitsync, commit, delete -->
- When the remote can't be reached or refuses the push, the error shows and nothing
  changes locally either. <!-- req: gitsync, commit, failed -->
- A push another instance beat is tried again on top of theirs.
  <!-- req: gitsync, commit, raced -->
- **Save** and **Delete** on the Hooks page commit the hook the same way.
  <!-- req: gitsync, hooks, commit -->
- **Save** and **Delete** on the Scripts page commit the script the same way.
  <!-- req: gitsync, scripts, commit -->

A script the repo lacks reaches it on its next **Save**.

## Back up and restore from the app

**Restore**, next to the dashboard page's **Save**, opens the dashboard's
revision list (10 at a time, scroll for more). Hooks and scripts have none.

- The revision list holds the dashboard's commits, newest first.
  <!-- req: gitsync, restore, list -->
- Picking a revision asks, then overwrites the local copy with it.
  <!-- req: gitsync, restore, pick -->
- An arrow marks the revision the local copy holds; none is marked while it is `not in
  git`. <!-- req: gitsync, restore, current -->
- With a remote, the dashboard picker marks a dashboard no commit holds as `<name> · not
  in git`, until a **Save** or a **Restore**. <!-- req: gitsync, status, not in git -->

## Merge-in

A sync fetches the repo and merges its head into the workspace. It runs:

- when a remote is saved (re-entering the same URL counts);
- on **Save**, **Rename**, **Delete**, **Restore**, and opening a revision list;
- on **Sync from repo** in the workspace panel (header dropdown → *Manage
  workspaces…*), to pick up what was committed elsewhere.

Opening or refreshing the app never syncs. The merge only adds, never overwrites:

- A sync imports what the repo has and the workspace lacks.
  <!-- req: gitsync, sync, imported -->
- A sync keeps what was removed here removed while the repo's copy is unchanged.
  <!-- req: gitsync, sync, removed here -->
- A dashboard you edited locally is an uncommitted change, not a conflict, while the
  repo's copy is unchanged. <!-- req: gitsync, sync, local edit -->
- A dashboard changed both here and in the repo keeps the local copy, and is listed
  under a **⚠** next to the workspace switcher. <!-- req: gitsync, conflict, kept -->
- **Save** (push yours) or **Restore** (take the repo's) takes a dashboard off the
  conflict list. <!-- req: gitsync, conflict, settled -->
- A sync imports a hook the workspace lacks; one you have is never overwritten or listed
  as a conflict. <!-- req: gitsync, hooks, sync -->
- A sync imports a script the workspace lacks; one you have is never overwritten or
  listed as a conflict. <!-- req: gitsync, scripts, sync -->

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

- A folder is the dashboard's, hook's or script's name, percent-encoded where needed,
  and names what it holds. <!-- req: gitsync, layout, folder name -->
- A folder that misses a required file, or holds a key QueryView [does not
  use](../architecture/storage.md#strict-yaml), is skipped by a sync, and a **Restore**
  of it says what is missing. <!-- req: gitsync, layout, broken folder -->
- A new name over 255 bytes once encoded is refused.
  <!-- req: gitsync, layout, too long -->
- A new name differing only by letter case from another dashboard's, or from a folder
  the repo holds, is refused: the two would share a folder on a case-insensitive disk.
  <!-- req: gitsync, layout, case twin -->

Both refusals hold with or without a remote.

Every QueryView on one repo, [viewer servers](./viewer_server.md)
included, must read this layout: one that expects the name in `meta.yaml`
skips dashboard folders. An older QueryView, or a viewer server, ignores
`scripts/`.

Dashboards saved before query text was renamed from `sql` to `query` still
load; to rewrite them in the repo too, run
`python -m queryview.migrations.upgrade_query_keys` once
([storage.md](../architecture/storage.md#renamed-keys)).
