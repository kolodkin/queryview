"""The /api/git surface and the save routes' `rev` (docs/specs/gitsync.md)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from queryview.conftest import app


# req: gitsync, commit, changed on disk, rev
def test_a_stale_rev_is_a_409_on_every_save_route(clone_base, default_ws_id):
    c = TestClient(app)
    bodies = {
        "scripts": {"name": "top", "script": "SELECT 1"},
        "hooks": {"name": "stock", "script": "async def hook():\n    return '1'\n", "every": 60, "env": []},
        "dashboards": {"name": "sales", "html": "<p/>", "queries": {"q": "SELECT 1"}},
    }
    changed = {"scripts": {"script": "SELECT 2"}, "hooks": {"every": 120}, "dashboards": {"html": "<p>new</p>"}}
    for kind, body in bodies.items():
        assert c.post(f"/api/{kind}", json={**body, "rev": None}).json()["ok"], kind
        rev = c.get(f"/api/{kind}/{body['name']}").json()["rev"]
        other = {**body, **changed[kind]}  # the same content again would pass: nothing to lose
        stale = c.post(f"/api/{kind}", json={**other, "rev": "0" * 64})
        assert stale.status_code == 409 and stale.json()["message"] == "changed on disk, reload", kind
        assert c.post(f"/api/{kind}", json={**other, "rev": None}).status_code == 409, kind  # it exists now
        again = c.post(f"/api/{kind}", json={**body, "rev": rev}).json()
        assert again["ok"] and again["rev"] == rev, kind  # unchanged content: the same rev, for the next save
        assert c.post(f"/api/{kind}", json=body).json()["ok"], kind  # no rev: not checked


# req: gitsync, status, api
def test_status_of_a_plain_folder(clone_base, default_ws_id):
    got = TestClient(app).get("/api/git/status").json()
    assert got == {
        "ok": True,
        "repo": False,
        "remote": False,
        "path": str(clone_base / str(default_ws_id)),
        "ahead": 0,
        "merging": False,
        "conflicts": [],
        "changed": [],
        "error": None,
    }


# req: gitsync, sync, api
def test_sync_and_cancel_routes(git_env, default_ws_id):
    c = TestClient(app)
    assert c.post("/api/scripts", json={"name": "one", "script": "SELECT 1"}).json()["committed"] is False
    assert c.post("/api/git/sync", json={}).json() == {"ok": True, "merged": False, "pushed": True, "conflicts": []}
    assert c.get("/api/git/status").json()["repo"] is True
    none = c.post("/api/git/cancel", json={})
    assert none.status_code == 409 and none.json()["ok"] is False


# req: gitsync, remote, set, unrelated
def test_entering_an_unrelated_remote_is_a_409_until_joined(git_env, default_ws_id):
    c = TestClient(app)
    assert c.post("/api/scripts", json={"name": "theirs", "script": "SELECT 1"}).json()["ok"]
    assert c.post("/api/git/sync", json={}).json()["ok"]
    assert c.post("/api/workspaces", json={"name": "aj-b"}).json()["ok"]
    try:
        assert c.post("/api/scripts", json={"name": "mine", "script": "SELECT 2", "workspace": "aj-b"}).json()["ok"]
        asked = c.patch("/api/workspaces/aj-b", json={"remote": str(git_env)})
        assert asked.status_code == 409 and asked.json()["join"] is True
        listed = {w["name"]: w for w in c.get("/api/workspaces").json()["workspaces"]}
        assert listed["aj-b"]["remote"] is None  # not saved
        joined = c.patch("/api/workspaces/aj-b", json={"remote": str(git_env), "join": True}).json()
        assert joined["ok"] and joined["sync"] == {"merged": True, "pushed": True, "conflicts": []}
    finally:
        for name in ("mine", "theirs"):
            c.delete(f"/api/scripts/{name}?workspace=aj-b")
        c.delete("/api/workspaces/aj-b")
        c.delete("/api/scripts/theirs")


# req: gitsync, sync, api
def test_sync_without_a_remote_is_a_409(clone_base, default_ws_id):
    assert TestClient(app).post("/api/git/sync", json={}).status_code == 409


# req: gitsync, restore, api
def test_history_and_restore_routes(clone_base, default_ws_id):
    c = TestClient(app)
    assert c.get("/api/git/history?kind=dashboard").status_code == 400
    assert c.get("/api/git/history?kind=hook&name=x").status_code == 400
    assert c.post("/api/git/restore", json={"kind": "dashboard"}).status_code == 400
    plain = c.get("/api/git/history?kind=dashboard&name=sales")
    assert plain.status_code == 409 and plain.json()["ok"] is False
    assert c.post("/api/git/restore", json={"kind": "dashboard", "name": "sales"}).status_code == 409
