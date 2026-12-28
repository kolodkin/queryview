"""yamlio: export/import round trips at the module level, plus document
validation (parse_document rejects malformed files before anything writes)."""

from __future__ import annotations

import asyncio

import pytest
import yaml

from queryview import hooks, saved_scripts
from queryview.dashboard_entries import MIXED
from queryview.dashboards import get_dashboard, upsert_dashboard
from queryview.itemfiles import name_error, slug, unslug
from queryview.workspaces import DEFAULT_WORKSPACE
from queryview.workspaces import resolve as resolve_ws
from queryview.yamlio import (
    YamlIOError,
    dashboard_from_data,
    dashboard_to_data,
    export,
    export_dashboard,
    export_workspace,
    import_text,
    parse_document,
)


def _run(coro):
    return asyncio.run(coro)


# req: gitsync, layout, folder name, encoded
def test_slug_passthrough_and_encoding():
    assert slug("top_errors") == "top_errors"
    assert slug("top errors 2.0") == "top errors 2.0"
    assert slug("a/b") == "a%2Fb"
    assert slug(".hidden") == "%2Ehidden"
    assert slug("héllo") == "h%C3%A9llo"


# req: gitsync, layout, folder name, encoded
def test_unslug_inverts_slug_and_refuses_other_spellings():
    for name in ["Sales 2026", ".hidden", "100% done", "a/b\\c", "销售", "x%41", ".."]:
        assert unslug(slug(name)) == name
    assert unslug("a%41") is None  # slug writes "aA"
    assert unslug("%zz") is None and unslug("%FF") is None and unslug("a%2f") is None
    assert unslug(" ") is None  # a blank name can't be saved or opened by name


# req: gitsync, layout, case twin, checked
# req: gitsync, layout, too long, checked
def test_name_error():
    assert name_error("x" * 255, []) is None
    too_long = name_error("x" * 256, [])
    assert too_long is not None and too_long[0] == 400
    non_ascii = name_error("é" * 43, [])  # 258 bytes encoded
    assert non_ascii is not None and non_ascii[0] == 400
    twin = name_error("Sales", ["sales"])
    assert twin is not None and twin[0] == 409 and "'sales'" in twin[1]
    assert name_error("sales", ["sales", "Sales"]) is None  # not new
    assert name_error("É", ["é"]) is None  # folders differ on any filesystem


# --- parse_document validation ---------------------------------------------


# req: export, api, import refused
def test_parse_rejects_non_mapping_and_unknown_kind():
    with pytest.raises(YamlIOError):
        parse_document("- just\n- a list\n")
    with pytest.raises(YamlIOError):
        parse_document("kind: nope\n")
    with pytest.raises(YamlIOError):
        parse_document("query_name: no kind\n")


# req: export, api, import refused
def test_parse_rejects_invalid_yaml():
    with pytest.raises(YamlIOError):
        parse_document("kind: [unclosed\n")


# req: export, format, saved queries, refused
def test_saved_queries_are_refused_not_ignored(default_ws_id):
    """The removed `query` kind, alone or inside a workspace bundle, fails
    with a message that says why — and writes nothing."""
    query = "kind: query\ntype: clickhouse\nquery_name: x\nquery: SELECT 1\n"
    bundle = (
        "kind: workspace\n"
        "queries:\n  - {type: clickhouse, query_name: x, query: SELECT 1}\n"
        "dashboards:\n  - {name: yio beside queries, html: <p/>}\n"
    )
    for doc in (query, bundle):
        with pytest.raises(YamlIOError) as e:
            _run(import_text(doc, default_ws_id))
        assert e.value.status == 400 and "saved queries are no longer supported" in str(e.value)
    assert _run(get_dashboard("yio beside queries", default_ws_id)) is None
    # An empty `queries` list (an older export of a query-free workspace) still imports.
    assert parse_document("kind: workspace\nqueries: []\n") == (
        "workspace",
        {"dashboards": [], "hooks": [], "scripts": []},
    )


# req: export, format, required
def test_parse_dashboard_requires_fields():
    with pytest.raises(YamlIOError):
        parse_document("kind: dashboard\nname: d\nconnection: c\n")  # no html
    with pytest.raises(YamlIOError):
        parse_document("kind: dashboard\nname: d\nconnection: c\nhtml: <p/>\nqueries: [notamap]\n")


# req: export, format, required
def test_parse_workspace_validates_entries():
    doc = "kind: workspace\ndashboards:\n  - name: missing html\n"
    with pytest.raises(YamlIOError):
        parse_document(doc)
    with pytest.raises(YamlIOError):
        parse_document("kind: workspace\ndashboards: notalist\n")


# req: export, format, required
def test_parse_empty_workspace_bundle_is_valid():
    kind, payload = parse_document("kind: workspace\n")
    assert kind == "workspace"
    assert payload == {"dashboards": [], "hooks": [], "scripts": []}


# --- Round trips ------------------------------------------------------------


# req: export, dashboard, round trip
def test_dashboard_export_import_round_trip(default_ws_id):
    _run(
        upsert_dashboard(
            "yio dash",
            "<html>\n<body>v1</body>\n</html>",
            {"panel": "SELECT 1"},
            workspace_id=default_ws_id,
        )
    )
    text = _run(export_dashboard("yio dash", default_ws_id))
    data = yaml.safe_load(text)
    assert data["kind"] == "dashboard" and "connection" not in data

    # Drift the stored copy, then import the export to restore it.
    _run(upsert_dashboard("yio dash", "<p>v2</p>", {}, workspace_id=default_ws_id))
    r = _run(import_text(text, default_ws_id))
    assert r == {"kind": "dashboard", "dashboards": 1, "hooks": 0, "scripts": 0}
    d = _run(get_dashboard("yio dash", default_ws_id))
    assert d is not None
    assert "v1" in d["html"] and d["queries"] == {"panel": "SELECT 1"}


# req: export, workspace, round trip
def test_workspace_export_import_round_trip(default_ws_id, wipe_workspace_entities):
    """Export one workspace's whole content and import it into another."""
    from queryview.workspaces import create_workspace, delete_workspace, resolve

    params = [{"name": "region", "options": ["emea", "apac"]}]
    _run(upsert_dashboard("ws dash", "<p>hi</p>", {"a": "SELECT 3"}, workspace_id=default_ws_id))
    _run(upsert_dashboard("ws dash 2", "<p>{region}</p>", {}, params, workspace_id=default_ws_id))
    text = _run(export_workspace(default_ws_id))
    data = yaml.safe_load(text)
    assert data["kind"] == "workspace" and "queries" not in data
    assert {"ws dash", "ws dash 2"} <= {d["name"] for d in data["dashboards"]}

    _run(create_workspace("yio target"))
    try:
        target = _run(resolve("yio target"))
        r = _run(import_text(text, target.id))
        assert r["kind"] == "workspace" and r["dashboards"] >= 2 and "queries" not in r
        d = _run(get_dashboard("ws dash", target.id))
        assert d is not None and d["queries"] == {"a": "SELECT 3"}
        d2 = _run(get_dashboard("ws dash 2", target.id))
        assert d2 is not None and d2["params"] == params
        # Clean the target so delete_workspace succeeds (it must be empty).
        wipe_workspace_entities(target.id)
    finally:
        _run(delete_workspace("yio target"))


# req: export, format, checked
def test_import_validates_before_writing(default_ws_id):
    """A workspace bundle with one bad entry writes nothing at all."""
    doc = "kind: workspace\ndashboards:\n  - name: good entry\n    html: <p/>\n  - name: bad entry\n"
    with pytest.raises(YamlIOError):
        _run(import_text(doc, default_ws_id))
    assert _run(get_dashboard("good entry", default_ws_id)) is None


# req: export, format, new name, checked
def test_import_refuses_a_case_twin(default_ws_id):
    _run(upsert_dashboard("imp sales", "<p>s</p>", {}, workspace_id=default_ws_id))
    doc = yaml.safe_dump({"kind": "dashboard", "name": "Imp sales", "html": "<p>x</p>", "queries": {}})
    with pytest.raises(YamlIOError) as e:
        _run(import_text(doc, default_ws_id))
    assert e.value.status == 409
    assert _run(get_dashboard("Imp sales", default_ws_id)) is None


# req: export, format, new name, checked
def test_import_refuses_twins_inside_one_bundle(default_ws_id):
    entries = [{"name": n, "html": "<p>x</p>", "queries": {}} for n in ("imp A", "imp a")]
    with pytest.raises(YamlIOError) as e:
        _run(import_text(yaml.safe_dump({"kind": "workspace", "dashboards": entries}), default_ws_id))
    assert e.value.status == 409
    assert _run(get_dashboard("imp A", default_ws_id)) is None and _run(get_dashboard("imp a", default_ws_id)) is None


_ORDERS = {"connection": "warehouse", "query": "SELECT 1"}


# req: export, dashboard, round trip
def test_dashboard_from_data_entries():
    def from_data(q):
        return dashboard_from_data({"name": "d", "html": "<p>", "queries": q})

    assert from_data({"orders": _ORDERS})["queries"] == {"orders": _ORDERS}
    with pytest.raises(YamlIOError, match="query 'orders': connection must be a non-empty string"):
        from_data({"orders": {"query": "SELECT 1"}})
    with pytest.raises(YamlIOError, match=MIXED):
        from_data({"orders": _ORDERS, "sales": "SELECT 1"})
    plain = {"name": "d", "html": "<p>", "queries": {"sales": "SELECT 1"}, "params": []}
    assert dashboard_to_data(dashboard_from_data(plain)) == {
        "name": "d",
        "html": "<p>",
        "queries": {"sales": "SELECT 1"},
    }


# --- Hooks ------------------------------------------------------------------

HOOK = "async def hook():\n    return 'a'\n"


# req: export, hook, round trip
def test_hook_round_trip(default_ws_id):
    _run(hooks.upsert_hook("yio_hook", HOOK, 120, ["A"], workspace_id=default_ws_id))
    ws = _run(resolve_ws(DEFAULT_WORKSPACE))
    filename, text = _run(export("hook", "yio_hook", ws))
    assert filename == "yio_hook.hook.yaml"
    assert yaml.safe_load(text) == {"kind": "hook", "name": "yio_hook", "script": HOOK, "every": 120, "env": ["A"]}
    _run(hooks.upsert_hook("yio_hook", "x", 600, [], workspace_id=default_ws_id))
    assert _run(import_text(text, default_ws_id)) == {"kind": "hook", "dashboards": 0, "hooks": 1, "scripts": 0}
    got = _run(hooks.get_hook("yio_hook", default_ws_id)) or {}
    assert (got.get("script"), got.get("every"), got.get("env")) == (HOOK, 120, ["A"])


# req: export, api, export refused
def test_export_missing_hook_404(default_ws_id):
    with pytest.raises(YamlIOError) as e:
        _run(export("hook", "yio_nohook", _run(resolve_ws(DEFAULT_WORKSPACE))))
    assert e.value.status == 404


# req: export, workspace, round trip
def test_workspace_export_carries_hooks(default_ws_id):
    _run(hooks.upsert_hook("yio_ws_hook", HOOK, 60, [], workspace_id=default_ws_id))
    data = yaml.safe_load(_run(export_workspace(default_ws_id)))
    assert {"name": "yio_ws_hook", "script": HOOK, "every": 60, "env": []} in data["hooks"]


# req: export, format, checked
def test_import_workspace_bad_hook_writes_nothing(default_ws_id):
    doc = (
        "kind: workspace\ndashboards:\n  - {name: yio good dash, html: <p/>}\n"
        "hooks:\n  - {name: yio_good, script: x, every: 60}\n  - {name: yio_bad, script: x, every: 5}\n"
    )
    with pytest.raises(YamlIOError) as e:
        _run(import_text(doc, default_ws_id))
    assert "hooks[1]" in str(e.value) and "every" in str(e.value)
    assert _run(get_dashboard("yio good dash", default_ws_id)) is None
    assert _run(hooks.get_hook("yio_good", default_ws_id)) is None


# --- Saved scripts ----------------------------------------------------------

SQL = "SELECT 1\nFROM staging_orders"


# req: export, script, round trip
def test_script_round_trip(default_ws_id):
    _run(saved_scripts.upsert_script("yio_load", SQL, workspace_id=default_ws_id))
    filename, text = _run(export("script", "yio_load", _run(resolve_ws(DEFAULT_WORKSPACE))))
    assert filename == "yio_load.script.yaml"
    assert yaml.safe_load(text) == {"kind": "script", "name": "yio_load", "script": SQL}
    _run(saved_scripts.upsert_script("yio_load", "SELECT 2", workspace_id=default_ws_id))
    assert _run(import_text(text, default_ws_id)) == {"kind": "script", "dashboards": 0, "hooks": 0, "scripts": 1}
    got = _run(saved_scripts.get_script("yio_load", default_ws_id)) or {}
    assert got.get("script") == SQL


# req: export, api, export refused
def test_export_missing_script_404(default_ws_id):
    with pytest.raises(YamlIOError) as e:
        _run(export("script", "yio_noscript", _run(resolve_ws(DEFAULT_WORKSPACE))))
    assert e.value.status == 404


# req: export, workspace, round trip
def test_workspace_document_carries_scripts(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    assert "scripts" not in yaml.safe_load(_run(export_workspace(default_ws_id)))
    _run(saved_scripts.upsert_script("yio_ws_script", SQL, workspace_id=default_ws_id))
    text = _run(export_workspace(default_ws_id))
    assert yaml.safe_load(text)["scripts"] == [{"name": "yio_ws_script", "script": SQL}]
    wipe_workspace_entities(default_ws_id)
    assert _run(import_text(text, default_ws_id))["scripts"] == 1
    assert (_run(saved_scripts.get_script("yio_ws_script", default_ws_id)) or {}).get("script") == SQL


# req: export, format, checked
def test_import_refuses_bad_script(default_ws_id):
    for doc, msg in (
        ("kind: script\nname: a b\nscript: SELECT 1\n", "script name is letters, digits and _"),
        ("kind: script\nname: yio_bad\nscript: '  '\n", "script is required"),
        (
            "kind: widget\nname: x\n",
            "malformed document: kind must be 'dashboard', 'hook', 'script' or 'workspace'",
        ),
    ):
        with pytest.raises(YamlIOError) as e:
            _run(import_text(doc, default_ws_id))
        assert e.value.status == 400 and msg in str(e.value)
    with pytest.raises(YamlIOError) as e:
        _run(
            import_text(
                "kind: workspace\nscripts:\n  - {name: yio_ok, script: x}\n  - {name: 'b b', script: x}\n",
                default_ws_id,
            )
        )
    assert "scripts[1]" in str(e.value)
    assert _run(saved_scripts.get_script("yio_ok", default_ws_id)) is None


# req: storage, upgrade, old keys, refused
def test_a_file_with_the_old_keys_is_refused_by_name(default_ws_id):
    old_query = {"queries": {"orders": {"connection": "warehouse", "sql": "SELECT 1"}}}
    old_param = {"params": [{"name": "region", "options_sql": "SELECT r"}]}
    for part, said in (
        (old_query, "malformed dashboard file: query 'orders': sql is now query"),
        (old_param, "malformed dashboard file: invalid params[0] options_sql is now options_query"),
    ):
        with pytest.raises(YamlIOError) as e:
            dashboard_from_data({"name": "d", "html": "<p>", **part})
        assert str(e.value) == said
    with pytest.raises(YamlIOError) as e:
        _run(import_text("kind: script\nname: yio_legacy\nsql: SELECT 1\n", default_ws_id))
    assert str(e.value) == "malformed script document: sql is now script"


# req: storage, files, strict, import
@pytest.mark.parametrize(
    "doc, said",
    [
        (
            "kind: dashboard\nname: d\nhtml: <p>\nconnection: warehouse\n",
            "dashboard document: unknown key 'connection'",
        ),
        ("kind: hook\nname: h\nscript: x\nevery: 60\ntimeout: 5\n", "hook document: unknown key 'timeout'"),
        ("kind: script\nname: s\nscript: x\nnote: y\n", "script document: unknown key 'note'"),
        ("kind: workspace\nwidgets: []\n", "workspace document: unknown key 'widgets'"),
        ("kind: workspace\ndashboards:\n  - {name: d, html: <p>, theme: dark}\n", "dashboards[0]: unknown key 'theme'"),
        (
            "kind: dashboard\nname: d\nhtml: <p>\nparams:\n  - {name: region, options: [eu], label: Region}\n",
            "dashboard document: invalid params[0] 'region' unknown key 'label'",
        ),
    ],
)
def test_a_document_with_an_unknown_key_is_refused(doc, said, default_ws_id):
    with pytest.raises(YamlIOError) as e:
        _run(import_text(doc, default_ws_id))
    assert e.value.status == 400 and str(e.value).endswith(said)


# req: export, files
def test_export_reads_files_and_import_writes_them(clone_base):
    ws = _run(resolve_ws(DEFAULT_WORKSPACE))
    d = clone_base / str(ws.id) / "scripts" / "by_hand"
    d.mkdir(parents=True)
    (d / "script.sql").write_text("SELECT 42")
    text = _run(export_workspace(ws.id))
    assert "by_hand" in text and "SELECT 42" in text
    (d / "script.sql").unlink()
    d.rmdir()
    _run(import_text(text, ws.id))
    assert (d / "script.sql").read_text() == "SELECT 42"


# req: export, broken, refused
def test_export_of_a_broken_item_is_refused(clone_base):
    ws = _run(resolve_ws(DEFAULT_WORKSPACE))
    d = clone_base / str(ws.id) / "scripts" / "bad"
    d.mkdir(parents=True)
    (d / "script.sql").write_text(" ")
    for kind, name in (("script", "bad"), ("workspace", "")):
        with pytest.raises(YamlIOError) as e:
            _run(export(kind, name, ws))
        assert e.value.status == 409 and "script is required" in str(e.value)


# req: export, format, all or nothing
def test_import_with_a_hook_twin_writes_nothing(default_ws_id):
    _run(hooks.upsert_hook("imp_refresh", "async def hook():\n    return '1'\n", 60, [], workspace_id=default_ws_id))
    doc = {
        "kind": "workspace",
        "dashboards": [{"name": "imp partial", "html": "<p>x</p>", "queries": {}}],
        "hooks": [{"name": "Imp_refresh", "script": "async def hook():\n    return '2'\n", "every": 60}],
        "scripts": [],
    }
    try:
        with pytest.raises(YamlIOError) as e:
            _run(import_text(yaml.safe_dump(doc), default_ws_id))
        assert e.value.status == 409 and _run(get_dashboard("imp partial", default_ws_id)) is None
    finally:
        _run(hooks.delete_hook("imp_refresh", workspace_id=default_ws_id))
