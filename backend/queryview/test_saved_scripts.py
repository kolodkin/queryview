import asyncio

import pytest

from .saved_scripts import (
    all_scripts,
    delete_script,
    get_script,
    list_scripts,
    rename_script,
    script_fields_error,
    upsert_script,
)
from .workspaces import WorkspaceError, create_workspace, delete_workspace, resolve, update_workspace


def _run(coro):
    return asyncio.run(coro)


# req: scripts, save, row
def test_upsert_get_list(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(upsert_script("b_load", "SELECT 2", workspace_id=default_ws_id))
    _run(upsert_script("a_clean", "DELETE FROM staging_orders", workspace_id=default_ws_id))
    _run(upsert_script("b_load", "SELECT 3", workspace_id=default_ws_id))
    loaded = _run(get_script("b_load", default_ws_id))
    assert loaded is not None and loaded["script"] == "SELECT 3"
    assert _run(get_script("missing", default_ws_id)) is None
    assert [s["name"] for s in _run(list_scripts(default_ws_id))] == ["a_clean", "b_load"]
    assert "sql" not in _run(list_scripts(default_ws_id))[0]


# req: scripts, save, row
def test_all_scripts_names_each_workspace(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(create_workspace("scripts-all"))
    other = _run(resolve("scripts-all"))
    try:
        _run(upsert_script("staging_orders", "SELECT 1", workspace_id=other.id))
        mine = {(s["workspace_id"], s["name"]): s for s in _run(all_scripts())}
        assert mine[(other.id, "staging_orders")]["workspace"] == "scripts-all"
        assert mine[(other.id, "staging_orders")]["script"] == "SELECT 1"
    finally:
        wipe_workspace_entities(other.id)
        _run(delete_workspace("scripts-all"))


# req: scripts, save, api
def test_rename_and_delete(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(upsert_script("a_clean", "SELECT 1", workspace_id=default_ws_id))
    _run(upsert_script("b_load", "SELECT 2", workspace_id=default_ws_id))
    with pytest.raises(KeyError):
        _run(rename_script("missing", "other", workspace_id=default_ws_id))
    with pytest.raises(ValueError):
        _run(rename_script("a_clean", "b_load", workspace_id=default_ws_id))
    _run(rename_script("a_clean", "c_clean", workspace_id=default_ws_id))
    assert [s["name"] for s in _run(list_scripts(default_ws_id))] == ["b_load", "c_clean"]
    _run(delete_script("c_clean", workspace_id=default_ws_id))
    assert _run(get_script("c_clean", default_ws_id)) is None
    with pytest.raises(KeyError):
        _run(delete_script("c_clean", workspace_id=default_ws_id))


# req: scripts, save, row, renamed
# req: scripts, save, row, kept
def test_scripts_follow_a_renamed_workspace_and_keep_it_from_deletion(wipe_workspace_entities):
    _run(create_workspace("scripts-own"))
    ws = _run(resolve("scripts-own"))
    _run(upsert_script("staging_orders", "SELECT 1", workspace_id=ws.id))
    _run(update_workspace("scripts-own", new_name="scripts-owned"))
    assert _run(get_script("staging_orders", ws.id)) is not None
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("scripts-owned"))
    assert e.value.status == 409
    assert "contains 1 entities" in e.value.args[0]
    wipe_workspace_entities(ws.id)
    _run(delete_workspace("scripts-owned"))


# req: scripts, save, limits, api
# req: scripts, save, name rule, api
def test_fields_error():
    assert script_fields_error("a b", "SELECT 1") == "script name is letters, digits and _"
    assert script_fields_error("a" * 101, "SELECT 1") == "script name is longer than 100 characters"
    assert script_fields_error("a" * 100, "SELECT 1") is None
    assert script_fields_error("ok", "  ") == "script is required"
    assert script_fields_error("ok", "x" * 100_001) == "script is longer than 100,000 characters"
    assert script_fields_error("ok", "x" * 100_000) is None
