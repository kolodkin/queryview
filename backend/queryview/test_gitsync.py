"""Git for a workspace's folder: Save is a commit of the item's own paths,
in a temp repo of the user's with staged and unstaged work that must survive."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from pathlib import Path

import pytest

from queryview import gitrun, gitsync, hooks, itemfiles, mcp_server, saved_scripts, workspaces, yamlio
from queryview.dashboards import (
    DASHBOARD,
    dashboard_from_files,
    dashboard_reldir,
    dashboard_to_files,
    get_dashboard,
    list_dashboards,
)
from queryview.errors import StatusError
from queryview.gitsync import GitSyncError
from queryview.itemfiles import ItemError
from queryview.workspaces import DEFAULT_WORKSPACE, WorkspaceRec


def _run(coro):
    return asyncio.run(coro)


def _out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def _log(repo: Path) -> list[str]:
    return _out(repo, "log", "--format=%s").splitlines()


def _status(repo: Path) -> str:
    return _out(repo, "status", "--porcelain")


def _committed_files(repo: Path) -> list[str]:
    return _out(repo, "show", "--name-only", "--no-renames", "--format=", "HEAD").split()


@pytest.fixture
def default_ws() -> WorkspaceRec:
    return _run(workspaces.resolve(DEFAULT_WORKSPACE))


@pytest.fixture
def local_ws(local_repo):
    """A workspace on the user's repo, with its staged and unstaged work."""
    _run(workspaces.create_workspace("gs-local", local_path=str(local_repo)))
    yield _run(workspaces.resolve("gs-local"))
    for kind in workspaces.ITEM_FOLDERS:
        subprocess.run(["rm", "-rf", str(local_repo / kind)], check=True)
    _run(workspaces.delete_workspace("gs-local"))


_SCRIPT = {"name": "top", "script": "SELECT 1"}
_HOOK = {"name": "stock", "script": "async def hook():\n    return '1'\n", "every": 60, "env": []}
_BOARD = {"name": "Sales", "html": "<p>v1</p>", "queries": {"q": "SELECT 1"}, "params": []}


# req: gitsync, repo, plain
def test_save_in_plain_folder_only_writes(default_ws):
    assert _run(gitsync.is_repo(default_ws)) is False
    out = _run(gitsync.save(default_ws, saved_scripts.SCRIPT, _SCRIPT))
    assert (out["committed"], out["sha"]) == (False, None) and out["rev"]
    assert _run(saved_scripts.get_script("top", default_ws.id))
    assert _run(gitsync.rename(default_ws, saved_scripts.SCRIPT, "top", "top2")) == {"committed": False, "sha": None}
    assert _run(gitsync.delete(default_ws, saved_scripts.SCRIPT, "top2")) == {"committed": False, "sha": None}


# req: gitsync, commit, own paths
def test_save_commits_only_the_item(local_ws, local_repo):
    assert _run(gitsync.is_repo(local_ws)) is True
    before = _status(local_repo)
    out = _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    assert out["committed"] and out["sha"] == _out(local_repo, "rev-parse", "HEAD").strip()
    assert _log(local_repo)[0] == "store script top"
    assert _status(local_repo) == before  # staged and unstaged work untouched
    assert _committed_files(local_repo) == ["scripts/top/script.sql"]


# req: gitsync, commit, own paths
# req: gitsync, commit, rename, moved
# req: gitsync, commit, removed
def test_rename_and_delete_leave_user_work(local_ws, local_repo):
    _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    before = _status(local_repo)
    assert _run(gitsync.rename(local_ws, saved_scripts.SCRIPT, "top", "Top"))["committed"]  # a change of case alone
    assert _log(local_repo)[0] == "rename script top → Top"
    assert sorted(_committed_files(local_repo)) == ["scripts/Top/script.sql", "scripts/top/script.sql"]
    assert _run(gitsync.delete(local_ws, saved_scripts.SCRIPT, "Top"))["committed"]
    assert _log(local_repo)[0] == "delete script Top" and not (local_repo / "scripts" / "Top").exists()
    assert _status(local_repo) == before
    assert len(_log(local_repo)) == 4  # start, store, rename, delete


# req: gitsync, commit, dashboard, unchanged
def test_save_that_changes_nothing_makes_no_commit(local_ws, local_repo):
    _run(gitsync.save(local_ws, DASHBOARD, _BOARD))
    n = len(_log(local_repo))
    assert _run(gitsync.save(local_ws, DASHBOARD, _BOARD))["committed"] is False
    assert len(_log(local_repo)) == n


# req: gitsync, commit, own paths
def test_hook_and_dashboard_commit_their_folders(local_ws, local_repo):
    _run(gitsync.save(local_ws, hooks.HOOK, _HOOK))
    assert sorted(_committed_files(local_repo)) == ["hooks/stock/hook.py", "hooks/stock/meta.yaml"]
    _run(gitsync.save(local_ws, DASHBOARD, _BOARD))
    assert sorted(_committed_files(local_repo)) == ["dashboards/Sales/dashboard.html", "dashboards/Sales/queries.yaml"]
    assert _run(gitsync.rename(local_ws, DASHBOARD, "Sales", "Sales EU"))["committed"]
    assert _run(gitsync.delete(local_ws, DASHBOARD, "Sales EU"))["committed"]
    assert _run(gitsync.rename(local_ws, hooks.HOOK, "stock", "stock2"))["committed"]
    assert _run(gitsync.delete(local_ws, hooks.HOOK, "stock2"))["committed"]


# req: gitsync, commit, own paths
def test_subfolder_is_where_the_items_are_committed(local_repo):
    _run(workspaces.create_workspace("gs-sub", local_path=str(local_repo), subfolder="qv/boards"))
    try:
        ws = _run(workspaces.resolve("gs-sub"))
        before = _status(local_repo)
        assert _run(gitsync.save(ws, saved_scripts.SCRIPT, _SCRIPT))["committed"]
        assert _committed_files(local_repo) == ["qv/boards/scripts/top/script.sql"]
        assert _status(local_repo) == before
        assert _run(gitsync.status(ws))["changed"] == []
        _run(gitsync.delete(ws, saved_scripts.SCRIPT, "top"))
    finally:
        _run(workspaces.delete_workspace("gs-sub"))


# req: gitsync, commit, changed on disk, rev
def test_save_refused_when_changed_on_disk(local_ws, local_repo):
    _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    rev = (_run(saved_scripts.get_script("top", local_ws.id)) or {})["rev"]
    f = local_repo / "scripts" / "top" / "script.sql"
    f.write_text("SELECT 2")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, {"name": "top", "script": "SELECT 3"}, rev))
    assert e.value.status == 409 and "changed on disk, reload" in str(e.value)
    assert f.read_text() == "SELECT 2"
    # A new item's rev is None: one that appeared meanwhile is refused too.
    with pytest.raises(GitSyncError):
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, {"name": "top", "script": "SELECT 3"}, None))
    now = (_run(saved_scripts.get_script("top", local_ws.id)) or {})["rev"]
    assert _run(gitsync.save(local_ws, saved_scripts.SCRIPT, {"name": "top", "script": "SELECT 3"}, now))["committed"]


def _open_merge(repo: Path) -> None:
    """Leave a conflicting merge open in `repo`, on a file of the user's."""
    _out(repo, "stash", "--include-untracked")
    _out(repo, "checkout", "-q", "-b", "other")
    (repo / "README.md").write_text("theirs\n")
    _out(repo, "commit", "-qam", "theirs")
    _out(repo, "checkout", "-q", "main")
    (repo / "README.md").write_text("ours\n")
    _out(repo, "commit", "-qam", "ours")
    subprocess.run(["git", "merge", "other"], cwd=repo, capture_output=True, check=False)


# req: gitsync, commit, busy
def test_save_refused_while_merge_open(local_ws, local_repo):
    _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    _open_merge(local_repo)
    assert "merge" in (_run(gitsync.busy_error(local_ws)) or "")
    for op in (
        gitsync.save(local_ws, saved_scripts.SCRIPT, {"name": "other", "script": "SELECT 9"}),
        gitsync.rename(local_ws, saved_scripts.SCRIPT, "top", "top2"),
        gitsync.delete(local_ws, saved_scripts.SCRIPT, "top"),
    ):
        with pytest.raises(GitSyncError) as e:
            _run(op)
        assert e.value.status == 409
    assert _run(saved_scripts.list_scripts(local_ws.id))[0]["name"] == "top"
    _out(local_repo, "merge", "--abort")
    assert _run(gitsync.busy_error(local_ws)) is None


# req: gitsync, commit, identity
def test_no_config_written_and_identity_falls_back(local_ws, local_repo, monkeypatch, tmp_path):
    _out(local_repo, "config", "--unset", "user.email")
    _out(local_repo, "config", "--unset", "user.name")
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))  # no global identity either
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    cfg = (local_repo / ".git" / "config").read_text()
    assert _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))["committed"]
    assert (local_repo / ".git" / "config").read_text() == cfg
    assert _out(local_repo, "log", "-1", "--format=%an <%ae>").strip() == "queryview <queryview@localhost>"


# req: gitsync, commit, identity
def test_the_repos_own_identity_signs_the_commit(local_ws, local_repo):
    _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    assert _out(local_repo, "log", "-1", "--format=%an <%ae>").strip() == "dev <dev@example.internal>"


# req: gitsync, commit, refused by git
def test_a_commit_the_repos_hook_refuses_is_a_refused_save(local_ws, local_repo):
    hook = local_repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'no commits on fridays' >&2\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    assert e.value.status == 409 and "no commits on fridays" in str(e.value)
    assert (local_repo / "scripts" / "top" / "script.sql").read_text() == "SELECT 1"  # left as written


# req: gitsync, status, api
def test_status_reports_changed_items(local_ws, local_repo, default_ws):
    _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _SCRIPT))
    _run(gitsync.save(local_ws, DASHBOARD, _BOARD))
    assert _run(gitsync.status(local_ws)) == {
        "repo": True,
        "remote": False,
        "path": str(local_repo),
        "ahead": 0,
        "merging": False,
        "conflicts": [],
        "changed": [],
        "error": None,
    }
    (local_repo / "scripts" / "top" / "script.sql").write_text("SELECT 2")
    (local_repo / "dashboards" / "Sales" / "dashboard.html").write_text("<p>v2</p>")
    assert _run(gitsync.status(local_ws))["changed"] == [
        {"kind": "dashboard", "name": "Sales"},
        {"kind": "script", "name": "top"},
    ]
    plain = _run(gitsync.status(default_ws))
    assert plain["repo"] is False and plain["changed"] == [] and plain["path"] == str(workspaces.root(default_ws))


# req: gitsync, commit, rename, taken
def test_rename_to_taken_name_is_409_and_missing_is_404(local_ws):
    _run(gitsync.save(local_ws, DASHBOARD, _BOARD))
    _run(gitsync.save(local_ws, DASHBOARD, {**_BOARD, "name": "Other"}))
    with pytest.raises(ItemError) as e:
        _run(gitsync.rename(local_ws, DASHBOARD, "Sales", "Other"))
    assert e.value.status == 409
    with pytest.raises(ItemError) as e:
        _run(gitsync.rename(local_ws, DASHBOARD, "nope", "x"))
    assert e.value.status == 404
    with pytest.raises(ItemError) as e:
        _run(gitsync.delete(local_ws, DASHBOARD, "nope"))
    assert e.value.status == 404


# req: gitsync, layout, too long, checked
# req: gitsync, layout, case twin, checked
def test_save_refuses_a_case_twin_and_an_overlong_name(default_ws):
    _run(gitsync.save(default_ws, DASHBOARD, _BOARD))
    with pytest.raises(ItemError) as e:
        _run(gitsync.save(default_ws, DASHBOARD, {**_BOARD, "name": "sales"}))
    assert e.value.status == 409 and "letter case" in str(e.value)
    _run(gitsync.save(default_ws, DASHBOARD, {**_BOARD, "name": "other"}))
    with pytest.raises(ItemError) as e:
        _run(gitsync.rename(default_ws, DASHBOARD, "other", "sales"))
    assert e.value.status == 409
    with pytest.raises(ItemError) as e:
        _run(gitsync.save(default_ws, DASHBOARD, {**_BOARD, "name": "x" * 300}))
    assert e.value.status == 400
    with pytest.raises(ItemError) as e:
        _run(gitsync.rename(default_ws, DASHBOARD, "Sales", "y" * 300))
    assert e.value.status == 400
    assert _run(get_dashboard("Sales", default_ws.id))


# --- Sync: two workspaces on one bare remote stand for two machines ----------


@pytest.fixture
def ws_a(git_env) -> WorkspaceRec:
    return _run(workspaces.resolve(DEFAULT_WORKSPACE))


@pytest.fixture
def ws_b(git_env):
    _run(workspaces.create_workspace("gs-b", remote=str(git_env)))
    ws = _run(workspaces.resolve("gs-b"))
    yield ws
    gitsync.forget(ws.id)
    _run(workspaces.delete_workspace("gs-b"))


def _script(name: str, sql: str) -> dict[str, str]:
    return {"name": name, "script": sql}


def _text(ws: WorkspaceRec, name: str) -> str:
    return (_run(saved_scripts.get_script(name, ws.id)) or {})["script"]


def _conflict(ws_a: WorkspaceRec, ws_b: WorkspaceRec) -> dict:
    """Both save script `one` with different text; a syncs, then b."""
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT a")))
    _run(gitsync.sync(ws_a))
    _run(gitsync.sync(ws_b))
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT a2")))
    _run(gitsync.sync(ws_a))
    _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("one", "SELECT b")))
    return _run(gitsync.sync(ws_b))


# req: gitsync, sync, whole folder
def test_sync_merges_edits_to_different_items(ws_a, ws_b):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    first = _run(gitsync.sync(ws_a))
    assert first == {"merged": False, "pushed": True, "conflicts": []}
    assert _run(gitsync.sync(ws_b))["merged"]
    _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("two", "SELECT 2")))
    _run(gitsync.save(ws_b, hooks.HOOK, _HOOK))
    out = _run(gitsync.sync(ws_b))
    assert out["pushed"] and not out["conflicts"]
    assert _run(gitsync.sync(ws_a)) == {"merged": True, "pushed": False, "conflicts": []}
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_a.id))] == ["one", "two"]
    assert [h["name"] for h in _run(hooks.list_hooks(ws_a.id))] == ["stock"]
    assert _run(gitsync.sync(ws_a)) == {"merged": False, "pushed": False, "conflicts": []}


# req: gitsync, sync, unrelated
def test_a_remote_that_shares_no_history_is_refused(ws_a, ws_b):
    _run(gitsync.attach_remote(ws_b))  # an empty remote: b is a repo with no commit
    _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("two", "SELECT 2")))  # b's first commit
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    _run(gitsync.sync(ws_a))  # a's first commit reaches the remote
    with pytest.raises(GitSyncError, match="shares no history") as e:
        _run(gitsync.sync(ws_b))
    assert e.value.status == 409 and not _run(gitsync.status(ws_b))["merging"]
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_b.id))] == ["two"]
    out = _run(gitsync.attach_remote(ws_b, join=True))  # entering the remote, confirmed, joins them
    assert out["merged"] and out["pushed"]
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_b.id))] == ["one", "two"]


# req: gitsync, sync, conflict, open merge
# req: gitsync, sync, conflict, item
def test_both_changed_leaves_merge_open(ws_a, ws_b):
    out = _conflict(ws_a, ws_b)
    assert out == {"merged": False, "pushed": False, "conflicts": [{"kind": "script", "name": "one"}]}
    st = _run(gitsync.status(ws_b))
    assert st["merging"] and st["conflicts"] == [{"kind": "script", "name": "one"}] and st["changed"] == []
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("other", "SELECT 9")))
    assert e.value.status == 409
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.sync(ws_b))
    assert e.value.status == 409
    assert _run(saved_scripts.list_scripts(ws_b.id))[0]["error"] == "in conflict"  # not opened


# req: gitsync, sync, cancel
def test_cancel_sync_puts_files_back(ws_a, ws_b):
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.cancel_sync(ws_b))
    assert e.value.status == 409
    _conflict(ws_a, ws_b)
    _run(gitsync.cancel_sync(ws_b))
    assert not _run(gitsync.status(ws_b))["merging"]
    assert _text(ws_b, "one") == "SELECT b"


# req: gitsync, sync, conflict, resolved
def test_resolving_in_the_folder_clears_the_conflict(ws_a, ws_b):
    _conflict(ws_a, ws_b)
    root = workspaces.root(ws_b)
    (root / "scripts" / "one" / "script.sql").write_text("SELECT both")
    _out(root, "add", "scripts/one/script.sql")
    _out(root, "-c", "user.name=agent", "-c", "user.email=agent@example.internal", "commit", "-qm", "resolve")
    st = _run(gitsync.status(ws_b))
    assert not st["merging"] and st["conflicts"] == [] and st["ahead"] == 2  # b's save and the merge
    assert _run(gitsync.sync(ws_b))["pushed"]
    _run(gitsync.sync(ws_a))
    assert _text(ws_a, "one") == "SELECT both"


# req: gitsync, sync, uncommitted
def test_sync_refused_with_uncommitted_changes(ws_a):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    (workspaces.root(ws_a) / "scripts" / "one" / "script.sql").write_text("SELECT 2")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.sync(ws_a))
    assert e.value.status == 409 and "script one" in str(e.value)
    assert _text(ws_a, "one") == "SELECT 2"


# req: gitsync, sync, push failed
def test_failed_push_keeps_commits(ws_a, git_env):
    _run(gitsync.sync(ws_a))
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    away = git_env.with_name("away.git")
    git_env.rename(away)
    with pytest.raises(GitSyncError):
        _run(gitsync.sync(ws_a))
    assert _run(gitsync.status(ws_a))["ahead"] == 1
    away.rename(git_env)
    assert _run(gitsync.sync(ws_a))["pushed"] and _run(gitsync.status(ws_a))["ahead"] == 0


# req: gitsync, sync, own folder
def test_sync_refused_for_plain_folder_and_local_path(default_ws, local_ws, local_repo):
    for ws in (default_ws, local_ws):
        with pytest.raises(GitSyncError) as e:
            _run(gitsync.sync(ws))
        assert e.value.status == 409
    assert not (local_repo / ".git" / "FETCH_HEAD").exists()


# req: gitsync, remote, set, items kept
def test_setting_a_remote_keeps_existing_items(default_ws, git_env):
    ws = _run(workspaces.resolve(DEFAULT_WORKSPACE))
    _run(workspaces.update_workspace(DEFAULT_WORKSPACE, remote=None))
    _run(gitsync.save(default_ws, saved_scripts.SCRIPT, _script("mine", "SELECT 1")))  # a plain folder: no commit
    _run(workspaces.update_workspace(DEFAULT_WORKSPACE, remote=str(git_env)))
    out = _run(gitsync.attach_remote(ws))
    assert out["pushed"] and _log(workspaces.root(ws))[0] == "import workspace"
    assert "scripts/mine/script.sql" in _out(git_env, "ls-tree", "-r", "--name-only", "main")


# req: gitsync, remote, set, items kept
def test_a_remote_with_content_is_merged_into_existing_items(ws_a, ws_b):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("theirs", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("mine", "SELECT 2")))  # b: a plain folder so far
    out = _run(gitsync.attach_remote(ws_b, join=True))
    assert out["merged"] and out["pushed"]
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_b.id))] == ["mine", "theirs"]


# req: gitsync, remote, set, unrelated
def test_entering_an_unrelated_remote_asks_before_joining(ws_a, ws_b, git_env):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("theirs", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    _run(gitsync.save(ws_b, saved_scripts.SCRIPT, _script("mine", "SELECT 2")))  # b: a plain folder so far
    with pytest.raises(gitsync.UnrelatedRemote) as e:
        _run(gitsync.attach_remote(ws_b))
    assert e.value.status == 409 and not _run(gitsync.status(ws_b))["merging"]
    assert [s["name"] for s in _run(saved_scripts.list_scripts(ws_b.id))] == ["mine"]
    assert "scripts/mine/script.sql" not in _out(git_env, "ls-tree", "-r", "--name-only", "main")


# req: gitsync, remote, set, unrelated
def test_entering_a_remote_an_empty_workspace_can_follow_does_not_ask(ws_a, ws_b):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("theirs", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    assert _run(gitsync.attach_remote(ws_b)) == {"merged": True, "pushed": False, "conflicts": []}


# req: gitsync, remote, changed, folder kept
def test_clearing_the_remote_keeps_folder_and_history(ws_a):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    _run(workspaces.update_workspace(DEFAULT_WORKSPACE, remote=None))
    ws = _run(workspaces.resolve(DEFAULT_WORKSPACE))
    assert _text(ws, "one") == "SELECT 1" and _log(workspaces.root(ws)) == ["import workspace"]
    assert _run(gitsync.save(ws, saved_scripts.SCRIPT, _script("one", "SELECT 2")))["committed"]  # still a repo
    st = _run(gitsync.status(ws))
    assert st["repo"] and not st["remote"] and st["ahead"] == 0


# req: gitsync, remote, changed, pushed
def test_a_new_empty_remote_gets_the_folders_commits(ws_a, git_env, tmp_path):
    _run(gitsync.save(ws_a, saved_scripts.SCRIPT, _script("one", "SELECT 1")))
    _run(gitsync.sync(ws_a))
    other = tmp_path / "other.git"
    _out(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    _run(workspaces.update_workspace(DEFAULT_WORKSPACE, remote=str(other)))
    ws = _run(workspaces.resolve(DEFAULT_WORKSPACE))
    assert _run(gitsync.status(ws))["ahead"] == 0  # not yet fetched: the old remote's head still stands
    assert _run(gitsync.attach_remote(ws))["pushed"]
    assert "scripts/one/script.sql" in _out(other, "ls-tree", "-r", "--name-only", "main")


# req: gitsync, sync, cancel, own folder
def test_cancel_sync_leaves_a_merge_in_a_local_path(local_ws, local_repo):
    _open_merge(local_repo)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.cancel_sync(local_ws))
    assert e.value.status == 409 and (local_repo / ".git" / "MERGE_HEAD").exists()
    _out(local_repo, "merge", "--abort")


# req: gitsync, remote, deleted, own folder
def test_deleting_a_workspace_removes_own_folder_not_local_path(local_ws, local_repo, ws_b):
    own = workspaces.root(ws_b)
    _run(gitsync.sync(ws_b))
    assert own.is_dir()
    gitsync.forget(ws_b.id)
    assert not own.exists()
    gitsync.forget(local_ws.id)
    assert (local_repo / ".git").is_dir() and (local_repo / "README.md").exists()


# --- History and restore -----------------------------------------------------


def _board(html: str, name: str = "sales") -> dict:
    return {"name": name, "html": html, "queries": {"q": "SELECT 1"}, "params": []}


def _html(ws: WorkspaceRec, name: str = "sales") -> str:
    return (_run(get_dashboard(name, ws.id)) or {})["html"]


# req: gitsync, restore, pick, files
def test_restore_writes_files_and_makes_no_commit(local_ws, local_repo):
    first = _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))["sha"]
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v2</p>")))
    n, before = len(_log(local_repo)), _status(local_repo)
    out = _run(gitsync.restore(local_ws, "dashboard", "sales", first))
    assert out == {"restored": True, "sha": first} and len(_log(local_repo)) == n
    assert _html(local_ws) == "<p>v1</p>"
    assert _run(gitsync.status(local_ws))["changed"] == [{"kind": "dashboard", "name": "sales"}]
    assert sorted(_status(local_repo).splitlines()) == sorted(
        [*before.splitlines(), " M dashboards/sales/dashboard.html"]
    )
    assert _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))["committed"]  # a later Save commits it


# req: gitsync, restore, pick, head
def test_restore_without_a_ref_reads_head(local_ws, local_repo):
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))
    (local_repo / "dashboards" / "sales" / "dashboard.html").write_text("<p>edited</p>")
    out = _run(gitsync.restore(local_ws, "dashboard", "sales"))
    assert out["sha"] == _out(local_repo, "rev-parse", "HEAD").strip() and _html(local_ws) == "<p>v1</p>"
    assert not (local_repo / ".git" / "FETCH_HEAD").exists()


# req: gitsync, restore, list, own
# req: gitsync, restore, list, unknown
def test_history_lists_the_dashboards_commits(local_ws):
    assert _run(gitsync.history(local_ws, "dashboard", "sales")) == {"revisions": [], "has_more": False}
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>other</p>", "other")))
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v2</p>")))
    page = _run(gitsync.history(local_ws, "dashboard", "sales", limit=1))
    assert [r["message"] for r in page["revisions"]] == ["store dashboard sales"] and page["has_more"]
    assert isinstance(page["revisions"][0]["date"], int)
    older = _run(gitsync.history(local_ws, "dashboard", "sales", before=page["revisions"][0]["sha"]))
    assert len(older["revisions"]) == 1 and not older["has_more"]
    assert older["revisions"][0]["sha"] != page["revisions"][0]["sha"]
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.history(local_ws, "dashboard", "sales", before="nope"))
    assert e.value.status == 404


# req: gitsync, restore, plain
def test_history_and_restore_refused_in_plain_folder(default_ws, local_ws, local_repo):
    for op in (gitsync.history(default_ws, "dashboard", "sales"), gitsync.restore(default_ws, "dashboard", "sales")):
        with pytest.raises(GitSyncError) as e:
            _run(op)
        assert e.value.status == 409
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))
    _open_merge(local_repo)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(local_ws, "dashboard", "sales"))
    assert e.value.status == 409
    assert _run(gitsync.history(local_ws, "dashboard", "sales"))["revisions"]  # reading goes on
    _out(local_repo, "merge", "--abort")


# req: gitsync, restore, pick, broken
def test_restoring_a_broken_revision_is_a_422_and_writes_nothing(local_ws, local_repo):
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))
    queries = local_repo / "dashboards" / "sales" / "queries.yaml"
    good = queries.read_text()
    queries.write_text("a: [")
    _out(local_repo, "commit", "-qam", "broken")
    queries.write_text(good)
    with pytest.raises(StatusError) as e:
        _run(gitsync.restore(local_ws, "dashboard", "sales"))
    assert e.value.status == 422 and queries.read_text() == good
    assert _run(mcp_server._git_tool(gitsync.restore(local_ws, "dashboard", "sales"))) == {
        "ok": False,
        "message": str(e.value),
    }


# req: gitsync, restore, pick, deleted
# req: gitsync, restore, pick, missing
def test_restore_brings_back_a_deleted_dashboard(local_ws):
    first = _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))["sha"]
    _run(gitsync.delete(local_ws, DASHBOARD, "sales"))
    for name, ref in (("sales", None), ("sales", "nope"), ("never", first)):
        with pytest.raises(GitSyncError) as e:
            _run(gitsync.restore(local_ws, "dashboard", name, ref))
        assert e.value.status == 404 and name in str(e.value)
    assert _run(gitsync.restore(local_ws, "dashboard", "sales", first))["restored"]
    assert _html(local_ws) == "<p>v1</p>"


# req: gitsync, restore, pick, missing
def test_restore_of_a_dashboard_missing_a_file_is_404(local_ws, local_repo):
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))
    _out(local_repo, "rm", "-q", "dashboards/sales/queries.yaml")
    _out(local_repo, "commit", "-qm", "hand edit")
    (local_repo / "dashboards" / "sales" / "queries.yaml").write_text("q: SELECT 1\n")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(local_ws, "dashboard", "sales"))
    assert e.value.status == 404 and "queries.yaml" in str(e.value)
    assert _html(local_ws) == "<p>v1</p>"  # nothing written


# req: gitsync, restore, pick, twin
def test_restore_refuses_a_twin_of_a_saved_dashboard(local_ws):
    first = _run(gitsync.save(local_ws, DASHBOARD, _board("<p>v1</p>")))["sha"]
    _run(gitsync.delete(local_ws, DASHBOARD, "sales"))
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>new</p>", "Sales")))
    with pytest.raises(ItemError) as e:
        _run(gitsync.restore(local_ws, "dashboard", "sales", first))
    assert e.value.status == 409


# req: gitsync, restore, api
def test_unknown_kind_is_400(local_ws):
    for op in (gitsync.history(local_ws, "hook", "x"), gitsync.restore(local_ws, "hook", "x")):
        with pytest.raises(GitSyncError) as e:
            _run(op)
        assert e.value.status == 400


# --- Renamed keys and strict files (docs/specs/storage.md) --------------------

_LEGACY_QUERIES = "q:\n  connection: warehouse\n  sql: SELECT 1\n"


# req: storage, upgrade, script, files
# req: storage, upgrade, script, untouched
def test_upgrade_rewrites_the_files_and_commits_nothing(local_ws, local_repo):
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>1</p>", "current")))
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>1</p>", "legacy")))
    queries = local_repo / "dashboards" / "legacy" / "queries.yaml"
    queries.write_text(_LEGACY_QUERIES)
    _out(local_repo, "commit", "-qm", "older queryview", "--", "dashboards/legacy/queries.yaml")
    n = len(_log(local_repo))
    assert _run(gitsync.upgrade_legacy(local_ws)) == {"legacy": "rewritten"}
    assert "query: SELECT 1" in queries.read_text() and "sql:" not in queries.read_text()
    assert len(_log(local_repo)) == n
    assert _run(gitsync.status(local_ws))["changed"] == [{"kind": "dashboard", "name": "legacy"}]
    assert _run(gitsync.upgrade_legacy(local_ws)) == {}


# req: storage, upgrade, old keys, repo
# req: storage, upgrade, old keys, refused
def test_a_restore_reads_the_old_keys_and_an_agents_folder_refuses_them(local_ws, local_repo):
    files = {"dashboard.html": "", "queries.yaml": _LEGACY_QUERIES}
    with pytest.raises(itemfiles.ItemError) as e:
        dashboard_from_files(files)
    assert str(e.value) == "malformed dashboard file: query 'q': sql is now query"
    _run(gitsync.save(local_ws, DASHBOARD, _board("<p>1</p>", "legacy")))
    (local_repo / "dashboards" / "legacy" / "queries.yaml").write_text(_LEGACY_QUERIES)
    _out(local_repo, "commit", "-qm", "older queryview", "--", "dashboards/legacy/queries.yaml")
    _run(gitsync.restore(local_ws, "dashboard", "legacy"))
    got = _run(get_dashboard("legacy", local_ws.id)) or {}
    assert got["queries"] == {"q": {"connection": "warehouse", "query": "SELECT 1"}}


# req: storage, files, strict, folder
def test_an_unknown_key_in_an_items_yaml_lists_it_with_the_error(default_ws):
    _run(gitsync.save(default_ws, DASHBOARD, _board("<p>1</p>")))
    _run(gitsync.save(default_ws, hooks.HOOK, _HOOK))
    base = workspaces.items_dir(default_ws)
    (base / "dashboards" / "sales" / "meta.yaml").write_text("theme: dark\n")
    (base / "hooks" / "stock" / "meta.yaml").write_text("every: 60\nenv: []\nowner: me\n")
    assert "unknown key 'theme'" in _run(list_dashboards(default_ws.id))[0]["error"]
    assert "unknown key 'owner'" in _run(hooks.list_hooks(default_ws.id))[0]["error"]
    with pytest.raises(itemfiles.ItemError):
        dashboard_from_files({"dashboard.html": "", "queries.yaml": "q: SELECT 1\n", "meta.yaml": "theme: dark\n"})


# req: gitsync, layout, folder name, encoded
def test_relpaths():
    assert dashboard_reldir("sales/eu") == "dashboards/sales%2Feu"


# req: storage, folder, files
def test_dashboard_files_round_trip():
    d = {
        "name": "sales",
        "html": "<html>\n<body>hi — ünicode</body>\n</html>",
        "queries": {"revenue": "SELECT 1", "multi": "SELECT a\nFROM b"},
        "params": [],
    }
    files = dashboard_to_files(d)
    assert set(files) == {"dashboard.html", "queries.yaml"}  # the folder holds the name
    assert files["dashboard.html"] == d["html"]  # verbatim
    assert dashboard_from_files(files) == {**d, "name": None}


# req: gitsync, remote, no git
def test_git_missing_binary_is_gitsync_error(tmp_path, monkeypatch):
    # An empty PATH means no `git` executable: report it as a GitSyncError
    # (502, like any other git failure) rather than leaking FileNotFoundError.
    assert "git cannot run in" in (_run(workspaces._git_top(tmp_path / "gone"))[1] or "")  # not "not installed"
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync._git("--version"))
    assert e.value.status == 502
    assert "git is not installed" in str(e.value)
    assert _run(workspaces._git_top(tmp_path)) == (None, "git is not installed on the server")


# req: gitsync, remote, credential
def test_split_credential_separates_http_userinfo():
    url = "https://x-access-token:ghp_tok@github.com/acme/repo.git"
    assert workspaces.split_credential(url) == (
        "https://github.com/acme/repo.git",
        ("x-access-token", "ghp_tok"),
    )


# req: gitsync, remote, credential
def test_split_credential_handles_a_bare_token_and_a_port():
    sanitized, cred = workspaces.split_credential("https://ghp_tok@git.example.internal:8443/a/b.git")
    assert sanitized == "https://git.example.internal:8443/a/b.git"
    assert cred == ("ghp_tok", "")


# req: gitsync, remote, credential
def test_split_credential_percent_decodes():
    _, cred = workspaces.split_credential("https://user:p%40ss%2Fword@example.internal/r.git")
    assert cred == ("user", "p@ss/word")


# req: gitsync, remote, credential
def test_split_credential_leaves_ssh_and_plain_urls_alone():
    """`git@host` is an SSH login, not a secret — stripping it breaks the URL."""
    for url in (
        "git@github.com:acme/repo.git",
        "ssh://git@github.com/acme/repo.git",
        "https://github.com/acme/repo.git",
        "/srv/mirrors/repo.git",
    ):
        assert workspaces.split_credential(url) == (url, None)


# req: gitsync, remote, credential, clone
def test_credential_helper_answers_git_from_the_environment():
    """Wiring check against real git: the helper must return what we put in the
    child's environment, for a host it has never seen."""
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=example.internal\n\n",
        env={
            **os.environ,
            "QV_GIT_USERNAME": "x-access-token",
            "QV_GIT_PASSWORD": "s3cr3t",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": gitsync._CREDENTIAL_HELPER,
        },
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "username=x-access-token" in out
    assert "password=s3cr3t" in out


# req: gitsync, remote, never asks
def test_git_runs_with_a_closed_stdin():
    """Nothing git asks for can be answered, so stdin must be /dev/null rather
    than the server's — otherwise a prompt blocks the request."""
    empty_blob = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    assert _run(gitsync._git("hash-object", "--stdin")).strip() == empty_blob


# req: gitsync, remote, timeout
def test_git_times_out_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(gitrun, "TIMEOUT_S", 0.2)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync._git("-c", "alias.zzz=!sleep 5", "zzz"))
    assert "timed out" in str(e.value)
    assert e.value.status == 502


# req: gitsync, status, no lock
def test_git_runs_without_optional_locks(tmp_path):
    assert _run(gitsync._git("-c", "alias.lockenv=!echo $GIT_OPTIONAL_LOCKS", "lockenv", cwd=tmp_path)).strip() == "0"


# req: export, api, import, open merge
def test_an_import_is_refused_while_a_merge_is_open(ws_a, ws_b):
    _conflict(ws_a, ws_b)
    _, doc = _run(yamlio.export("script", "one", ws_a))
    file = workspaces.items_dir(ws_b) / "scripts" / "one" / "script.sql"
    before = file.read_text()
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.import_text(ws_b, doc))
    assert e.value.status == 409 and file.read_text() == before
    _run(gitsync.cancel_sync(ws_b))
    assert _run(gitsync.import_text(ws_b, doc))["scripts"] == 1


# req: gitsync, commit, lock held
def test_a_commit_waits_out_a_lock_the_users_git_holds(local_ws, local_repo, monkeypatch):
    lock = local_repo / ".git" / "index.lock"
    lock.touch()
    release = threading.Timer(0.4, lock.unlink)
    release.start()
    try:
        assert _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("waited", "SELECT 1")))["committed"]
    finally:
        release.join()
    lock.touch()  # held for good: the save gives up and says so
    monkeypatch.setattr(gitsync, "_LOCK_WAIT", 0.3)
    with pytest.raises(GitSyncError, match="index.lock") as e:
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("stuck", "SELECT 2")))
    lock.unlink()
    assert e.value.status == 409


# req: gitsync, commit, refused by git, again
def test_a_save_git_refused_can_be_sent_again(local_ws, local_repo):
    rev = _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("top", "SELECT 1")))["rev"]
    hook = local_repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("top", "SELECT 2"), rev))
    assert e.value.status == 409
    hook.unlink()
    assert _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("top", "SELECT 2"), rev))[
        "committed"
    ]  # the tab's rev is stale
    with pytest.raises(GitSyncError, match="changed on disk"):
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("top", "SELECT 3"), rev))


# req: gitsync, remote, locale
def test_git_runs_in_the_c_locale(tmp_path, monkeypatch):
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    assert _run(gitsync._git("-c", "alias.loc=!echo $LC_ALL", "loc", cwd=tmp_path)).strip() == "C"
    assert _run(workspaces._git_top(tmp_path)) == (None, None)  # git's refusal is matched in English


# req: gitsync, remote, locale
def test_restore_reads_a_folder_named_with_any_character(local_repo):
    _run(workspaces.create_workspace("gs-sub", local_path=str(local_repo), subfolder="données"))
    ws = _run(workspaces.resolve("gs-sub"))
    try:
        first = _run(gitsync.save(ws, DASHBOARD, _board("<p>v1</p>")))["sha"]
        _run(gitsync.save(ws, DASHBOARD, _board("<p>v2</p>")))
        assert _run(gitsync.restore(ws, "dashboard", "sales", first))["restored"] and _html(ws) == "<p>v1</p>"
    finally:
        _run(gitsync.delete(ws, DASHBOARD, "sales"))
        _run(workspaces.delete_workspace("gs-sub"))


# req: storage, folder, marker text
def test_text_with_conflict_markers_is_not_saved(local_ws, local_repo):
    text = "<<<<<<< HEAD\nSELECT 1\n=======\nSELECT 2\n>>>>>>> main\n"
    with pytest.raises(ItemError, match="conflict marker") as e:
        _run(gitsync.save(local_ws, saved_scripts.SCRIPT, _script("marked", text)))
    assert e.value.status == 409 and not (local_repo / "scripts" / "marked").exists()


# req: storage, folder, not an item
def test_a_project_folder_that_is_no_item_is_left_alone(local_ws, local_repo):
    run = local_repo / "scripts" / "deploy" / "run.sh"
    run.parent.mkdir(parents=True)
    run.write_text("echo deploy\n")
    assert _run(saved_scripts.list_scripts(local_ws.id)) == [] and workspaces.item_count(local_ws) == 0
    for change in (
        gitsync.delete(local_ws, saved_scripts.SCRIPT, "deploy"),
        gitsync.rename(local_ws, saved_scripts.SCRIPT, "deploy", "other"),
    ):
        with pytest.raises(ItemError) as e:
            _run(change)
        assert e.value.status == 404
    assert run.read_text() == "echo deploy\n"
