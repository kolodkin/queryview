"""Workspace store: CRUD, name rules, encrypted-remote round trip, and the
delete-refuses-on-non-empty rule. The 'default' workspace is seeded by the
migration and is an ordinary row."""

from __future__ import annotations

import asyncio
import sqlite3

import pytest

from queryview import connect, sessions
from queryview.connect import _db_path
from queryview.workspaces import (
    DEFAULT_WORKSPACE,
    WorkspaceError,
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
    _sql(
        "INSERT INTO dashboards (name, workspace_id, html, queries, params, updated_at) VALUES (?, ?, '<p/>', '{}', '[]', 1)",
        name,
        workspace_id,
    )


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

    _sql("DELETE FROM dashboards WHERE workspace_id=?", rec.id)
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


# req: scripts, save, row, kept
# req: workspace, delete, not empty, refused
def test_a_script_keeps_its_workspace_from_deletion_and_counts_as_one_entity():
    _run(create_workspace("t2-script"))
    rec = _run(resolve("t2-script"))
    _sql(
        "INSERT INTO scripts (name, workspace_id, sql, updated_at) VALUES ('staging_orders', ?, 'SELECT 1', 1)", rec.id
    )
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("t2-script"))
    assert e.value.status == 409 and "contains 1 entities" in e.value.args[0]
    _sql("DELETE FROM scripts WHERE workspace_id=?", rec.id)
    _run(delete_workspace("t2-script"))


# req: workspace, delete, not empty, refused
def test_delete_refuses_a_dashboard_saved_after_the_emptiness_check(monkeypatch):
    """A dashboard saved between the emptiness check and the delete must keep
    the workspace (409), not be orphaned by it."""
    from queryview import workspaces

    _run(create_workspace("t2-race"))
    rec = _run(resolve("t2-race"))
    real_count = workspaces._entity_count

    async def count_then_save(*args):
        n = await real_count(*args)
        _add_dashboard(rec.id, "late")
        return n

    monkeypatch.setattr(workspaces, "_entity_count", count_then_save)
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("t2-race"))
    assert e.value.status == 409
    monkeypatch.undo()

    assert _run(resolve("t2-race")).id == rec.id
    assert _sql("SELECT COUNT(*) FROM dashboards WHERE workspace_id=?", rec.id) == 1
    _sql("DELETE FROM dashboards WHERE workspace_id=?", rec.id)
    _run(delete_workspace("t2-race"))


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
