"""The hook MCP tools: an agent drafts and tries hooks; the user saves."""

import asyncio
import sqlite3

import duckdb
import pytest
from fastapi.testclient import TestClient

from . import hook_schedule, hooks, remote, sessions
from .conftest import app
from .connect import _save_active_connection
from .drivers import DRIVERS
from .drivers.base import QueryRows, RowsResult
from .drivers.clickhouse import ChConfig
from .drivers.duckdb import DuckConfig
from .drivers.sqlite import SqliteConfig
from .mcp_server import _FILE_REFUSED, _NEW_NAME, list_hooks, push_hook, run_hook

OK = 'async def hook():\n    return "alpha,beta"\n'
BAD = 'async def hook():\n    raise ValueError("bad feed")\n'


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def rid(default_ws_id, wipe_workspace_entities):
    """An armed channel on a fresh session, on an empty default workspace."""
    wipe_workspace_entities(default_ws_id)
    rid = remote.register(_run(sessions.create_session()).id)
    yield rid
    remote.unregister(rid)
    wipe_workspace_entities(default_ws_id)


def _pushed(rid):
    return _run(remote.next_message(rid, 0.5))


# req: hooks, agent, new, script
def test_a_new_draft_is_pushed_unnamed(rid):
    out = _run(push_hook(rid, script=OK))
    assert out["ok"] is True and out["pushed"] is True
    assert _pushed(rid) == {"type": "hook", "name": "", "script": OK, "every": 600, "env": []}


# req: hooks, agent, change, saved
def test_a_named_push_edits_the_saved_hook(rid, default_ws_id):
    _run(hooks.upsert_hook("mcp_watch", OK, 900, ["WATCH_REGION"], workspace_id=default_ws_id))
    assert _run(push_hook(rid, every=60, name="mcp_watch"))["ok"]
    assert _pushed(rid) == {"type": "hook", "name": "mcp_watch", "script": OK, "every": 60, "env": ["WATCH_REGION"]}


# req: hooks, agent, change, saved
def test_an_unsaved_name_is_refused(rid):
    out = _run(push_hook(rid, script=OK, name="nope"))
    assert out == {"ok": False, "pushed": False, "message": _NEW_NAME.format(kind="hook", name="nope")}
    assert _pushed(rid) is None


# req: hooks, agent, refused
# req: hooks, agent, new, script
@pytest.mark.parametrize(
    "kw, said",
    [
        ({"script": OK, "every": "600"}, "every must be a whole number of seconds, at least 60"),
        ({"script": OK, "env": "A"}, "env must be a list of variable names"),
        ({"script": "  "}, "script is required"),
        ({}, "script is required"),
    ],
)
def test_bad_fields_are_refused(rid, kw, said):
    assert _run(push_hook(rid, **kw))["message"] == said
    assert _pushed(rid) is None


# req: hooks, agent, folder
def test_a_folder_is_read(rid, tmp_path):
    (tmp_path / "hook.py").write_text(OK)
    # meta.yaml holds no name: only the `name` argument edits a saved hook
    (tmp_path / "meta.yaml").write_text("name: watchlist\nevery: 120\nenv: [WATCH_REGION]\n")
    assert "meta.yaml: unknown key 'name'" in _run(push_hook(rid, dir=str(tmp_path)))["message"]
    (tmp_path / "meta.yaml").write_text("every: 120\nenv: [WATCH_REGION]\n")
    assert _run(push_hook(rid, dir=str(tmp_path)))["ok"]
    assert _pushed(rid) == {"type": "hook", "name": "", "script": OK, "every": 120, "env": ["WATCH_REGION"]}
    assert _run(push_hook(rid, dir=str(tmp_path), every=60, env=[]))["ok"]
    assert _pushed(rid) == {"type": "hook", "name": "", "script": OK, "every": 60, "env": []}


# req: hooks, agent, folder, refused
def test_folder_refusals(rid, tmp_path):
    (tmp_path / "hook.py").write_text(OK)
    assert _run(push_hook(rid, script=OK, dir=str(tmp_path)))["message"] == "pass either `script`, or `dir`"
    assert "absolute path" in _run(push_hook(rid, dir="relative/dir"))["message"]
    dashboard = tmp_path / "dash"
    dashboard.mkdir()
    (dashboard / "dashboard.html").write_text("<p></p>")
    assert "cannot read hook.py" in _run(push_hook(rid, dir=str(dashboard)))["message"]
    assert _pushed(rid) is None


# req: hooks, agent, blocked, lock
def test_blocked_while_the_user_edits(rid):
    assert remote.acquire(rid, "human")[0]
    assert _run(push_hook(rid, script=OK))["message"] == "blocked, user editing"


# req: hooks, agent, run, tool
def test_run_hook_returns_the_value_and_stores_nothing(rid, default_ws_id):
    assert _run(run_hook(rid, script=OK)) == {"ok": True, "value": "alpha,beta"}
    assert _run(hooks.list_hooks(default_ws_id)) == []
    assert _pushed(rid) is None


# req: hooks, agent, run, tool
def test_run_hook_reports_a_failure(rid):
    assert _run(run_hook(rid, script=BAD)) == {"ok": False, "message": "ValueError: bad feed"}
    assert _run(run_hook(rid)) == {"ok": False, "message": "script is required"}


# req: hooks, agent, run, tool
# req: hooks, agent, folder
def test_run_hook_takes_env_from_the_folder(rid, tmp_path, monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    monkeypatch.setenv("WATCH_REGION", "eu")
    (tmp_path / "hook.py").write_text('import os\nasync def hook():\n    return str(os.getenv("WATCH_REGION"))\n')
    (tmp_path / "meta.yaml").write_text("env: [WATCH_REGION]\n")
    assert _run(run_hook(rid, dir=str(tmp_path)))["value"] == "eu"
    assert _run(run_hook(rid, dir=str(tmp_path), env=[]))["value"] == "None"


# req: hooks, agent, listed
def test_list_hooks_is_the_sessions_workspace(rid, default_ws_id):
    _run(hooks.upsert_hook("mcp_listed", OK, 120, [], workspace_id=default_ws_id))
    listed = _run(list_hooks(rid))["hooks"]
    assert [(h["name"], h["every"]) for h in listed] == [("mcp_listed", 120)]
    assert "script" not in listed[0]


def _query(conn):
    return f'async def hook():\n    return str(await query("{conn}", "SELECT n FROM orders"))\n'


@pytest.fixture
def files(tmp_path, monkeypatch):
    """Saved connections: a DuckDB and a SQLite file in and out of AGENT_FILE_PATHS
    ("rh-<kind>-in", "rh-<kind>-out"), a DuckDB folder out of them, and `:memory:`."""
    allowed, outside = tmp_path / "analytics", tmp_path / "hr"
    for where, folder in (("in", allowed), ("out", outside)):
        folder.mkdir()
        duck, lite = folder / "orders.duckdb", folder / "orders.sqlite"
        duckdb.connect(str(duck)).execute("CREATE TABLE orders AS SELECT 7 AS n").close()
        con = sqlite3.connect(lite)
        con.execute("CREATE TABLE orders AS SELECT 7 AS n")
        con.commit()
        con.close()
        _run(_save_active_connection(f"rh-duck-{where}", DuckConfig(str(duck)), "duckdb"))
        _run(_save_active_connection(f"rh-lite-{where}", SqliteConfig(str(lite)), "sqlite"))
    _run(_save_active_connection("rh-folder", DuckConfig(str(outside)), "duckdb"))
    _run(_save_active_connection("rh-memory", DuckConfig(":memory:"), "duckdb"))
    monkeypatch.setenv("AGENT_FILE_PATHS", str(allowed))


REFUSED = {"ok": False, "message": f"RuntimeError: {_FILE_REFUSED}"}


# req: connect, files, paths, hook
# req: connect, files, paths, folder
@pytest.mark.parametrize("conn", ["rh-duck-out", "rh-lite-out", "rh-folder", "rh-memory"])
def test_run_hook_refuses_a_file_outside_the_agent_paths(rid, files, conn):
    assert _run(run_hook(rid, script=_query(conn))) == REFUSED


# req: connect, files, paths, hook
@pytest.mark.parametrize("conn", ["rh-duck-in", "rh-lite-in"])
def test_run_hook_reads_a_file_only_while_a_path_covers_it(rid, files, conn, monkeypatch):
    assert _run(run_hook(rid, script=_query(conn))) == {"ok": True, "value": "[[7]]"}
    monkeypatch.delenv("AGENT_FILE_PATHS")
    assert _run(run_hook(rid, script=_query(conn))) == REFUSED


# req: connect, files, paths, hook
# req: connect, files, paths, folder
def test_run_hook_queries_a_network_connection(rid, monkeypatch):
    async def one_row(*_):
        return RowsResult(QueryRows([], [[7]]))

    monkeypatch.delenv("AGENT_FILE_PATHS", raising=False)
    monkeypatch.setattr(DRIVERS["clickhouse"], "run_sql", one_row)
    cfg = ChConfig("db.example.internal", 8123, "u", "p", database="sales_reporting")
    _run(_save_active_connection("rh-net", cfg, "clickhouse"))
    assert _run(run_hook(rid, script=_query("rh-net"))) == {"ok": True, "value": "[[7]]"}


# req: hooks, query, any file
@pytest.mark.parametrize("conn", ["rh-duck-out", "rh-lite-out"])
def test_run_now_and_the_schedule_read_any_saved_file(files, default_ws_id, wipe_workspace_entities, conn):
    r = TestClient(app).post("/api/hooks/run", json={"script": _query(conn)})
    assert r.json() == {"ok": True, "value": "[[7]]"}
    wipe_workspace_entities(default_ws_id)
    _run(hooks.upsert_hook("rh_watch", _query(conn), 600, [], workspace_id=default_ws_id))
    _run(hook_schedule.tick())
    assert (hook_schedule.status(default_ws_id, "rh_watch") or {}).get("value") == "[[7]]"
    wipe_workspace_entities(default_ws_id)
