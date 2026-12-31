import asyncio

import pytest

from . import hooks, itemfiles
from .itemfiles import ItemError
from .workspaces import WorkspaceError, create_workspace, delete_workspace, resolve, update_workspace


def _run(coro):
    return asyncio.run(coro)


OK = 'async def hook():\n    return "alpha,beta"\n'


# req: storage, folder, files
def test_a_hook_round_trips(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(hooks.upsert_hook("watchlist", OK, 600, ["WATCH_REGION"], workspace_id=default_ws_id))
    h = _run(hooks.get_hook("watchlist", default_ws_id))
    assert h is not None
    assert (h["name"], h["script"], h["every"], h["env"]) == ("watchlist", OK, 600, ["WATCH_REGION"])
    assert [x["name"] for x in _run(hooks.list_hooks(default_ws_id))] == ["watchlist"]
    _run(hooks.upsert_hook("watchlist", OK, 900, [], workspace_id=default_ws_id))
    h = _run(hooks.get_hook("watchlist", default_ws_id))
    assert h is not None and (h["every"], h["env"]) == (900, [])
    assert _run(hooks.get_hook("missing", default_ws_id)) is None


# req: hooks, store, all
def test_all_hooks_names_each_workspace(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(create_workspace("hooks-all"))
    other = _run(resolve("hooks-all"))
    try:
        _run(hooks.upsert_hook("watchlist", OK, 600, [], workspace_id=default_ws_id))
        _run(hooks.upsert_hook("regions", OK, 60, ["WATCH_REGION"], workspace_id=other.id))
        mine = {(h["workspace_id"], h["name"]): h for h in _run(hooks.all_hooks())}
        assert mine[(other.id, "regions")]["workspace"] == "hooks-all"
        assert mine[(other.id, "regions")]["env"] == ["WATCH_REGION"]
        assert (default_ws_id, "watchlist") in mine
    finally:
        wipe_workspace_entities(other.id)
        _run(delete_workspace("hooks-all"))


# req: storage, folder, files
def test_rename_and_delete(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    _run(hooks.upsert_hook("watchlist", OK, 600, [], workspace_id=default_ws_id))
    _run(hooks.upsert_hook("regions", OK, 600, [], workspace_id=default_ws_id))
    with pytest.raises(ItemError, match="not found"):
        _run(hooks.rename_hook("missing", "other", workspace_id=default_ws_id))
    with pytest.raises(ValueError):
        _run(hooks.rename_hook("watchlist", "regions", workspace_id=default_ws_id))
    _run(hooks.rename_hook("watchlist", "watched", workspace_id=default_ws_id))
    assert [h["name"] for h in _run(hooks.list_hooks(default_ws_id))] == ["regions", "watched"]
    _run(hooks.delete_hook("watched", workspace_id=default_ws_id))
    with pytest.raises(ItemError, match="not found"):
        _run(hooks.delete_hook("watched", workspace_id=default_ws_id))
    assert [h["name"] for h in _run(hooks.list_hooks(default_ws_id))] == ["regions"]


# req: workspace, delete, not empty, refused
def test_hooks_follow_a_renamed_workspace_and_keep_it_from_deletion(wipe_workspace_entities):
    _run(create_workspace("hooks-own"))
    ws = _run(resolve("hooks-own"))
    _run(hooks.upsert_hook("watchlist", OK, 600, [], workspace_id=ws.id))
    _run(update_workspace("hooks-own", new_name="hooks-owned"))
    assert _run(hooks.get_hook("watchlist", ws.id)) is not None
    with pytest.raises(WorkspaceError) as e:
        _run(delete_workspace("hooks-owned"))
    assert e.value.status == 409
    wipe_workspace_entities(ws.id)
    _run(delete_workspace("hooks-owned"))


# req: hooks, api, refused
@pytest.mark.parametrize(
    "fields, said",
    [
        (("watch list", OK, 600, []), "hook name is letters, digits and _"),
        ((5, OK, 600, []), "hook name is letters, digits and _"),
        (("watchlist", "  ", 600, []), "script is required"),
        (("watchlist", "x" * 20_001, 600, []), "script is longer than 20,000 characters"),
        (("watchlist", OK, 59, []), "every must be a whole number of seconds, at least 60"),
        (("watchlist", OK, "600", []), "every must be a whole number of seconds, at least 60"),
        (("watchlist", OK, True, []), "every must be a whole number of seconds, at least 60"),
        (("watchlist", OK, 600, ["A", 5]), "env must be a list of variable names"),
        (("watchlist", OK, 600, "A"), "env must be a list of variable names"),
    ],
)
def test_field_rules(fields, said):
    assert hooks.hook_fields_error(*fields) == said


# req: hooks, api, refused
def test_good_fields_pass():
    assert hooks.hook_fields_error("watchlist", OK, 60, ["WATCH_REGION"]) is None


# req: hooks, agent, folder
def test_hook_from_files_reads_the_script_and_meta():
    assert hooks.hook_from_files({"hook.py": OK}) == {"script": OK, "every": None, "env": None}
    with pytest.raises(ValueError, match="meta.yaml: unknown key 'name'"):
        hooks.hook_from_files({"hook.py": OK, "meta.yaml": "name: watchlist\nevery: 120\n"})
    meta = "every: 120\nenv: [WATCH_REGION]\n"
    assert hooks.hook_from_files({"hook.py": OK, "meta.yaml": meta}) == {
        "script": OK,
        "every": 120,
        "env": ["WATCH_REGION"],
    }


# req: hooks, agent, folder, refused
def test_hook_from_files_refuses_a_meta_that_is_not_a_mapping():
    with pytest.raises(ValueError, match="meta.yaml must be a mapping"):
        hooks.hook_from_files({"hook.py": OK, "meta.yaml": "- a\n"})


_SCRIPT = "async def hook():\n    return '1'\n"


# req: storage, folder, files
def test_hook_is_files_in_the_folder(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", _SCRIPT, 60, ["TOKEN"], workspace_id=default_ws_id))
    d = clone_base / str(default_ws_id) / "hooks" / "stock"
    assert (d / "hook.py").read_text() == _SCRIPT and (d / "meta.yaml").exists()
    got = _run(hooks.get_hook("stock", default_ws_id)) or {}
    assert got["every"] == 60 and got["env"] == ["TOKEN"] and got["rev"]


# req: storage, folder, disk
def test_edit_on_disk_is_what_get_returns(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", _SCRIPT, 60, [], workspace_id=default_ws_id))
    before = (_run(hooks.get_hook("stock", default_ws_id)) or {})["rev"]
    (clone_base / str(default_ws_id) / "hooks" / "stock" / "hook.py").write_text(_SCRIPT.replace("1", "2"))
    got = _run(hooks.get_hook("stock", default_ws_id)) or {}
    assert "'2'" in got["script"] and got["rev"] != before


# req: storage, folder, broken
def test_broken_hook_is_listed_with_its_error(default_ws_id, clone_base):
    d = clone_base / str(default_ws_id) / "hooks" / "stock"
    d.mkdir(parents=True)
    (d / "hook.py").write_text("<<<<<<< HEAD\n")
    (d / "meta.yaml").write_text("every: [")
    listed = _run(hooks.list_hooks(default_ws_id))
    assert [(h["name"], h["every"]) for h in listed] == [("stock", None)] and listed[0]["error"]
    with pytest.raises(itemfiles.ItemError):
        _run(hooks.get_hook("stock", default_ws_id))


# req: gitsync, layout, case twin, checked
def test_case_only_twin_refused(default_ws_id):
    _run(hooks.upsert_hook("stock", _SCRIPT, 60, [], workspace_id=default_ws_id))
    with pytest.raises(ValueError, match="letter case"):
        _run(hooks.upsert_hook("Stock", _SCRIPT, 60, [], workspace_id=default_ws_id))
    _run(hooks.rename_hook("stock", "Stock", workspace_id=default_ws_id))  # its own name, recased
    assert [h["name"] for h in _run(hooks.list_hooks(default_ws_id))] == ["Stock"]


# req: storage, folder, name
def test_a_name_that_is_no_folder_name_reaches_nothing(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", _SCRIPT, 60, [], workspace_id=default_ws_id))
    for bad in ("..", ".", "", "../hooks/stock", "stock/.."):
        assert _run(hooks.get_hook(bad, default_ws_id)) is None, bad
        with pytest.raises(ItemError, match="not found"):
            _run(hooks.delete_hook(bad, workspace_id=default_ws_id))
        with pytest.raises(ItemError, match="not found"):
            _run(hooks.rename_hook(bad, "other", workspace_id=default_ws_id))
    with pytest.raises(ValueError):
        _run(hooks.rename_hook("stock", "../out", workspace_id=default_ws_id))
    assert (clone_base / str(default_ws_id) / "hooks" / "stock" / "hook.py").exists()


# req: storage, folder, own files
def test_a_save_keeps_other_files_in_the_folder(default_ws_id, clone_base):
    _run(hooks.upsert_hook("stock", _SCRIPT, 60, [], workspace_id=default_ws_id))
    notes = clone_base / str(default_ws_id) / "hooks" / "stock" / "NOTES.md"
    notes.write_text("mine")
    _run(hooks.upsert_hook("stock", _SCRIPT, 120, [], workspace_id=default_ws_id))
    assert notes.read_text() == "mine"
