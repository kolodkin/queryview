# Git sync

How a workspace's clone, commits and merges work. Setting a remote, saving and restoring are in [gitsync.md](../user_guide/gitsync.md); the endpoints are in [api.md](./api.md#git-sync).

## The clone

Each workspace has one clone, at `{data dir}/gitsync/{workspace id}/`. What the
workspace and the repo last agreed on, the repo object id each entity had when it was
imported, committed, restored or found identical, is kept with the conflict list in
`{data dir}/gitsync/{workspace id}.sync.json`. Changing a workspace's remote or branch
drops both.

- **gitsync, remote, none, refused:** a git call in a workspace without a remote is a
  `409`; a save, rename or delete there writes the row alone.
- **gitsync, remote, own, isolated:** a commit in one workspace never shows in another's
  remote or history.
- **gitsync, remote, credential:** `http(s)` userinfo is split off the URL and
  percent-decoded; the `git@` in `git@host:path` is an SSH login and stays.
- **gitsync, remote, credential, clone:** the clone's `.git/config` and git's arguments
  never hold it: each network call gets it through its environment.
- **gitsync, remote, never asks:** git runs with stdin closed and prompts disabled, SSH
  in batch mode.
- **gitsync, remote, timeout:** a git call that hangs is stopped, after two minutes.
- **gitsync, remote, no git:** a server without a `git` executable answers with that
  reason, as any git failure.

## Commits

Git commits are the versions: each user action makes exactly one commit touching
one entity, so an entity's history is `git log -- <its path>`.

- **gitsync, commit, dashboard, own folder:** a save commits and pushes the dashboard's
  folder alone, whatever else lies in the clone.
- **gitsync, commit, dashboard, unchanged:** a save that changes nothing makes no commit.
- **gitsync, commit, rename, moved:** the rename is a pure `git mv`, a change of letter
  case included.
- **gitsync, commit, rename, not in repo:** renaming a dashboard the repo doesn't hold
  makes no commit.
- **gitsync, commit, rename, taken:** a name a row or a repo folder already holds is a
  `409`, and an unknown dashboard a `404`.
- **gitsync, commit, rename, conflict:** a conflict follows the new name.
- **gitsync, commit, delete, gone:** a later sync does not bring the dashboard back.
- **gitsync, commit, failed, rolled back:** the row changes only once the push succeeds;
  a refused push also puts the clone back on the remote's head.
- **gitsync, commit, raced, retried:** a rejected push is merged and tried again, each
  time after a longer random wait.
- **gitsync, status, commit sha:** a row's `commit_sha` is the last commit that touched
  its folder and holds exactly its content; it is `NULL` once the content changes
  outside git.
- **gitsync, status, commit sha, set:** a save, rename, restore or merge-in sets it; a
  rename of a locally changed dashboard leaves it `NULL`.
- **gitsync, hooks, commit, folder:** a hook's save, rename and delete commit
  `hooks/{name}/` alone, by the same rules.
- **gitsync, scripts, commit, folder:** a script's save, rename and delete commit
  `scripts/{name}/` alone, by the same rules.

A YAML import clears `commit_sha`, since no commit holds that content.

## Restore

Restore reads files at a chosen commit (`git show`) and overwrites the row; HEAD never
moves and history is append-only.

- **gitsync, restore, list, own:** history pages newest first over the entity's own
  commits; an unknown `before` is a `404`.
- **gitsync, restore, pick, head:** without a `ref` it reads the remote's head, and a
  branch name reads that branch on the remote, never the local copy of it.
- **gitsync, restore, pick, missing:** an entity or `ref` that isn't there is a `404`
  naming both.
- **gitsync, restore, pick, twin:** bringing back a case twin of a saved dashboard is
  refused.
- **gitsync, status, api:** `GET /api/git/status` says whether the workspace has a remote
  and lists its conflicts.
- **gitsync, restore, api:** `/api/git/history` and `/api/git/restore` serve dashboards
  only: another `kind` or a missing argument is a `400`.
- **gitsync, commit, api:** no endpoint commits by itself: the entity's save, rename and
  delete do.

## Merging

- **gitsync, sync, imported, reply:** a sync answers with what it imported and with every
  conflict; it reads nothing outside `dashboards/`, `hooks/` and `scripts/`.
- **gitsync, sync, imported, no remote:** a sync without a remote is a `409`.
- **gitsync, sync, removed here, agreed:** a row gone locally is imported again only when
  the repo's copy changed since the two last agreed.
- **gitsync, sync, local edit, agreed:** a differing copy is a conflict only when the
  repo's changed since then.
- **gitsync, conflict, kept, stored:** the conflicts are stored, so the app can list them
  without a sync; a kind QueryView no longer syncs is left out.
- **gitsync, conflict, settled, either way:** a commit of the local copy or a restore of
  the repo's clears it.
- **gitsync, hooks, sync, checked:** a sync imports a hook the workspace lacks, unless
  it was removed here, misses a file or breaks a hook's rules.
- **gitsync, scripts, sync, checked:** a sync imports a script the workspace lacks and
  keeps the one it has.

## Folders

- **gitsync, layout, folder name, encoded:** a name is percent-encoded into one path
  segment, and a folder the encoding would not write (`a%41` for `aA`) is skipped with
  a warning in the server log.
- **gitsync, layout, files:** a dashboard is `dashboard.html`, verbatim, and
  `queries.yaml`, plus `meta.yaml` only when it declares params.
- **gitsync, layout, broken folder, missing:** both files are required: a restore of a
  folder missing one is a `404` naming the file, and a sync skips it.
- **gitsync, layout, broken folder, malformed:** malformed YAML or params refuse the
  folder.
- **gitsync, layout, broken folder, renamed:** a dashboard whose repo folder is refused
  can still be renamed.
- **gitsync, layout, too long, checked:** the length is checked on a save and a rename,
  before anything is written.
- **gitsync, layout, case twin, checked:** a twin is a `409` on a save and a rename, with
  or without a remote, also when another instance pushed it first.
- **gitsync, layout, case twin, existing:** twins that already exist, here or in the
  repo, can both still be saved.
