import asyncio

import pytest
from fastapi.testclient import TestClient

from . import hook_schedule, hooks, sessions
from .conftest import app
from .workspaces import session_values

OK = 'async def hook():\n    return "alpha,beta"\n'
BAD = 'async def hook():\n    raise ValueError("bad feed")\n'


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean(default_ws_id, wipe_workspace_entities):
    hook_schedule.forget()
    wipe_workspace_entities(default_ws_id)
    yield
    hook_schedule.forget()
    wipe_workspace_entities(default_ws_id)


def _client() -> TestClient:
    return TestClient(app, headers={"X-QV-Session": _run(sessions.create_session()).id})


# req: architecture/api/hooks-api
def test_save_get_list_rename_delete():
    c = _client()
    body = {"name": "api_watch", "script": OK, "every": 600, "env": ["WATCH_REGION"]}
    assert c.post("/api/hooks", json=body).json()["ok"] is True
    got = c.get("/api/hooks/api_watch").json()
    assert (got["script"], got["every"], got["env"]) == (OK, 600, ["WATCH_REGION"])
    assert "last_run" not in got
    assert [h["name"] for h in c.get("/api/hooks").json()["hooks"]] == ["api_watch"]
    assert c.post("/api/hooks/api_watch/rename", json={"new_name": "api_watch2"}).json()["ok"] is True
    assert c.get("/api/hooks/api_watch").status_code == 404
    assert c.delete("/api/hooks/api_watch2").json()["ok"] is True
    assert c.delete("/api/hooks/api_watch2").status_code == 404


# req: architecture/api/hooks-api
def test_env_defaults_to_none():
    c = _client()
    assert c.post("/api/hooks", json={"name": "api_noenv", "script": OK, "every": 60}).json()["ok"] is True
    assert c.get("/api/hooks/api_noenv").json()["env"] == []


# req: architecture/api/hooks-api
@pytest.mark.parametrize(
    "body, said",
    [
        ({"name": "api_watch", "script": OK, "every": "600"}, "every must be a whole number of seconds, at least 60"),
        ({"name": "api watch", "script": OK, "every": 600}, "hook name is letters, digits and _"),
        ({"name": "api_watch", "script": OK, "every": 600, "env": "A"}, "env must be a list of variable names"),
    ],
)
def test_a_bad_hook_is_refused_with_the_reason(body, said):
    r = _client().post("/api/hooks", json=body)
    assert r.status_code == 400 and r.json() == {"ok": False, "message": said}


# req: architecture/api/hooks-api
def test_rename_refusals():
    c = _client()
    for name in ("api_one", "api_two"):
        assert c.post("/api/hooks", json={"name": name, "script": OK, "every": 60}).json()["ok"]
    assert c.post("/api/hooks/api_missing/rename", json={"new_name": "api_x"}).status_code == 404
    assert c.post("/api/hooks/api_one/rename", json={"new_name": "api_two"}).status_code == 409
    assert c.post("/api/hooks/api_one/rename", json={"new_name": "bad name"}).status_code == 400


# req: architecture/api/hooks-api
def test_run_returns_the_value_and_stores_nothing(default_ws_id):
    c = _client()
    _, before = _run(session_values(c.headers["X-QV-Session"]))
    assert c.post("/api/hooks/run", json={"script": OK}).json() == {"ok": True, "value": "alpha,beta"}
    assert _run(hooks.list_hooks(default_ws_id)) == []
    assert _run(session_values(c.headers["X-QV-Session"]))[1] == before


# req: architecture/api/hooks-api
def test_run_reports_a_failure_as_a_message():
    r = _client().post("/api/hooks/run", json={"script": BAD})
    assert r.status_code == 200 and r.json() == {"ok": False, "message": "ValueError: bad feed"}


# req: architecture/api/hooks-api
@pytest.mark.parametrize("body", [{"script": 5}, {"script": "  "}, {}, {"script": OK, "env": "A"}])
def test_run_refuses_a_malformed_body(body):
    assert _client().post("/api/hooks/run", json=body).status_code == 400


# req: architecture/api/hooks-api
def test_last_run_follows_the_schedule():
    c = _client()
    assert c.post("/api/hooks", json={"name": "api_sched", "script": OK, "every": 60}).json()["ok"]
    _run(hook_schedule.tick())
    assert c.get("/api/hooks/api_sched").json()["last_run"]["value"] == "alpha,beta"
    assert c.get("/api/hooks").json()["hooks"][0]["last_run"]["value"] == "alpha,beta"


PARAMS = [{"name": "workspace.api_marked", "kind": "text", "readonly": True}]


def _resolved(c):
    r = c.post("/api/runqueries", json={"queries": {}, "params": PARAMS})
    assert r.status_code == 200, r.text
    return r.json()["params"][0]


# req: architecture/api/hook-error
def test_a_failed_hook_marks_its_workspace_parameter():
    c = _client()
    assert c.post("/api/hooks", json={"name": "api_marked", "script": BAD, "every": 60}).json()["ok"]
    _run(hook_schedule.tick())
    resolved = _resolved(c)
    assert resolved["hook_error"] == "ValueError: bad feed" and "hook_value_at" not in resolved
    assert c.post("/api/hooks", json={"name": "api_marked", "script": OK, "every": 60}).json()["ok"]
    _run(hook_schedule.tick(now=1000))
    resolved = _resolved(c)
    assert "hook_error" not in resolved and "hook_value_at" not in resolved and resolved["value"] == "alpha,beta"
    assert c.post("/api/hooks", json={"name": "api_marked", "script": BAD, "every": 60}).json()["ok"]
    _run(hook_schedule.tick(now=1005))
    resolved = _resolved(c)
    assert resolved["hook_error"] == "ValueError: bad feed" and resolved["hook_value_at"] == 1_000_000
    assert resolved["value"] == "alpha,beta"
