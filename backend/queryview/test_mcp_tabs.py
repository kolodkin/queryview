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
from queryview.drivers.duckdb import DuckConfig
from queryview.mcp_server import (
    new_dashboard,
    new_hook,
    new_script,
    push_script,
    run_dashboard,
    run_query,
    run_script,
)
from queryview.test_mcp_connections import _agent_add, _connected_session


def _run(coro):
    return asyncio.run(coro)


def _ctx(url: str) -> Any:
    """What the tool reads off the MCP request: where the client reached us."""
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(url=URL(url))))


def _agent_duck(name: str) -> None:
    assert _agent_add(name)["ok"]


# req: mcp, tab, opens, connection
# req: mcp, tab, opens, refused
def test_new_script_opens_a_connected_tab_whose_pushes_wait_for_it():
    ctx = _ctx("http://localhost:5555/mcp/")
    _agent_duck("tabs-duck")
    # The agent's connection is no session's: a new tab opens on it by name.
    out = _run(new_script("orders", "SELECT 1", "tabs-duck", ctx=ctx))
    sid = out["session_id"]
    assert (out["ok"], out["url"]) == (True, f"http://localhost:5555/?session={sid}")
    rec = _run(sessions.get_session_rec(sid))
    assert rec is not None and rec.connection_name == "tabs-duck"
    remote.unregister(sid)

    dash = _run(new_dashboard("d", "<p></p>", {"q": "SELECT 1"}, connection="tabs-duck"))
    rec = _run(sessions.get_session_rec(dash["session_id"]))
    assert dash["ok"] and rec is not None and rec.connection_name == "tabs-duck"
    remote.unregister(dash["session_id"])

    before = len(_run(sessions.list_sessions()))
    assert _run(new_script(" ", "SELECT 1", "x", ctx=ctx))["message"] == "session_name required"
    assert _run(new_script("orders", "SELECT 1", "absent", ctx=ctx))["ok"] is False
    assert len(_run(sessions.list_sessions())) == before


# req: mcp, tab, link, queued
# req: mcp, tab, named, label
# req: mcp, tab, opens, refused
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


# req: query, agent, named connection
# req: scripts, agent, run, named connection
# req: dashboard, agent, run, named connection
def test_runs_naming_a_connection_leave_the_session_alone():
    sid = _connected_session("tabs-own", DuckConfig(":memory:"))
    _agent_duck("tabs-agent-duck")
    out = _run(run_query(sid, "SELECT 42 AS answer", connection="tabs-agent-duck"))
    assert out["rows"] == [[42]]
    assert _run(run_script(sid, "SELECT 1 AS a; SELECT 2 AS b", connection="tabs-agent-duck"))["ok"]
    dash = _run(run_dashboard(sid, {"q": "SELECT 7 AS n"}, connection="tabs-agent-duck"))
    assert dash["ok"] and dash["results"] == {"q": {"n": [7]}} and "connections" not in dash
    fed = {"q": {"connection": "tabs-agent-duck", "query": "SELECT 1"}}
    assert "name none" in _run(run_dashboard(sid, fed, connection="tabs-agent-duck"))["message"]
    mixed = {**fed, "r": "SELECT 2"}  # refused too, not run half on each connection
    assert "name none" in _run(run_dashboard(sid, mixed, connection="tabs-agent-duck"))["message"]
    param = [{"name": "p", "options_query": "SELECT 1", "connection": "tabs-agent-duck"}]  # a param naming one
    assert "name none" in _run(run_dashboard(sid, {"q": "SELECT 1"}, param, connection="tabs-agent-duck"))["message"]
    rec = _run(sessions.get_session_rec(sid))
    assert rec is not None and rec.connection_name == "tabs-own"
    # The user's own DuckDB is the session's, not the agent's: naming it is refused.
    assert _run(run_query(sid, "SELECT 1", connection="tabs-own"))["ok"] is False


# req: mcp, tab, opens, refused
def test_a_fill_that_raises_leaves_no_tab(monkeypatch):
    async def boom(*_a: Any) -> dict[str, Any]:
        raise RuntimeError("boom")

    monkeypatch.setattr(mcp_server, "push_hook", boom)
    before = len(_run(sessions.list_sessions()))
    with pytest.raises(RuntimeError):
        _run(new_hook("crash", "async def hook():\n    return 'x'\n"))
    assert len(_run(sessions.list_sessions())) == before
