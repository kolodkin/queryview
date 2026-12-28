# Git sync

A [workspace](./workspace.md) is a folder of files. When that folder is a git repo,
each **Save** of a dashboard, [hook](./hooks.md) or [script](./scripts.md) is a
commit, and you can restore any past revision of a dashboard, from the dashboard page
(`/dashboard`) and the workspace manage panel. To copy dashboards as one file instead,
see [export_import.md](./export_import.md). Connections are never written to the
folder (their config holds credentials). The rules behind this page are in
[specs/gitsync.md](../specs/gitsync.md).

## What each action does

The table lists every action that touches a workspace's folder. Only **Save**,
**Rename** and **Delete** commit, and only **Sync** reaches the remote.

| Action | Files in the folder | Commit | Remote |
| --- | --- | --- | --- |
| A file changed on disk, by you, an editor or an agent | changed | none: the item is `not committed` | untouched |
| **Import**, **Restore**, an agent's push | written | none: the item is `not committed` | untouched |
| `upgrade_query_keys`, the [legacy upgrade](#repository-layout) | rewritten | none: the item is `not committed` | untouched |
| **Save**, **Rename**, **Delete** of a dashboard, hook or script | written | [one commit](#committing) | untouched |
| **Sync** | merged with the remote's | a merge commit when both sides changed | [fetched and pushed](#sync) |
| Saving a remote in the manage panel | as **Sync** | as **Sync** | as **Sync** |
| **Cancel sync** | put back as before the sync | the open merge is dropped | untouched |
| Deleting a workspace | QueryView's own folder is removed; a folder of yours is kept | none | untouched |
| Opening the app, **Export**, running a hook or a dashboard | read only | none | untouched |

A `not committed` item becomes a commit at its next **Save**; **Sync** waits for that.
In a [folder of yours](./workspace.md#keep-a-workspace-in-a-folder-of-yours) **Sync**
and **Cancel sync** are not offered: you fetch, push and close merges with git. In a
folder that is no repo nothing commits.

## Configuration

A workspace's folder is a repo in one of two ways:

- **A remote.** Set a remote URL and branch in the workspace's
  [manage panel](./workspace.md#set-a-git-remote): QueryView makes its own folder a
  repo and [syncs](#sync) it with that remote. New workspaces start on branch `main`.
- **A folder of yours.** Point the workspace at a
  [local path](./workspace.md#keep-a-workspace-in-a-folder-of-yours) that is a git
  repo. QueryView commits there and never fetches or pushes: you do, with git.

- Without a remote **Sync** is not offered. <!-- req: gitsync, remote, none -->

A remote URL may embed a credential (`https://x-access-token:<token>@host/...`). Git
never asks for one: a missing credential, a key passphrase or an unknown host fails
instead, which is why a container wants a token rather than a key it cannot unlock.
Mounting for that case is in [docker.md](./docker.md#git-sync).

## Committing

Your **Save**, **Rename** and **Delete** on the
[dashboard](./dashboard.md#the-page-dashboard), [Hooks](./hooks.md) and
[Scripts](./scripts.md#save-a-script) pages write the item's files. In a repo each is
also one commit, on whatever branch is checked out. Nothing is pushed until you
[sync](#sync). An agent's push, an Import and a Restore write files and commit nothing.

| Action | Commit |
| --- | --- |
| **Save** | `store dashboard <name>`: the dashboard as saved |
| **Rename** | `rename dashboard <old> → <new>`: its folder moved |
| **Delete** | `delete dashboard <name>`: its folder removed |

A hook's or a script's commits read `store hook <name>`, `store script <name>` and so
on.

- In a folder that is no repo, a save writes the files and commits nothing.
  <!-- req: gitsync, repo -->
- Each **Save** of a changed dashboard is one commit.
  <!-- req: gitsync, commit, dashboard -->
- **Rename** moves the dashboard's folder in one commit.
  <!-- req: gitsync, commit, rename -->
- **Save** and **Delete** on the Hooks page commit the hook the same way.
  <!-- req: gitsync, hooks, commit -->
- **Save** and **Delete** on the Scripts page commit the script the same way.
  <!-- req: gitsync, scripts, commit -->

A commit holds the item's own files and nothing else: in a
[folder of yours](./workspace.md#keep-a-workspace-in-a-folder-of-yours), what you
staged and what you are editing stay as they are.

- When the item's files changed on disk after you opened it, by an agent, an editor or
  a `git pull`, **Save** is refused with `changed on disk, reload`.
  <!-- req: gitsync, commit, changed on disk -->

Reload the page to see the files' version; your draft is lost unless you copy it
first.

## Restore

**Restore**, next to the dashboard page's **Save**, opens the dashboard's
revision list (10 at a time, scroll for more), in any workspace whose folder is a
repo. Hooks and scripts have none.

- The revision list holds the dashboard's commits, newest first.
  <!-- req: gitsync, restore, list -->
- Picking a revision asks, then overwrites the dashboard's files with it. No commit is
  made: the next **Save** commits it.
  <!-- req: gitsync, restore, pick -->
- An arrow marks the newest revision while the dashboard's files are as committed; none
  is marked while it is `not committed`. <!-- req: gitsync, restore, current -->
- In a repo, the dashboard picker marks a dashboard whose files no commit holds as
  `<name> · not committed`, after an Import, an agent's write or a **Restore**, until
  a **Save**. <!-- req: gitsync, status, not committed -->

In a folder that is no repo, **Restore** is not shown.

## Sync

**Sync**, in the workspace panel (header dropdown → *Manage workspaces…*), fetches
the remote's branch, merges it into the workspace's folder and pushes your commits.
It also runs when a remote is saved. Nothing else fetches or pushes: opening the app,
**Save** and **Restore** do not.

- A sync brings in what was committed elsewhere and pushes what was committed here,
  for the whole workspace at once. <!-- req: gitsync, sync -->
- An item changed both here and on the remote is a conflict: the merge stays open in
  the folder, and the workspace takes no save until it is closed.
  <!-- req: gitsync, sync, conflict -->

While a conflict is open, a **⚠** next to the workspace switcher opens a notice with the
items in conflict, the folder's path and `Ask your agent to resolve the git conflict in
this folder.`; you can also resolve it yourself with git. **Cancel sync** in the notice
aborts the merge and puts the files back as they were before the sync. An item in
conflict is listed as `in conflict` and is not opened or run.

Next to the switcher, `↑3` counts the commits a **Sync** has yet to push.

**Sync** is refused while an item has changes no commit holds, after an Import, an
agent's push or a Restore: **Save** the item first. When the push fails, your commits
stay in the folder and the next **Sync** pushes them.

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
- A new name over 255 bytes once encoded is refused.
  <!-- req: gitsync, layout, too long -->
- A new name differing only by letter case from another dashboard's is refused: the two
  would share a folder on a case-insensitive disk.
  <!-- req: gitsync, layout, case twin -->

Both refusals hold with or without a remote.

Every QueryView on one repo must read this layout: one that expects the name
in `meta.yaml` skips dashboard folders. An older QueryView ignores `scripts/`.

Dashboards saved before query text was renamed from `sql` to `query` still
load; to rewrite them in the repo too, run
`python -m queryview.migrations.upgrade_query_keys` once
([specs/storage.md](../specs/storage.md#renamed-keys)).
