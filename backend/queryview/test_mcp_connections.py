"""MCP tools run on the session's connection, or on one they name; the agent
switches only its own tabs."""

from __future__ import annotations

import asyncio
import os
import sqlite3
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, TypeVar

import duckdb

from queryview import connect, remote, sessions
from queryview.connect import _save_active_connection, open_saved
from queryview.drivers import DRIVERS
from queryview.drivers.base import DatabasesResult, DriverConfig, Err
from queryview.drivers.clickhouse import ChConfig
from queryview.drivers.duckdb import DuckConfig
from queryview.drivers.sqlite import SqliteConfig
from queryview.mcp_server import (
    _AGENT_DRIVERS,
    _FILE_KINDS,
    _FILE_REFUSED,
    add_connection,
    list_connections,
    list_databases,
    new_explorer,
    new_script,
    open_explorer,
    push_dashboard,
    push_script,
    run_dashboard,
    run_query,
    run_script,
    session_info,
)

T = TypeVar("T")


def _run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _connected_session(name: str, config: DriverConfig | None = None, conn_type: str = "duckdb") -> str:
    """A new session on a saved connection named `name`, by default on a DuckDB file the agent may use."""
    _run(_save_active_connection(name, config or _agent_duck_config(name), conn_type))
    rec = _run(sessions.create_session())
    assert _run(open_saved(rec.id, name))["ok"]
    return rec.id


# req: query, agent, session
def test_run_query_uses_the_session_connection():
    from queryview.mcp_server import run_query

    sid = _connected_session("sc-duck")
    out = _run(run_query(sid, "SELECT 42 AS answer, 'x' AS label", limit=10))
    assert out["ok"] is True
    assert out["columns"] == ["answer", "label"]
    assert out["rows"] == [[42, "x"]]
    assert len(out["types"]) == 2
    assert "connection" not in out


# req: query, agent, as written
# req: query, agent, truncated
# req: query, agent, read only
def test_run_query_runs_non_select_and_flags_truncation():
    from queryview.mcp_server import run_query

    sid = _connected_session("sc-duck-raw")
    out = _run(run_query(sid, "DESCRIBE SELECT 1 AS a, 2 AS b"))
    assert out["ok"] is True and [r[0] for r in out["rows"]] == ["a", "b"]
    out = _run(run_query(sid, "SELECT * FROM range(5)", limit=3))
    assert out["rows"] == [[0], [1], [2]] and out["truncated"] is True
    # read_only alone would let COPY write a file, or a second statement ride along
    for sql in ("COPY (SELECT 1) TO 'x.csv'", "SELECT 1; SELECT 2"):
        assert _run(run_query(sid, sql))["ok"] is False


# req: query, agent, not connected
def test_run_query_on_disconnected_session_fails():
    from queryview.mcp_server import run_query

    rec = _run(sessions.create_session())
    out = _run(run_query(rec.id, "SELECT 1"))
    assert out == {"ok": False, "message": "not connected"}


# req: query, agent, unknown session
def test_run_query_unknown_session_fails():
    from queryview.mcp_server import run_query

    out = _run(run_query("no-such-session", "SELECT 1"))
    assert out["ok"] is False


# req: dashboard, agent, push, draft
def test_push_dashboard_names_no_connection():
    """The draft carries no connection: it runs on whichever session views it."""
    from queryview.mcp_server import push_dashboard

    sid = _connected_session("sc-dash")
    rid = remote.register(sid)
    try:
        out = _run(push_dashboard(rid, "<p></p>", {"q": "SELECT 1"}))
        assert out["ok"] is True and out["pushed"] is True
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None and msg["type"] == "dashboard" and "connection" not in msg
    finally:
        remote.unregister(rid)


# req: dashboard, agent, folder, name, unknown key
def test_push_dashboard_refuses_a_name_in_the_folders_meta(tmp_path):
    """Only the `name` argument edits a saved dashboard; the folder never names one."""
    (tmp_path / "dashboard.html").write_text("<p></p>")
    (tmp_path / "queries.yaml").write_text("q: SELECT 1\n")
    (tmp_path / "meta.yaml").write_text("name: no such dash\n")
    rid = remote.register(_connected_session("sc-dir"))
    try:
        out = _run(push_dashboard(rid, dir=str(tmp_path)))
        assert out["message"] == "malformed dashboard file: meta.yaml: unknown key 'name'"
        (tmp_path / "meta.yaml").unlink()
        assert _run(push_dashboard(rid, dir=str(tmp_path)))["pushed"] is True
        msg = _run(remote.next_message(rid, 1.0))
        assert msg is not None and msg["name"] == ""
    finally:
        remote.unregister(rid)


# req: dashboard, agent, push, not connected
def test_push_dashboard_on_disconnected_session_fails_without_pushing():
    from queryview.mcp_server import push_dashboard

    rec = _run(sessions.create_session())
    rid = remote.register(rec.id)
    try:
        out = _run(push_dashboard(rid, "<p></p>", {"q": "SELECT 1"}))
        assert out["ok"] is False and out["pushed"] is False
        assert out["message"] == "not connected"
        assert _run(remote.next_message(rid, 0.1)) is None
    finally:
        remote.unregister(rid)


def _agent_duck_config(name: str) -> DuckConfig:
    """A fresh DuckDB file in the suite's AGENT_FILE_PATHS (conftest): one the agent may use."""
    path = Path(os.environ["AGENT_FILE_PATHS"]) / f"{name}.duckdb"
    path.unlink(missing_ok=True)
    duckdb.connect(str(path)).close()
    return DuckConfig(str(path))


def _agent_add(name: str) -> dict:
    """A connection the agent owns, on an offline DuckDB file, added directly."""
    from queryview.connect import add_session_connection

    state, message = _run(
        add_session_connection(connect.AGENT_CONNS, name, _agent_duck_config(name), "duckdb", "agent")
    )
    return {"ok": state is not None, "message": message}


# req: connect, agent, add, kinds
def test_add_connection_refuses_duckdb_and_adds_a_network_one_directly(monkeypatch):
    from queryview.drivers import DRIVERS
    from queryview.drivers.base import DatabasesResult
    from queryview.mcp_server import add_connection, list_connections

    async def two_dbs(config, limit=1000, current=None):
        return DatabasesResult(databases=["a", "b"])

    monkeypatch.setattr(DRIVERS["clickhouse"], "list_databases", two_dbs)
    sid = _run(sessions.create_session()).id
    out = _run(add_connection("ag-duck", "duckdb", {"path": "/etc/passwd"}))
    assert out["ok"] is False and ", ".join(_AGENT_DRIVERS) in out["message"]
    cfg = {"host": "db.example.internal", "port": 8123, "username": "u", "password": "p"}
    out = _run(add_connection("ag-ch", "clickhouse", cfg))
    assert out == {"ok": True, "name": "ag-ch", "type": "clickhouse", "databases": ["a", "b"]}
    entry = _names(_run(list_connections(sid)))["ag-ch"]
    assert entry["scope"] == "session" and entry["created_by"] == "agent"


# req: connect, agent, add, kinds
# req: connect, agent, add, any session
def test_add_connection_adds_a_graphql_endpoint(gql):
    sid = _run(sessions.create_session()).id
    out = _run(add_connection("ag-gql", "graphql", {"url": gql + "/graphql"}))
    assert out == {"ok": True, "name": "ag-gql", "type": "graphql", "databases": []}
    rows = _run(run_query(sid, "{ items { id } }", connection="ag-gql"))
    assert rows["ok"] and rows["rows"] == [["1"], ["2"], ["3"]]


# req: connect, agent, add, kinds
def test_add_connection_adds_a_rest_api(rest):
    out = _run(add_connection("ag-rest", "rest", {"schema_url": rest + "/openapi.json"}))
    assert out == {"ok": True, "name": "ag-rest", "type": "rest", "databases": []}


# req: mcp, session info, rest
def test_session_info_gives_an_endpoint_s_request(rest):
    _run(add_connection("ag-rest-info", "rest", {"schema_url": rest + "/openapi.json"}))
    reply = _run(new_explorer("endpoints", "ag-rest-info"))
    tables = _run(session_info(reply["session_id"]))["tables"]
    assert {"name": "/things/{id}", "query": "GET /things/{id}", "params": ["id"]} in tables
    assert tables[2] == {
        "name": "/things",
        "query": "GET /things?limit=$limit&offset=$offset",
        "params": ["search", "order", "tag"],
    }


# req: connect, files, paths, named
# req: connect, files, paths, own data
# req: connect, files, paths, folder
# req: connect, files, paths, moved
# req: connect, agent, add, kinds
def test_agent_reaches_duckdb_and_sqlite_files_only_inside_agent_file_paths(tmp_path, monkeypatch):
    allowed = tmp_path / "analytics"
    allowed.mkdir()
    duck, outside, lite = allowed / "sales.duckdb", tmp_path / "hr.duckdb", allowed / "ops.sqlite"
    duckdb.connect(str(duck)).execute("CREATE TABLE orders AS SELECT 7 AS n").close()
    duckdb.connect(str(outside)).close()
    sqlite3.connect(lite).close()
    monkeypatch.setenv("AGENT_FILE_PATHS", str(allowed))
    sid = _run(sessions.create_session()).id

    refused = f"the agent may add only {_FILE_KINDS}"
    for name, kind, path in (
        ("af-out", "duckdb", outside),
        ("af-folder", "duckdb", tmp_path),  # holds the listed folder
        ("af-mem", "duckdb", ":memory:"),
    ):
        assert _run(add_connection(name, kind, {"path": str(path)})) == {"ok": False, "message": refused}
    assert _run(add_connection("af-lite", "sqlite", {"path": str(lite)}))["ok"] is True
    # QueryView's own db.sqlite (saved connections, locks) stays out, even when a path covers it.
    monkeypatch.setenv("AGENT_FILE_PATHS", f"{allowed}{os.pathsep}{os.environ['DATA_DIR']}")
    own = {"path": str(connect._db_path())}
    assert _run(add_connection("af-own", "sqlite", own)) == {"ok": False, "message": refused}
    # So does a folder that is it, sits in it or holds it.
    data = Path(os.environ["DATA_DIR"]).resolve()
    (data / "inner").mkdir(exist_ok=True)
    monkeypatch.setenv("AGENT_FILE_PATHS", str(data.parent))
    for folder in (data, data / "inner", data.parent):
        out = _run(add_connection("af-own", "duckdb", {"path": str(folder)}))
        assert out == {"ok": False, "message": refused}, folder
    # The agent's own is checked at every use: once out of the paths, it is refused too.
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path / "elsewhere"))
    assert _run(run_query(sid, "SELECT 1", connection="af-lite"))["message"] == _FILE_REFUSED
    monkeypatch.setenv("AGENT_FILE_PATHS", str(allowed))

    # The user's saved ones: reached by name and in a new tab inside the paths only.
    _run(_save_active_connection("af-saved", DuckConfig(str(duck)), "duckdb"))
    _run(_save_active_connection("af-saved-out", DuckConfig(str(outside)), "duckdb"))
    assert _run(run_query(sid, "SELECT n FROM orders", connection="af-saved"))["rows"] == [[7]]
    assert _run(new_explorer("sales", "af-saved", table="orders"))["ok"] is True
    assert _run(run_query(sid, "SELECT 1", connection="af-saved-out"))["message"] == _FILE_REFUSED
    assert _run(new_script("hr", "SELECT 1", "af-saved-out"))["message"] == _FILE_REFUSED


# req: connect, files, paths, folder
def test_the_agent_reads_a_markdown_file_live_from_a_folder_it_adds(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "STATUS.md").write_text("# Monday")
    (tmp_path / "secret.md").write_text("TOP SECRET")
    # QueryView's data folder, when the folder links to it.
    (notes / "own").symlink_to(os.environ["DATA_DIR"], target_is_directory=True)
    monkeypatch.setenv("AGENT_FILE_PATHS", str(notes))
    sid = _run(sessions.create_session()).id
    assert _run(add_connection("af-notes", "duckdb", {"path": str(notes)}))["ok"] is True
    assert _names(_run(list_connections(sid)))["af-notes"]["reachable"] is True

    status = {
        "connection": "af-notes",
        "query": f"SELECT content FROM read_text('{notes}/STATUS.md')",
    }
    for text in ("# Monday", "# Tuesday"):  # read at each run, never copied
        (notes / "STATUS.md").write_text(text)
        out = _run(run_dashboard(sid, {"status": status}))
        assert out["ok"] is True and text in str(out["results"]), out
    for path in (tmp_path / "secret.md", notes / "own" / "db.sqlite"):
        out = _run(run_query(sid, f"SELECT * FROM read_blob('{path}')", connection="af-notes"))
        assert out["ok"] is False and "Permission" in out["message"]
    written = notes / "new.md"
    out = _run(run_script(sid, f"COPY (SELECT 1) TO '{written}'", connection="af-notes"))
    assert out["results"][0]["ok"] is False and not written.exists()


# req: connect, files, paths, session
# req: connect, files, paths, session, info
def test_an_armed_session_on_a_file_outside_the_paths_is_refused(tmp_path, monkeypatch):
    path, planted = tmp_path / "hr.sqlite", tmp_path / "planted.sqlite"
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE staff AS SELECT 7 AS n")
    _run(_save_active_connection("af-session", SqliteConfig(str(path)), "sqlite"))
    sid = _run(sessions.create_session()).id
    assert _run(open_saved(sid, "af-session"))["ok"]  # as the user, in their own tab
    remote.register(sid)
    calls = {
        "run_query": lambda: run_query(sid, "SELECT n FROM staff"),
        "run_script": lambda: run_script(sid, f"ATTACH '{planted}' AS p; CREATE TABLE p.t (n)"),
        "run_dashboard": lambda: run_dashboard(sid, {"q": "SELECT n FROM staff"}),
        "push_script": lambda: push_script(sid, "SELECT 1", run=True),
        "push_dashboard": lambda: push_dashboard(sid, "<p/>", {"q": "SELECT n FROM staff"}),
        "open_explorer": lambda: open_explorer(sid, "staff"),
    }
    try:
        for name, call in calls.items():
            out = _run(call())
            assert (out["ok"], out["message"]) == (False, _FILE_REFUSED), name
        assert not planted.exists()
        assert _run(remote.next_message(sid, 0.05)) is None  # nothing reached the tab
        info = _run(session_info(sid))
        assert (info["connection"], info["reachable"]) == ("af-session", False)
        assert info["tables"] == [] and info["databases"] == [] and "staff" not in str(info)

        monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))
        for name in ("run_query", "run_dashboard", "push_script", "push_dashboard", "open_explorer"):
            assert _run(calls[name]())["ok"] is True, name
        info = _run(session_info(sid))
        assert info["reachable"] is True and [t["name"] for t in info["tables"]] == ["staff"]
    finally:
        remote.unregister(sid)


# req: connect, files, paths, listed
# req: connect, agent, use, listed
def test_list_connections_marks_file_connections_outside_agent_file_paths(tmp_path, monkeypatch):
    allowed = tmp_path / "analytics"
    allowed.mkdir()
    (tmp_path / "hr" / "payroll").mkdir(parents=True)  # a DuckDB folder outside the paths
    duckdb.connect(str(allowed / "sales.duckdb")).close()
    _run(_save_active_connection("lf-in", DuckConfig(str(allowed / "sales.duckdb")), "duckdb"))
    _run(_save_active_connection("lf-out", DuckConfig(str(tmp_path / "hr")), "duckdb"))
    sid = _run(sessions.create_session()).id

    def reachable(out):
        return {n: c["reachable"] for n, c in _names(out).items() if n.startswith("lf-")}

    monkeypatch.delenv("AGENT_FILE_PATHS", raising=False)
    out = _run(list_connections(sid))
    assert out["file_paths"] == [] and reachable(out) == {"lf-in": False, "lf-out": False}
    monkeypatch.setenv("AGENT_FILE_PATHS", str(allowed))
    out = _run(list_connections(sid))
    assert out["file_paths"] == [str(allowed)] and reachable(out) == {"lf-in": True, "lf-out": False}
    # list_databases shows both too, marked the same way, but never opens the unreachable folder.
    listed = _run(list_databases(sid))
    assert reachable(listed) == {"lf-in": True, "lf-out": False}
    assert _names(listed)["lf-out"] == {"name": "lf-out", "type": "duckdb", "reachable": False}


def _names(out):
    return {c["name"]: c for c in out["connections"]}


# req: connect, agent, add, kinds
# req: connect, agent, add, any session
# req: connect, agent, remove, own
def test_agent_connection_lifecycle():
    """Added in memory only, usable from every session and removable by the agent, never saved."""
    from queryview import connect
    from queryview.mcp_server import list_connections, remove_connection, run_query

    sid = _run(sessions.create_session()).id
    other = _run(sessions.create_session()).id
    duck = {"path": _agent_duck_config("ag-mem").path}
    assert _run(add_connection("ag-mem", "duckdb", duck))["ok"] is True
    assert "ag-mem" not in _run(connect.list_connection_names())
    assert _names(_run(list_connections(other)))["ag-mem"]["created_by"] == "agent"
    assert _run(open_saved(other, "ag-mem"))["ok"]  # another session is on it

    entry = _names(_run(list_connections(sid)))["ag-mem"]
    assert entry["scope"] == "session" and entry["created_by"] == "agent" and entry["active"] is False

    # Queried by name, without switching the session onto it.
    assert _run(run_query(sid, "SELECT 1 AS one", connection="ag-mem"))["rows"] == [[1]]
    assert _names(_run(list_connections(sid)))["ag-mem"]["active"] is False

    assert _run(remove_connection("ag-mem"))["ok"] is True
    assert "ag-mem" not in _names(_run(list_connections(sid)))
    assert _run(run_query(sid, "SELECT 1", connection="ag-mem"))["message"] == 'unknown connection "ag-mem"'
    assert _run(run_query(other, "SELECT 1")) == {"ok": False, "message": "not connected"}  # disconnected with it
    # The user removes one from any tab (its card's ✕), as the agent does.
    assert _agent_add("ag-mem-ui")["ok"]
    assert _run(connect.delete_connection(other, "ag-mem-ui", "")) == {"ok": True}
    assert "ag-mem-ui" not in _names(_run(list_connections(sid)))
    assert _run(run_query(sid, "SELECT 1")) == {"ok": False, "message": "not connected"}


# req: connect, agent, add, refused
def test_add_connection_refuses_a_taken_name_and_bad_input():
    from queryview.mcp_server import add_connection

    _run(_save_active_connection("ag-taken", DuckConfig(":memory:"), "duckdb"))
    cfg = {"host": "db.example.internal", "port": 8123, "username": "u", "password": "p"}
    assert "already exists" in _run(add_connection("ag-taken", "clickhouse", cfg))["message"]
    assert _run(add_connection("x", "nope", {}))["ok"] is False
    assert _run(add_connection("x", "clickhouse", {"host": "h", "port": 0}))["ok"] is False


# req: connect, agent, remove, own
def test_agent_cannot_remove_saved_or_user_connections_nor_switch_to_their_duckdb():
    from queryview.connect import add_session_connection
    from queryview.mcp_server import new_script, remove_connection, run_query

    sid = _connected_session("ag-saved", DuckConfig(":memory:"))
    _run(add_session_connection(sid, "ag-user", DuckConfig(":memory:"), "duckdb", "user"))
    for name in ("ag-saved", "ag-user"):
        out = _run(remove_connection(name))
        assert out["ok"] is False and "ask the user" in out["message"]
    out = _run(new_script("t", "SELECT 1", "ag-saved"))
    assert out["ok"] is False and ", ".join(_AGENT_DRIVERS) in out["message"]
    out = _run(run_query(sid, "SELECT 1", connection="ag-saved", database="x"))
    assert out["ok"] is False and ", ".join(_AGENT_DRIVERS) in out["message"]
    assert "no connection named" in _run(new_script("t", "SELECT 1", "ag-absent"))["message"]


# req: connect, agent, add, any session
def test_agent_switches_to_a_saved_network_connection(monkeypatch):
    from queryview import connect
    from queryview.mcp_server import new_script

    async def one_db(conn_type, config, limit=1000, current=None):  # no live server
        return DatabasesResult(["analytics"]), None

    monkeypatch.setattr(connect, "_list_databases", one_db)
    _run(_save_active_connection("ag-saved-ch", ChConfig("h.example.internal", 8123, "u", "p"), "clickhouse"))
    out = _run(new_script("orders", "SELECT 1", "ag-saved-ch", "analytics"))
    assert out["ok"] is True and out["database"] == "analytics"
    rec = _run(sessions.get_session_rec(out["session_id"]))
    assert rec is not None and (rec.connection_name, rec.tab) == ("ag-saved-ch", "orders")
    remote.unregister(out["session_id"])


# req: connect, open, unknown
def test_open_saved_unknown_connection_lists_available_names():
    _run(_save_active_connection("lc-open", ChConfig("h.example.internal", 8123, "u", "p"), "clickhouse"))
    out = _run(open_saved("lc-open-sid", "lc-absent"))
    assert out["not_found"] is True
    assert "available: " in out["message"] and "lc-open" in out["message"]


# req: connect, open, localhost
def test_localhost_hint_only_inside_container(monkeypatch):
    import queryview.connect as connect

    cfg = ChConfig("localhost", 8123, "u", "p")
    monkeypatch.setattr(connect, "_in_container", lambda: False)
    assert connect._with_localhost_hint("refused", cfg) == "refused"
    monkeypatch.setattr(connect, "_in_container", lambda: True)
    assert "host.docker.internal" in connect._with_localhost_hint("refused", cfg)
    other = ChConfig("db.example.internal", 8123, "u", "p")
    assert connect._with_localhost_hint("refused", other) == "refused"


# req: mcp, session, info
def test_session_info_describes_the_session(tmp_path, monkeypatch):
    import duckdb

    from queryview.mcp_server import session_info

    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))
    path = str(tmp_path / "info.duckdb")
    duckdb.connect(path).execute("CREATE TABLE info_items (id INTEGER)").close()
    _run(_save_active_connection("sc-info", DuckConfig(path), "duckdb"))
    sid = _run(sessions.create_session()).id
    assert _run(open_saved(sid, "sc-info"))["ok"]

    out = _run(session_info(sid))
    assert out["ok"] is True and out["connected"] is True
    assert out["connection"] == "sc-info" and out["type"] == "duckdb"
    assert out["workspace"]
    assert "info_items" in [t["name"] for t in out["tables"]]
    assert all("query" not in t for t in out["tables"])


# req: connect, agent, use, listed
# req: mcp, session, info, read only
def test_list_connections_and_session_info_report_read_only():
    from queryview.mcp_server import session_info

    _run(_save_active_connection("ro-on", DuckConfig(":memory:", read_only=True), "duckdb"))
    sid = _connected_session("ro-off")
    flags = {n: c["read_only"] for n, c in _names(_run(list_connections(sid))).items() if n.startswith("ro-")}
    assert flags == {"ro-on": True, "ro-off": False}
    assert _run(session_info(sid))["read_only"] is False
    assert _run(open_saved(sid, "ro-on"))["ok"]
    assert _run(session_info(sid))["read_only"] is True


# req: mcp, session, info, disconnected
def test_session_info_on_a_disconnected_or_unknown_session():
    from queryview.mcp_server import session_info

    rec = _run(sessions.create_session())
    out = _run(session_info(rec.id))
    assert out["ok"] is True and out["connected"] is False and "tables" not in out
    assert _run(session_info("no-such-session"))["ok"] is False


# req: connect, names, unique
def test_saved_connect_refuses_a_session_connection_name():
    from queryview.connect import add_session_connection, connect_new

    sid = _run(sessions.create_session()).id
    _run(add_session_connection(sid, "ag-clash", DuckConfig(":memory:"), "duckdb", "user"))
    out = _run(connect_new(sid, "ag-clash", DuckConfig(":memory:"), "duckdb"))
    assert out["ok"] is False and "already exists" in out["message"]


# req: connect, names, unique
def test_session_connection_names_are_unique_across_sessions():
    from queryview.connect import add_session_connection, connect_new, open_saved

    a = _run(sessions.create_session()).id
    b = _run(sessions.create_session()).id
    _run(add_session_connection(a, "ag-shared", DuckConfig(":memory:"), "duckdb", "user"))
    assert "already exists" in _run(connect_new(b, "ag-shared", DuckConfig(":memory:"), "duckdb"))["message"]
    state, message = _run(add_session_connection(b, "ag-shared", DuckConfig(":memory:"), "duckdb", "user"))
    assert state is None and "already exists" in (message or "")
    assert _run(add_session_connection("", "ag-nosid", DuckConfig(":memory:"), "duckdb", "user"))[1] == "no session"
    # The unknown-name error lists the session's own connections too.
    assert "ag-shared" in _run(open_saved(a, "ag-absent"))["message"]


# req: connect, agent, refresh, message
def test_add_and_remove_connection_tell_an_armed_browser_to_refresh(monkeypatch):
    from queryview.drivers import DRIVERS
    from queryview.drivers.base import DatabasesResult
    from queryview.mcp_server import add_connection, remove_connection

    async def one_db(config, limit=1000, current=None):
        return DatabasesResult(databases=["a"])

    monkeypatch.setattr(DRIVERS["clickhouse"], "list_databases", one_db)
    rids = [remote.register(_run(sessions.create_session()).id) for _ in range(2)]  # every armed tab
    try:
        cfg = {"host": "db.example.internal", "port": 8123, "username": "u", "password": "p"}
        assert _run(add_connection("ag-notify", "clickhouse", cfg))["ok"]
        assert [_run(remote.next_message(rid, 1.0)) for rid in rids] == [{"type": "connections"}] * 2
        assert _run(remove_connection("ag-notify"))["ok"]
        assert [_run(remote.next_message(rid, 1.0)) for rid in rids] == [{"type": "connections"}] * 2
    finally:
        for rid in rids:
            remote.unregister(rid)


def _orders(connection: str) -> dict:
    return {"orders": {"connection": connection, "query": "SELECT 1"}}


def _push(sid: str, **kw) -> tuple[dict, dict | None]:
    """push_dashboard to armed session `sid`: the reply and what reached the browser."""
    rid = remote.register(sid)
    try:
        return _run(push_dashboard(rid, **kw)), _run(remote.next_message(rid, 0.2))
    finally:
        remote.unregister(rid)


# req: dashboard, agent, federated, push
def test_push_takes_a_query_naming_a_connection():
    sid = _run(sessions.create_session()).id  # disconnected: a federated push needs no connection
    assert _agent_add("pd-wh")["ok"]
    out, msg = _push(sid, html="<p></p>", queries=_orders("pd-wh"))
    assert out["ok"] is True and out["pushed"] is True
    assert msg is not None and msg["queries"] == _orders("pd-wh")


# req: dashboard, agent, federated, unreachable
def test_push_refuses_a_file_connection_the_agent_did_not_add():
    _run(_save_active_connection("pd-user-duck", DuckConfig(":memory:"), "duckdb"))
    out, msg = _push(_run(sessions.create_session()).id, html="<p></p>", queries=_orders("pd-user-duck"))
    assert out["pushed"] is False and msg is None
    assert out["message"] == f"orders: {_FILE_REFUSED}"


# req: dashboard, agent, federated, unknown
# req: dashboard, agent, federated, malformed
def test_push_refuses_an_unknown_connection():
    sid = _run(sessions.create_session()).id
    assert _agent_add("pd-known")["ok"]
    out, msg = _push(sid, html="<p></p>", queries=_orders("pd-absent"))
    assert out["pushed"] is False and msg is None and out["message"] == 'orders: unknown connection "pd-absent"'
    params = [{"name": "region", "options_query": "SELECT 1", "connection": "pd-absent"}]
    out, _ = _push(sid, html="<p></p>", queries=_orders("pd-known"), params=params)
    assert out["message"] == 'region: unknown connection "pd-absent"'
    out, _ = _push(sid, html="<p></p>", queries={"orders": {"connection": "", "query": "SELECT 1"}})
    assert out["message"] == "query 'orders': connection must be a non-empty string"
    out, _ = _push(sid, html="<p></p>", queries={**_orders("pd-known"), "q": "SELECT 1"})
    assert out["message"] == "every query and options_query names a connection, or none does"


# req: dashboard, agent, federated, push
def test_push_reads_a_query_naming_a_connection_from_a_folder(tmp_path):
    (tmp_path / "dashboard.html").write_text("<p></p>")
    (tmp_path / "queries.yaml").write_text("orders:\n  connection: pd-dir-wh\n  query: SELECT 1\n")
    sid = _run(sessions.create_session()).id
    assert _agent_add("pd-dir-wh")["ok"]
    out, msg = _push(sid, dir=str(tmp_path))
    assert out["pushed"] is True and msg is not None and msg["queries"] == _orders("pd-dir-wh")


# req: connect, lock, hidden, unknown
def test_a_locked_connection_named_by_a_query_reads_as_unknown():
    _run(connect.delete_connection("x", "warehouse", ""))
    owner = _connected_session("warehouse")
    assert _run(connect.lock_connection(owner, "warehouse", "open sesame"))["ok"]
    try:
        ran = _run(run_dashboard(owner, _orders("warehouse")))  # unlocked in the owner's tab, still hidden
        pushed, msg = _push(_run(sessions.create_session()).id, html="<p></p>", queries=_orders("warehouse"))
    finally:
        assert _run(connect.delete_connection(owner, "warehouse", "open sesame"))["ok"]
    assert msg is None
    for out in (ran, pushed):
        assert out["ok"] is False and out["message"] == 'orders: unknown connection "warehouse"'
        assert "locked" not in str(out)
    assert [c["status"] for c in ran["connections"]] == ["unknown"]


# req: connect, read only, agent, script
def test_a_read_only_connection_the_agent_adds_runs_scripts_through_run_sql(monkeypatch):
    seen = []

    async def one_db(config, limit=1000, current=None):
        return DatabasesResult(databases=["a"])

    async def refuse(config, sql, database, max_rows):
        seen.append((sql, database, config.read_only))
        return Err("Cannot execute query in readonly mode")

    monkeypatch.setattr(DRIVERS["clickhouse"], "list_databases", one_db)
    monkeypatch.setattr(DRIVERS["clickhouse"], "run_sql", refuse)
    sid = _run(sessions.create_session()).id
    cfg = {"host": "db.example.internal", "port": 8123, "username": "u", "password": "p"}
    refused = _run(add_connection("ag-ro", "clickhouse", {**cfg, "read_only": False}))
    assert refused["ok"] is False and "read-only" in refused["message"]
    assert _run(add_connection("ag-ro", "clickhouse", cfg))["ok"]  # read-only without asking
    assert _names(_run(list_connections(sid)))["ag-ro"]["read_only"] is True
    out = _run(run_script(sid, "INSERT INTO t VALUES (1); SELECT 1", connection="ag-ro", database="a"))
    assert seen == [("INSERT INTO t VALUES (1)", "a", True)]
    assert [(r["ok"], r["message"]) for r in out["results"]] == [(False, "Cannot execute query in readonly mode")]
