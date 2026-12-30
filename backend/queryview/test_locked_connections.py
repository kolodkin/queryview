"""Locked connections: a passphrase-locked saved connection serves only the
tab holding its unlock token; the agent (MCP tools, or REST without the token)
is refused. See docs/user_guide/connect.md#locked-connections."""

from __future__ import annotations

import asyncio
import sqlite3

import duckdb
import pytest
from fastapi.testclient import TestClient

from queryview import connect, mcp_server, remote, sessions
from queryview.conftest import app
from queryview.connect import _db_path, _hash_passphrase, _passphrase_matches, add_session_connection
from queryview.dashboard_queries import LookupError_
from queryview.test_mcp_connections import _agent_duck_config


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch):
    """Wrong guesses sleep; tests only record that they would have."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(connect, "_backoff", fake_sleep)
    connect._unlock_failures.clear()
    return slept


def _client() -> TestClient:
    """A client on a fresh session row, as every tab has one."""
    return TestClient(app, headers={"X-QV-Session": _run(sessions.create_session()).id})


def _connected(name: str, path: str = ":memory:") -> TestClient:
    """A client whose session is on a saved DuckDB connection `name`, in memory by default."""
    c = _client()
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": name, "path": path})
    assert r.json()["ok"], r.text
    return c


# req: connect, lock, card, hash
def test_hash_verifies_and_never_stores_the_passphrase():
    stored = _hash_passphrase("open sesame")
    assert "open sesame" not in stored
    assert _passphrase_matches(stored, "open sesame")
    assert not _passphrase_matches(stored, "open sesame!")
    assert _hash_passphrase("x") != _hash_passphrase("x"), "a fresh salt per lock"


# req: connect, lock, card, hash
# req: connect, lock, rest, routes
def test_lock_keeps_the_locking_tab_working_and_shuts_out_everyone_else():
    c = _connected("lock-duck")
    # A space can't appear in base64, so the plaintext never hides in the hash by chance.
    r = c.post("/api/db/lock", json={"name": "lock-duck", "passphrase": "open sesame"})
    assert r.json()["ok"], r.text
    token = r.json()["token"]

    con = sqlite3.connect(_db_path())
    try:
        (lock_hash,) = con.execute("SELECT lock_hash FROM connections WHERE name='lock-duck'").fetchone()
    finally:
        con.close()
    assert lock_hash and "open sesame" not in lock_hash

    # The same session without the token: what an agent copying the id sends.
    for path, body in (("/api/db/query", {"query": "SELECT 1"}), ("/api/db/execute", {"script": "SELECT 1"})):
        r = c.post(path, json=body)
        assert r.status_code == 403 and r.json()["message"] == "connection is locked", (path, r.text)
    assert c.get("/api/db/tables").status_code == 403
    assert c.post("/api/db/database", json={"database": "x"}).status_code == 403
    probe = c.get("/api/session").json()
    assert probe["locked"] is True and probe["unlocked"] is False

    c.headers["X-QV-Token"] = token
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).json()["ok"] is True
    probe = c.get("/api/session").json()
    assert probe["locked"] is True and probe["unlocked"] is True
    cards = {x["name"]: x for x in c.get("/api/db/connections").json()["connections"]}
    assert cards["lock-duck"]["locked"] is True

    # A wrong token is no token.
    c.headers["X-QV-Token"] = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).status_code == 403


# req: connect, lock, agent, tools
# req: connect, lock, hidden, lists
def test_mcp_tools_are_refused_on_a_locked_connection():
    c = _connected("lock-mcp-duck")
    assert c.post("/api/db/lock", json={"name": "lock-mcp-duck", "passphrase": "pw"}).json()["ok"]
    sid = c.headers["X-QV-Session"]
    remote.register(sid)  # armed, so a push would otherwise be delivered

    assert _run(mcp_server.run_query(sid, "SELECT 1"))["message"] == "connection is locked"
    assert _run(mcp_server.run_script(sid, "SELECT 1"))["message"] == "connection is locked"
    assert _run(mcp_server.run_dashboard(sid, {"q": "SELECT 1"}))["message"] == "connection is locked"
    assert _run(mcp_server.push_script(sid, "SELECT 1"))["message"] == "connection is locked"
    pushed = _run(mcp_server.push_dashboard(sid, "<p>", {"q": "SELECT 1"}))
    assert pushed["ok"] is False and pushed["message"] == "connection is locked"
    info = _run(mcp_server.session_info(sid))
    assert info["locked"] is True and info["tables"] == [] and "unlocked" not in info
    listed = [x["name"] for x in _run(mcp_server.list_connections(sid))["connections"]]
    assert "lock-mcp-duck" not in listed  # though this session is on it, unlocked
    assert _run(mcp_server.open_explorer(sid))["message"] == "connection is locked"
    tab = _run(mcp_server.push_script(script="SELECT 1", session_name="locked", connection="lock-mcp-duck"))
    assert tab == {"ok": False, "message": "connection is locked", "database": None}
    # The REST push surface, with the session id only.
    saved = c.post("/api/dashboards", json={"name": "lock-mcp dash", "html": "<p/>", "session_id": sid}).json()
    assert saved["pushed"] is False and saved["message"] == "connection is locked"


# req: connect, lock, agent, session info
# req: connect, lock, agent, tools
def test_a_locked_connection_tells_the_agent_nothing_about_itself(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.csv").write_text("id\n1\n")
    c = _client()
    r = c.post("/api/db/connect", json={"type": "duckdb", "name": "lock-hidden-duck", "path": str(tmp_path)}).json()
    assert r["ok"] and r["database"] == "." and r["databases"] == [".", "sub"], r
    assert c.post("/api/db/lock", json={"name": "lock-hidden-duck", "passphrase": "pw"}).json()["ok"]
    sid = c.headers["X-QV-Session"]
    remote.register(sid)

    info = _run(mcp_server.session_info(sid))
    info.pop("url", None)
    assert info == {"ok": True, "workspace": info["workspace"], "connected": True, "locked": True, "tables": []}
    # A refused tool names no database either.
    assert _run(mcp_server.open_explorer(sid))["database"] is None
    assert _run(mcp_server.push_dashboard(sid, "<p>", {"q": "SELECT 1"}))["database"] is None


# req: connect, lock, asks, token
# req: connect, lock, guesses, backoff
def test_unlock_takes_the_passphrase_and_opening_lands_locked(_no_backoff):
    c = _connected("lock-open-duck")
    assert c.post("/api/db/lock", json={"name": "lock-open-duck", "passphrase": "pw"}).json()["ok"]

    # Opening lands on the connection, telling the tab to ask; data stays shut.
    other = _client()
    r = other.post("/api/db/open", json={"name": "lock-open-duck"}).json()
    assert r["ok"] and r["locked"] is True and r["unlocked"] is False
    assert other.post("/api/db/query", json={"query": "SELECT 1"}).status_code == 403

    r = other.post("/api/db/unlock", json={"name": "lock-open-duck", "passphrase": "nope"})
    assert r.status_code == 403 and r.json()["message"] == "wrong passphrase"
    r = other.post("/api/db/unlock", json={"name": "lock-open-duck", "passphrase": "nope"})
    assert r.status_code == 403
    assert _no_backoff == [2], "the second wrong guess waited; the first was free"

    r = other.post("/api/db/unlock", json={"name": "lock-open-duck", "passphrase": "pw"})
    assert r.json()["ok"], r.text
    assert _no_backoff == [2, 4], "the right guess after two wrong ones waited too, then reset"
    assert "lock-open-duck" not in connect._unlock_failures
    other.headers["X-QV-Token"] = r.json()["token"]
    assert other.post("/api/db/query", json={"query": "SELECT 1"}).json()["ok"]
    # A session's token is its own: it does not open the connection elsewhere.
    third = _client()
    third.headers["X-QV-Token"] = other.headers["X-QV-Token"]
    assert third.post("/api/db/open", json={"name": "lock-open-duck"}).json()["unlocked"] is False
    assert third.post("/api/db/query", json={"query": "SELECT 1"}).status_code == 403


# req: connect, lock, asks, token
def test_lock_refusals_and_removal():
    c = _connected("lock-rm-duck", _agent_duck_config("lock-rm-duck").path)
    assert c.post("/api/db/lock", json={"name": "lock-rm-duck", "passphrase": ""}).status_code == 400
    assert c.post("/api/db/lock", json={"name": "lock-absent", "passphrase": "pw"}).status_code == 400
    assert c.post("/api/db/unlock", json={"name": "lock-rm-duck", "passphrase": "pw"}).status_code == 400
    assert c.post("/api/db/lock", json={"name": "lock-rm-duck", "passphrase": "pw"}).json()["ok"]
    assert c.post("/api/db/lock", json={"name": "lock-rm-duck", "passphrase": "pw"}).status_code == 400

    r = c.request("DELETE", "/api/db/lock", json={"name": "lock-rm-duck", "passphrase": "wrong"})
    assert r.status_code == 403
    r = c.request("DELETE", "/api/db/lock", json={"name": "lock-rm-duck", "passphrase": "pw"})
    assert r.json()["ok"], r.text
    # No token needed any more, by the tab or the agent.
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).json()["ok"]
    assert _run(mcp_server.run_query(c.headers["X-QV-Session"], "SELECT 1"))["ok"] is True
    assert c.get("/api/session").json()["locked"] is False
    # Relocking, with a new passphrase, starts over.
    assert c.post("/api/db/lock", json={"name": "lock-rm-duck", "passphrase": "pw2"}).json()["ok"]
    assert _run(mcp_server.run_query(c.headers["X-QV-Session"], "SELECT 1"))["message"] == "connection is locked"
    assert c.post("/api/db/unlock", json={"name": "lock-rm-duck", "passphrase": "pw"}).status_code == 403
    assert c.post("/api/db/unlock", json={"name": "lock-rm-duck", "passphrase": "pw2"}).json()["ok"]


# req: connect, lock, tab, restart
def test_a_restart_forgets_tokens_but_not_the_lock():
    c = _connected("lock-restart-duck")
    r = c.post("/api/db/lock", json={"name": "lock-restart-duck", "passphrase": "pw"})
    c.headers["X-QV-Token"] = r.json()["token"]
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).json()["ok"]

    connect._unlocked.clear()  # what a restart does to memory
    connect._sessions.clear()
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).status_code == 403
    assert c.get("/api/session").json() | {"unlocked": False} == c.get("/api/session").json()
    r = c.post("/api/db/unlock", json={"name": "lock-restart-duck", "passphrase": "pw"})
    c.headers["X-QV-Token"] = r.json()["token"]
    assert c.post("/api/db/query", json={"query": "SELECT 1"}).json()["ok"]


# req: connect, lock, card, others
def test_lock_reaches_sessions_already_on_the_connection():
    c = _connected("lock-shared-duck")
    other = _client()
    assert other.post("/api/db/open", json={"name": "lock-shared-duck"}).json()["ok"]
    assert c.post("/api/db/lock", json={"name": "lock-shared-duck", "passphrase": "pw"}).json()["ok"]
    assert other.post("/api/db/query", json={"query": "SELECT 1"}).status_code == 403
    assert _run(mcp_server.run_query(other.headers["X-QV-Session"], "SELECT 1"))["message"] == "connection is locked"


# req: connect, lock, rest, routes
def test_resaving_a_locked_connection_keeps_it_locked():
    c = _connected("lock-resave-duck")
    token = c.post("/api/db/lock", json={"name": "lock-resave-duck", "passphrase": "pw"}).json()["token"]
    body = {"type": "duckdb", "name": "lock-resave-duck", "path": ":memory:"}
    # Without the token the config behind the lock cannot be replaced either.
    r = c.post("/api/db/connect", json=body)
    assert r.status_code == 403 and r.json() == {"ok": False, "message": "connection is locked"}
    c.headers["X-QV-Token"] = token
    r = c.post("/api/db/connect", json=body)
    assert r.json()["ok"], r.text
    c.headers.pop("x-qv-token")
    assert _run(mcp_server.run_query(c.headers["X-QV-Session"], "SELECT 1"))["message"] == "connection is locked"
    assert c.get("/api/session").json()["locked"] is True


# req: connect, lock, asks, token
def test_one_token_per_session_so_locking_another_connection_keeps_this_one_open():
    c = _connected("lock-tok-a")
    _connected("lock-tok-b")
    token = c.post("/api/db/lock", json={"name": "lock-tok-a", "passphrase": "pw"}).json()["token"]
    assert c.post("/api/db/lock", json={"name": "lock-tok-b", "passphrase": "pw"}).json()["token"] == token


# req: connect, edit, blank password, route
def test_edit_reads_the_config_back_without_the_password_and_a_blank_one_keeps_it(monkeypatch):
    from queryview.drivers import DRIVERS
    from queryview.drivers.base import DatabasesResult

    seen: list[str] = []

    async def one_db(config, limit=1000, current=None):
        seen.append(config.password)
        return DatabasesResult(databases=["a"])

    monkeypatch.setattr(DRIVERS["clickhouse"], "list_databases", one_db)
    c = _client()
    body = {"type": "clickhouse", "name": "edit-ch", "host": "h", "port": 8123, "username": "u", "password": "p"}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    r = c.get("/api/db/connections/edit-ch").json()
    config = {"host": "h", "port": 8123, "username": "u", "password": "", "database": "", "read_only": False}
    assert r == {"ok": True, "name": "edit-ch", "type": "clickhouse", "config": config}
    # A re-save with a blank password keeps the saved one; a new one replaces it.
    assert c.post("/api/db/connect", json={**body, "host": "h2", "password": ""}).json()["ok"]
    assert c.post("/api/db/connect", json={**body, "password": "p2"}).json()["ok"]
    assert seen == ["p", "p", "p2"]
    assert c.get("/api/db/connections/edit-ch").json()["config"]["host"] == "h"
    assert c.get("/api/db/connections/nope").status_code == 404


# req: connect, lock, rest, routes
def test_a_locked_connection_hides_its_config_from_a_tab_without_the_token():
    c = _connected("edit-locked-duck")
    token = c.post("/api/db/lock", json={"name": "edit-locked-duck", "passphrase": "pw"}).json()["token"]
    r = c.get("/api/db/connections/edit-locked-duck")
    assert r.status_code == 403 and r.json()["message"] == "connection is locked"
    c.headers["X-QV-Token"] = token
    assert c.get("/api/db/connections/edit-locked-duck").json()["config"] == {"path": ":memory:", "read_only": False}


# req: connect, lock, rest, routes
def test_delete_disconnects_every_session_on_it_and_a_locked_one_takes_the_passphrase():
    c = _connected("del-duck")
    other = _client()
    assert other.post("/api/db/open", json={"name": "del-duck"}).json()["ok"]
    r = c.request("DELETE", "/api/db/connections", json={"name": "del-duck"})
    assert r.json() == {"ok": True}
    names = {x["name"] for x in c.get("/api/db/connections").json()["connections"]}
    assert "del-duck" not in names
    for client in (c, other):
        assert client.get("/api/session").json()["connected"] is False
    assert c.request("DELETE", "/api/db/connections", json={"name": "del-duck"}).status_code == 404

    c = _connected("del-locked-duck")
    assert c.post("/api/db/lock", json={"name": "del-locked-duck", "passphrase": "pw"}).json()["ok"]
    r = c.request("DELETE", "/api/db/connections", json={"name": "del-locked-duck"})
    assert r.status_code == 403
    r = c.request("DELETE", "/api/db/connections", json={"name": "del-locked-duck", "passphrase": "nope"})
    assert r.status_code == 403 and r.json()["message"] == "wrong passphrase"
    r = c.request("DELETE", "/api/db/connections", json={"name": "del-locked-duck", "passphrase": "pw"})
    assert r.json() == {"ok": True}
    assert c.get("/api/session").json()["connected"] is False


def test_delete_drops_a_session_connection_of_this_session():
    c = _client()
    body = {"type": "duckdb", "name": "del-session-duck", "path": ":memory:", "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    assert c.request("DELETE", "/api/db/connections", json={"name": "del-session-duck"}).json() == {"ok": True}
    assert c.get("/api/session").json()["connected"] is False
    assert "del-session-duck" not in {x["name"] for x in c.get("/api/db/connections").json()["connections"]}


# req: connect, lock, hidden, lists
def test_list_databases_leaves_out_locked_connections_even_when_unlocked():
    c = _connected("lock-list-duck")
    sid = c.headers["X-QV-Session"]
    assert {"name": "lock-list-duck", "type": "duckdb", "reachable": False} in _run(mcp_server.list_databases(sid))[
        "connections"
    ]
    assert _run(mcp_server.list_databases(sid, "lock-list-duck"))["connections"] == [
        {"name": "lock-list-duck", "type": "duckdb", "reachable": False}
    ]
    # The locking tab holds the unlock token, but the lock is the connection's.
    assert c.post("/api/db/lock", json={"name": "lock-list-duck", "passphrase": "pw"}).json()["ok"]
    names = [x["name"] for x in _run(mcp_server.list_databases(sid))["connections"]]
    assert "lock-list-duck" not in names
    assert _run(mcp_server.list_databases(sid, "lock-list-duck")) == {
        "ok": False,
        "message": 'no connection named "lock-list-duck"',
    }
    assert _run(mcp_server.list_databases("no-such-session"))["ok"] is False


# req: connect, agent, use, databases
# req: connect, agent, use, databases failed
def test_list_databases_reports_a_failing_connection_without_failing_the_rest(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))  # reachable, so it is opened
    sid = _connected("list-fail-duck", str(tmp_path / "fail.duckdb")).headers["X-QV-Session"]
    _connected("list-fine-duck", str(tmp_path / "fine.duckdb"))
    list_databases = connect.DRIVERS["duckdb"].list_databases

    async def boom(config, limit=1000, current=None):
        if config.path.endswith("fail.duckdb"):
            raise RuntimeError("server gone")
        return await list_databases(config, limit, current)

    monkeypatch.setattr(connect.DRIVERS["duckdb"], "list_databases", boom)
    listed = {x["name"]: x for x in _run(mcp_server.list_databases(sid))["connections"]}
    assert listed["list-fail-duck"]["error"] == "RuntimeError: server gone"
    assert listed["list-fine-duck"]["reachable"] is True and "error" not in listed["list-fine-duck"]
    out = _run(mcp_server.list_databases(sid, "list-fail-duck"))
    assert out["connections"] == [
        {"name": "list-fail-duck", "type": "duckdb", "reachable": True, "error": "RuntimeError: server gone"}
    ]


# req: dashboard, federated, lookup, locked
def test_a_dashboard_reaches_a_locked_connection_only_with_the_token():
    _run(connect.delete_connection("", "warehouse", ""))
    owner = _connected("warehouse")
    assert owner.post("/api/db/lock", json={"name": "warehouse", "passphrase": "pw"}).json()["ok"]
    try:
        other = _client()
        body = {"queries": {"orders": {"connection": "warehouse", "query": "SELECT 1 AS v"}}}
        r = other.post("/api/runqueries", json=body)
        assert r.status_code == 400 and r.json()["message"] == 'orders: connection "warehouse" is locked'
        assert r.json()["connections"][0]["status"] == "locked"

        r = other.post("/api/db/unlock", json={"name": "warehouse", "passphrase": "pw"})
        other.headers["X-QV-Token"] = r.json()["token"]
        r = other.post("/api/runqueries", json=body)
        assert r.status_code == 200 and r.json()["results"] == {"orders": {"v": [1]}}, r.text
    finally:
        _run(connect.delete_connection("", "warehouse", "pw"))


# req: connect, lock, hidden, unknown
# req: dashboard, agent, federated, unknown
def test_a_connection_locked_mid_run_reads_as_unknown_to_the_agent(monkeypatch):
    sid = _run(sessions.create_session()).id
    _run(add_session_connection(sid, "lock-race-duck", _agent_duck_config("lock-race-duck"), "duckdb", "agent"))

    def locked_lookup(_sid):
        async def lookup(name, database):
            return LookupError_("locked", f'connection "{name}" is locked')

        return lookup

    # Locked between the listing and the lookup.
    monkeypatch.setattr(mcp_server.dashboard_queries, "session_lookup", locked_lookup)
    out = _run(mcp_server.run_dashboard(sid, {"orders": {"connection": "lock-race-duck", "query": "SELECT 1"}}))
    assert out["ok"] is False and out["message"] == 'orders: unknown connection "lock-race-duck"'
    assert [c["status"] for c in out["connections"]] == ["unknown"]
    assert "locked" not in str(out)


# req: hooks, query, locked
def test_a_saved_target_of_a_locked_connection_is_refused_whoever_unlocked_it():
    c = _connected("lock-hook-duck")
    assert c.post("/api/db/lock", json={"name": "lock-hook-duck", "passphrase": "pw"}).json()["ok"]
    assert c.post("/api/db/unlock", json={"name": "lock-hook-duck", "passphrase": "pw"}).json()["ok"]
    assert _run(connect.saved_target("lock-hook-duck", None)) == ("locked", 'connection "lock-hook-duck" is locked')
    assert _run(connect.saved_target("lock-nowhere", None)) == ("unknown", 'unknown connection "lock-nowhere"')


# req: connect, read only, open tabs, re-save
def test_a_re_save_reaches_the_tabs_already_on_the_connection(tmp_path):
    path = str(tmp_path / "shared.duckdb")
    duckdb.connect(path).close()
    body = {"type": "duckdb", "name": "shared-ro", "path": path}
    a, b = _client(), _client()
    assert a.post("/api/db/connect", json=body).json()["ok"]
    assert b.post("/api/db/connect", json={**body, "read_only": True}).json()["ok"]
    # Tab A never reopened it, yet its next script is read-only too.
    r = a.post("/api/db/execute", json={"script": "CREATE TABLE t (id INTEGER)"}).json()
    assert r["results"][0]["ok"] is False
    assert b.post("/api/db/connect", json=body).json()["ok"]
    assert a.post("/api/db/execute", json={"script": "CREATE TABLE t (id INTEGER)"}).json()["results"][0]["ok"]


# req: connect, session only, save, route
# req: connect, session only, save, other name
def test_save_turns_a_session_connection_into_a_saved_one():
    c = _client()
    body = {"type": "duckdb", "name": "save-session-duck", "path": ":memory:", "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    assert c.post("/api/db/connections/save", json={"name": "save-session-duck"}).json() == {"ok": True}
    listed = [x for x in c.get("/api/db/connections").json()["connections"] if x["name"] == "save-session-duck"]
    assert [(x["scope"], x["created_by"]) for x in listed] == [("saved", "user")]
    assert c.get("/api/session").json()["connected"] is True
    assert c.get("/api/db/connections/save-session-duck").json()["config"]["path"] == ":memory:"
    # Only a session connection: a saved one or an unknown name is a 404.
    assert c.post("/api/db/connections/save", json={"name": "save-session-duck"}).status_code == 404
    assert c.post("/api/db/connections/save", json={"name": "nope"}).status_code == 404
    # The agent's, no session's: any session saves it.
    agent = add_session_connection(
        connect.AGENT_CONNS, "save-agent-duck", _agent_duck_config("save-agent-duck"), "duckdb", "agent"
    )
    assert asyncio.run(agent)[0] is not None
    assert c.post("/api/db/connections/save", json={"name": "save-agent-duck"}).json() == {"ok": True}
    assert connect._session_conn(connect.AGENT_CONNS, "save-agent-duck") is None


# req: connect, session only, save, once
def test_a_failed_save_keeps_the_session_connection_and_two_at_once_save_it_once(monkeypatch):
    c = _client()
    name = "save-twice-duck"
    body = {"type": "duckdb", "name": name, "path": ":memory:", "session": True}
    assert c.post("/api/db/connect", json=body).json()["ok"]
    sid = c.headers["X-QV-Session"]

    async def full(*args):
        raise OSError("disk full")

    async def twice():
        return await asyncio.gather(*(connect.save_session_connection(sid, name) for _ in range(2)))

    with monkeypatch.context() as m:
        m.setattr(connect, "_save_active_connection", full)
        with pytest.raises(OSError):
            asyncio.run(connect.save_session_connection(sid, name))
    first, second = asyncio.run(twice())
    assert first == {"ok": True} and second["not_found"]
    assert c.get(f"/api/db/connections/{name}").json()["ok"]
