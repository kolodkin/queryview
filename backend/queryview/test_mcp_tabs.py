"""The new_* tools open a tab of the agent's own and fill it in one call; pushes
to it queue until the browser tab arms
(docs/user_guide/mcp.md#let-the-agent-open-its-own-tabs). Runs naming a
connection leave every session as it is."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.datastructures import URL

from queryview import mcp_server, remote, sessions
from queryview.connect import add_session_connection
from queryview.drivers.duckdb import DuckConfig
from queryview.mcp_server import (
    new_connection,
    new_hook,
    new_script,
    push_script,
    run_dashboard,
    run_script,
    run_sql,
)
from queryview.test_mcp_connections import _connected_session


def _run(coro):
    return asyncio.run(coro)


def _ctx(url: str) -> Any:
    """What the tool reads off the MCP request: where the client reached us."""
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(url=URL(url))))


def _agent_duck(sid: str, name: str) -> None:
    """A DuckDB session connection the agent added (add_connection refuses DuckDB)."""
    state, message = _run(add_session_connection(sid, name, DuckConfig(":memory:"), "duckdb", "agent"))
    assert state is not None, message


# req: architecture/mcp/tab-queue, architecture/mcp/agent-tabs
def test_new_script_opens_a_connected_tab_whose_pushes_wait_for_it():
    ctx = _ctx("http://localhost:5555/mcp/")
    users = _connected_session("tabs-users")  # so the agent has a session to add its connection on
    _agent_duck(users, "tabs-duck")
    # A session connection belongs to its session: the tab can't see the user's.
    assert "no connection named" in _run(new_script("orders", "SELECT 1", "tabs-duck", ctx=ctx))["message"]

    out = _run(new_connection("orders", "tabs-ch", "clickhouse", {"host": "h", "port": 0}, ctx))
    assert out["ok"] is False and "session_id" not in out  # refused: no tab left behind
    before = len(_run(sessions.list_sessions()))
    assert _run(new_script(" ", "SELECT 1", "x", ctx=ctx))["message"] == "session_name required"
    assert _run(new_script("orders", "SELECT 1", "absent", ctx=ctx))["ok"] is False
    assert len(_run(sessions.list_sessions())) == before


def test_new_hook_queues_into_a_tab_that_arms_later():
    r = _run(new_hook("watch", "async def hook():\n    return 'x'\n", ctx=_ctx("http://localhost:5555/mcp/")))
    sid = r["session_id"]
    assert (r["ok"], r["message"], r["url"]) == (True, "queued for the tab", f"http://localhost:5555/?session={sid}")
    rec = _run(sessions.get_session_rec(sid))
    assert rec is not None and sessions.display_label(rec) == "Agent › watch"
    try:
        remote.register(sid)  # the browser tab arms and finds the hook queued
        msg = _run(remote.next_message(sid, 1.0))
        assert msg is not None and msg["type"] == "hook"
        assert _run(push_script(sid, "SELECT 2"))["message"] == "not connected"  # no connection: nothing pushed
    finally:
        remote.unregister(sid)
    # A refused push creates no tab.
    assert "session_id" not in _run(new_hook("watch", "async def hook():\n    return 1\n", every=1))


# req: architecture/mcp/run-sql, architecture/mcp/run-script, architecture/mcp/run-dashboard
def test_runs_naming_a_connection_leave_the_session_alone():
    sid = _connected_session("tabs-own")
    _agent_duck(sid, "tabs-agent-duck")
    out = _run(run_sql(sid, "SELECT 42 AS answer", connection="tabs-agent-duck"))
    assert out["rows"] == [[42]]
    assert _run(run_script(sid, "SELECT 1 AS a; SELECT 2 AS b", connection="tabs-agent-duck"))["ok"]
    dash = _run(run_dashboard(sid, {"q": "SELECT 7 AS n"}, connection="tabs-agent-duck"))
    assert dash["ok"] and dash["results"] == {"q": {"n": [7]}} and "connections" not in dash
    fed = {"q": {"connection": "tabs-agent-duck", "sql": "SELECT 1"}}
    assert "name none" in _run(run_dashboard(sid, fed, connection="tabs-agent-duck"))["message"]
    mixed = {**fed, "r": "SELECT 2"}  # refused too, not run half on each connection
    assert "name none" in _run(run_dashboard(sid, mixed, connection="tabs-agent-duck"))["message"]
    param = [{"name": "p", "options_sql": "SELECT 1", "connection": "tabs-agent-duck"}]  # a param naming one
    assert "name none" in _run(run_dashboard(sid, {"q": "SELECT 1"}, param, connection="tabs-agent-duck"))["message"]
    rec = _run(sessions.get_session_rec(sid))
    assert rec is not None and rec.connection_name == "tabs-own"
    # The user's own DuckDB is the session's, not the agent's: naming it is refused.
    assert _run(run_sql(sid, "SELECT 1", connection="tabs-own"))["ok"] is False


def test_a_fill_that_raises_leaves_no_tab(monkeypatch):
    async def boom(*_a: Any) -> dict[str, Any]:
        raise RuntimeError("boom")

    monkeypatch.setattr(mcp_server, "push_hook", boom)
    before = len(_run(sessions.list_sessions()))
    with pytest.raises(RuntimeError):
        _run(new_hook("crash", "async def hook():\n    return 'x'\n"))
    assert len(_run(sessions.list_sessions())) == before
