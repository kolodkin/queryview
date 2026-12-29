# Git sync

What git adds to a workspace's [folder](./workspace.md) when that folder is a repo:
commits, sync, history and restore. Using them is in
[gitsync.md](../user_guide/gitsync.md); the endpoints are [below](#endpoints). The
files themselves are in [storage.md](./storage.md#workspace-folder).

## The folder as a repo

A workspace's folder is a repo when it is the top of a git work tree. QueryView's own
folder becomes one when a remote is set; a local path is one when the user made it
one.

- A save, rename or delete in a folder that is no repo changes the files alone, and
  answers `committed: false`. <!-- req: gitsync, repo, plain -->
- `http(s)` userinfo is split off the URL and percent-decoded; the `git@` in
  `git@host:path` is an SSH login and stays. <!-- req: gitsync, remote, credential -->
- Git's arguments never hold the credential: each network call gets it through its
  environment. <!-- req: gitsync, remote, credential, clone -->
- Git runs with stdin closed and prompts disabled, SSH in batch mode.
  <!-- req: gitsync, remote, never asks -->
- Reading a folder's state never takes git's index lock (`GIT_OPTIONAL_LOCKS=0`), so it
  blocks neither a save nor a git command of the user's. <!-- req: gitsync, status, no lock -->
- A git call that hangs is stopped, after two minutes.
  <!-- req: gitsync, remote, timeout -->
- A server without a `git` executable answers with that reason, as any git failure.
  <!-- req: gitsync, remote, no git -->
- Git runs in the `C` locale, and paths are read NUL-separated: its messages and a path
  with any character read the same on every machine. <!-- req: gitsync, remote, locale -->

## Commits

Each save, rename and delete is one commit touching one item, so an item's history is
`git log -- <its folder>`. Nothing here fetches or pushes.

- A commit holds the item's folder alone: files outside it, what the user staged and
  what they left unstaged are as before. <!-- req: gitsync, commit, own paths -->
- A save that changes nothing makes no commit.
  <!-- req: gitsync, commit, dashboard, unchanged -->
- A rename moves the folder in one commit, a change of letter case included.
  <!-- req: gitsync, commit, rename, moved -->
- A rename onto a taken name is a `409`, and an unknown item a `404`.
  <!-- req: gitsync, commit, rename, taken -->
- A delete removes the folder in one commit. <!-- req: gitsync, commit, removed -->
- A save carrying a `rev` that is not the item's files' now is a `409`,
  `changed on disk, reload`, and writes nothing; `rev` is what the item's read
  returned, `null` for a new item, and a save answers the new one.
  <!-- req: gitsync, commit, changed on disk, rev -->
- A save, rename or delete while a merge or rebase is open in the folder is a `409`.
  <!-- req: gitsync, commit, busy -->
- A commit is signed with the repo's own identity, or as
  `queryview <queryview@localhost>` when it has none; the repo's config is not
  written. <!-- req: gitsync, commit, identity -->
- A commit the repo refuses, by a hook or signing, is a `409` with git's message, and
  the item's files stay as written. <!-- req: gitsync, commit, refused by git -->
- A save of exactly what the files already hold passes the `rev` check, so a save whose
  commit git refused can be sent again. <!-- req: gitsync, commit, refused by git, again -->
- A commit that finds git's index lock held, by a git command of the user's, tries
  again for up to 2 seconds before it is that `409`. <!-- req: gitsync, commit, lock held -->
- A hook's save, rename and delete commit `hooks/{name}/` alone, by the same rules.
  <!-- req: gitsync, hooks, commit, folder -->
- A script's save, rename and delete commit `scripts/{name}/` alone, by the same rules.
  <!-- req: gitsync, scripts, commit, folder -->

**Why `--only`:** a local path is the user's working repo. `git commit --only -- <paths>`
commits those paths and leaves the rest of their index and work tree alone.

## Sync

Sync is `git fetch`, `git merge origin/<branch>` and `git push origin HEAD:<branch>`
in QueryView's own folder. It never resets, cleans or switches a branch.

- A sync merges the remote's branch into the folder and pushes the folder's commits:
  two workspaces on one remote end up with each other's items.
  <!-- req: gitsync, sync, whole folder -->
- A sync refuses a remote branch that shares no commit with the folder's, with a `409`
  and nothing merged: only entering the remote joins two histories.
  <!-- req: gitsync, sync, unrelated -->
- Entering a remote whose branch shares no commit with a folder that has commits is a
  `409` carrying `join: true`: nothing is merged or pushed and the remote is not
  saved. Sent again with `join: true`, the two histories are joined and pushed.
  <!-- req: gitsync, remote, set, unrelated -->
- A sync of a workspace without a remote, or on a local path, is a `409`, and git is
  not run there. <!-- req: gitsync, sync, own folder -->
- A sync while an item has uncommitted changes is a `409` naming the items.
  <!-- req: gitsync, sync, uncommitted -->
- A merge that conflicts is left open: the sync answers the items in `conflicts`,
  pushes nothing, and a save or another sync is a `409` until the merge is closed.
  <!-- req: gitsync, sync, conflict, open merge -->
- An item whose file holds git's conflict markers is listed with the error
  `in conflict`. <!-- req: gitsync, sync, conflict, item -->
- A merge committed in the folder, by anyone, ends the conflict, and the next sync
  pushes it. <!-- req: gitsync, sync, conflict, resolved -->
- `POST /api/git/cancel` runs `git merge --abort`; with no merge open it is a `409`.
  <!-- req: gitsync, sync, cancel -->
- In a local path it is a `409`: a merge open there is the user's own.
  <!-- req: gitsync, sync, cancel, own folder -->
- The app's conflict notice shows only while a merge is open, with the items in
  conflict and the folder's path. <!-- req: gitsync, sync, conflict, notice -->
- A push that fails leaves the commits in the folder: `ahead` counts them, and the
  next sync pushes them. <!-- req: gitsync, sync, push failed -->
- `POST /api/git/sync` answers `{merged, pushed, conflicts}`.
  <!-- req: gitsync, sync, api -->

## The remote

- Setting a remote on a folder that holds items makes it a repo, commits them as
  `import workspace`, merges the remote's branch and pushes.
  <!-- req: gitsync, remote, set, items kept -->
- Changing or clearing the remote keeps the folder and its history: only `origin`
  changes. <!-- req: gitsync, remote, changed, folder kept -->
- The sync that follows a changed remote pushes the folder's commits to the new one.
  <!-- req: gitsync, remote, changed, pushed -->
- Deleting a workspace removes QueryView's own folder, and never a local path.
  <!-- req: gitsync, remote, deleted, own folder -->

## Restore

History and restore read the folder's own repo at what is checked out, in a local path
too. Nothing is fetched.

- History pages newest first over the dashboard's own commits.
  <!-- req: gitsync, restore, list, own -->
- An unknown `before` in a history request is a `404`.
  <!-- req: gitsync, restore, list, unknown -->
- A restore overwrites the dashboard's files with the commit's and makes no commit:
  the dashboard is then `changed` until a save. <!-- req: gitsync, restore, pick, files -->
- Without a `ref`, a restore reads `HEAD`. <!-- req: gitsync, restore, pick, head -->
- A restore brings back a dashboard deleted since `ref`.
  <!-- req: gitsync, restore, pick, deleted -->
- A dashboard or `ref` that isn't there, or a folder missing a required file, is a
  `404` naming it, and nothing is written. <!-- req: gitsync, restore, pick, missing -->
- Bringing back a case twin of a saved dashboard is refused.
  <!-- req: gitsync, restore, pick, twin -->
- History and restore in a folder that is no repo are a `409`, as is a restore while a
  merge is open. <!-- req: gitsync, restore, plain -->
- `/api/git/history` and `/api/git/restore` serve dashboards only: another `kind` or a
  missing argument is a `400`. <!-- req: gitsync, restore, api -->

## Status

- `GET /api/git/status` answers `repo`, `remote`, the folder's `path`, `ahead` (commits
  not yet pushed), `merging`, the items in `conflicts`, the `changed` ones, which
  differ from the last commit, and `error`: why the folder takes no save, else null. <!-- req: gitsync, status, api -->

## Folders

- A dashboard's name is percent-encoded into one path segment.
  <!-- req: gitsync, layout, folder name, encoded -->
- A dashboard is `dashboard.html`, verbatim, and `queries.yaml`, plus `meta.yaml` only
  when it declares params. <!-- req: gitsync, layout, files -->
- A name's length is checked on a save and a rename, before anything is written.
  <!-- req: gitsync, layout, too long, checked -->
- A case twin is a `409` on a save and a rename.
  <!-- req: gitsync, layout, case twin, checked -->

## Endpoints

| Method | Path              | Body          | Description |
| ------ | ----------------- | ------------- | ----------- |
| GET    | `/api/git/status` | `?workspace=` | `{ok, repo, remote, path, ahead, merging, conflicts: [{kind, name}], changed: [{kind, name}], error}`. |
| POST   | `/api/git/sync`   | `{workspace?}` | Fetch, merge, push. `{ok, merged, pushed, conflicts}`; refused → `409`, git or the remote failing → `502`. |
| POST   | `/api/git/cancel` | `{workspace?}` | Abort the open merge. `{ok}`; none open → `409`. |
| GET    | `/api/git/history` | `?kind=&name=&before=&limit=10&workspace=` | The dashboard's revisions, newest first. `{ok, revisions: [{sha, date, message}], has_more}`. |
| POST   | `/api/git/restore` | `{kind, name, ref?, workspace?}` | Overwrite the dashboard's files with those at `ref`, a sha from history or any ref of the repo, by default `HEAD`. `{ok, restored, sha}`. |

In `conflicts` and `changed`, `kind` is `"dashboard"`, `"hook"` or `"script"`; history
and restore take `"dashboard"` only. MCP tools `git_history` and `git_restore` mirror
those two, resolving the workspace from an optional `session_id` (see
[workspace.md](../user_guide/workspace.md)).
