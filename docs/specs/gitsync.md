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
- A git call that hangs is stopped, after two minutes.
  <!-- req: gitsync, remote, timeout -->
- A server without a `git` executable answers with that reason, as any git failure.
  <!-- req: gitsync, remote, no git -->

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
  returned, `null` for a new item. <!-- req: gitsync, commit, changed on disk -->
- A save, rename or delete while a merge or rebase is open in the folder is a `409`.
  <!-- req: gitsync, commit, busy -->
- A commit is signed with the repo's own identity, or as
  `queryview <queryview@localhost>` when it has none; the repo's config is not
  written. <!-- req: gitsync, commit, identity -->
- A commit the repo refuses, by a hook or signing, is a `409` with git's message, and
  the item's files stay as written. <!-- req: gitsync, commit, refused by git -->
- A hook's save, rename and delete commit `hooks/{name}/` alone, by the same rules.
  <!-- req: gitsync, hooks, commit, folder -->
- A script's save, rename and delete commit `scripts/{name}/` alone, by the same rules.
  <!-- req: gitsync, scripts, commit, folder -->

**Why `--only`:** a local path is the user's working repo. `git commit --only -- <paths>`
commits those paths and leaves the rest of their index and work tree alone.

## Status

- `GET /api/git/status` answers `repo`, `remote`, the folder's `path`, `ahead` (commits
  not yet pushed), `merging`, the items in `conflicts` and the `changed` ones, which
  differ from the last commit. <!-- req: gitsync, status, api -->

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
| GET    | `/api/git/status` | `?workspace=` | `{ok, repo, remote, path, ahead, merging, conflicts: [{kind, name}], changed: [{kind, name}]}`. |

`kind` is `"dashboard"`, `"hook"` or `"script"`.
