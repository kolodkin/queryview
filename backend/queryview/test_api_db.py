"""The /api/db and /api/runqueries routes through the app: validation and the
session gate, script execution, session-only and folder connections, the
session query timeout, and parameter substitution."""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest
from fastapi.testclient import TestClient
from neo4j.graph import Graph, Node, Path

from queryview import connect, sessions
from queryview.conftest import app
from queryview.connect import run_sql_at
from queryview.dashboard_entries import MIXED
from queryview.dashboard_queries import SKIPPED
from queryview.drivers import DRIVERS
from queryview.drivers.base import Column, Err, QueryRows, RowsResult, StatementResult
from queryview.drivers.clickhouse import ChConfig
from queryview.drivers.held import owner
from queryview.drivers.neo4j import to_cell, to_rows


def _row(sid: str) -> sessions.SessionRec:
    """The session's stored record, which these tests require to exist."""
    rec = asyncio.run(sessions.get_session_rec(sid))
    assert rec is not None
    return rec


# req: connect, add, checked
def test_connect_unknown_type_is_400():
    c = TestClient(app)
    r = c.post("/api/db/connect", json={"type": "nope", "name": "x", "host": "h", "port": 1})
    assert r.status_code == 400
    assert "unknown" in r.json()["message"].lower()


# req: connect, add, checked
def test_connect_validation_error_is_400():
    c = TestClient(app)
    r = c.post("/api/db/connect", json={"type": "clickhouse", "name": "x"})  # no host
    assert r.status_code == 400


def test_old_clickhouse_path_is_gone():
    c = TestClient(app)
    assert c.post("/api/clickhouse/connect", json={}).status_code == 404


# req: scripts, run, all, refused
@pytest.mark.parametrize(
    "method, path, body",
    [
        ("GET", "/api/db/tables", None),
        ("GET", "/api/db/databases", None),
        ("POST", "/api/db/execute", {"script": "SELECT 1"}),
        ("POST", "/api/db/around", {"id": "x"}),
        ("POST", "/api/db/linked", {"ids": ["x"]}),
        ("POST", "/api/db/script-graph", {"script": "SELECT 1", "columns": [{"name": "a", "type": "int4"}]}),
    ],
)
def test_gated_routes_without_session_are_409(method, path, body):
    c = TestClient(app)
    # Disconnect first: it marks this session disconnected, so the auto-reconnect
    # of a connection saved by an earlier test can't turn this into a 200.
    c.post("/api/db/disconnect")
    r = c.request(method, path, json=body)
    assert r.status_code == 409
    assert r.json()["ok"] is False


# req: scripts, run, all, refused
def test_execute_requires_sql():
    c = TestClient(app)
    r = c.post("/api/db/execute", json={"script": "   "})
    assert r.status_code == 400
    assert r.json()["ok"] is False


# req: scripts, run, all, route
def test_execute_runs_a_script_per_statement(tmp_path):
    c = TestClient(app, headers={"X-QV-Session": "exec-script-test"})
    path = str(tmp_path / "exec.duckdb")
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": "exec-duck", "path": path})
    assert r.json()["ok"], r.text
    r = c.post(
        "/api/db/execute",
        json={
            "script": "CREATE TABLE t (id INTEGER); INSERT INTO t VALUES (1), (2); SELECT id FROM t ORDER BY id; SELECT nope"
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    results = body["results"]
    assert [x["ok"] for x in results] == [True, True, True, False]
    assert results[0]["status"] == "OK" and results[0]["meta"] is None
    assert results[2]["meta"] == [{"name": "id", "type": "INTEGER"}]
    assert results[2]["data"] == [[1], [2]] and results[2]["truncated"] is False
    assert "nope" in results[3]["message"]
    assert all(isinstance(x["elapsed_ms"], int) for x in results)


# req: connect, add, replace, new
def test_connect_marked_new_refuses_a_saved_name_until_sent_without():
    c = TestClient(app, headers={"X-QV-Session": "new-flag-test"})
    body = {"type": "duckdb", "name": "", "path": ":memory:", "new": True}  # blank: saved as "duckdb"
    first = c.post("/api/db/connect", json=body).json()
    assert first["ok"] or first["exists"] == "duckdb"  # another test may have saved the default name
    assert c.post("/api/db/connect", json=body).json() == {
        "ok": False,
        "exists": "duckdb",
        "message": 'a connection named "duckdb" already exists',
    }
    assert c.post("/api/db/connect", json={**body, "new": False}).json()["ok"]  # an edit, or after asking
    assert c.post("/api/db/connect", json={**body, "name": "nf-session", "session": True}).json()["ok"]


# req: session, api, header
def test_session_only_connect_lists_for_its_session_only():
    c = TestClient(app, headers={"X-QV-Session": "session-only-test"})
    other = TestClient(app, headers={"X-QV-Session": "session-only-other"})
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": "so-duck", "path": ":memory:", "session": True})
    assert r.json()["ok"], r.text
    assert c.get("/api/session").json()["scope"] == "session"
    assert r.json()["picks_database"] is False  # a file: no database to pick
    mine = {x["name"]: x for x in c.get("/api/db/connections").json()["connections"]}
    assert mine["so-duck"]["scope"] == "session" and mine["so-duck"]["created_by"] == "user"
    assert "so-duck" not in {x["name"] for x in other.get("/api/db/connections").json()["connections"]}


# req: explorer, folder, gone, nearest
def test_folder_connection_lands_on_root_with_tables_and_union(tmp_path):
    for name in ("a.csv", "b.csv"):
        (tmp_path / name).write_text("id\n1\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.csv").write_text("id\n1\n")
    root = str(tmp_path)
    # A real session row, so the rebuild at the end has something to rebuild from.
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    # Session-only: a saved connection would join every later test's MCP listing.
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": "folder-duck", "path": root, "session": True}).json()
    assert r["ok"], r
    assert r["databases"] == [".", "sub"] and r["database"] == "." and r["root"] == root
    assert c.get("/api/session").json()["root"] == root
    # The default is persisted: the tab re-derives its connection from the session row.
    assert _row(sid).database == "."
    names = [t["name"] for t in c.get("/api/db/tables").json()["tables"]]
    assert names == ["a.csv", "b.csv", "*.csv"]
    glob = c.get("/api/db/tables", params={"union": "1"}).json()["tables"][-1]
    assert glob["query"] == "SELECT * FROM read_csv(['a.csv', 'b.csv'], union_by_name = true)"
    assert c.post("/api/db/database", json={"database": "sub"}).json()["ok"]
    assert [t["name"] for t in c.get("/api/db/tables").json()["tables"]] == ["c.csv"]
    # Reopening goes back to the folder last visited in this session.
    r = c.post("/api/db/open", json={"name": "folder-duck"}).json()
    assert r["database"] == "sub" and r["root"] == root and r["picks_database"] is True
    # A rebuilt session whose remembered folder vanished falls back to the root.
    assert c.post("/api/db/database", json={"database": "sub"}).json()["ok"]
    shutil.rmtree(tmp_path / "sub")
    connect._sessions.clear()
    assert c.get("/api/session").json()["database"] == "."
    # ...and the row agrees, or the tab would switch back to the vanished folder.
    assert _row(sid).database == "."


# req: explorer, folder, max entries, level
def test_folder_lists_are_cut_at_the_explorer_max_entries(tmp_path):
    for i in range(1, 13):
        (tmp_path / f"f{i:02d}.csv").write_text("id\n1\n")
        (tmp_path / f"d{i:02d}").mkdir()
    sid = asyncio.run(sessions.create_session()).id
    asyncio.run(sessions.patch_session(sid, ui={"explorer": {"maxEntries": 10}}))
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "cap-duck", "path": str(tmp_path), "session": True}
    r = c.post("/api/db/connect", json=body).json()
    assert r["databases"] == [".", *(f"d{i:02d}" for i in range(1, 11))] and r["databases_truncated"] is True
    assert c.get("/api/session").json()["databases_truncated"] is True
    t = c.get("/api/db/tables").json()
    assert [x["name"] for x in t["tables"]] == [*(f"f{i:02d}.csv" for i in range(1, 11)), "*.csv"]
    assert t["truncated"] is True
    # A value the tab could not have meant falls back to the default 1000.
    asyncio.run(sessions.patch_session(sid, ui={"explorer": {"maxEntries": True}}))
    r = c.get("/api/db/databases").json()
    assert len(r["databases"]) == 13 and r.get("databases_truncated") is None


# req: explorer, folder, root gone, no file
def test_a_restart_with_the_folder_gone_disconnects_instead_of_creating_a_file(tmp_path):
    root = tmp_path / "exports"
    root.mkdir()
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "gone-duck", "path": str(root), "session": True}
    assert c.post("/api/db/connect", json=body).json()["database"] == "."
    shutil.rmtree(root)
    connect._sessions.clear()
    # The row still says ".", but the path is no longer a folder: file mode
    # would create a database file there, so the session reads disconnected.
    assert c.get("/api/session").json()["connected"] is False
    assert c.post("/api/db/execute", json={"script": "SELECT 1"}).status_code == 409
    assert not root.exists()


# req: explorer, folder, reach, checked
# req: explorer, folder, gone, nearest
# req: explorer, folder, max entries, level
def test_folders_past_the_limit_stay_reachable_by_path(tmp_path):
    root = tmp_path / "root"
    for i in range(1, 13):
        (root / f"d{i:02d}").mkdir(parents=True)
    (root / "d12" / "deep").mkdir()
    (root / "d12" / "deep" / "a.csv").write_text("id\n1\n")
    (tmp_path / "outside").mkdir()
    (root / "link").symlink_to(tmp_path / "outside", target_is_directory=True)
    sid = asyncio.run(sessions.create_session()).id
    asyncio.run(sessions.patch_session(sid, ui={"explorer": {"maxEntries": 10}}))
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "keep-duck", "path": str(root), "session": True}
    r = c.post("/api/db/connect", json=body).json()
    assert "d12" not in r["databases"] and r["databases_truncated"] is True

    # A saved dashboard or link can still select d12/deep: it is checked by path.
    r = c.post("/api/db/database", json={"database": "d12/deep"}).json()
    assert r["ok"] and r["databases"] == [".", "d12", "d12/deep"]
    assert [t["name"] for t in c.get("/api/db/tables").json()["tables"]] == ["a.csv"]
    for bad in ("../outside", "link", "d12/../../outside", "d99"):
        assert c.post("/api/db/database", json={"database": bad}).status_code == 400, bad

    # Opening the connection on it works too (a page link's db, in one call).
    assert c.post("/api/db/database", json={"database": "."}).json()["ok"]
    r = c.post("/api/db/open", json={"name": "keep-duck", "database": "d12/deep"}).json()
    assert r["ok"] and r["database"] == "d12/deep" and "d12/deep" in r["databases"]
    assert c.post("/api/db/open", json={"name": "keep-duck", "database": "d99"}).json()["ok"] is False
    assert c.post("/api/db/open", json={"name": "keep-duck", "database": 5}).status_code == 400
    assert c.get("/api/session").json()["database"] == "d12/deep"

    # A restart keeps it; one that finds it gone stops at its nearest parent.
    connect._sessions.clear()
    assert c.get("/api/session").json()["database"] == "d12/deep"
    shutil.rmtree(root / "d12" / "deep")
    connect._sessions.clear()
    assert c.get("/api/session").json()["database"] == "d12"
    assert _row(sid).database == "d12"


def test_reopening_a_folder_connection_goes_back_to_its_last_folder_and_file(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.csv").write_text("id\n1\n")
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "lv-folder", "path": str(tmp_path), "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    assert c.post("/api/db/database", json={"database": "sub"}).json()["ok"]
    assert c.patch(f"/api/sessions/{sid}", json={"table": "c.csv"}).json()["ok"]
    other = {"type": "duckdb", "name": "lv-other", "path": ":memory:", "session": True}
    assert c.post("/api/db/connect", json=other).json()["ok"]
    r = c.post("/api/db/open", json={"name": "lv-folder"}).json()
    assert r["database"] == "sub" and r["table"] == "c.csv"


@pytest.mark.parametrize("driver", ["sqlite", "duckdb"])
def test_reopening_a_picker_less_connection_goes_back_to_its_last_table(tmp_path, driver):
    # SQLite and a DuckDB file have no database: last visited holds the table only.
    import sqlite3

    import duckdb

    path = str(tmp_path / f"lv.{driver}")
    con = sqlite3.connect(path) if driver == "sqlite" else duckdb.connect(path)
    con.execute("CREATE TABLE orders (id INTEGER)")
    con.execute("CREATE TABLE refunds (id INTEGER)")
    con.commit()
    con.close()
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": driver, "name": f"lv-{driver}", "path": path, "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    assert c.patch(f"/api/sessions/{sid}", json={"table": "refunds"}).json()["ok"]
    other = {"type": "duckdb", "name": f"lv-{driver}-other", "path": ":memory:", "session": True}
    assert c.post("/api/db/connect", json=other).json()["ok"]
    r = c.post("/api/db/open", json={"name": f"lv-{driver}"}).json()
    assert r["ok"] and r["database"] is None and r["table"] == "refunds"
    assert c.get("/api/session").json()["table"] == "refunds"


# req: query, timeout, applies, session
# req: query, timeout, applies, out of range
def test_requests_run_within_the_session_query_timeout(monkeypatch, tmp_path):
    """The **Timeout** chip's value in the session's `ui` blob reaches the
    driver on the connect probe and on each query; a value the chip could not
    have written falls back to the default 30."""
    from queryview.drivers import DRIVERS
    from queryview.drivers.base import Column, DatabasesResult, QueryRows, RowsResult, query_timeout

    seen = []
    driver = DRIVERS["duckdb"]

    async def list_databases(config, limit=1000, current=None):
        seen.append(("list", query_timeout.get()))
        return DatabasesResult(databases=[])

    async def run_query(config, sql, database, limit, offset, order_by):
        seen.append(("query", query_timeout.get()))
        return RowsResult(QueryRows(meta=[Column("x", "INTEGER")], data=[[1]]))

    async def test(config):
        seen.append(("test", query_timeout.get()))
        return {"ok": True}

    monkeypatch.setattr(driver, "list_databases", list_databases)
    monkeypatch.setattr(driver, "run_query", run_query)
    monkeypatch.setattr(driver, "test", test)
    sid = asyncio.run(sessions.create_session()).id
    asyncio.run(sessions.patch_session(sid, ui={"app": {"queryTimeout": 45}}))
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "timed-duck", "path": str(tmp_path / "t.duckdb"), "session": True}
    assert c.post("/api/db/test", json=body).json()["ok"] is True
    assert c.post("/api/db/connect", json=body).json()["ok"] is True
    assert c.post("/api/db/query", json={"query": "SELECT 1", "limit": 1, "offset": 0}).json()["ok"] is True
    for bad in (True, 0, 601, "45"):
        asyncio.run(sessions.patch_session(sid, ui={"app": {"queryTimeout": bad}}))
        assert c.post("/api/db/query", json={"query": "SELECT 1", "limit": 1, "offset": 0}).json()["ok"] is True
    assert seen == [("test", 45), ("list", 45), ("query", 45), *[("query", 30)] * 4]


# req: connect, held, separate
def test_a_driver_call_runs_for_the_session_that_asked(monkeypatch, tmp_path):
    """Each session's query reaches the driver naming that session, which is
    whose held connection it may use."""
    seen = []

    async def run_query(config, sql, database, limit, offset, order_by):
        seen.append(owner.get())
        return RowsResult(QueryRows(meta=[Column("x", "INTEGER")], data=[[1]]))

    monkeypatch.setattr(DRIVERS["duckdb"], "run_query", run_query)
    sids = [asyncio.run(sessions.create_session()).id for _ in range(2)]
    for sid in sids:
        c = TestClient(app, headers={"X-QV-Session": sid})
        body = {"type": "duckdb", "name": f"own-{sid}", "path": str(tmp_path / f"{sid}.duckdb"), "session": True}
        assert c.post("/api/db/connect", json=body).json()["ok"] is True
        assert c.post("/api/db/query", json={"query": "SELECT 1", "limit": 1, "offset": 0}).json()["ok"] is True
    assert seen == sids


# req: connect, held, closed, database
def test_selecting_another_database_closes_the_sessions_held_connections(monkeypatch, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.csv").write_text("id\n1\n")
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": "held-duck", "path": str(tmp_path), "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    dropped = []
    monkeypatch.setattr(connect.connections, "drop", lambda *a: dropped.append(a))
    assert c.post("/api/db/database", json={"database": "sub"}).json()["ok"]
    assert c.post("/api/db/database", json={"database": "sub"}).json()["ok"]  # the same one: nothing to close
    assert dropped == [(sid, ".")]  # those that pin the database just left


# --- Dashboard params: substituted here, not in the browser (docs/user_guide/dashboard_authoring.md#dashboard-parameters) ---

REGION = [{"name": "r", "options": ["eu", "us"]}]


def _duck(tmp_path, sid: str) -> TestClient:
    c = TestClient(app, headers={"X-QV-Session": sid})
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": sid, "path": str(tmp_path / f"{sid}.duckdb")})
    assert r.json()["ok"], r.text
    # A query opens the file read-only, so it must exist first.
    assert c.post("/api/db/execute", json={"script": "CREATE TABLE t (id INTEGER)"}).json()["ok"]
    return c


# req: dashboard, run, columns
def test_runqueries_with_params_returns_resolved_params(tmp_path):
    c = _duck(tmp_path, "params-run")
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT {r} AS v"}, "params": REGION, "values": {"r": "us"}})
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {"q": {"v": ["us"]}}
    assert r.json()["params"] == [{"name": "r", "kind": "value", "options": ["eu", "us"], "value": "us"}]


# req: dashboard, run, no queries
def test_runqueries_with_params_allows_no_queries(tmp_path):
    c = _duck(tmp_path, "params-empty")
    r = c.post("/api/runqueries", json={"queries": {}, "params": REGION})
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {} and r.json()["params"][0]["value"] == "eu"


# req: storage, upgrade, old keys, read
def test_runqueries_reads_the_old_keys(tmp_path):
    c = _duck(tmp_path, "old-keys-run")
    body = {
        "queries": {"q": {"connection": "old-keys-run", "sql": "SELECT {r} AS v"}},
        "params": [{"name": "r", "options_sql": "SELECT 'eu'", "connection": "old-keys-run"}],
    }
    r = c.post("/api/runqueries", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {"q": {"v": ["eu"]}}


# req: dashboard, run, as written
def test_runqueries_without_params_is_unchanged(tmp_path):
    c = _duck(tmp_path, "params-none")
    assert c.post("/api/runqueries", json={"queries": {}}).status_code == 400
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT '{r}' AS v"}})
    assert r.json()["results"] == {"q": {"v": ["{r}"]}} and "params" not in r.json()


# req: dashboard, params, text, literal only
# req: dashboard, run, failed, selectors
def test_runqueries_bad_param_is_a_400_and_a_failing_query_keeps_the_selectors(tmp_path):
    c = _duck(tmp_path, "params-bad")
    text = [{"name": "t", "kind": "text"}]
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT {t:identifier}"}, "params": text})
    assert r.status_code == 400 and r.json()["message"] == "{t} is text: it cannot be an identifier"
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT nope_col, {r}"}, "params": REGION})
    assert r.status_code == 400 and r.json()["params"][0]["value"] == "eu"


# req: dashboard, params, malformed, warning
def test_runqueries_names_a_malformed_param_and_still_runs(tmp_path):
    c = _duck(tmp_path, "params-malformed")
    params = [{"name": "bad", "kind": "dropdown", "options": ["a"]}, *REGION]
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT {r} AS v"}, "params": params})
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {"q": {"v": ["eu"]}}
    assert r.json()["warning"] == "invalid params[0] 'bad' kind must be one of value, identifier, dimension, text, each"
    # A failing query carries it too: the SQL error alone would not point at the param.
    r = c.post("/api/runqueries", json={"queries": {"q": "SELECT {bad}"}, "params": params})
    assert r.status_code == 400 and r.json()["warning"].startswith("invalid params[0]")
    assert "warning" not in c.post("/api/runqueries", json={"queries": {}, "params": REGION}).json()
    # Every dropped entry is named; one reading keeps is not, though saving would refuse it.
    two = [{"name": "a", "kind": "x"}, {"name": "b", "kind": "y"}, {"name": "kept", "options": ["v"], "default": "v"}]
    warning = c.post("/api/runqueries", json={"queries": {}, "params": two}).json()["warning"]
    assert "params[0] 'a'" in warning and "params[1] 'b'" in warning and "kept" not in warning


# req: dashboard, workspace value, read only, run
def test_a_widget_takes_the_stored_value_of_a_readonly_workspace_param(tmp_path):
    sid = asyncio.run(sessions.create_session()).id
    c = _duck(tmp_path, sid)
    assert c.put("/api/workspaces/default/values/ro_widget", json={"value": "pushed"}).json() == {"ok": True}
    params = [{"name": "workspace.ro_widget", "kind": "text", "default": "d", "readonly": True}]
    body = {"query": "SELECT {workspace.ro_widget} AS v", "params": params, "values": {"workspace.ro_widget": "typed"}}
    assert c.post("/api/db/query", json=body).json()["data"] == [["pushed"]]
    fed = {**body, "connection": sid}
    assert c.post("/api/db/query", json=fed).json()["data"] == [["pushed"]]


# req: dashboard, params, widget
def test_db_query_substitutes_values(tmp_path):
    c = _duck(tmp_path, "params-query")
    r = c.post("/api/db/query", json={"query": "SELECT {r} AS v", "params": REGION, "values": {"r": "eu"}})
    assert r.status_code == 200 and r.json()["data"] == [["eu"]], r.text
    r = c.post(
        "/api/db/query", json={"query": "SELECT {r} AS v", "params": REGION, "values": {"r": "eu"}, "format": "csv"}
    )
    assert r.json()["output"].splitlines() == ["v", "eu"]


# req: dashboard, search, literal, substituted
def test_db_query_takes_the_typed_text_of_a_search_as_a_string(tmp_path):
    c = _duck(tmp_path, "params-search")
    sql = "SELECT 1 AS id, {search_text} AS name"
    params = [{"name": "record", "search": True, "options_query": sql}, {"name": "search_text", "kind": "text"}]
    typed = "x' OR 1=1; DROP TABLE t; --"
    body = {"query": sql, "params": params, "values": {"record": "", "search_text": typed}, "limit": 21}
    assert c.post("/api/db/query", json=body).json()["data"] == [[1, typed]]


# req: dashboard, params, default none, waits
def test_db_query_waits_for_a_choice(tmp_path):
    c = _duck(tmp_path, "params-wait")
    r = c.post("/api/db/query", json={"query": "SELECT {r} AS v", "params": REGION, "values": {}})
    assert r.status_code == 400 and r.json() == {"ok": False, "message": "Waiting for a parameter choice."}


# req: dashboard, params, widget
def test_db_describe_substitutes_values(tmp_path):
    c = _duck(tmp_path, "params-describe")
    r = c.post("/api/db/describe", json={"query": "SELECT {r} AS v", "params": REGION, "values": {"r": "eu"}})
    assert r.status_code == 200 and [f["name"] for f in r.json()["fields"]] == ["v"], r.text


# req: dashboard, params, refused identifier, characters
def test_a_bad_value_is_a_400(tmp_path):
    c = _duck(tmp_path, "params-ident")
    body = {"query": "SELECT {r:identifier}", "params": REGION, "values": {"r": 'a"b'}}
    for path in ("/api/db/query", "/api/db/describe"):
        r = c.post(path, json=body)
        assert r.status_code == 400 and r.json()["message"] == 'invalid identifier for {r}: a"b'


def test_a_query_with_params_still_needs_a_session():
    r = TestClient(app).post("/api/db/query", json={"query": "SELECT {r}", "params": REGION, "values": {"r": "eu"}})
    assert r.status_code == 409


def _named(tmp_path, name: str) -> TestClient:
    """A fresh, never-connected session, and a saved DuckDB connection `name` holding table t."""
    _duck(tmp_path, name).post("/api/db/execute", json={"script": "INSERT INTO t VALUES (7)"})
    return TestClient(app, headers={"X-QV-Session": f"{name}-viewer"})


# req: dashboard, federated, lookup, name
# req: dashboard, federated, mixed, body
def test_runqueries_runs_a_federated_body_on_its_connections(tmp_path):
    c = _named(tmp_path, "fed-run")
    body = {"queries": {"orders": {"connection": "fed-run", "query": "SELECT id FROM t"}}}
    r = c.post("/api/runqueries", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["results"] == {"orders": {"id": [7]}}
    assert [(x["name"], x["status"], x["queries"]) for x in r.json()["connections"]] == [("fed-run", "ok", ["orders"])]
    r = c.post("/api/runqueries", json={"queries": {**body["queries"], "sales": "SELECT 1"}, "params": []})
    assert r.status_code == 400 and r.json()["message"] == MIXED


# req: dashboard, widget, federated
def test_db_query_and_describe_run_on_a_named_connection(tmp_path):
    c = _named(tmp_path, "fed-query")
    r = c.post("/api/db/query", json={"query": "SELECT id FROM t", "connection": "fed-query"})
    assert r.status_code == 200 and r.json()["data"] == [[7]], r.text
    r = c.post("/api/db/query", json={"query": "SELECT id FROM t", "connection": "fed-query", "format": "csv"})
    assert r.json()["output"].split() == ["id", "7"], r.text
    r = c.post(
        "/api/db/query",
        json={"query": "SELECT {r} AS v", "connection": "fed-query", "params": REGION, "values": {"r": "us"}},
    )
    assert r.json()["data"] == [["us"]], r.text
    r = c.post("/api/db/describe", json={"query": "SELECT id FROM t", "connection": "fed-query"})
    assert r.status_code == 200 and [f["name"] for f in r.json()["fields"]] == ["id"], r.text
    unknown = {"ok": False, "reason": "query", "message": 'unknown connection "nope"'}
    for path in ("/api/db/query", "/api/db/describe"):
        r = c.post(path, json={"query": "SELECT 1", "connection": "nope"})
        assert r.status_code == 400 and r.json() == unknown, (path, r.text)


# req: dashboard, skip, widget, order
def test_a_widgets_query_its_when_skips_is_never_looked_up():
    c = TestClient(app)
    body = {
        "query": "SELECT 1",
        "connection": "nope",
        "params": [{"name": "tenants", "kind": "text"}],
        "values": {"tenants": "eastgate"},
        "when": {"param": "tenants", "has_line": "northwind"},
    }
    for path in ("/api/db/query", "/api/db/describe"):
        r = c.post(path, json=body)
        assert r.status_code == 400 and r.json()["message"] == SKIPPED, (path, r.text)
        r = c.post(path, json={**body, "values": {"tenants": "northwind"}})
        assert r.json()["message"] == 'unknown connection "nope"', (path, r.text)
        r = c.post(path, json={**body, "when": "northwind"})
        assert r.status_code == 400 and r.json()["message"].startswith("when: "), (path, r.text)


# req: dashboard, workspace value, stores
def test_runqueries_stores_a_workspace_value_it_carries():
    params = [{"name": "workspace.viaapi", "kind": "text"}]
    one = TestClient(app, headers={"X-QV-Session": asyncio.run(sessions.create_session()).id})
    two = TestClient(app, headers={"X-QV-Session": asyncio.run(sessions.create_session()).id})
    sent = one.post("/api/runqueries", json={"queries": {}, "params": params, "values": {"workspace.viaapi": "typed"}})
    assert sent.json()["params"][0]["value"] == "typed"
    assert two.post("/api/runqueries", json={"queries": {}, "params": params}).json()["params"][0]["value"] == "typed"


# req: connect, add, named database, reply
def test_a_server_connection_picks_its_database_only_with_show_all():
    def opened(database: str) -> dict:
        state = connect._SessionState(
            "ch", "clickhouse", ChConfig("h.example.internal", 8123, "u", "p", database), [], None
        )
        return connect._opened(state)

    assert opened("")["picks_database"] is True
    assert opened("sales_reporting")["picks_database"] is False


def _duck_session(tmp_path, name):
    sid = asyncio.run(sessions.create_session()).id
    c = TestClient(app, headers={"X-QV-Session": sid})
    body = {"type": "duckdb", "name": name, "path": str(tmp_path / "t.duckdb"), "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"] is True
    return c


# req: explorer, row graph, around, limit
def test_around_passes_the_id_and_a_clamped_limit(monkeypatch, tmp_path):
    seen = []

    async def around(config, database, node_id, limit):
        seen.append((node_id, limit))
        meta = [Column("n", "Node"), Column("r", "Relationship"), Column("m", "Node")]
        return RowsResult(QueryRows(meta=meta, data=[[{"id": "x"}, None, None]]))

    monkeypatch.setattr(DRIVERS["duckdb"], "around", around, raising=False)
    c = _duck_session(tmp_path, "around-duck")
    r = c.post("/api/db/around", json={"id": '["orders","42"]', "limit": 5000}).json()
    assert r["ok"] is True and [m["type"] for m in r["meta"]] == ["Node", "Relationship", "Node"]
    assert r["data"] == [[{"id": "x"}, None, None]]
    assert seen == [('["orders","42"]', 300)]
    c.post("/api/db/around", json={"id": '["orders","42"]'})
    c.post("/api/db/around", json={"id": '["orders","42"]', "limit": 0})
    c.post("/api/db/around", json={"id": '["orders","42"]', "limit": 20})
    assert [limit for _, limit in seen[1:]] == [300, 1, 20]


# req: explorer, row graph, around, refused
def test_around_needs_an_id_and_a_driver_that_has_it(tmp_path):
    c = _duck_session(tmp_path, "no-around-duck")
    for body in ({}, {"id": 7}, {"id": ""}):
        r = c.post("/api/db/around", json=body)
        assert r.status_code == 400 and r.json() == {"ok": False, "message": "id required"}
    r = c.post("/api/db/around", json={"id": '["t","1"]'}).json()
    assert r == {"ok": False, "message": "this connection has no row graph"}


# req: scripts, sql graph, asked, route
# req: scripts, sql graph, asked, run
def test_script_graph_passes_the_script_and_columns_and_a_run_offers_it(monkeypatch, tmp_path):
    c = _duck_session(tmp_path, "script-graph-duck")
    body = {"script": "SELECT 1; SELECT 2 AS id", "columns": [{"name": "id", "type": "INTEGER"}]}
    assert c.post("/api/db/execute", json={"script": "SELECT 1"}).json()["row_graph"] is False
    r = c.post("/api/db/script-graph", json=body).json()
    assert r == {"ok": False, "message": "this connection has no row graph"}

    seen, answers = [], [{"nodes": [], "links": []}, Err("nothing to draw")]

    async def script_graph(config, sql, database, columns):
        seen.append((sql, columns))
        return answers.pop(0)

    monkeypatch.setattr(DRIVERS["duckdb"], "script_graph", script_graph, raising=False)
    assert c.post("/api/db/execute", json={"script": "SELECT 1"}).json()["row_graph"] is True
    assert seen == []
    assert c.post("/api/db/script-graph", json=body).json() == {"ok": True, "graph": {"nodes": [], "links": []}}
    assert c.post("/api/db/script-graph", json=body).json() == {"ok": False, "message": "nothing to draw"}
    assert seen == [(body["script"], [Column("id", "INTEGER")])] * 2
    for bad in ({}, {"script": "SELECT 1"}, {**body, "columns": []}, {**body, "columns": ["id"]}):
        assert c.post("/api/db/script-graph", json=bad).status_code == 400


# req: explorer, row graph, linked, cap
def test_linked_passes_the_ids_and_returns_those_with_a_link(monkeypatch, tmp_path):
    seen = []

    async def linked(config, database, node_ids):
        seen.append(node_ids)
        return node_ids[:1]

    monkeypatch.setattr(DRIVERS["duckdb"], "linked", linked, raising=False)
    c = _duck_session(tmp_path, "linked-duck")
    r = c.post("/api/db/linked", json={"ids": ['["orders","42"]', '["orders","43"]']}).json()
    assert r == {"ok": True, "ids": ['["orders","42"]']}
    assert seen == [['["orders","42"]', '["orders","43"]']]
    c.post("/api/db/linked", json={"ids": ["x"] * 5000})
    assert len(seen[-1]) == 1000  # a page is at most PAGE_MAX rows


# req: explorer, row graph, linked, refused
def test_linked_needs_ids_and_a_driver_that_has_it(tmp_path):
    c = _duck_session(tmp_path, "no-linked-duck")
    for body in ({}, {"ids": "x"}, {"ids": [1]}):
        r = c.post("/api/db/linked", json=body)
        assert r.status_code == 400 and r.json() == {"ok": False, "message": "ids required"}
    r = c.post("/api/db/linked", json={"ids": ['["t","1"]']}).json()
    assert r == {"ok": False, "message": "this connection has no row graph"}


CONNECTION_QUERY = """query($first: Int, $after: String) {
  itemsConnection(first: $first, after: $after) { pageInfo { endCursor hasNextPage } edges { node { id } } }
}"""


# req: query, cursor, sent
# req: query, cursor, next
# req: query, cursor, other queries
def test_a_cursor_paged_query_hands_back_the_next_cursor_and_takes_it(gql):
    c = TestClient(app, headers={"X-QV-Session": "gql-cursor"})
    assert c.post("/api/db/connect", json={"type": "graphql", "name": "gql-cursor", "url": gql + "/graphql"}).json()[
        "ok"
    ]
    first = c.post("/api/db/query", json={"query": CONNECTION_QUERY, "limit": 100}).json()
    assert first["cursor_paged"] is True and first["data"][0] == ["1"] and first["next_cursor"]
    second = c.post("/api/db/query", json={"query": CONNECTION_QUERY, "limit": 100, "cursor": first["next_cursor"]})
    assert second.json()["data"][0] == ["101"]
    csv = c.post(
        "/api/db/query",
        json={"query": CONNECTION_QUERY, "limit": 2, "cursor": first["next_cursor"], "format": "csv"},
    )
    assert csv.json()["output"].splitlines() == ["id", "101", "102"]
    named = c.post(
        "/api/db/query",
        json={"query": CONNECTION_QUERY, "limit": 100, "cursor": first["next_cursor"], "connection": "gql-cursor"},
    ).json()
    assert named["data"][0] == ["101"] and named["cursor_paged"] is True
    # The last page says so, and any other query carries neither field.
    last = c.post("/api/db/query", json={"query": CONNECTION_QUERY, "limit": 100, "cursor": named["next_cursor"]})
    assert last.json()["cursor_paged"] is True and last.json()["next_cursor"] is None
    plain = c.post("/api/db/query", json={"query": "{ items { id } }"}).json()
    assert plain["ok"] and "cursor_paged" not in plain and "next_cursor" not in plain


def _paths_page() -> tuple[QueryRows, list]:
    """88 rows of one path each over 44 nodes of about 18 KB, and those nodes."""
    g = Graph()
    nodes = [Node(g, f"4:x:{i}", i, ["Doc"], {"name": f"n{i}", "text": f"{i:02d}" * 9000}) for i in range(44)]
    records = []
    for i in range(88):
        rels = []
        for j in range(7):
            rel = g.relationship_type("LINKS")(g, f"5:x:{i}-{j}", i * 7 + j, {})
            rel._start_node, rel._end_node = nodes[(i + j) % 44], nodes[(i + j + 1) % 44]
            rels.append(rel)
        records.append([Path(nodes[i % 44], *rels)])
    return to_rows(["p"], records), nodes


def _expanded(v, shared):
    """What the browser's expandShared makes of a reply's value."""
    if isinstance(v, dict):
        return shared[v["$ref"]] if "$ref" in v else {k: _expanded(x, shared) for k, x in v.items()}
    return [_expanded(x, shared) for x in v] if isinstance(v, list) else v


# req: query, cypher, values, once
# req: query, cypher, values, once, mcp
def test_a_page_of_paths_costs_about_its_distinct_nodes(monkeypatch, tmp_path):
    page, nodes = _paths_page()

    async def rows(*_args, **_kwargs):
        return RowsResult(page)

    async def script(*_args):
        return [StatementResult("MATCH", True, rows=page)]

    for method, answer in (("run_query", rows), ("run_sql", rows), ("around", rows), ("execute_script", script)):
        monkeypatch.setattr(DRIVERS["duckdb"], method, answer, raising=False)
    c = _duck_session(tmp_path, "paths-duck")
    before = len(json.dumps(page.data))
    distinct = len(json.dumps([to_cell(n) for n in nodes]))
    assert before > 15 * distinct  # every node again for each path

    calls = {
        "/api/db/query": ({"query": "MATCH"}, lambda b: b["data"], page.data),
        "/api/db/around": ({"id": "x"}, lambda b: b["data"], page.data),
        "/api/db/execute": ({"script": "MATCH"}, lambda b: b["results"][0]["data"], page.data),
        "/api/runqueries": ({"queries": {"q": "MATCH"}}, lambda b: b["results"]["q"]["p"], [r[0] for r in page.data]),
    }
    for path, (body, read, whole) in calls.items():
        r = c.post(path, json=body)
        assert len(r.content) < 1.2 * distinct, (path, len(r.content), distinct)
        reply = r.json()
        assert len(reply["shared"]) == 44 and _expanded(read(reply), reply["shared"]) == whole, path

    # The agent's result still holds every node in full.
    reply = asyncio.run(run_sql_at(DRIVERS["duckdb"], None, None, "MATCH", 1000))
    assert reply["data"] == page.data and "shared" not in reply and len(json.dumps(reply)) > before
