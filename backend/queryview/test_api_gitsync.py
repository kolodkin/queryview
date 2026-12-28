"""The /api/git surface and the save routes' `rev` (docs/specs/gitsync.md)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from queryview.conftest import app


# req: gitsync, commit, changed on disk
def test_a_stale_rev_is_a_409_on_every_save_route(clone_base, default_ws_id):
    c = TestClient(app)
    bodies = {
        "scripts": {"name": "top", "script": "SELECT 1"},
        "hooks": {"name": "stock", "script": "async def hook():\n    return '1'\n", "every": 60, "env": []},
        "dashboards": {"name": "sales", "html": "<p/>", "queries": {"q": "SELECT 1"}},
    }
    for kind, body in bodies.items():
        assert c.post(f"/api/{kind}", json={**body, "rev": None}).json()["ok"], kind
        rev = c.get(f"/api/{kind}/{body['name']}").json()["rev"]
        stale = c.post(f"/api/{kind}", json={**body, "rev": "0" * 64})
        assert stale.status_code == 409 and stale.json()["message"] == "changed on disk, reload", kind
        assert c.post(f"/api/{kind}", json={**body, "rev": None}).status_code == 409, kind  # it exists now
        assert c.post(f"/api/{kind}", json={**body, "rev": rev}).json()["ok"], kind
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
    }
