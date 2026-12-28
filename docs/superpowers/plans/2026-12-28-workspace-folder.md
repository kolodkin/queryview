# A Workspace Is a Folder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dashboards, saved scripts and hooks live only as files in the workspace's folder; when that folder is a git repo, Save commits and Sync pulls, merges and pushes.

**Architecture:** The three store modules keep their function names and read and write `{folder}/{subfolder}/dashboards|hooks|scripts/{name}/` through one small file helper. `gitsync.py` shrinks to: commit an item's paths, Sync (fetch, merge, push), an open merge as the conflict state, history and restore. The `dashboards`, `hooks` and `scripts` tables are dropped.

**Tech Stack:** Python (FastAPI, SQLModel, Alembic), the `git` CLI through `gitsync._git`, React and TypeScript, pytest, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-workspace-folder-design.md`. Read its "Decided" section before any task.

## Global Constraints

- Before each task load the project `vmodel` skill and `devpowers:vmodel`: write the doc statement with its `<!-- req: … -->` marker first, then the test naming it, then the code.
- Run with `uv run` (`uv run --group test pytest <file>`). Never run a full suite locally: lint, types, the touched test files, then push and let CI run the rest.
- Imports at the top of the file; no `__all__`; break an import cycle by moving code.
- Invented names only in examples and tests (`sales_reporting`, `example.internal`).
- No Claude or AI attribution in commit messages.
- QueryView never runs `reset --hard`, `clean` or a branch switch in any workspace folder.
- In a local path QueryView also never writes git config and never deletes the folder.
- A commit carries only the item's own paths: `git commit --only -- <paths>`.
- Refusals are `409` with a message; a broken item is never a `500`.
- Each task's commit adds its line to `CHANGELOG.md` under **Unreleased** when a user can see the change.

## Review Focus

1. An item's files hold git conflict markers or unparsable YAML: the list shows the item with its error, opening it answers `422`, nothing answers `500` (Task 2).
2. A name differing from an existing one only by letter case, on a case-insensitive file system: save and rename are refused (Task 2).
3. The user's staged and unstaged work in a local path: unchanged after save, rename and delete (Task 3).
4. A local path that was moved or deleted after it was set: the workspace lists nothing with an error, and the hook tick goes on to other workspaces (Task 2).
5. A push that fails at Sync (offline, rejected): the commits stay, `ahead` counts them, the next Sync pushes them (Task 4).

---

### Task 1: Workspace settings and the folder

**Files:**
- Modify: `backend/queryview/workspaces.py`, `backend/queryview/app.py` (workspace routes), `backend/queryview/conftest.py`
- Create: `backend/queryview/migrations/versions/<rev>_workspace_folder.py`
- Test: `backend/queryview/test_workspaces.py`, `backend/queryview/test_api_workspaces.py`, `backend/queryview/test_migrations.py`
- Docs: `docs/user_guide/workspace.md`, `docs/specs/workspace.md`, `docs/specs/storage.md`

**Interfaces:**
- Produces:
  - `WorkspaceRec(id, name, remote, branch, local_path: str | None = None, subfolder: str | None = None)`
  - `workspaces.folder_base() -> Path` (`{data dir}/gitsync`, moved from `gitsync._clone_base`; the `clone_base` fixture patches it here)
  - `workspaces.root(ws: WorkspaceRec) -> Path`: `Path(ws.local_path)` or `folder_base() / str(ws.id)`
  - `workspaces.items_dir(ws: WorkspaceRec) -> Path`: `root(ws) / (ws.subfolder or "")`
  - `async workspaces.by_id(workspace_id: int) -> WorkspaceRec` (KeyError when gone)
  - `workspaces.subfolder_error(value: object) -> str | None`
  - `create_workspace(name, remote=None, branch="main", local_path=None, subfolder=None)` and the same two keywords on `update_workspace`; `list_workspaces()` entries carry both.
  - conftest fixture `local_repo(tmp_path) -> Path`: a git repo with one commit, a staged file `notes/staged.txt` and an unstaged edit to `README.md`.

- [ ] **Step 1: State the rules in the three doc pages**, each with a `req` marker: remote or local path never both; the local path is an existing directory, and inside a git work tree it must be the top; one workspace per local path; the subfolder rules; where QueryView's own folder is.

- [ ] **Step 2: Write the failing tests**

```python
def test_root_is_own_folder_or_local_path(clone_base, tmp_path):
    assert workspaces.root(WorkspaceRec(7, "a", None, "main")) == clone_base / "7"
    ws = WorkspaceRec(7, "a", None, "main", local_path=str(tmp_path), subfolder="qv/boards")
    assert workspaces.items_dir(ws) == tmp_path / "qv" / "boards"

@pytest.mark.parametrize("bad", ["/abs", "a/../b", "..", "a/.git/b", ".git", 3])
def test_subfolder_error_refuses(bad):
    assert workspaces.subfolder_error(bad)

def test_subfolder_error_accepts():
    assert workspaces.subfolder_error("qv/boards") is None and workspaces.subfolder_error(None) is None

def test_remote_and_local_path_refused(local_repo):
    with pytest.raises(WorkspaceError) as e:
        _run(workspaces.create_workspace("a", remote="https://example.internal/r.git", local_path=str(local_repo)))
    assert e.value.status == 400

def test_local_path_must_exist_and_be_repo_top(local_repo, tmp_path):
    for bad in (tmp_path / "missing", local_repo / "notes"):
        with pytest.raises(WorkspaceError):
            _run(workspaces.create_workspace("a", local_path=str(bad)))

def test_local_path_used_once(local_repo):
    _run(workspaces.create_workspace("a", local_path=str(local_repo)))
    with pytest.raises(WorkspaceError) as e:
        _run(workspaces.create_workspace("b", local_path=str(local_repo)))
    assert e.value.status == 409

def test_subfolder_holding_other_files_refused(local_repo):
    (local_repo / "qv").mkdir(); (local_repo / "qv" / "README.md").write_text("x")
    with pytest.raises(WorkspaceError):
        _run(workspaces.create_workspace("a", local_path=str(local_repo), subfolder="qv"))
```

API test: `POST /api/workspaces` and `PATCH /api/workspaces/{name}` accept `local_path` and `subfolder`; `GET /api/workspaces` returns them; the refusals above come back as `400`/`409` with the message. Migration test: after upgrade `workspaces` has both columns, nullable.

- [ ] **Step 3: Run them, expect FAIL** — `uv run --group test pytest backend/queryview/test_workspaces.py backend/queryview/test_api_workspaces.py backend/queryview/test_migrations.py`

- [ ] **Step 4: Implement.** The repo-top check is `git -C <path> rev-parse --show-toplevel` compared with the resolved path; a directory git knows nothing about is a plain folder and is accepted; a git error other than "not a git repository" (e.g. dubious ownership) is refused with git's message. The subfolder content check lists the directory on disk.

- [ ] **Step 5: Run them, expect PASS; commit** — `git commit -m "Workspace settings: local path and subfolder"`

---

### Task 2: Items are files

**Files:**
- Create: `backend/queryview/itemfiles.py`, `backend/queryview/migrations/versions/<rev>_drop_item_tables.py`
- Modify: `backend/queryview/dashboards.py`, `hooks.py`, `saved_scripts.py`, `yamlio.py`, `gitsync.py`, `hook_schedule.py`, `workspaces.py` (drop `_entity_count` and the three table clauses), `migrations/env.py`, `migrations/upgrade_query_keys.py`, `app.py`, `mcp_server.py`, `conftest.py` (`wipe_workspace_entities` empties the folders)
- Test: `backend/queryview/test_itemfiles.py` (new), `test_dashboards.py`, `test_hooks.py`, `test_saved_scripts.py`, `test_yamlio.py`, `test_hook_schedule.py`, `test_api_hooks.py`, `test_api_scripts.py`, `test_migrations.py`
- Docs: `docs/specs/storage.md`, `docs/specs/dashboard.md`, `docs/specs/hooks.md`, `docs/specs/scripts.md`, `docs/specs/export_import.md`

**Interfaces:**
- Consumes: `workspaces.by_id`, `workspaces.items_dir` (Task 1).
- Produces, in `itemfiles.py` (plain functions, no git, no database):
  - `class ItemError(ValueError)`: a broken item; its text is shown to the user.
  - `slug`, `unslug`, `name_error`: moved from `yamlio.py`, which imports them back.
  - `read(folder: Path, names: tuple[str, ...]) -> dict[str, str] | None`: the named files present; None when the folder is absent.
  - `write(folder: Path, files: dict[str, str]) -> None`: the folder holds exactly `files`.
  - `folders(parent: Path) -> list[str]`: sub-folder names, sorted, dot-names skipped; `[]` when `parent` is absent.
  - `rev(folder: Path, names: tuple[str, ...]) -> str | None`: sha256 hex over each present name and its bytes; None when absent.
  - `updated_at(folder: Path, names: tuple[str, ...]) -> int`: newest modified time, unix ms.
  - `move(src: Path, dst: Path) -> None`: a rename; a case-only change goes through `<parent>/.renaming`.
  - `twin(parent: Path, folder: str) -> str | None`: another folder differing only by case.
- Produces, in the stores (names unchanged, `workspace_id` keywords unchanged):
  - `dashboard_reldir`, `dashboard_to_files`, `dashboard_from_files`, `DASHBOARD_FILES` move from `gitsync.py` to `dashboards.py`; `hook_reldir`, `hook_to_files` to `hooks.py`; `script_reldir` to `saved_scripts.py`. `gitsync.py` imports them.
  - `get_*` return today's payload plus `rev: str`, without `commit_sha`; they raise `ItemError` for a broken item and return None for a missing one.
  - `list_*` entries are `{name, updated_at, error: str | None}` (hooks keep `every`, None when broken).
  - `all_hooks()` and `all_scripts()` walk `workspaces.list_workspaces()`; a broken hook is `{name, workspace_id, workspace, updated_at, error}`.
  - `upsert_dashboard(name, html, queries, params=None, *, workspace_id)`; `upsert_*`, `rename_*`, `delete_*` keep their errors (KeyError missing, ValueError taken) and refuse a case-only twin with ValueError.
  - Removed: the three SQLModel classes, `set_commit_sha`, `legacy_names`, every `commit_sha` parameter.
- `gitsync.py` in this task: `save*`, `rename*`, `delete*` call the store and return `{"committed": False, "sha": None}`. `sync`, `history`, `restore` raise `GitSyncError("not available", status=409)` until Tasks 4 and 5. `_merge*`, the state file, `_commit_once`, `_user_action`, `_retry_if_rejected`, `_agree*`, `_forget`, `conflicts` are deleted with their tests in `test_gitsync.py`, `test_api_gitsync.py`, `test_mcp_gitsync.py`.

- [ ] **Step 1: State it in the docs**: `storage.md` loses the three tables and gains "Workspace folder" (layout, what stays in the database, a broken item, names and case); the other pages say where each kind's files are. Mark each with `req`.

- [ ] **Step 2: Write the failing tests**

```python
# test_itemfiles.py
def test_write_then_read_holds_exactly_files(tmp_path):
    d = tmp_path / "a"
    itemfiles.write(d, {"x.txt": "1", "y.txt": "2"}); itemfiles.write(d, {"x.txt": "3"})
    assert itemfiles.read(d, ("x.txt", "y.txt")) == {"x.txt": "3"}
    assert itemfiles.read(tmp_path / "none", ("x.txt",)) is None

def test_rev_changes_with_content(tmp_path):
    d = tmp_path / "a"; itemfiles.write(d, {"x.txt": "1"}); r = itemfiles.rev(d, ("x.txt",))
    (d / "x.txt").write_text("2")
    assert r and itemfiles.rev(d, ("x.txt",)) != r and itemfiles.rev(tmp_path / "none", ("x.txt",)) is None

def test_move_case_only(tmp_path):
    itemfiles.write(tmp_path / "sales", {"x": "1"}); itemfiles.move(tmp_path / "sales", tmp_path / "Sales")
    assert itemfiles.folders(tmp_path) == ["Sales"]

def test_twin(tmp_path):
    itemfiles.write(tmp_path / "Sales", {"x": "1"})
    assert itemfiles.twin(tmp_path, "sales") == "Sales" and itemfiles.twin(tmp_path, "Sales") is None
```

```python
# test_hooks.py (the same three shapes in test_dashboards.py and test_saved_scripts.py)
def test_hook_is_files_in_the_folder(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", "async def hook():\n    return '1'\n", 60, ["TOKEN"], workspace_id=default_ws_id))
    d = clone_base / str(default_ws_id) / "hooks" / "stock"
    assert (d / "hook.py").exists() and (d / "meta.yaml").exists()
    got = _run(hooks.get_hook("stock", default_ws_id))
    assert got["every"] == 60 and got["env"] == ["TOKEN"] and got["rev"]

def test_edit_on_disk_is_what_get_returns(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", "async def hook():\n    return '1'\n", 60, [], workspace_id=default_ws_id))
    (clone_base / str(default_ws_id) / "hooks" / "stock" / "hook.py").write_text("async def hook():\n    return '2'\n")
    assert "'2'" in _run(hooks.get_hook("stock", default_ws_id))["script"]

def test_broken_hook_is_listed_with_its_error(default_ws_id, clone_base):
    d = clone_base / str(default_ws_id) / "hooks" / "stock"; d.mkdir(parents=True)
    (d / "hook.py").write_text("<<<<<<< HEAD\n"); (d / "meta.yaml").write_text("every: [")
    assert _run(hooks.list_hooks(default_ws_id))[0]["error"]
    with pytest.raises(itemfiles.ItemError):
        _run(hooks.get_hook("stock", default_ws_id))

def test_case_only_twin_refused(default_ws_id):
    _run(hooks.upsert_hook("stock", "async def hook():\n    return '1'\n", 60, [], workspace_id=default_ws_id))
    with pytest.raises(ValueError):
        _run(hooks.upsert_hook("Stock", "async def hook():\n    return '1'\n", 60, [], workspace_id=default_ws_id))
```

```python
# test_hook_schedule.py
def test_broken_hook_does_not_run_and_shows_error(default_ws_id, clone_base): ...
    # a hooks/stock folder with unparsable meta.yaml: after tick(), status() has "error" and no value
def test_missing_local_path_does_not_stop_the_tick(local_repo, default_ws_id): ...
    # workspace "b" on local_repo, folder then removed; a hook in the default workspace still runs
```

API tests: `GET /api/hooks/{name}`, `/api/scripts/{name}`, `/api/dashboards/{name}` answer `422` with the error for a broken item; the lists carry `error`. `test_yamlio.py`: a workspace export after writing files by hand holds them; an import writes files. `test_migrations.py`: after upgrade the three tables are gone.

- [ ] **Step 3: Run them, expect FAIL** — `uv run --group test pytest backend/queryview/test_itemfiles.py backend/queryview/test_hooks.py backend/queryview/test_dashboards.py backend/queryview/test_saved_scripts.py backend/queryview/test_hook_schedule.py backend/queryview/test_yamlio.py backend/queryview/test_api_hooks.py backend/queryview/test_api_scripts.py backend/queryview/test_migrations.py`

- [ ] **Step 4: Implement.** `updated_at` in `hook_schedule._due` now comes from the files, so an edit on disk reruns the hook. `upgrade_query_keys.py` walks every workspace's `dashboards/` folders and rewrites files holding old keys (`gitsync._has_old_keys` already reads files); no commit.

- [ ] **Step 5: Run them, expect PASS; also `uv run ruff check backend` and the type check; commit** — `git commit -m "Dashboards, hooks and scripts are files in the workspace folder"`

---

### Task 3: Save is a commit

**Files:**
- Modify: `backend/queryview/gitsync.py`, `backend/queryview/app.py` (save, rename, delete routes; `/api/git/status`)
- Test: `backend/queryview/test_gitsync.py`, `backend/queryview/test_api_gitsync.py`
- Docs: `docs/user_guide/gitsync.md`, `docs/specs/gitsync.md`, `docs/specs/api.md`

**Interfaces:**
- Consumes: the stores and `itemfiles.rev` (Task 2), `workspaces.root`, `items_dir`, `local_repo` (Task 1).
- Produces:
  - `async gitsync.is_repo(ws) -> bool`: `root(ws)` is the top of a git work tree.
  - `async gitsync.busy_error(ws) -> str | None`: a merge or rebase is open in the folder.
  - `save(ws, d, rev: str | None)`, `save_hook(ws, h, rev)`, `save_script(ws, s, rev)`, `rename*`, `delete*`: each returns `{"committed": bool, "sha": str | None}`. `rev` is the value the tab loaded, None for a new item.
  - `async gitsync.status(ws) -> dict`: `{"repo": bool, "remote": bool, "path": str, "ahead": int, "merging": bool, "conflicts": [{"kind", "name"}], "changed": [{"kind", "name"}]}`. `changed` is items with uncommitted changes; `conflicts` is items with unmerged paths. `GET /api/git/status` returns it; `configured` is gone.
  - `save_and_push` takes `rev` and passes it on.

- [ ] **Step 1: State it in the docs**: Save writes then commits only the item's paths; plain folder writes only; the `rev` refusal and its exact message `changed on disk, reload`; refused while a merge or rebase is open; commit identity fallback; a failed commit is a refused save with git's message.

- [ ] **Step 2: Write the failing tests**

```python
def _log(repo): return subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True).stdout.splitlines()
def _status(repo): return subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout

def test_save_in_plain_folder_only_writes(default_ws):
    out = _run(gitsync.save_script(default_ws, {"name": "top", "script": "SELECT 1"}, None))
    assert out == {"committed": False, "sha": None} and _run(saved_scripts.get_script("top", default_ws.id))

def test_save_commits_only_the_item(local_ws, local_repo):
    before = _status(local_repo)
    out = _run(gitsync.save_script(local_ws, {"name": "top", "script": "SELECT 1"}, None))
    assert out["committed"] and _log(local_repo)[0] == "store script top"
    assert _status(local_repo) == before  # staged and unstaged work untouched
    files = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=local_repo, capture_output=True, text=True).stdout.split()
    assert files == ["scripts/top/script.sql"]

def test_rename_and_delete_leave_user_work(local_ws, local_repo): ...
    # same `before == after` assertion around rename_script and delete_script; one commit each

def test_save_refused_when_changed_on_disk(local_ws, local_repo):
    _run(gitsync.save_script(local_ws, {"name": "top", "script": "SELECT 1"}, None))
    rev = _run(saved_scripts.get_script("top", local_ws.id))["rev"]
    (local_repo / "scripts" / "top" / "script.sql").write_text("SELECT 2")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save_script(local_ws, {"name": "top", "script": "SELECT 3"}, rev))
    assert e.value.status == 409 and "changed on disk, reload" in str(e.value)
    assert (local_repo / "scripts" / "top" / "script.sql").read_text() == "SELECT 2"

def test_save_refused_while_merge_open(local_ws, local_repo): ...
    # leave a conflicting `git merge` open by hand: save, rename and delete raise 409

def test_no_config_written_in_local_path(local_ws, local_repo):
    cfg = (local_repo / ".git" / "config").read_text()
    _run(gitsync.save_script(local_ws, {"name": "top", "script": "SELECT 1"}, None))
    assert (local_repo / ".git" / "config").read_text() == cfg

def test_status_reports_changed_items(local_ws, local_repo): ...
    # after a save then a hand edit: status()["changed"] == [{"kind": "script", "name": "top"}], repo True, remote False
```

`local_ws`/`default_ws` are small fixtures in `test_gitsync.py` resolving a workspace on `local_repo` and the default one. API tests: `POST /api/scripts` with a stale `rev` answers `409`; `GET /api/git/status` has the new keys.

- [ ] **Step 3: Run them, expect FAIL** — `uv run --group test pytest backend/queryview/test_gitsync.py backend/queryview/test_api_gitsync.py`

- [ ] **Step 4: Implement.** Order in a save: lock, `busy_error`, compare `rev` with `itemfiles.rev` of the folder now, store write, then in a repo `git add -A -- <paths>` and `git commit --only -m <message> -- <paths>`; nothing to commit is `committed: False`. Identity: pass `-c user.name=queryview -c user.email=queryview@localhost` only when `git config user.email` is empty. A commit that fails raises `GitSyncError(git's message, 409)` and leaves the files as written. Commit messages stay as today (`store script top`, `rename script a → b`, `delete script top`).

- [ ] **Step 5: Run them, expect PASS; commit** — `git commit -m "Save commits the item's paths and never pushes"`

---

### Task 4: Sync, the open merge, and the remote

**Files:**
- Modify: `backend/queryview/gitsync.py`, `backend/queryview/app.py` (`/api/git/sync`, new `POST /api/git/cancel`, workspace update and delete), `backend/queryview/mcp_server.py` (sync tool wording)
- Test: `backend/queryview/test_gitsync.py`, `backend/queryview/test_api_gitsync.py`, `backend/queryview/test_api_workspaces.py`
- Docs: `docs/user_guide/gitsync.md`, `docs/specs/gitsync.md`, `docs/specs/api.md`, `docs/user_guide/workspace.md`

**Interfaces:**
- Consumes: `is_repo`, `busy_error`, `status` (Task 3); the `git_env` fixture.
- Produces:
  - `async gitsync.sync(ws) -> dict`: `{"merged": bool, "pushed": bool, "conflicts": [{"kind", "name"}]}`. Raises `GitSyncError(409)` for a workspace with no remote or with a local path, with a merge already open, or with uncommitted item changes (the message names the items).
  - `async gitsync.cancel_sync(ws) -> None`: `git merge --abort`; `409` when no merge is open.
  - `async gitsync.attach_remote(ws) -> dict`: called when a remote is set or changed. Makes the folder a repo if it is not, commits what is there (`import workspace`), sets `origin`, then `sync`.
  - `gitsync.forget(workspace_id)` removes QueryView's own folder; called only when a workspace is deleted, never for a local path. Changing or clearing a remote no longer calls it.

- [ ] **Step 1: State it in the docs**: Sync is fetch, merge, push for the whole folder; the conflict is the open merge; saves wait; Cancel sync; a failed push keeps the commits; setting a remote on a folder with items; changing or clearing a remote; deleting a workspace.

- [ ] **Step 2: Write the failing tests** (two workspaces on one bare remote stand for two machines)

```python
def test_sync_merges_edits_to_different_items(ws_a, ws_b):
    _run(gitsync.save_script(ws_a, {"name": "one", "script": "SELECT 1"}, None)); _run(gitsync.sync(ws_a))
    _run(gitsync.sync(ws_b)); _run(gitsync.save_script(ws_b, {"name": "two", "script": "SELECT 2"}, None))
    out = _run(gitsync.sync(ws_b)); _run(gitsync.sync(ws_a))
    assert out["pushed"] and not out["conflicts"]
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_a.id))] == ["one", "two"]

def test_both_changed_leaves_merge_open(ws_a, ws_b):
    ...  # both save script "one" with different SQL; a syncs; b syncs
    assert out["conflicts"] == [{"kind": "script", "name": "one"}] and not out["pushed"]
    st = _run(gitsync.status(ws_b))
    assert st["merging"] and st["conflicts"] == [{"kind": "script", "name": "one"}]
    with pytest.raises(GitSyncError):
        _run(gitsync.save_script(ws_b, {"name": "other", "script": "SELECT 9"}, None))
    assert _run(saved_scripts.list_scripts(ws_b.id))[0]["error"]  # in conflict, not opened

def test_cancel_sync_puts_files_back(ws_a, ws_b):
    ...  # the conflict above, then
    _run(gitsync.cancel_sync(ws_b))
    assert not _run(gitsync.status(ws_b))["merging"]
    assert _run(saved_scripts.get_script("one", ws_b.id))["script"] == "SELECT b"

def test_resolving_in_the_folder_clears_the_conflict(ws_a, ws_b): ...
    # write the file, `git add`, `git commit` by hand in ws_b's folder: status has no conflicts; the next sync pushes

def test_sync_refused_with_uncommitted_changes(ws_a): ...
    # a hand edit to an item's file: 409 naming it

def test_failed_push_keeps_commits(ws_a, git_env):
    _run(gitsync.save_script(ws_a, {"name": "one", "script": "SELECT 1"}, None))
    ...  # make the bare remote unreachable (rename its directory)
    with pytest.raises(GitSyncError): _run(gitsync.sync(ws_a))
    assert _run(gitsync.status(ws_a))["ahead"] == 1
    ...  # put the remote back
    assert _run(gitsync.sync(ws_a))["pushed"] and _run(gitsync.status(ws_a))["ahead"] == 0

def test_sync_refused_for_plain_folder_and_local_path(default_ws, local_ws): ...  # both 409

def test_setting_a_remote_keeps_existing_items(default_ws, git_env): ...
    # a script saved in the plain folder, then the remote is set: the script is committed and pushed

def test_clearing_the_remote_keeps_folder_and_history(ws_a): ...
def test_deleting_a_workspace_removes_own_folder_not_local_path(local_ws, local_repo): ...
```

API tests: `POST /api/git/cancel` answers `409` with no merge open and `200` after one; `POST /api/git/sync` returns the new shape.

- [ ] **Step 3: Run them, expect FAIL** — `uv run --group test pytest backend/queryview/test_gitsync.py backend/queryview/test_api_gitsync.py backend/queryview/test_api_workspaces.py`

- [ ] **Step 4: Implement.** Sync: `git fetch origin`, then `git merge origin/<branch>` (with `--allow-unrelated-histories` only inside `attach_remote`), then `git push origin HEAD:<branch>`. A merge that exits with conflicts is left as it is and reported; nothing is reset. An empty remote skips the merge and pushes. `conflicts` comes from `git diff --name-only --diff-filter=U`, mapped to items by path. A store read of an item with unmerged paths raises `ItemError("in conflict")`.

- [ ] **Step 5: Run them, expect PASS; commit** — `git commit -m "Sync is fetch, merge and push; a conflict is the open merge"`

---

### Task 5: History and restore

**Files:**
- Modify: `backend/queryview/gitsync.py`, `backend/queryview/app.py`, `backend/queryview/mcp_server.py`
- Test: `backend/queryview/test_gitsync.py`, `backend/queryview/test_api_gitsync.py`, `backend/queryview/test_mcp_gitsync.py`
- Docs: `docs/user_guide/gitsync.md`, `docs/specs/gitsync.md`, `docs/specs/mcp.md`

**Interfaces:**
- Produces: `history(ws, kind, name, before=None, limit=10)` with today's result shape, from `git log` of the dashboard's folder at `HEAD`; `restore(ws, kind, name, ref=None) -> {"restored": True, "sha": str}`, `ref` defaulting to `HEAD`. Both `409` in a plain folder; restore also `409` while a merge is open. `kind` is `dashboard` only, as today.

- [ ] **Step 1: State it in the docs**: restore overwrites the dashboard's files with the chosen commit's and makes no commit; it works in a local path too; no fetch.

- [ ] **Step 2: Write the failing tests**

```python
def test_restore_writes_files_and_makes_no_commit(local_ws, local_repo):
    ...  # save dashboard "sales" twice (html "v1" then "v2"); first = sha of the first commit
    n = len(_log(local_repo))
    out = _run(gitsync.restore(local_ws, "dashboard", "sales", first))
    assert out["restored"] and len(_log(local_repo)) == n
    assert "v1" in _run(get_dashboard("sales", local_ws.id))["html"]
    assert _run(gitsync.status(local_ws))["changed"] == [{"kind": "dashboard", "name": "sales"}]

def test_history_lists_the_dashboards_commits(local_ws): ...   # two revisions, newest first
def test_history_and_restore_refused_in_plain_folder(default_ws): ...  # 409
def test_restore_brings_back_a_deleted_dashboard(local_ws): ...
```

- [ ] **Step 3: Run them, expect FAIL.**
- [ ] **Step 4: Implement** with `git show <sha>:<path>` per file, parsed fully before anything is written (today's "both required files or nothing" rule stays).
- [ ] **Step 5: Run them, expect PASS; commit** — `git commit -m "History and restore read the folder's own repo"`

---

### Task 6: The UI

**Files:**
- Modify: `frontend/src/app/gitsync.ts`, `frontend/src/app/controls/WorkspaceSwitcher.tsx`, `frontend/src/app/DashboardView.tsx`, the hooks and scripts panels that save, and the Manage panel form
- Test: `frontend/src/app/gitsync.test.ts`, `e2e/workspaces.spec.ts`, `e2e/dashboard.spec.ts`, `e2e/scripts.spec.ts`, `e2e/hooks.spec.ts`, `e2e/acceptance.spec.ts`
- Docs: `docs/user_guide/gitsync.md`, `workspace.md`, `dashboard.md`, `scripts.md`, `hooks.md`

**Interfaces:**
- Consumes: `GET /api/git/status` (Task 3), `POST /api/git/sync`, `POST /api/git/cancel` (Task 4), `rev` on item payloads and save bodies, `error` on list entries (Task 2).
- Produces: `gitState(workspace): Promise<GitState>` replacing `gitStatus` and `gitConflicts`, with `type GitState = { repo: boolean; remote: boolean; path: string; ahead: number; merging: boolean; conflicts: GitItem[]; changed: GitItem[] }`; `gitCancelSync(workspace)`.

- [ ] **Step 1: State what the user sees in the guide pages**: the two Manage fields (**Local path**, **Subfolder**); **Sync** only with a remote; the unsynced mark with the count of commits waiting; the conflict notice naming the items and the folder path, with the text `Ask your agent to resolve the git conflict in this folder.` and **Cancel sync**; history and restore hidden in a plain folder; a broken or conflicted item shown with its error and not opened; the `changed on disk, reload` message on save. The "not in git" tag becomes "not committed", from `changed`.

- [ ] **Step 2: Write the failing tests.** Vitest: a pure helper `conflictNotice(state)` returns null without a merge and the item names and path with one. Playwright (`data-testid`s `ws-local-path`, `ws-subfolder`, `git-conflict-notice`, `git-cancel-sync`, `git-unsynced`, `item-error`):
  - a workspace created with a local path saves a script, and the folder holds `scripts/<name>/script.sql`;
  - two workspaces on one remote edit the same script; after Sync the notice shows the folder path, Save is refused, **Cancel sync** clears the notice;
  - a script edited on disk while open in a tab: Save shows `changed on disk, reload`.

- [ ] **Step 3: Run them, expect FAIL** — `npm test -w frontend -- gitsync` and `npx playwright test e2e/workspaces.spec.ts e2e/scripts.spec.ts --trace off`
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run them, expect PASS, plus the type check and lint; commit** — `git commit -m "UI: local path, subfolder, unsynced mark and the conflict notice"`

---

### Task 7: The viewer server's subfolder

**Files:**
- Modify: `backend/queryview/server/config.py`, `backend/queryview/server/repo.py`, `backend/queryview/gitsync.py` (`_repo_entities` takes the prefix)
- Test: `backend/queryview/server/test_config.py`, `backend/queryview/server/test_repo.py`, `backend/queryview/server/test_main.py`
- Docs: `docs/user_guide/viewer_server.md`, `docs/specs/viewer_server.md`

**Interfaces:**
- Consumes: `workspaces.subfolder_error` (Task 1).
- Produces: `git.subfolder` in `server.yaml` (optional string); `Repo(remote, branch, subfolder=None)`.

- [ ] **Step 1: State it in the two pages.**
- [ ] **Step 2: Write the failing tests**: a repo whose dashboards are under `qv/dashboards/` is shown with `git.subfolder: qv` and shows nothing without it; `git.subfolder: ../x` and `git.subfolder: 3` are a `ConfigError`.
- [ ] **Step 3: Run them, expect FAIL.**
- [ ] **Step 4: Implement.** The server keeps its own clone and its reset-free read of the branch head; only the path prefix is new.
- [ ] **Step 5: Run them, expect PASS; commit** — `git commit -m "Viewer server: git.subfolder"`

---

### Task 8: Changelog and clean-up

**Files:**
- Modify: `CHANGELOG.md`, `docs/user_guide/export_import.md`, `CONTRIBUTING.md` if it names the removed tables or the state file
- Delete: `docs/superpowers/specs/2026-12-27-workspace-folder-design.md`, this plan

- [ ] **Step 1:** Under **Unreleased** add a **Changed** entry opening with `**Breaking:**`: dashboards, saved scripts and hooks are files in the workspace's folder; the database no longer holds them; before upgrading, export each workspace to YAML and import it after; Save commits and no longer pushes; Sync pulls and pushes. Add the **Added** lines for local path, subfolder and `git.subfolder`. The release that carries this is `0.2.0`.
- [ ] **Step 2:** In `export_import.md` add the upgrade steps as a short section with a `req` marker proved by the existing export and import tests.
- [ ] **Step 3:** `grep -rn "commit_sha\|sync.json\|_clone_base\|configured" backend frontend docs` and remove what is left.
- [ ] **Step 4:** `uv run python scripts/vmodel_check.py --strict` exits 0.
- [ ] **Step 5:** Delete the design and this plan, fix links to them, commit — `git commit -m "Changelog for the folder store; remove its design and plan"` — push, and wait for CI.
