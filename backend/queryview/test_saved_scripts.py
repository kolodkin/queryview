import asyncio

import pytest

from . import itemfiles, saved_scripts
from .saved_scripts import (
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


# req: storage, folder, files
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


# req: storage, folder, files
def test_script_is_a_file_in_the_folder(default_ws_id, clone_base):
    _run(saved_scripts.upsert_script("top", "SELECT 1", workspace_id=default_ws_id))
    f = clone_base / str(default_ws_id) / "scripts" / "top" / "script.sql"
    assert f.read_text() == "SELECT 1"
    f.write_text("SELECT 2")
    assert (_run(saved_scripts.get_script("top", default_ws_id)) or {})["script"] == "SELECT 2"


# req: storage, folder, broken
def test_broken_script_is_listed_with_its_error(default_ws_id, clone_base):
    d = clone_base / str(default_ws_id) / "scripts" / "top"
    d.mkdir(parents=True)
    (d / "script.sql").write_text("   ")
    assert _run(saved_scripts.list_scripts(default_ws_id))[0]["error"] == "script is required"
    with pytest.raises(itemfiles.ItemError):
        _run(saved_scripts.get_script("top", default_ws_id))


# req: gitsync, layout, case twin, checked
def test_script_case_only_twin_refused(default_ws_id):
    _run(saved_scripts.upsert_script("top", "SELECT 1", workspace_id=default_ws_id))
    with pytest.raises(ValueError, match="letter case"):
        _run(saved_scripts.upsert_script("Top", "SELECT 1", workspace_id=default_ws_id))


# req: storage, folder, name
def test_script_name_that_is_no_folder_name_reaches_nothing(default_ws_id, clone_base):
    _run(saved_scripts.upsert_script("top", "SELECT 1", workspace_id=default_ws_id))
    for bad in ("..", ".", "", "top/.."):
        assert _run(saved_scripts.get_script(bad, default_ws_id)) is None, bad
        with pytest.raises(KeyError):
            _run(saved_scripts.delete_script(bad, workspace_id=default_ws_id))
        with pytest.raises(KeyError):
            _run(saved_scripts.rename_script(bad, "other", workspace_id=default_ws_id))
    assert (clone_base / str(default_ws_id) / "scripts" / "top" / "script.sql").exists()
