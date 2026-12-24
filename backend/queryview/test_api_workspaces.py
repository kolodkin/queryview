"""The /api/workspaces surface: CRUD round trip and no-secret listing.
Store-level rules (delete-non-empty 409, name validation details) are covered
in test_workspaces.py."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from queryview import sessions
from queryview.conftest import app


# req: workspace/manage/routes
def test_list_includes_default():
    c = TestClient(app)
    names = [w["name"] for w in c.get("/api/workspaces").json()["workspaces"]]
    assert "default" in names


# req: workspace/manage/routes, workspace/manage/unreachable, workspace/manage/token/stripped
# req: workspace/manage/remote-kept, workspace/delete/empty/sessions
def test_create_list_update_delete_round_trip():
    c = TestClient(app)
    r = c.post(
        "/api/workspaces",
        json={"name": "t6-rt", "remote": "https://u:tok@example.test/r.git", "branch": "dev"},
    )
    # Saved even though the fake remote can't be reached to merge from.
    assert r.json()["ok"] is True and "sync_error" in r.json()

    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert listed["t6-rt"] == {
        "name": "t6-rt",
        "branch": "dev",
        "configured": True,
        # Shown without the credential, which never leaves the server.
        "remote": "https://example.test/r.git",
    }
    assert "tok" not in r.text and "tok" not in str(listed["t6-rt"])

    # Rename + clear the remote (present-but-null clears; absent keeps).
    assert c.patch("/api/workspaces/t6-rt", json={"name": "t6-rt2", "remote": None}).json() == {"ok": True}
    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert "t6-rt" not in listed
    assert listed["t6-rt2"]["configured"] is False

    assert c.delete("/api/workspaces/t6-rt2").json() == {"ok": True, "workspace": "default"}
    assert c.delete("/api/workspaces/t6-rt2").status_code == 404


# req: workspace/manage/taken/conflict
def test_create_validation_and_conflict():
    c = TestClient(app)
    assert c.post("/api/workspaces", json={}).status_code == 400
    c.post("/api/workspaces", json={"name": "t6-dup"})
    assert c.post("/api/workspaces", json={"name": "t6-dup"}).status_code == 409


# req: dashboard/workspace-value/push/api
def test_put_a_workspace_value():
    c = TestClient(app)
    url = "/api/workspaces/default/values/pushed_list"
    assert c.put(url, json={"value": "alpha,beta"}).json() == {"ok": True}
    sid = asyncio.run(sessions.create_session()).id
    params = [{"name": "workspace.pushed_list", "kind": "text", "readonly": True}]
    r = TestClient(app, headers={"X-QV-Session": sid}).post("/api/runqueries", json={"queries": {}, "params": params})
    assert r.json()["params"][0]["value"] == "alpha,beta"


# req: dashboard/workspace-value/push/refused
def test_put_a_workspace_value_refuses_bad_input():
    c = TestClient(app)
    url = "/api/workspaces/default/values/pushed_list"
    assert c.put("/api/workspaces/default/values/a-b", json={"value": "x"}).status_code == 400
    assert c.put(url, json={"value": 3}).status_code == 400
    assert c.put(url, json={}).status_code == 400
    assert c.put(url, content=b"not json").status_code == 400
    assert c.put(url, json={"value": "x" * 10_001}).status_code == 400
    lone_surrogate = b'{"value": "\\ud800"}'  # JSON parses it; UTF-8 cannot store it
    assert c.put(url, content=lone_surrogate, headers={"content-type": "application/json"}).status_code == 400
    assert c.put("/api/workspaces/no_such_ws/values/pushed_list", json={"value": "x"}).status_code == 404
