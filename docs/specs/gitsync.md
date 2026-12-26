# Git sync

How a workspace's clone, commits and merges work. Setting a remote, saving and restoring are in [gitsync.md](../user_guide/gitsync.md); the endpoints are [below](#endpoints).

## The clone

Each workspace has one clone, at `{data dir}/gitsync/{workspace id}/`. What the
workspace and the repo last agreed on, the repo object id each entity had when it was
imported, committed, restored or found identical, is kept with the conflict list in
`{data dir}/gitsync/{workspace id}.sync.json`. Changing a workspace's remote or branch
drops both.

- A git call in a workspace without a remote is a `409`.
  <!-- req: gitsync, remote, none, refused -->
- A save, rename or delete in a workspace without a remote writes the row alone.
  <!-- req: gitsync, remote, none, row alone -->
- A commit in one workspace never shows in another's remote or history.
  <!-- req: gitsync, remote, own, isolated -->
- `http(s)` userinfo is split off the URL and percent-decoded; the `git@` in
  `git@host:path` is an SSH login and stays. <!-- req: gitsync, remote, credential -->
- The clone's `.git/config` and git's arguments never hold the credential: each network
  call gets it through its environment. <!-- req: gitsync, remote, credential, clone -->
- Git runs with stdin closed and prompts disabled, SSH in batch mode.
  <!-- req: gitsync, remote, never asks -->
- A git call that hangs is stopped, after two minutes.
  <!-- req: gitsync, remote, timeout -->
- A server without a `git` executable answers with that reason, as any git failure.
  <!-- req: gitsync, remote, no git -->

## Commits

Git commits are the versions: each user action makes exactly one commit touching
one entity, so an entity's history is `git log -- <its path>`.

- A save commits and pushes the dashboard's folder alone, whatever else lies in the
  clone. <!-- req: gitsync, commit, dashboard, own folder -->
- A save that changes nothing makes no commit.
  <!-- req: gitsync, commit, dashboard, unchanged -->
- A rename is a pure `git mv`, a change of letter case included.
  <!-- req: gitsync, commit, rename, moved -->
- Renaming a dashboard the repo doesn't hold makes no commit.
  <!-- req: gitsync, commit, rename, not in repo -->
- A name a row or a repo folder already holds is a `409`, and an unknown dashboard a
  `404`. <!-- req: gitsync, commit, rename, taken -->
- A conflict follows a renamed dashboard to its new name.
  <!-- req: gitsync, commit, rename, conflict -->
- A later sync does not bring a deleted dashboard back.
  <!-- req: gitsync, commit, delete, gone -->
- The row changes only once the push succeeds; a refused push also puts the clone back
  on the remote's head. <!-- req: gitsync, commit, failed, rolled back -->
- A rejected push is merged and tried again, each time after a longer random wait.
  <!-- req: gitsync, commit, raced, retried -->
- A row's `commit_sha` is the last commit that touched its folder and holds exactly its
  content; it is `NULL` once the content changes outside git.
  <!-- req: gitsync, status, commit sha -->
- A save, rename, restore or merge-in sets `commit_sha`; a rename of a locally changed
  dashboard leaves it `NULL`. <!-- req: gitsync, status, commit sha, set -->
- A hook's save, rename and delete commit `hooks/{name}/` alone, by the same rules.
  <!-- req: gitsync, hooks, commit, folder -->
- A script's save, rename and delete commit `scripts/{name}/` alone, by the same rules.
  <!-- req: gitsync, scripts, commit, folder -->

A YAML import clears `commit_sha`, since no commit holds that content.

## Restore

Restore reads files at a chosen commit (`git show`) and overwrites the row; HEAD never
moves and history is append-only.

- History pages newest first over the entity's own commits.
  <!-- req: gitsync, restore, list, own -->
- An unknown `before` in a history request is a `404`.
  <!-- req: gitsync, restore, list, unknown -->
- Without a `ref`, a restore reads the remote's head, and a branch name reads that
  branch on the remote, never the local copy of it.
  <!-- req: gitsync, restore, pick, head -->
- An entity or `ref` that isn't there is a `404` naming both.
  <!-- req: gitsync, restore, pick, missing -->
- Bringing back a case twin of a saved dashboard is refused.
  <!-- req: gitsync, restore, pick, twin -->
- `GET /api/git/status` says whether the workspace has a remote and lists its conflicts.
  <!-- req: gitsync, status, api -->
- `/api/git/history` and `/api/git/restore` serve dashboards only: another `kind` or a
  missing argument is a `400`. <!-- req: gitsync, restore, api -->
- No endpoint commits by itself: the entity's save, rename and delete do.
  <!-- req: gitsync, commit, api -->

## Merging

- A sync answers with what it imported and with every conflict.
  <!-- req: gitsync, sync, imported, reply -->
- A sync reads nothing outside `dashboards/`, `hooks/` and `scripts/`.
  <!-- req: gitsync, sync, imported, folders -->
- A sync without a remote is a `409`. <!-- req: gitsync, sync, imported, no remote -->
- A row gone locally is imported again only when the repo's copy changed since the two
  last agreed. <!-- req: gitsync, sync, removed here, agreed -->
- A differing copy is a conflict only when the repo's copy changed since the two last
  agreed. <!-- req: gitsync, sync, local edit, agreed -->
- The conflicts are stored, so the app can list them without a sync.
  <!-- req: gitsync, conflict, kept, stored -->
- A stored conflict of a kind QueryView no longer syncs is left out.
  <!-- req: gitsync, conflict, kept, old kind -->
- A commit of the local copy or a restore of the repo's clears it.
  <!-- req: gitsync, conflict, settled, either way -->
- A sync imports a hook the workspace lacks, unless it was removed here, misses a file
  or breaks a hook's rules. <!-- req: gitsync, hooks, sync, checked -->
- A sync imports a script the workspace lacks and keeps the one it has.
  <!-- req: gitsync, scripts, sync, checked -->

## Folders

- A name is percent-encoded into one path segment, and a folder the encoding would not
  write (`a%41` for `aA`) is skipped with a warning in the server log.
  <!-- req: gitsync, layout, folder name, encoded -->
- A dashboard is `dashboard.html`, verbatim, and `queries.yaml`, plus `meta.yaml` only
  when it declares params. <!-- req: gitsync, layout, files -->
- `dashboard.html` and `queries.yaml` are both required: a restore of a folder missing
  one is a `404` naming the file, and a sync skips it.
  <!-- req: gitsync, layout, broken folder, missing -->
- Malformed YAML or params make a folder refused.
  <!-- req: gitsync, layout, broken folder, malformed -->
- A dashboard whose repo folder is refused can still be renamed.
  <!-- req: gitsync, layout, broken folder, renamed -->
- A name's length is checked on a save and a rename, before anything is written.
  <!-- req: gitsync, layout, too long, checked -->
- A case twin is a `409` on a save and a rename, with or without a remote, also when
  another instance pushed it first. <!-- req: gitsync, layout, case twin, checked -->
- Case twins that already exist, here or in the repo, can both still be saved.
  <!-- req: gitsync, layout, case twin, existing -->

## Endpoints

Dashboards can be backed up to (and restored from) each
workspace's git repository, per entity. See
[gitsync.md](../user_guide/gitsync.md) for the UI.

| Method | Path              | Body                                            | Description |
| ------ | ----------------- | ------------------------------------------------ | ----------- |
| GET    | `/api/git/status`  | `?workspace=`                                    | Whether the workspace has a git remote configured, and the conflicts the last sync recorded. `{configured, conflicts: [{kind, name}]}`. |
| POST   | `/api/git/sync`    | `{workspace?}`                                   | Merge the repo in (see [gitsync.md](../user_guide/gitsync.md#merge-in)). `{ok, imported, conflicts}`; no remote → `409`. |
| GET    | `/api/git/history` | `?kind=&name=&before=&limit=10&workspace=` | The entity's revisions, newest first. `{ok, revisions: [{sha, date, message}], has_more}`. |
| POST   | `/api/git/restore` | `{kind, name, ref?, workspace?}`                | Overwrite the local DB row with the entity's content at `ref`: a sha from history or a branch name (read as `origin/<name>`), by default the remote branch head. `{ok, restored, sha, imported, conflicts}`. Bringing back a name [its folder can't hold](../user_guide/gitsync.md#repository-layout) → `400` / `409`, as on Save. |

`kind` is `"dashboard"`. MCP tools `git_history` and
`git_restore` mirror the same surface, resolving the workspace from an
optional `session_id` (see [workspace.md](../user_guide/workspace.md)).
