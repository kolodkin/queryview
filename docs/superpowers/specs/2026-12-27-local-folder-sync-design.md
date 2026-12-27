# Git sync into a local repo folder, and a subfolder

## Intent

Keep a workspace's dashboards, hooks and scripts inside an existing git repo
on the machine QueryView runs on, optionally in a subfolder of it, so they sit
beside the project they belong to. *(The why is our reading, not stated.)*

Today a workspace syncs only through a remote URL, into QueryView's own clone
at `{data dir}/gitsync/{workspace id}/`, and always at the repo root.

## Goals

- Two new optional workspace settings, both empty by default. A workspace with
  both empty behaves exactly as today.
- **Local path**: an existing git repo folder on the QueryView machine. When
  set, QueryView commits in that folder; there is no second clone.
- **Subfolder**: where in the repo `dashboards/`, `hooks/` and `scripts/`
  live. Empty is the repo root. It works in both modes.
- The viewer server gets the subfolder setting too (`git.subfolder` in its
  config), so it can show a repo whose dashboards sit in a subfolder.

## Non-goals

- No push, fetch or any network call in local mode: pulling and pushing are
  the user's, with git.
- No restore and no revision history in local mode: the user reverts with
  git, then Sync brings it in.
- No local path for the viewer server.
- QueryView never creates a repo: the folder must already be one.

## Anti-goals

- QueryView never destroys anything in the user's folder. In local mode it
  never runs `reset --hard`, `clean`, `checkout`, a branch switch or a
  `git config` write there, and never deletes the folder. Today's store path
  does the first three (`gitsync.py`, `_user_action`) and `forget` removes the
  clone: none of that may reach a local path.
- A commit never carries the user's own work: not files outside the entity's
  folder, and not changes the user had staged.
- An existing workspace changes in no way when it upgrades.

## Decided

Said by the user:

- Both settings are optional and backward compatible.
- No mirror clone: with a local path, QueryView works in that folder.
- A save commits and does not push.
- A save commits onto whatever the folder has checked out; QueryView does not
  care which branch that is.
- Restore is off in local mode.
- The subfolder must be empty or already hold QueryView-synced data.
- The viewer server gets the subfolder setting.

Our calls, for the user to check:

- A workspace has a remote or a local path, never both: setting both is
  refused.
- The workspace's `branch` is ignored in local mode.
- The history list goes with restore. `/api/git/history`, `/api/git/restore`
  and their MCP tools answer `409` with a message naming local mode; the UI
  hides both.
- Sync stays, and reads the folder's `HEAD` commit. Uncommitted edits are
  invisible to it, as edits outside a commit are today.
- A save, rename or delete is refused (`409`) when the entity's folder has
  uncommitted changes, or when the repo is mid-merge or mid-rebase. A
  detached `HEAD` or a repo with no commit yet is fine: it just commits.
- The local path is checked when it is set: an existing directory that is the
  top of a git work tree, else refused. A path inside a container is the
  container's path.
- The subfolder is a relative path: no leading `/`, no `..`, no `.git`
  segment. It is checked when it is set, and when a remote or local path is
  set: at the head being synced, it holds nothing, or only `dashboards/`,
  `hooks/` and `scripts/`. Local mode also counts untracked files. Else
  refused.
- Changing the local path or the subfolder drops the sync state file, as
  changing a remote does; leaving local mode leaves the folder as it is.
- Commits in local mode use the repo's own git identity, falling back to
  `queryview <queryview@localhost>` per command (`-c`), never written to the
  repo's config.

- The subfolder check runs only when a subfolder is set. The repo root is
  never checked, as today, so a project repo's root can be used in either
  mode. A set subfolder holding anything else, a stray README included, is
  refused.
- Local-mode commits honour the repo's own hooks and signing. A commit they
  fail is a refused save carrying git's message, and the entity's paths are
  put back.
- QueryView never overrides git's safety checks. A folder git refuses
  ("dubious ownership", common for a mounted folder in a container) is
  refused when the local path is set, with git's message; the guide says how
  to mark it safe.
- One workspace per local repo: a local path another workspace already uses
  is refused. *(Several workspaces in subfolders of one repo can come later;
  it needs a per-repo lock.)*
- The legacy-key upgrade (`migrations/upgrade_query_keys.py`) upgrades a
  local-mode workspace's rows only and makes no commit there. The next save
  of a dashboard writes its files with the new keys.

## Open

- **How a changed repo copy of something QueryView already has gets in, in
  local mode.** Sync only adds: it never overwrites a row, and Restore, the
  one way to take the repo's side, is off. Proposed: in local mode, Sync
  overwrites a row that is unchanged since its last sync with the repo's
  newer copy, for dashboards, hooks and scripts; one changed on both sides
  stays a conflict, settled by Save (yours) or by a new "take the repo's
  copy" that reads `HEAD`.

## Approaches

1. **One sync engine, two modes** (picked). `gitsync.py` resolves the working
   copy to the local path, skips clone, fetch and push there, reads `HEAD`
   where it reads `origin/<branch>`, and prefixes every path with the
   subfolder. Least new code; Sync, conflicts and `commit_sha` keep working.
2. **A separate local-folder engine.** Clean separation, but save, rename,
   delete and Sync would exist twice and drift.
3. **Keep the clone, use the folder as its remote.** Smallest change and
   works today untested, but the user ruled out the mirror clone, and git
   refuses a push to a checked-out branch.

## Design

- **Data.** `workspaces` gains `local_path` and `subfolder`, both nullable
  text, with a migration. `WorkspaceRec` carries both. `local_path` is not a
  secret and is stored plain.
- **Paths.** One prefix helper applied by `dashboard_reldir`, `hook_reldir`,
  `script_reldir` and the tree readers that parse `dashboards/<name>/…` by
  position (`_repo_entities`, the folder listing in rename, `.renaming`).
- **Working copy.** `_workdir` returns the local path when set. `configured`
  is true for a remote or a local path. The sync state file stays in the data
  dir.
- **Store in local mode.** No reset, clean, fetch or push. Check the refusals
  above, write the entity's files, then commit only those paths
  (`git commit --only -- <paths>`), so the user's index is left alone. A
  failed commit restores only the entity's own paths.
- **API and UI.** Workspace create and update accept `local_path` and
  `subfolder`; the list returns them. The Manage panel gets two fields beside
  the remote and branch. `/api/git/status` says which mode the workspace is
  in, so the UI can hide Restore and history.
- **Viewer server.** `git.subfolder` in `server.yaml`, passed to the same
  path prefix; an unknown or unsafe value is a `ConfigError`.
- **Docs and tests.** The guide and spec pages for git sync, workspace and
  viewer server gain the statements above, each proved per the `vmodel`
  skill. Local-mode tests use a temp repo and assert the user's staged and
  unstaged work survives every operation.

## Left to the builder

- Field names in the UI, error wording, and how the mode shows in the
  workspace list.
- Whether the MCP workspace tools expose the two settings, following what
  they expose for remote and branch today.
- The exact git commands for the refusal checks.
