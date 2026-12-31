import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from . import sessions
from .conftest import app


@pytest.fixture
def client(default_ws_id, wipe_workspace_entities):
    wipe_workspace_entities(default_ws_id)
    yield TestClient(app, headers={"X-QV-Session": asyncio.run(sessions.create_session()).id})
    wipe_workspace_entities(default_ws_id)


# req: scripts, save, api
def test_save_get_list_rename_delete(client):
    assert client.post("/api/scripts", json={"name": "load", "script": "SELECT 1"}).json()["ok"]
    assert client.get("/api/scripts/load").json()["script"] == "SELECT 1"
    assert [s["name"] for s in client.get("/api/scripts").json()["scripts"]] == ["load"]
    assert client.post("/api/scripts/load/rename", json={"new_name": "load2"}).json()["ok"]
    assert client.get("/api/scripts/load").status_code == 404
    assert client.delete("/api/scripts/load2").json()["ok"]
    assert client.delete("/api/scripts/load2").status_code == 404


# req: scripts, save, limits, api
# req: scripts, save, name rule, api
# req: scripts, save, rename, refused
def test_refusals(client):
    for body, said in (
        ({"name": "a b", "script": "SELECT 1"}, "script name is letters, digits and _"),
        ({"name": "a" * 101, "script": "SELECT 1"}, "script name is longer than 100 characters"),
        ({"name": "load", "script": "  "}, "script is required"),
        ({"name": "load", "script": "x" * 100_001}, "script is longer than 100,000 characters"),
    ):
        r = client.post("/api/scripts", json=body)
        assert r.status_code == 400 and r.json() == {"ok": False, "message": said}
    for name in ("one", "two"):
        assert client.post("/api/scripts", json={"name": name, "script": "SELECT 1"}).json()["ok"]
    assert client.post("/api/scripts/one/rename", json={"new_name": "bad name"}).status_code == 400
    assert client.post("/api/scripts/missing/rename", json={"new_name": "x"}).status_code == 404
    assert client.post("/api/scripts/one/rename", json={"new_name": "two"}).status_code == 409


# req: storage, folder, broken
def test_broken_items_are_a_422_and_listed_with_error(default_ws_id, clone_base):
    base = clone_base / str(default_ws_id)
    for kind, files in (
        ("scripts", {"script.sql": " "}),
        ("hooks", {"hook.py": "x", "meta.yaml": "every: ["}),
        ("dashboards", {"dashboard.html": "<p/>", "queries.yaml": "q: ["}),
    ):
        (base / kind / "bad").mkdir(parents=True)
        for name, text in files.items():
            (base / kind / "bad" / name).write_text(text)
        c = TestClient(app)
        got = c.get(f"/api/{kind}/bad")
        assert got.status_code == 422 and got.json()["message"], kind
        assert c.get(f"/api/{kind}").json()[kind][0]["error"] == got.json()["message"], kind


# req: storage, folder, name
def test_a_dot_dot_name_in_the_url_deletes_nothing(default_ws_id, clone_base):
    c = TestClient(app, raise_server_exceptions=False)
    base = clone_base / str(default_ws_id)
    assert c.post("/api/scripts", json={"name": "kept", "script": "SELECT 1"}).json()["ok"]
    for kind in ("scripts", "hooks"):
        assert c.delete(f"/api/{kind}/%2e%2e").status_code in (400, 404), kind
        assert c.post(f"/api/{kind}/%2e%2e/rename", json={"new_name": "x"}).status_code in (400, 404), kind
        assert c.get(f"/api/{kind}/%2e%2e").status_code in (400, 404), kind
    assert (base / "scripts" / "kept" / "script.sql").exists()


# req: storage, folder, disk refused
def test_a_write_the_disk_refuses_is_a_409_with_the_reason(client, monkeypatch):
    def refuse(*_a, **_k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    for path, body in (
        ("/api/scripts", {"json": {"name": "load", "script": "SELECT 1"}}),
        ("/api/import", {"content": "kind: script\nname: load\nscript: SELECT 1\n"}),
    ):
        got = client.post(path, **body)
        assert got.status_code == 409 and "Permission denied" in got.json()["message"], path
