"""The /api/workspaces surface: CRUD round trip and no-secret listing.
Store-level rules (delete-non-empty 409, name validation details) are covered
in test_workspaces.py."""

from __future__ import annotations

import asyncio
import os
import subprocess

from fastapi.testclient import TestClient

from queryview import connect, sessions
from queryview.conftest import app


# req: workspace, manage, routes
def test_list_includes_default():
    c = TestClient(app)
    names = [w["name"] for w in c.get("/api/workspaces").json()["workspaces"]]
    assert "default" in names


# req: workspace, manage, routes
# req: workspace, manage, unknown
# req: workspace, manage, unreachable
# req: workspace, manage, token, stripped
# req: workspace, manage, remote kept
# req: workspace, delete, empty, sessions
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
        "local_path": None,
        "subfolder": None,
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


# req: workspace, manage, taken, conflict
def test_create_validation_and_conflict():
    c = TestClient(app)
    assert c.post("/api/workspaces", json={}).status_code == 400
    c.post("/api/workspaces", json={"name": "t6-dup"})
    assert c.post("/api/workspaces", json={"name": "t6-dup"}).status_code == 409


# req: dashboard, workspace value, push, api
def test_put_a_workspace_value():
    c = TestClient(app)
    url = "/api/workspaces/default/values/pushed_list"
    assert c.put(url, json={"value": "alpha,beta"}).json() == {"ok": True}
    sid = asyncio.run(sessions.create_session()).id
    params = [{"name": "workspace.pushed_list", "kind": "text", "readonly": True}]
    r = TestClient(app, headers={"X-QV-Session": sid}).post("/api/runqueries", json={"queries": {}, "params": params})
    assert r.json()["params"][0]["value"] == "alpha,beta"


# req: dashboard, workspace value, push, refused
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


# req: storage, encryption, key, changed, remote
def test_a_remote_saved_under_another_key_is_entered_again(tmp_path, monkeypatch, clone_base):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    c = TestClient(app, raise_server_exceptions=False)
    name = "rekeyed"
    assert c.post("/api/workspaces", json={"name": name, "remote": str(bare)}).json()["ok"] is True

    monkeypatch.setattr(connect, "_key", os.urandom(32))
    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert (listed[name]["configured"], listed[name]["remote"]) == (False, None)
    for path in ("dashboards", "hooks", "scripts"):
        assert c.get(f"/api/{path}?workspace={name}").status_code == 200, path
    script = {"name": "kept", "script": "SELECT 1", "workspace": name}
    saved = c.post("/api/scripts", json=script)
    assert saved.status_code == 200 and saved.json()["committed"] is True  # the folder is still a repo

    again = c.patch(f"/api/workspaces/{name}", json={"remote": str(bare)})
    assert again.status_code == 200 and again.json()["ok"] is True and "sync_error" not in again.json()
    assert again.json()["sync"]["pushed"] is True  # the save made meanwhile reaches the remote
    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert listed[name]["configured"] is True

    assert c.delete(f"/api/scripts/kept?workspace={name}").json()["ok"] is True
    assert c.delete(f"/api/workspaces/{name}").json()["ok"] is True


# req: workspace, folder, routes
# req: workspace, folder, remote or path
def test_local_path_and_subfolder_round_trip(local_repo):
    c = TestClient(app)
    path = str(local_repo)
    r = c.post("/api/workspaces", json={"name": "api-lp", "local_path": path, "subfolder": "qv"})
    assert r.json() == {"ok": True}
    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert (listed["api-lp"]["local_path"], listed["api-lp"]["subfolder"]) == (path, "qv")
    assert (listed["default"]["local_path"], listed["default"]["subfolder"]) == (None, None)
    r = c.patch("/api/workspaces/api-lp", json={"remote": "https://example.internal/r.git"})
    assert r.status_code == 400 and "local path" in r.json()["message"]
    assert c.patch("/api/workspaces/api-lp", json={"subfolder": "../x"}).status_code == 400
    assert c.patch("/api/workspaces/api-lp", json={"subfolder": None, "local_path": None}).json()["ok"]
    listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
    assert (listed["api-lp"]["local_path"], listed["api-lp"]["subfolder"]) == (None, None)
    assert c.delete("/api/workspaces/api-lp").json()["ok"]
