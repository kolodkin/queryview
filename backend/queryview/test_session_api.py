"""The /api/sessions surface: attach claims a session, patches round-trip, and
a session a live tab holds refuses deletion."""

from __future__ import annotations

from fastapi.testclient import TestClient

from queryview.conftest import app


# req: session, claim, attach, new
def test_attach_creates_a_session_and_returns_it():
    client = TestClient(app)
    r = client.post("/api/sessions/attach", json={"tab": "tab-http-1"})
    assert r.status_code == 200
    body = r.json()
    assert body["session"]["url"] == "/connect"
    assert body["session"]["id"]


# req: session, claim, attach, tab token
def test_attach_requires_a_tab_token():
    client = TestClient(app)
    r = client.post("/api/sessions/attach", json={})
    assert r.status_code == 400


# req: session, claim, attach, new
def test_attach_starts_a_new_session_when_the_last_named_one_is_held():
    client = TestClient(app)
    ids = []
    for tab, label in (("tab-http-old", "older report"), ("tab-http-last", "last report")):
        sid = client.post("/api/sessions/select", json={"tab": tab}).json()["session"]["id"]
        client.patch(f"/api/sessions/{sid}", json={"label": label})
        ids.append(sid)
    client.post("/api/sessions/release", json={"tab": "tab-http-old"})
    # The older one is free, but the last one is held: no falling back to it.
    fresh = client.post("/api/sessions/attach", json={"tab": "tab-http-new"}).json()["session"]
    assert fresh["id"] not in ids
    assert fresh["pinned"] is False


# req: session, api, patch
def test_patch_and_read_back_through_the_header():
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-2"}).json()["session"]["id"]
    r = client.patch(f"/api/sessions/{sid}", json={"url": "/explorer?table=events"})
    # The updated session comes back, so the client's mirror cannot drift.
    assert r.json()["session"]["url"] == "/explorer?table=events"
    listed = client.get("/api/sessions").json()["sessions"]
    assert any(row["id"] == sid for row in listed)


# req: session, name, reserved, own
def test_patch_refuses_an_ordinal_label():
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-7"}).json()["session"]["id"]
    r = client.patch(f"/api/sessions/{sid}", json={"label": "Session 7"})
    assert r.status_code == 400
    assert "reserved" in r.json()["message"]


# req: session, switch, delete, refused
def test_delete_refuses_a_held_session():
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-3"}).json()["session"]["id"]
    r = client.request("DELETE", f"/api/sessions/{sid}")
    assert r.status_code == 409


# req: session, claim, attach, named
def test_release_frees_the_claim_so_the_next_tab_resumes_it():
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-4"}).json()["session"]["id"]
    client.patch(f"/api/sessions/{sid}", json={"label": "nightly audit"})  # unnamed ones are not resumed
    client.post("/api/sessions/release", json={"tab": "tab-http-4"})
    again = client.post("/api/sessions/attach", json={"tab": "tab-http-5"}).json()
    assert again["created"] is False
    assert again["session"]["id"] == sid


# req: session, store, release
def test_release_applies_the_state_the_tab_had_not_flushed():
    """A reload fires pagehide inside the client's debounce window, so the
    beacon carries the pending patch and it must not be lost."""
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-6"}).json()["session"]["id"]
    client.patch(f"/api/sessions/{sid}", json={"label": "nightly audit"})

    client.post(
        "/api/sessions/release",
        json={"tab": "tab-http-6", "session_id": sid, "ui": {"explorer": {"sidebarWidth": 376}}},
    )

    resumed = client.post("/api/sessions/attach", json={"tab": "tab-http-7"}).json()["session"]
    assert resumed["id"] == sid
    assert resumed["ui"]["explorer"]["sidebarWidth"] == 376


# req: session, claim, late release
def test_a_release_from_the_page_before_a_reload_frees_nothing():
    """A reload's pagehide beacon can land after the new page's attach."""
    client = TestClient(app)
    old = {"tab": "tab-http-8", "page": "1"}
    sid = client.post("/api/sessions/attach", json=old).json()["session"]["id"]
    new = {"tab": "tab-http-8", "page": "2", "session_id": sid}
    client.post("/api/sessions/attach", json=new)

    # Nor does the old page's heartbeat, landing late too, make it the claim's page.
    client.post("/api/sessions/attach", json={**old, "session_id": sid, "keep": True})
    client.post("/api/sessions/release", json=old)

    # Still held: a copy of the tab does not get its session.
    copy = client.post("/api/sessions/attach", json={"tab": "tab-http-9", "session_id": sid}).json()
    assert copy["session"]["id"] != sid
    client.post("/api/sessions/release", json=new)
    assert client.delete(f"/api/sessions/{sid}").status_code == 200  # the page's own release frees it


# req: session, claim, taken
# req: session, claim, forced
def test_a_heartbeat_on_a_taken_session_is_409_and_force_takes_it_back():
    client = TestClient(app)
    sid = client.post("/api/sessions/attach", json={"tab": "tab-http-6"}).json()["session"]["id"]
    r = client.post("/api/sessions/select", json={"tab": "tab-http-7", "id": sid, "force": True})
    assert r.json()["session"]["id"] == sid
    beat = client.post("/api/sessions/attach", json={"tab": "tab-http-6", "session_id": sid, "keep": True})
    assert beat.status_code == 409
