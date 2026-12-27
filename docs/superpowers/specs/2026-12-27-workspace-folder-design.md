# A workspace is a folder

Replaces the earlier "git sync into a local repo folder" design: its two modes
and its per-item sync rules are gone. Its subfolder setting, its rules for the
user's own folder and its viewer server part are kept below.

## Intent

A workspace's dashboards, saved scripts and hooks are files in one folder, and
nothing else holds them. The folder may be a git repo, and then git gives
Save, history, restore and sync, the way people already work with a repo.

Today the database holds them, and a workspace with a remote copies them into
QueryView's own clone, item by item.

## Goals

- The folder is the single source of truth for dashboards, saved scripts and
  hook definitions. Their three database tables go.
- A workspace is a plain folder, or a git repo at one commit as a whole.
- **Local path** (optional): a folder of the user's on the QueryView machine.
  Empty means QueryView's own folder, `{data dir}/gitsync/{workspace id}/`,
  where a synced workspace's clone already is.
- **Subfolder** (optional): where in the folder `dashboards/`, `hooks/` and
  `scripts/` live. Empty is the top. The viewer server gets it too
  (`git.subfolder` in its config).
- One Save and one Sync for every workspace: Save is a commit, Sync is pull,
  push and conflict handling.

## Non-goals

- No merge screen in QueryView. A conflict is resolved in the folder, by the
  user's agent or by hand.
- No per-item sync state: no commit recorded per dashboard, no state file.
- No local path for the viewer server. It keeps reading its remote's branch
  head.
- Connections and credentials, workspace settings, sessions and tab state, and
  workspace values (hook results) stay in the database.

## Anti-goals

- QueryView never destroys work in a workspace folder, its own or the
  user's: no `reset --hard`, no `clean`, no branch switch. Today's store path
  does the first two on every save (`gitsync.py`, `_commit_once`); the folder
  now holds the only copy, so none of that may remain.
- In the user's own folder QueryView also never writes git config and never
  deletes the folder.
- A commit never carries the user's other work: not files outside the item's
  folder, and not changes the user had staged.
- An upgrade loses nothing and shows the same dashboards, scripts and hooks.

## Decided

Said by the user:

- Files only, in every workspace, not only with a local path.
- The truth is the files on disk, committed or not.
- A draft stays in the browser tab until Save, as today.
- Save is a commit and never pushes. It commits onto whatever the folder has
  checked out.
- Sync is pull, push and conflict handling.
- Sync is all or nothing: the workspace is one repo at one commit, and an open
  conflict holds the whole workspace.
- A conflict is a real git merge left open in the folder. The UI says so,
  shows the folder path, and tells the user to ask their agent to resolve the
  git conflict there. No take-mine or take-theirs per item.
- Restore stays per item. It overwrites that item's files with the older
  version and makes no commit; a later Save commits it. The repo never moves
  back.
- QueryView's own folder is where the clone is today.
- The subfolder must be empty or already hold QueryView data, and the viewer
  server gets the setting.

Our calls, for the user to check:

- **Git or not.** A folder that is the top of a git work tree is a repo;
  any other existing directory is a plain folder. In a plain folder Save only
  writes the files, and history, restore and Sync are off (`409`, hidden in
  the UI). QueryView's own folder is plain until a remote is set.
- **Remote or local path, never both.** With a local path, QueryView never
  fetches or pushes: pulling and pushing there are the user's, with git. Sync
  is offered only for QueryView's own folder with a remote.
- **A local path inside a repo but not at its top is refused**: point at the
  top and use the subfolder.
- **Cancel sync.** While a conflict is open the UI offers one "Cancel sync",
  which runs `git merge --abort`: the files are as before the Sync.
- **While a merge or rebase is open**, save, rename, delete, restore and Sync
  are refused (`409`), whoever started it. Reading and running go on. An item
  git reports unmerged shows as "in conflict" and is not opened or run.
- **Sync with uncommitted changes** under the workspace's three folders is
  refused, naming the items: save or discard them first.
- **History and restore are for dashboards only**, as today. Hooks and
  scripts can get them later.
- **Hooks and scripts now merge like dashboards.** Today one that differs
  from the repo's copy stays as it is, unreported (`_merge_hooks`); with git
  doing the merge it is merged, or is a conflict.
- **A failed push** leaves the commits in the folder. The workspace shows as
  unsynced and the next Sync pushes them.
- **A broken file** (unparsable `meta.yaml`, a missing file) lists the item
  with its error; it is not opened or run, and never hidden.
- **Names.** The folder name is the item's name. A save or rename to a name
  that differs from an existing one only by case is refused.
- **Setting a remote on a folder that already has items**: QueryView makes it
  a repo, commits what is there, then merges the remote's branch. The same
  name on both sides with different content is a conflict like any other.
- **Changing or clearing the remote** keeps the folder and its history; only
  the remote URL changes. Deleting a workspace removes QueryView's own folder
  and never the user's.
- **Commits in the user's folder** use the repo's identity, falling back to
  `queryview <queryview@localhost>` per command (`-c`), and honour its hooks
  and signing. A commit they fail is a refused save carrying git's message,
  with the item's files left as written.
- **Git's safety checks stand.** A folder git refuses ("dubious ownership") is
  refused when the local path is set, with git's message.
- **One workspace per folder**: a local path another workspace uses is
  refused.
- **The subfolder** is a relative path: no leading `/`, no `..`, no `.git`
  segment. When set it must hold nothing, or only `dashboards/`, `hooks/` and
  `scripts/`, untracked files included. The top of a folder is never checked.
- **Upgrade** writes every workspace's rows out as files once, on first
  start. The three tables stay, unread, for one release as a backup.
- **The legacy-key upgrade** (`migrations/upgrade_query_keys.py`) rewrites
  files and makes no commit; the next save commits them.

## Open

- **A save over a file changed on disk since the tab loaded it.** Files on
  disk are the truth, so an editor or agent can change an item while a tab
  holds a draft of it. Proposed: the tab's load carries a hash of the item's
  files, and a save whose hash no longer matches is refused (`409`) with
  "changed on disk, reload". The alternative is last write wins, as between
  two tabs today.
- **Upgrading a synced workspace whose clone is behind.** Rows written over
  an old clone would show as changed when they are not. Proposed: the upgrade
  fetches where it can and moves the clone to the remote's head before
  writing the rows. Offline, it writes over what is there and the first Sync
  sorts it out, possibly as a conflict.

## Approaches

1. **The folder is the store** (picked). One store, one Save, one Sync; git
   does the merging. The three store modules and most of the sync engine are
   replaced, not doubled.
2. **Files only with a local path, the database elsewhere.** Two stores behind
   every read and write, and two kinds of sync to keep alike.
3. **Keep the database, sync it into a local folder** (the earlier design).
   Least change, but the same item lives in two places and needs rules for
   when they differ.

## Design

- **Data.** `workspaces` gains `local_path` and `subfolder`, nullable text,
  stored plain. The `dashboards`, `hooks` and `scripts` tables are no longer
  read or written; a later release drops them. `commit_sha` and the
  `{id}.sync.json` state file go.
- **Store.** `dashboards.py`, `hooks.py` and `saved_scripts.py` keep their
  functions and read and write the workspace's folder, through the existing
  file shapes (`dashboard_to_files`, `dashboard_from_files`,
  `hook_from_files`). `updated_at` is the newest modified time of the item's
  files. Callers (`app.py`, `mcp_server.py`, `yamlio.py`) keep their calls.
- **Paths.** One helper gives a workspace's folder (local path or own folder)
  plus subfolder; `dashboard_reldir`, `hook_reldir`, `script_reldir` and the
  tree readers go through it.
- **Save, rename, delete.** Check the refusals above, change the item's files
  (a rename moves the folder), then in a repo commit only those paths
  (`git commit --only -- <paths>`), so the user's index is left alone.
- **Sync.** Fetch, merge the remote's branch, push. A merge that conflicts is
  left open. The reset, the per-item compare and the push retry go.
- **Status.** `/api/git/status` says whether the folder is a repo, whether a
  remote is set, the folder path, how many commits wait to be pushed, and the
  items in conflict.
- **History and restore.** History is `git log` of the item's folder. Restore
  writes that folder's files as they were at the chosen commit.
- **Hook schedule.** Each tick reads the hooks of every workspace's folder. A
  hook that is broken or in conflict does not run and shows its error.
- **Export and import.** The YAML export reads the files; the import writes
  them, without a commit.
- **Upgrade.** A startup step, once: for each workspace, make its three
  folders match its rows, items the rows lack removed. In a synced workspace
  the differences from the clone's commit show as uncommitted changes.
- **API and UI.** Workspace create and update accept `local_path` and
  `subfolder`. The Manage panel gets the two fields. The conflict list and
  its per-item actions are replaced by the notice, the folder path, and
  Cancel sync; an unsynced mark shows commits waiting.
- **Viewer server.** `git.subfolder` in `server.yaml`, through the same path
  helper; an unknown or unsafe value is a `ConfigError`.
- **Docs and tests.** The guide and spec pages for storage, git sync,
  workspace, dashboards, hooks, scripts, export and import, and the viewer
  server change to the statements above, each proved per the `vmodel` skill.
  Tests use temp folders and repos, and assert that the user's staged and
  unstaged work survives every operation.

## Left to the builder

- Field names in the UI, error wording, and how a plain folder, a repo and an
  unsynced repo show in the workspace list.
- Whether the MCP workspace tools expose the two settings, and whether MCP
  gets tools to list a conflict's items.
- What replaces `commit_sha` in the dashboard list. The UI uses it twice
  (`DashboardView.tsx`): the "not in git" tag, and the current revision in
  the history panel. Git's status and log of the item's paths give both.
- The exact git commands for the checks.
