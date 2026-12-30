"""Tests for the dashboard store and its REST surface. These don't need a real
ClickHouse: the store is pure SQLite, and route tests exercise validation plus
the persist/push path (the runner's happy/bad ClickHouse paths live in e2e)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from queryview import remote, sessions
from queryview.conftest import app
from queryview.connect import _data_dir, _save_active_connection
from queryview.dashboard_entries import MIXED, Entry
from queryview.dashboards import (
    delete_dashboard,
    get_dashboard,
    list_dashboards,
    rename_dashboard,
    upsert_dashboard,
)
from queryview.drivers.clickhouse import ChConfig
from queryview.gitsync import save_and_push
from queryview.itemfiles import ItemError
from queryview.mcp_server import push_dashboard
from queryview.workspaces import DEFAULT_WORKSPACE, resolve


def _run(coro):
    return asyncio.run(coro)


def test_upsert_creates_then_updates_by_name(default_ws_id):
    _run(upsert_dashboard("d1", "<h1>v1</h1>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    got = _run(get_dashboard("d1", default_ws_id))
    assert got is not None
    assert got["html"] == "<h1>v1</h1>"
    assert got["queries"] == {"q": "SELECT 1"}

    _run(upsert_dashboard("d1", "<h1>v2</h1>", {"q": "SELECT 2"}, workspace_id=default_ws_id))
    got = _run(get_dashboard("d1", default_ws_id))
    assert got is not None
    assert got["html"] == "<h1>v2</h1>"
    assert got["queries"] == {"q": "SELECT 2"}


def test_get_dashboard_round_trips_queries_dict(default_ws_id):
    queries: dict[str, Entry] = {"sales": "SELECT * FROM sales", "users": "SELECT count() FROM users"}
    _run(upsert_dashboard("multi", "<div></div>", queries, workspace_id=default_ws_id))
    got = _run(get_dashboard("multi", default_ws_id))
    assert got is not None
    assert got["queries"] == queries


def test_get_missing_dashboard_is_none(default_ws_id):
    assert _run(get_dashboard("does-not-exist", default_ws_id)) is None


def test_rename_dashboard_moves_the_row(default_ws_id):
    old, new = f"sales {uuid.uuid4().hex}", f"sales 2026 {uuid.uuid4().hex}"
    _run(upsert_dashboard(old, "<p>s</p>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    _run(rename_dashboard(old, new, workspace_id=default_ws_id))
    assert _run(get_dashboard(old, default_ws_id)) is None
    got = _run(get_dashboard(new, default_ws_id))
    assert got is not None and got["queries"] == {"q": "SELECT 1"}


def test_rename_dashboard_to_taken_name_raises(default_ws_id):
    a, b = f"a {uuid.uuid4().hex}", f"b {uuid.uuid4().hex}"
    _run(upsert_dashboard(a, "<p>a</p>", {}, workspace_id=default_ws_id))
    _run(upsert_dashboard(b, "<p>b</p>", {}, workspace_id=default_ws_id))
    with pytest.raises(ValueError):
        _run(rename_dashboard(a, b, workspace_id=default_ws_id))
    got_a, got_b = _run(get_dashboard(a, default_ws_id)), _run(get_dashboard(b, default_ws_id))
    assert got_a is not None and got_a["html"] == "<p>a</p>"
    assert got_b is not None and got_b["html"] == "<p>b</p>"


def test_rename_missing_dashboard_raises(default_ws_id):
    with pytest.raises(ItemError, match="not found"):
        _run(rename_dashboard(f"nope {uuid.uuid4().hex}", "x", workspace_id=default_ws_id))


def test_delete_dashboard(default_ws_id):
    name = f"ops {uuid.uuid4().hex}"
    _run(upsert_dashboard(name, "<p>o</p>", {}, workspace_id=default_ws_id))
    _run(delete_dashboard(name, workspace_id=default_ws_id))
    assert _run(get_dashboard(name, default_ws_id)) is None
    with pytest.raises(ItemError, match="not found"):
        _run(delete_dashboard(name, workspace_id=default_ws_id))


def test_list_dashboards_orders_by_name_and_omits_payload(default_ws_id):
    _run(upsert_dashboard("zeta", "<i></i>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    _run(upsert_dashboard("alpha", "<i></i>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    names = [d["name"] for d in _run(list_dashboards(default_ws_id))]
    assert names.index("alpha") < names.index("zeta")
    row = next(d for d in _run(list_dashboards(default_ws_id)) if d["name"] == "alpha")
    assert set(row) == {"name", "updated_at", "error"}
    assert row["error"] is None


def _default_ws():
    return _run(resolve(DEFAULT_WORKSPACE))


# req: dashboard, save, api, routes
def test_save_and_push_persists_without_session(default_ws_id):
    pushed, _, _ = _run(save_and_push(_default_ws(), "np", "<p></p>", {"q": "SELECT 1"}, None))
    assert pushed is False
    assert _run(get_dashboard("np", default_ws_id)) is not None


# req: dashboard, save, api, push
def test_save_and_push_delivers_to_registered_session(default_ws_id):
    rid = remote.register(uuid.uuid4().hex)
    try:
        pushed, _, _ = _run(save_and_push(_default_ws(), "pushed", "<p>x</p>", {"q": "SELECT 1"}, rid))
        assert pushed is True
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None
        assert msg["type"] == "dashboard"
        assert msg["name"] == "pushed"
        assert msg["html"] == "<p>x</p>"
        assert msg["queries"] == {"q": "SELECT 1"}
    finally:
        remote.unregister(rid)


# --- REST surface ---------------------------------------------------------


def _post_dash(client, name: str) -> None:
    assert client.post("/api/dashboards", json={"name": name, "html": "<p>x</p>", "queries": {}}).status_code == 200


# req: dashboard, save, api, routes
# req: dashboard, save, api, refused
def test_dashboards_rename_route():
    client = TestClient(app)
    old, new, taken = (f"{p} {uuid.uuid4().hex}" for p in ("ren", "ren new", "ren taken"))
    _post_dash(client, old)
    _post_dash(client, taken)
    assert client.post(f"/api/dashboards/{old}/rename", json={"new_name": " "}).status_code == 400
    assert client.post(f"/api/dashboards/{old}/rename", json={"new_name": taken}).status_code == 409
    r = client.post(f"/api/dashboards/{old}/rename", json={"new_name": new})
    assert r.status_code == 200 and (r.json()["ok"], r.json()["committed"]) == (True, False)
    assert client.get(f"/api/dashboards/{old}").status_code == 404
    assert client.get(f"/api/dashboards/{new}").status_code == 200
    assert client.post(f"/api/dashboards/{old}/rename", json={"new_name": "x"}).status_code == 404


# req: dashboard, save, name, folder
def test_save_and_rename_answer_a_name_the_repo_folder_cannot_hold():
    """The server refuses the name and says why: the UI shows `message` as is."""
    client = TestClient(app)
    for name in ("api Sales", "api other"):
        _post_dash(client, name)
    twin = client.post("/api/dashboards", json={"name": "api sales", "html": "<p>x</p>", "queries": {}})
    assert twin.status_code == 409 and "letter case" in twin.json()["message"]
    long = client.post("/api/dashboards/api other/rename", json={"new_name": "n" * 256})
    assert long.status_code == 400 and "too long" in long.json()["message"]
    assert client.get("/api/dashboards/api sales").status_code == 404
    assert client.get("/api/dashboards/api other").status_code == 200


# req: dashboard, save, api, routes
# req: dashboard, save, api, refused
def test_dashboards_delete_route():
    client = TestClient(app)
    name = f"del {uuid.uuid4().hex}"
    _post_dash(client, name)
    r = client.delete(f"/api/dashboards/{name}")
    assert r.status_code == 200 and (r.json()["ok"], r.json()["committed"]) == (True, False)
    assert client.get(f"/api/dashboards/{name}").status_code == 404
    assert client.delete(f"/api/dashboards/{name}").status_code == 404


def test_runqueries_requires_queries():
    client = TestClient(app)
    assert client.post("/api/runqueries", json={}).status_code == 400
    assert client.post("/api/runqueries", json={"queries": {}}).status_code == 400


# req: dashboard, run, failed, no session
def test_runqueries_on_a_disconnected_session_is_409():
    """A dashboard runs on the viewing session's connection; with none there
    is nothing to run on, and the session (not the request) must change."""
    client = TestClient(app)
    r = client.post("/api/runqueries", json={"queries": {"q": "SELECT 1"}})
    assert r.status_code == 409
    assert r.json()["ok"] is False and r.json()["reason"] == "no-session"


# req: dashboard, run, failed, no session
def test_runqueries_resolves_static_params_on_a_disconnected_session():
    """Nothing here touches a database, so the page still renders."""
    client = TestClient(app)
    params = [
        {"name": "region", "options": ["eu", "us"]},
        {"name": "by_city", "kind": "dimension"},
        {"name": "note", "kind": "text", "default": "hi"},
    ]
    r = client.post("/api/runqueries", json={"queries": {}, "params": params, "values": {"region": "us"}})
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {}
    assert [(p["name"], p["value"]) for p in r.json()["params"]] == [("region", "us"), ("by_city", ""), ("note", "hi")]
    # An options_query needs the connection.
    sql = [{"name": "region", "options_query": "SELECT 'eu'"}]
    assert client.post("/api/runqueries", json={"queries": {}, "params": sql}).status_code == 409


# req: dashboard, save, api, refused
def test_dashboards_upsert_requires_fields():
    client = TestClient(app)
    r = client.post("/api/dashboards", json={"name": "x"})  # no html
    assert r.status_code == 400


# req: dashboard, save, api, routes
def test_dashboards_upsert_persists_and_lists_and_gets():
    client = TestClient(app)
    r = client.post(
        "/api/dashboards",
        json={
            "name": "rest-dash",
            "html": "<h1>hi</h1>",
            "queries": {"q": "SELECT 1"},
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["persisted"] is True and body["pushed"] is False

    listed = client.get("/api/dashboards").json()["dashboards"]
    assert any(d["name"] == "rest-dash" for d in listed)

    got = client.get("/api/dashboards/rest-dash").json()
    assert got["html"] == "<h1>hi</h1>"
    assert got["queries"] == {"q": "SELECT 1"}


# req: dashboard, save, api, refused
def test_dashboards_get_missing_returns_404():
    client = TestClient(app)
    assert client.get("/api/dashboards/missing-one").status_code == 404


# req: dashboard, save, api, push
def test_dashboards_upsert_pushes_to_registered_session():
    rid = remote.register(uuid.uuid4().hex)
    try:
        client = TestClient(app)
        r = client.post(
            "/api/dashboards",
            json={
                "session_id": rid,
                "name": "live-dash",
                "html": "<p></p>",
                "queries": {"q": "SELECT 1"},
            },
        )
        assert r.json()["pushed"] is True
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None
        assert msg["type"] == "dashboard" and msg["name"] == "live-dash"
    finally:
        remote.unregister(rid)


# req: dashboard, agent, push, draft
# req: dashboard, agent, name, draft
# req: dashboard, agent, name, saved only
def test_mcp_upsert_dashboard_pushes_draft_without_persisting(default_ws_id):
    _run(_save_active_connection("c", ChConfig("h", 8123, "u", "p"), "clickhouse"))
    rec = _run(sessions.create_session())
    _run(sessions.set_connection(rec.id, "c"))
    rid = remote.register(rec.id)
    try:
        # The agent can't coin a name: only the user names a new dashboard.
        out = _run(push_dashboard(rid, "<p>d</p>", {"q": "SELECT 1"}, name="draftdash"))
        assert out["pushed"] is False and 'no saved dashboard named "draftdash"' in out["message"]
        out = _run(push_dashboard(rid, "<p>d</p>", {"q": "SELECT 1"}))
        assert out["pushed"] is True and "persisted" not in out
        # Draft: the agent push must NOT persist — only the user's Save does.
        assert _run(get_dashboard("draftdash", default_ws_id)) is None
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None
        assert msg["type"] == "dashboard" and msg["name"] == ""
    finally:
        remote.unregister(rid)


# req: dashboard, agent, folder, own files, read
# req: dashboard, agent, folder, own files, refused
# req: dashboard, agent, folder, params, inline
def test_mcp_push_dashboard_reads_dir(tmp_path):
    _run(_save_active_connection("c-dir", ChConfig("h", 8123, "u", "p"), "clickhouse"))
    rec = _run(sessions.create_session())
    _run(sessions.set_connection(rec.id, "c-dir"))
    rid = remote.register(rec.id)
    try:
        assert "or `dir`" in _run(push_dashboard(rid))["message"]
        assert "absolute" in _run(push_dashboard(rid, dir="sales-overview"))["message"]
        assert "data dir" in _run(push_dashboard(rid, dir=str(_data_dir() / "gitsync")))["message"]
        assert "either" in _run(push_dashboard(rid, "<p>", {"q": "SELECT 1"}, dir=str(tmp_path)))["message"]
        assert "cannot read" in _run(push_dashboard(rid, dir=str(tmp_path)))["message"]

        (tmp_path / "dashboard.html").symlink_to(_data_dir() / "queryview.db")
        assert "data dir" in _run(push_dashboard(rid, dir=str(tmp_path)))["message"]
        (tmp_path / "dashboard.html").unlink()
        # Nor to a file outside the folder: only the folder's own files are read.
        outside = tmp_path.with_name(f"{tmp_path.name}-outside.html")
        outside.write_text("<p>elsewhere</p>", encoding="utf-8")
        (tmp_path / "queries.yaml").write_text("sales: SELECT 1\n", encoding="utf-8")
        (tmp_path / "dashboard.html").symlink_to(outside)
        assert "cannot read dashboard.html" in _run(push_dashboard(rid, dir=str(tmp_path)))["message"]
        (tmp_path / "dashboard.html").unlink()
        (tmp_path / "dashboard.html").write_text("<p>from disk</p>", encoding="utf-8")
        (tmp_path / "queries.yaml").write_text("- not a map\n", encoding="utf-8")
        assert "queries must be" in _run(push_dashboard(rid, dir=str(tmp_path)))["message"]

        (tmp_path / "queries.yaml").write_text("sales: SELECT 1\n", encoding="utf-8")
        (tmp_path / "meta.yaml").write_text("params:\n  - name: region\n    options: [east, west]\n", encoding="utf-8")
        out = _run(push_dashboard(rid, dir=str(tmp_path)))
        assert out["pushed"] is True, out
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None and msg["html"] == "<p>from disk</p>"
        assert msg["queries"] == {"sales": "SELECT 1"} and msg["params"][0]["name"] == "region"

        # Inline params win over meta.yaml.
        assert _run(push_dashboard(rid, params=[], dir=str(tmp_path)))["pushed"] is True
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None and msg["params"] == []
    finally:
        remote.unregister(rid)


# req: dashboard, save, api, workspace
def test_dashboard_names_distinct_per_workspace(default_ws_id):
    from queryview.workspaces import create_workspace, resolve

    _run(create_workspace("t4-iso"))
    other = _run(resolve("t4-iso")).id
    _run(upsert_dashboard("iso d", "<html>1</html>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    _run(upsert_dashboard("iso d", "<html>2</html>", {"q": "SELECT 2"}, workspace_id=other))

    d_default = _run(get_dashboard("iso d", default_ws_id))
    d_other = _run(get_dashboard("iso d", other))
    assert d_default is not None and d_default["html"] == "<html>1</html>"
    assert d_other is not None and d_other["html"] == "<html>2</html>"
    assert "iso d" in [d["name"] for d in _run(list_dashboards(default_ws_id))]
    assert "iso d" in [d["name"] for d in _run(list_dashboards(other))]


# req: dashboard, agent, list
def test_mcp_list_dashboards_scopes_by_session_workspace(default_ws_id):
    from queryview.mcp_server import list_dashboards as mcp_list
    from queryview.workspaces import create_workspace, resolve

    _run(create_workspace("t-mcp-ld"))
    other = _run(resolve("t-mcp-ld")).id
    _run(upsert_dashboard("mcp ld", "<i></i>", {}, workspace_id=other))

    # No session_id -> default workspace: the other workspace's dashboard is absent.
    names = [d["name"] for d in _run(mcp_list())["dashboards"]]
    assert "mcp ld" not in names

    # A session on the other workspace sees it. The workspace comes from the
    # session row now, not from the browser reporting it into the channel.
    rec = _run(sessions.create_session())
    _run(sessions.patch_session(rec.id, workspace="t-mcp-ld"))
    remote.register(rec.id)
    try:
        names = [d["name"] for d in _run(mcp_list(session_id=rec.id))["dashboards"]]
        assert names == ["mcp ld"]
    finally:
        remote.unregister(rec.id)


# req: dashboard, save, api, routes
def test_dashboards_with_a_slash_rename_and_delete():
    client = TestClient(app)
    name = f"ops/latency {uuid.uuid4().hex}"
    _post_dash(client, name)
    assert client.get(f"/api/dashboards/{name}").status_code == 200
    assert client.post(f"/api/dashboards/{name}/rename", json={"new_name": f"{name} 2"}).status_code == 200
    assert client.delete(f"/api/dashboards/{name} 2").status_code == 200


def test_save_reports_no_commit_without_a_remote():
    r = TestClient(app).post("/api/dashboards", json={"name": f"nc {uuid.uuid4().hex}", "html": "<p/>", "queries": {}})
    assert r.json()["committed"] is False


# req: dashboard, save, api, entries
# req: dashboard, save, api, malformed
# req: dashboard, save, api, mixed
def test_dashboards_save_federated_entries():
    client = TestClient(app)
    name = f"fed-{uuid.uuid4().hex[:8]}"
    orders = {"connection": "warehouse", "query": "SELECT 1"}
    body = {"name": name, "html": "<p>x</p>", "queries": {"orders": orders, "bad": {"query": "SELECT 1"}}}
    assert client.post("/api/dashboards", json=body).status_code == 200
    assert client.get(f"/api/dashboards/{name}").json()["queries"] == {"orders": orders}
    r = client.post("/api/dashboards", json={**body, "queries": {"orders": orders, "sales": "SELECT 1"}})
    assert (r.status_code, r.json()["message"]) == (400, MIXED)


# req: storage, upgrade, old keys, read
def test_a_row_and_a_browser_body_with_the_old_keys_read_as_query(default_ws_id):
    old_entry = {"connection": "warehouse", "sql": "SELECT 1"}
    old_param = {"name": "region", "options_sql": "SELECT r", "connection": "warehouse"}
    _run(upsert_dashboard("legacy-row", "<p>x</p>", {"orders": old_entry}, [old_param], workspace_id=default_ws_id))
    d = _run(get_dashboard("legacy-row", default_ws_id)) or {}
    assert d["queries"] == {"orders": {"connection": "warehouse", "query": "SELECT 1"}}
    assert d["params"] == [{"name": "region", "options_query": "SELECT r", "connection": "warehouse"}]
    client = TestClient(app)
    name = f"legacy-{uuid.uuid4().hex[:8]}"
    body = {"name": name, "html": "<p>x</p>", "queries": {"orders": old_entry}, "params": [old_param]}
    assert client.post("/api/dashboards", json=body).status_code == 200
    saved = client.get(f"/api/dashboards/{name}").json()
    assert saved["queries"] == d["queries"] and saved["params"] == d["params"]


# req: dashboard, save, api, entries
# req: dashboard, save, api, mixed
# req: dashboard, skip, undeclared, refused
def test_save_keeps_a_when_and_refuses_one_naming_an_undeclared_param():
    client = TestClient(app)
    name = f"when {uuid.uuid4().hex}"
    entry = {
        "connection": "warehouse",
        "query": "SELECT 1",
        "on_error": "report",
        "when": {"param": "tenants", "has_line": "northwind"},
    }
    body = {"name": name, "html": "<p>x</p>", "queries": {"q": entry}}
    r = client.post("/api/dashboards", json=body)
    assert r.status_code == 400 and r.json()["message"] == "query 'q': when names undeclared param 'tenants'"
    params = [{"name": "tenants", "kind": "text"}]
    assert client.post("/api/dashboards", json={**body, "params": params}).json()["ok"]
    assert client.get(f"/api/dashboards/{name}").json()["queries"] == {"q": entry}
    client.delete(f"/api/dashboards/{name}")


# req: storage, folder, files
def test_dashboard_is_files_in_the_folder(default_ws_id, clone_base):
    _run(upsert_dashboard("Sales / EU", "<p>v1</p>", {"q": "SELECT 1"}, workspace_id=default_ws_id))
    d = clone_base / str(default_ws_id) / "dashboards" / "Sales %2F EU"
    assert (d / "dashboard.html").read_text() == "<p>v1</p>" and (d / "queries.yaml").exists()
    assert not (d / "meta.yaml").exists()
    (d / "dashboard.html").write_text("<p>v2</p>")
    got = _run(get_dashboard("Sales / EU", default_ws_id)) or {}
    assert got["html"] == "<p>v2</p>" and got["rev"] and "commit_sha" not in got


# req: storage, folder, broken
def test_broken_dashboard_is_listed_with_its_error(default_ws_id, clone_base):
    d = clone_base / str(default_ws_id) / "dashboards" / "sales"
    d.mkdir(parents=True)
    (d / "dashboard.html").write_text("<p/>")
    (d / "queries.yaml").write_text("<<<<<<< HEAD\nq: [")
    row = _run(list_dashboards(default_ws_id))[0]
    assert row["name"] == "sales" and "malformed dashboard file" in row["error"]
    with pytest.raises(ItemError):
        _run(get_dashboard("sales", default_ws_id))
    (d / "queries.yaml").unlink()
    assert "queries.yaml is missing" in _run(list_dashboards(default_ws_id))[0]["error"]


# req: gitsync, layout, case twin, checked
def test_dashboard_case_only_twin_refused(default_ws_id):
    _run(upsert_dashboard("sales", "<p/>", {}, workspace_id=default_ws_id))
    with pytest.raises(ValueError, match="letter case"):
        _run(upsert_dashboard("Sales", "<p/>", {}, workspace_id=default_ws_id))
    _run(upsert_dashboard("a/b", "<p/>", {}, workspace_id=default_ws_id))
    with pytest.raises(ValueError, match="'a/b' already exists"):  # the name as typed, not its folder's
        _run(upsert_dashboard("A/b", "<p/>", {}, workspace_id=default_ws_id))


# req: storage, folder, dashboard name
def test_a_folder_named_by_hand_is_listed_with_the_name_it_needs(default_ws_id, clone_base):
    folder = clone_base / str(default_ws_id) / "dashboards" / "ventas-año"
    folder.mkdir(parents=True)
    (folder / "dashboard.html").write_text("<p/>")
    (folder / "queries.yaml").write_text("{}")
    listed = [d for d in _run(list_dashboards(default_ws_id)) if d["name"] == "ventas-año"]
    assert "ventas-a%C3%B1o" in listed[0]["error"]


# req: storage, folder, name
def test_an_empty_dashboard_name_reaches_nothing(default_ws_id, clone_base):
    _run(upsert_dashboard("sales", "<p/>", {}, workspace_id=default_ws_id))
    assert _run(get_dashboard("", default_ws_id)) is None
    with pytest.raises(ItemError, match="not found"):
        _run(delete_dashboard("", workspace_id=default_ws_id))
    with pytest.raises(ItemError, match="not found"):
        _run(rename_dashboard("", "other", workspace_id=default_ws_id))
    assert (clone_base / str(default_ws_id) / "dashboards" / "sales").is_dir()
