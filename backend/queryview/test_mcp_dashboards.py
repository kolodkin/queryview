"""The run_dashboard MCP tool: a draft's queries run for the agent, its
params resolved and substituted as the page's own run does."""

from __future__ import annotations

import duckdb
import mcp_types as types
from mcp import Client
from mcp.client.extension import advertise

from queryview import mcp_server, sessions
from queryview.connect import _save_active_connection, open_saved
from queryview.dashboard_entries import MIXED
from queryview.drivers.duckdb import DuckConfig
from queryview.mcp_server import _FILE_REFUSED, mcp, push_dashboard, run_dashboard
from queryview.test_mcp_connections import _agent_add, _connected_session, _run

REGION = [{"name": "region", "options": ["eu", "us"]}]
Q = {"q": "SELECT {region} AS v"}


# req: dashboard, agent, run, values
def test_substitutes_the_given_value():
    out = _run(run_dashboard(_connected_session("rd-value"), Q, REGION, {"region": "us"}))
    assert out["ok"] is True and out["results"] == {"q": {"v": ["us"]}}
    assert out["meta"]["q"][0]["name"] == "v"
    assert out["params"][0]["value"] == "us" and "database" in out


# req: dashboard, agent, run, values
def test_a_param_left_out_or_not_offered_takes_its_default():
    sid = _connected_session("rd-default")
    for values in (None, {"region": "mars"}, {"region": 3}):
        assert _run(run_dashboard(sid, Q, REGION, values))["results"] == {"q": {"v": ["eu"]}}


# req: dashboard, agent, run, params
def test_a_query_waiting_on_a_choice_is_left_out():
    params = [{**REGION[0], "default": "none"}]
    out = _run(run_dashboard(_connected_session("rd-wait"), Q, params))
    assert out["ok"] is True and out["results"] == {}


# req: dashboard, agent, run, params
def test_each_runs_once_per_option():
    params = [{"name": "region", "kind": "each", "options": ["eu", "us"]}]
    out = _run(run_dashboard(_connected_session("rd-each"), Q, params))
    assert out["results"] == {"q": {"v": ["eu", "us"]}}


# req: dashboard, agent, run, limit
def test_limit_cuts_rows_and_is_clamped():
    sid = _connected_session("rd-limit")
    q = {"q": "SELECT * FROM range(5) AS t(i)"}
    assert _run(run_dashboard(sid, q, limit=2))["results"]["q"]["i"] == [0, 1]
    assert _run(run_dashboard(sid, q, limit=0))["results"]["q"]["i"] == [0]
    assert len(_run(run_dashboard(sid, q, limit=99999))["results"]["q"]["i"]) == 5


# req: dashboard, agent, run, folder
# req: dashboard, agent, run, folder alone
def test_reads_a_folder(tmp_path):
    (tmp_path / "dashboard.html").write_text("<p></p>")
    (tmp_path / "queries.yaml").write_text("q: SELECT {region} AS v\n")
    (tmp_path / "meta.yaml").write_text("params:\n  - name: region\n    options: [eu, us]\n")
    sid = _connected_session("rd-dir")
    assert _run(run_dashboard(sid, dir=str(tmp_path)))["results"] == {"q": {"v": ["eu"]}}
    both = _run(run_dashboard(sid, Q, dir=str(tmp_path)))
    assert both == {"ok": False, "message": "pass either `queries`, or `dir`"}
    (tmp_path / "queries.yaml").write_text("q: ''\n")
    assert _run(run_dashboard(sid, dir=str(tmp_path))) == {"ok": False, "message": "no runnable query in `dir`"}


# req: dashboard, agent, run, blank
def test_refusals():
    sid = _connected_session("rd-refuse")
    assert _run(run_dashboard(sid)) == {"ok": False, "message": "pass `queries`, or `dir`"}
    assert "exactly one" in _run(run_dashboard(sid, Q, [{"name": "region"}]))["message"]
    rec = _run(sessions.create_session())
    assert _run(run_dashboard(rec.id, Q, REGION)) == {"ok": False, "message": "not connected"}


# req: dashboard, agent, run, failed
def test_a_failing_query_names_itself_and_keeps_the_params():
    sid = _connected_session("rd-fail")
    out = _run(run_dashboard(sid, {"q": "SELECT {region} FROM no_such_table"}, REGION))
    assert out["ok"] is False and out["message"].startswith("q:") and out["params"][0]["value"] == "eu"


# req: dashboard, agent, run, read only
def test_a_drop_as_a_query_fails_and_leaves_the_table(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))
    path = str(tmp_path / "sales_reporting.duckdb")
    with duckdb.connect(path) as con:
        con.execute("CREATE TABLE kept (a INTEGER)")
    _run(_save_active_connection("rd-file", DuckConfig(path), "duckdb"))
    sid = _run(sessions.create_session()).id
    assert _run(open_saved(sid, "rd-file"))["ok"]
    assert _run(run_dashboard(sid, {"q": "DROP TABLE kept"}))["ok"] is False
    assert _run(run_dashboard(sid, {"q": "SELECT count(*) AS n FROM kept"}))["results"] == {"q": {"n": [0]}}


# req: dashboard, agent, run, values
def test_a_value_not_offered_takes_the_default_over_mcp_too():
    args = {"session_id": _connected_session("rd-wire"), "queries": Q, "params": REGION, "values": {"region": 3}}
    assert '"eu"' in str(_run(mcp.call_tool("run_dashboard", args)))


# req: dashboard, agent, run, typed
def test_a_number_or_boolean_value_is_read_as_its_text():
    sid = _connected_session("rd-typed")
    params = [{"name": "n", "options": [1, 2]}, {"name": "b", "options": [False, True]}]
    out = _run(run_dashboard(sid, {"q": "SELECT {n} AS n, {b} AS b"}, params, {"n": 2, "b": True}))
    assert [p["value"] for p in out["params"]] == ["2", "true"]
    dim = [{"name": "region", "kind": "dimension"}]
    assert _run(run_dashboard(sid, Q, dim, {"region": False}))["results"] == {"q": {"v": [""]}}


# req: dashboard, agent, run, timeout
def test_a_run_past_the_deadline_times_out(monkeypatch):
    monkeypatch.setattr(mcp_server, "RUN_DASHBOARD_TIMEOUT_SECONDS", 0.2)
    slow = {"q": "SELECT count(*) AS n FROM range(100000000000) a, range(1000) b"}
    out = _run(run_dashboard(_connected_session("rd-slow"), slow))
    assert out == {"ok": False, "message": "dashboard run timed out after 0.2s"}


# req: dashboard, agent, run, folder
def test_a_folder_needs_no_html(tmp_path):
    (tmp_path / "queries.yaml").write_text("q: SELECT 7 AS n\n")
    out = _run(run_dashboard(_connected_session("rd-nohtml"), dir=str(tmp_path)))
    assert out["results"] == {"q": {"n": [7]}}


# req: dashboard, agent, run, blank
def test_a_blank_query_is_skipped():
    out = _run(run_dashboard(_connected_session("rd-blank"), {"q": "SELECT 7 AS n", "empty": "   "}))
    assert out["results"] == {"q": {"n": [7]}}


def _orders(connection: str) -> dict:
    return {"orders": {"connection": connection, "query": "SELECT 2 AS n"}}


# req: dashboard, agent, federated, run
def test_a_query_runs_on_the_connection_it_names():
    sid = _connected_session("rd-named-main")
    assert _agent_add("rd-named-wh")["ok"]
    out = _run(run_dashboard(sid, _orders("rd-named-wh")))
    assert out["ok"] is True and out["results"] == {"orders": {"n": [2]}}
    assert [(c["name"], c["status"], c["queries"]) for c in out["connections"]] == [("rd-named-wh", "ok", ["orders"])]


# req: dashboard, agent, federated, run
def test_a_disconnected_session_runs_named_queries():
    sid = _run(sessions.create_session()).id
    assert _agent_add("rd-loose-wh")["ok"]
    out = _run(run_dashboard(sid, _orders("rd-loose-wh")))
    assert out["ok"] is True and out["results"] == {"orders": {"n": [2]}} and out["database"] is None


# req: dashboard, agent, federated, unreachable
def test_a_file_connection_the_agent_did_not_add_is_refused():
    _run(_save_active_connection("rd-user-duck", DuckConfig(":memory:"), "duckdb"))
    out = _run(run_dashboard(_run(sessions.create_session()).id, _orders("rd-user-duck")))
    assert out["ok"] is False
    assert out["message"] == f"orders: {_FILE_REFUSED}"
    assert [c["status"] for c in out["connections"]] == ["failed"]


# req: dashboard, agent, federated, malformed
def test_a_malformed_entry_is_refused():
    out = _run(run_dashboard(_connected_session("rd-malformed"), _orders("")))
    assert out == {"ok": False, "message": "query 'orders': connection must be a non-empty string"}


# req: storage, upgrade, old keys, refused
def test_the_old_keys_are_refused_by_name(tmp_path):
    sid = _connected_session("rd-old-keys")
    out = _run(run_dashboard(sid, {"orders": {"connection": "warehouse", "sql": "SELECT 1"}}))
    assert out == {"ok": False, "message": "query 'orders': sql is now query"}
    old_param = [{"name": "col", "kind": "dimension", "options_sql": "SELECT 1"}]
    out = _run(run_dashboard(sid, {"q": "SELECT 1"}, params=old_param))
    assert out == {"ok": False, "message": "invalid params[0] options_sql is now options_query"}
    (tmp_path / "queries.yaml").write_text("orders:\n  connection: warehouse\n  sql: SELECT 1\n")
    out = _run(run_dashboard(sid, dir=str(tmp_path)))
    assert out == {"ok": False, "message": "malformed dashboard file: query 'orders': sql is now query"}


# req: dashboard, agent, federated, malformed
def test_a_mixed_dashboard_is_refused():
    sid = _connected_session("rd-mixed")
    assert _agent_add("rd-mixed-wh")["ok"]
    out = _run(run_dashboard(sid, {**_orders("rd-mixed-wh"), "q": "SELECT 1"}))
    assert out == {"ok": False, "message": MIXED}


# req: dashboard, agent, federated, unknown session
def test_a_federated_run_on_a_made_up_session_is_refused():
    _run(_save_active_connection("rd-ghost-duck", DuckConfig(":memory:"), "duckdb"))
    assert _run(run_dashboard("no-such-session", _orders("rd-ghost-duck"))) == {
        "ok": False,
        "message": "unknown session",
    }


# req: dashboard, agent, federated, unknown session
def test_a_federated_push_on_a_made_up_session_is_refused():
    out = _run(push_dashboard("no-such-session", "<p></p>", _orders("rd-ghost-duck")))
    assert out["ok"] is False and out["message"] == "not connected"


APPS = advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})


# req: mcp, dashboard view, framed
def test_new_dashboard_is_bound_to_a_view_that_frames_the_tab():
    async def go():
        async with Client(mcp) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
            listed = {str(r.uri): r for r in (await c.list_resources()).resources}
            content = (await c.read_resource(mcp_server.DASHBOARD_VIEW)).contents[0]
            return c.server_capabilities.extensions, tools, listed, content

    extensions, tools, listed, content = _run(go())
    assert "io.modelcontextprotocol/ui" in (extensions or {})
    assert tools["new_dashboard"].meta == {"ui": {"resourceUri": "ui://queryview/dashboard.html"}}
    # A later push updates the framed tab in place: a second frame of it would contend for the session.
    assert tools["push_dashboard"].meta is None
    assert isinstance(content, types.TextResourceContents)
    assert content.mime_type == "text/html;profile=mcp-app"
    frames = {"csp": {"frameDomains": ["http://localhost:*", "http://127.0.0.1:*"]}}
    assert listed["ui://queryview/dashboard.html"].meta == {"ui": frames}
    assert "ui/notifications/tool-result" in content.text and "iframe" in content.text


# req: mcp, dashboard view, shown inline
def test_new_dashboard_says_shown_inline_only_to_a_client_that_renders_the_view(monkeypatch):
    async def go(extensions, host="localhost"):
        async def made(*_):
            return {"ok": True, "session_id": "s", "url": f"http://{host}:8312/?session=s"}

        monkeypatch.setattr(mcp_server, "_in_new_tab", made)
        async with Client(mcp, extensions=extensions) as c:
            return (await c.call_tool("new_dashboard", {"session_name": "inline"})).structured_content

    assert _run(go([APPS]))["shown_inline"] is True
    assert "shown_inline" not in _run(go(None))
    # A host outside frameDomains leaves the frame blank: the agent still opens the link.
    assert "shown_inline" not in _run(go([APPS], "db.example.internal"))
