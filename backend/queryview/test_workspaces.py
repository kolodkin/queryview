"""Workspace store: CRUD, name rules, encrypted-remote round trip, and the
delete-refuses-on-non-empty rule. The 'default' workspace is seeded by the
migration and is an ordinary row."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from queryview import connect, gitsync, saved_scripts, sessions, workspaces
from queryview.connect import _db_path
from queryview.dashboards import delete_dashboard, upsert_dashboard
from queryview.workspaces import (
    DEFAULT_WORKSPACE,
    WorkspaceError,
    WorkspaceRec,
    create_workspace,
    delete_workspace,
    list_workspaces,
    resolve,
    session_values,
    store_value,
    update_workspace,
)


def _run(coro):
    return asyncio.run(coro)


def _sql(statement: str, *params) -> int:
    """Run one statement on the DB file directly, outside the app's engine;
    returns the first column of the first row (0 when there is none)."""
    con = sqlite3.connect(_db_path())
    try:
        row = con.execute(statement, params).fetchone()
        con.commit()
    finally:
        con.close()
    return row[0] if row else 0


def _add_dashboard(workspace_id: int, name: str) -> None:
    _run(upsert_dashboard(name, "<p/>", {}, workspace_id=workspace_id))


# req: workspace, default, fallback, renamed
def test_default_workspace_is_seeded():
    rec = _run(resolve(DEFAULT_WORKSPACE))
    assert rec.name == "default"
    assert isinstance(rec.id, int)


# req: workspace, manage, unknown
def test_resolve_unknown_is_404():
    with pytest.raises(WorkspaceError) as e:
        _run(resolve("no-such-ws"))
    assert e.value.status == 404


# req: workspace, manage, token, stripped
def test_create_list_and_encrypted_remote_round_trip():
    _run(create_workspace("t2-crt", remote="https://u:tok@example.test/r.git", branch="dev"))
    rec = _run(resolve("t2-crt"))
    assert rec.remote == "https://u:tok@example.test/r.git"  # decrypted for gitsync
    assert rec.branch == "dev"

    listed = {w["name"]: w for w in _run(list_workspaces())}
    assert listed["t2-crt"] == {
        "name": "t2-crt",
        "branch": "dev",
        "configured": True,
        "local_path": None,
        "subfolder": None,
        # Shown without the credential, which never leaves the server.
        "remote": "https://example.test/r.git",
    }
    assert "tok" not in str(listed["t2-crt"])  # the credential never leaves the store

    # At rest the remote is ciphertext, not the URL.
    con = sqlite3.connect(_db_path())
    try:
        stored = con.execute("SELECT remote FROM workspaces WHERE name='t2-crt'").fetchone()[0]
    finally:
        con.close()
    assert "example.test" not in stored


# req: workspace, manage, taken, conflict
def test_create_duplicate_is_409_and_bad_names_400():
    _run(create_workspace("t2-dup"))
    with pytest.raises(WorkspaceError) as e:
        _run(create_workspace("t2-dup"))
    assert e.value.status == 409
    with pytest.raises(WorkspaceError) as e:
        _run(create_workspace("   "))
    assert e.value.status == 400
    with pytest.raises(WorkspaceError) as e:
        _run(create_workspace("a/b"))  # names travel in URL paths
    assert e.value.status == 400


# req: workspace, manage, routes
# req: workspace, manage, remote kept
# req: workspace, manage, taken, conflict
def test_update_rename_set_and_clear_remote():
    _run(create_workspace("t2-upd", remote="https://example.test/a.git"))
    _run(update_workspace("t2-upd", new_name="t2-upd2", branch="rel"))
    rec = _run(resolve("t2-upd2"))
    assert rec.branch == "rel" and rec.remote == "https://example.test/a.git"  # remote untouched
    _run(update_workspace("t2-upd2", remote=None))
    assert _run(resolve("t2-upd2")).remote is None
    with pytest.raises(WorkspaceError) as e:
        _run(update_workspace("t2-upd2", new_name=DEFAULT_WORKSPACE))
    assert e.value.status == 409


# req: workspace, delete, not empty, refused
def test_delete_refuses_non_empty_then_deletes_empty():
    _run(create_workspace("t2-del"))
    rec = _run(resolve("t2-del"))
    _add_dashboard(rec.id, "held")
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("t2-del"))
    assert e.value.status == 409

    _run(delete_dashboard("held", workspace_id=rec.id))
    _run(delete_workspace("t2-del"))
    with pytest.raises(WorkspaceError):
        _run(resolve("t2-del"))


# req: workspace, manage, rename, sessions
# req: workspace, delete, empty, sessions
def test_rename_and_delete_carry_sessions_along():
    """Sessions name their workspace, so a rename moves them with it and a
    delete moves them to the fallback workspace instead of stranding them."""
    from queryview import sessions
    from queryview.workspaces import create_workspace, delete_workspace, fallback, update_workspace

    _run(create_workspace("t-carry", None, "main"))
    rec = _run(sessions.create_session())
    _run(sessions.patch_session(rec.id, workspace="t-carry"))

    _run(update_workspace("t-carry", new_name="t-carried"))
    assert _run(sessions.workspace_of(rec.id)) == "t-carried"

    moved_to = _run(delete_workspace("t-carried"))
    assert moved_to == _run(fallback()).name
    assert _run(sessions.workspace_of(rec.id)) == moved_to


# req: workspace, delete, last, refused
def test_the_last_workspace_is_not_deleted(tmp_path, monkeypatch):
    """On a private DB: the shared one holds other tests' workspaces."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(connect, "_engine", None)
    monkeypatch.setattr(connect, "_schema_ready", False)
    monkeypatch.setattr(connect, "_key", None)
    with pytest.raises(WorkspaceError, match="last workspace") as e:
        _run(delete_workspace(DEFAULT_WORKSPACE))
    assert e.value.status == 409
    assert _run(resolve(DEFAULT_WORKSPACE)).name == DEFAULT_WORKSPACE


# req: workspace, default, fallback, renamed
def test_the_fallback_survives_renaming_the_seeded_workspace():
    """Nothing looks the first workspace up by the name "default"."""
    from queryview import sessions
    from queryview.workspaces import DEFAULT_WORKSPACE, fallback, update_workspace

    _run(update_workspace(DEFAULT_WORKSPACE, new_name="t-renamed-default"))
    try:
        assert _run(fallback()).name == "t-renamed-default"
        new = _run(sessions.create_session())
        assert new.workspace == "t-renamed-default"
    finally:
        _run(update_workspace("t-renamed-default", new_name=DEFAULT_WORKSPACE))


# req: workspace, delete, not empty, refused
def test_a_script_keeps_its_workspace_from_deletion_and_counts_as_one_entity():
    _run(create_workspace("t2-script"))
    rec = _run(resolve("t2-script"))
    _run(saved_scripts.upsert_script("staging_orders", "SELECT 1", workspace_id=rec.id))
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("t2-script"))
    assert e.value.status == 409 and "contains 1 entities" in e.value.args[0]
    _run(saved_scripts.delete_script("staging_orders", workspace_id=rec.id))
    _run(delete_workspace("t2-script"))


def _values_in(workspace: str) -> dict[str, str]:
    """The values a session in `workspace` reads."""
    sid = _run(sessions.create_session()).id
    _run(sessions.patch_session(sid, workspace=workspace))
    found, values = _run(session_values(sid))
    assert found == workspace
    return values


# req: dashboard, workspace value, stored, deleted
def test_an_unknown_session_reads_no_workspace_values():
    assert _run(session_values("no-such-session")) == (None, {})


# req: dashboard, workspace value, stored
# req: dashboard, workspace value, stored, deleted
def test_workspace_values_are_kept_per_workspace_and_go_with_it():
    _run(create_workspace("wv-a"))
    _run(create_workspace("wv-b"))
    _run(store_value("wv-a", "watchlist", "1"))
    _run(store_value("wv-a", "watchlist", "2"))  # replaces
    assert _values_in("wv-a") == {"watchlist": "2"}
    assert _values_in("wv-b") == {}
    # A rename keeps them: they hang on the id.
    _run(update_workspace("wv-a", new_name="wv-a2"))
    assert _values_in("wv-a2") == {"watchlist": "2"}
    # They are not entities: the workspace deletes, and they go with it.
    _run(delete_workspace("wv-a2"))
    assert _sql("SELECT count(*) FROM workspace_values WHERE name='watchlist'") == 0


# req: dashboard, workspace value, stored, at once
def test_two_first_stores_of_one_value_at_once_both_succeed():
    _run(create_workspace("wv-c"))

    async def both():
        await asyncio.gather(*(store_value("wv-c", "watchlist", v) for v in ("1", "2", "3", "4")))

    _run(both())
    assert _values_in("wv-c")["watchlist"] in {"1", "2", "3", "4"}
    _run(delete_workspace("wv-c"))


# req: workspace, folder, where
def test_root_is_own_folder_or_local_path(clone_base, tmp_path):
    assert workspaces.root(WorkspaceRec(7, "a", None, "main")) == clone_base / "7"
    ws = WorkspaceRec(7, "a", None, "main", local_path=str(tmp_path), subfolder="qv/boards")
    assert workspaces.items_dir(ws) == tmp_path / "qv" / "boards"


# req: workspace, folder, subfolder, shape
@pytest.mark.parametrize("bad", ["/abs", "a/../b", "..", "a/.git/b", ".git", 3, "a\\..\\b", ".", "./qv"])
def test_subfolder_error_refuses(bad):
    assert workspaces.subfolder_error(bad)


# req: workspace, folder, subfolder, shape
def test_subfolder_error_accepts():
    assert workspaces.subfolder_error("qv/boards") is None
    assert workspaces.subfolder_error(None) is None


def _refused(status: int, name: str, **kwargs) -> str:
    with pytest.raises(WorkspaceError) as e:
        _run(create_workspace(name, **kwargs))
    assert e.value.status == status
    assert name not in [w["name"] for w in _run(list_workspaces())]
    return str(e.value)


# req: workspace, folder, remote or path
def test_remote_and_local_path_refused(local_repo):
    _refused(400, "lp-both", remote="https://example.internal/r.git", local_path=str(local_repo))


# req: workspace, folder, path, checked
def test_local_path_must_exist_and_be_repo_top(local_repo, tmp_path, monkeypatch):
    _refused(400, "lp-missing", local_path=str(tmp_path / "missing"))
    _refused(400, "lp-inner", local_path=str(local_repo / "notes"))
    plain = tmp_path / "plain"
    plain.mkdir()
    _run(create_workspace("lp-plain", local_path=str(plain)))  # no git: a plain folder
    assert _run(resolve("lp-plain")).local_path == str(plain)
    _run(delete_workspace("lp-plain"))
    monkeypatch.setenv("PATH", str(plain))  # no `git` executable
    assert "git is not installed" in _refused(400, "lp-no-git", local_path=str(plain))


# req: workspace, folder, path, once
def test_local_path_used_once(local_repo):
    _run(create_workspace("lp-a", local_path=str(local_repo)))
    try:
        _refused(409, "lp-b", local_path=str(local_repo))
        _refused(409, "lp-b", local_path=f"{local_repo}/")  # the same folder, spelled otherwise
        _run(create_workspace("lp-c"))
        with pytest.raises(WorkspaceError) as e:
            _run(update_workspace("lp-c", local_path=str(local_repo)))
        assert e.value.status == 409
        _run(update_workspace("lp-a", local_path=str(local_repo)))  # its own path again is fine
    finally:
        _run(delete_workspace("lp-a"))
        _run(delete_workspace("lp-c"))


# req: workspace, folder, subfolder, contents
def test_subfolder_holding_other_files_refused(local_repo):
    (local_repo / "qv").mkdir()
    (local_repo / "qv" / "README.md").write_text("x")
    assert "README.md" in _refused(400, "lp-sub", local_path=str(local_repo), subfolder="qv")
    (local_repo / "qv" / "README.md").unlink()
    (local_repo / "qv" / "dashboards").mkdir()
    _run(create_workspace("lp-sub", local_path=str(local_repo), subfolder="qv"))
    assert workspaces.items_dir(_run(resolve("lp-sub"))) == Path(local_repo) / "qv"
    _run(delete_workspace("lp-sub"))


# req: workspace, folder, moved, items
def test_folder_settings_do_not_change_while_the_folder_holds_items(local_repo, tmp_path):
    _run(workspaces.create_workspace("ws-held"))
    ws = _run(workspaces.resolve("ws-held"))
    _run(saved_scripts.upsert_script("top", "SELECT 1", workspace_id=ws.id))
    try:
        for change in ({"subfolder": "qv"}, {"local_path": str(local_repo)}):
            with pytest.raises(WorkspaceError) as e:
                _run(workspaces.update_workspace("ws-held", **change))
            assert e.value.status == 409 and "holds" in str(e.value)
        _run(workspaces.update_workspace("ws-held", new_name="ws-held"))  # other settings still change
    finally:
        _run(saved_scripts.delete_script("top", workspace_id=ws.id))
    _run(workspaces.update_workspace("ws-held", subfolder="qv"))  # empty: free to move
    _run(workspaces.delete_workspace("ws-held"))


def test_a_workspace_deleted_mid_request_is_a_404():
    with pytest.raises(workspaces.WorkspaceError, match="workspace 999999 no longer exists") as e:
        _run(saved_scripts.delete_script("top", workspace_id=999999))
    assert e.value.status == 404


# req: workspace, folder, gone
def test_a_local_path_that_is_gone_is_not_written_to(tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    _run(workspaces.create_workspace("ws-gone", local_path=str(gone)))
    ws = _run(workspaces.resolve("ws-gone"))
    gone.rmdir()
    try:
        with pytest.raises(workspaces.WorkspaceError, match="gone") as e:
            _run(saved_scripts.upsert_script("top", "SELECT 1", workspace_id=ws.id))
        assert e.value.status == 409 and not gone.exists()
        assert "gone" in _run(gitsync.status(ws))["error"]
    finally:
        _run(workspaces.delete_workspace("ws-gone"))
