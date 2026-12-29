"""Session store: rows persist UI state, labels are pinned or ordinal, and a
held session refuses deletion."""

from __future__ import annotations

import asyncio

import pytest

from queryview import sessions
from queryview.connect import _now_ms as _now_ms_for_test


def _row(sid: str) -> sessions.SessionRec:
    """The session's stored record, which these tests require to exist."""
    rec = _run(sessions.get_session_rec(sid))
    assert rec is not None
    return rec


def _run(coro):
    return asyncio.run(coro)


# req: session, store, defaults
def test_create_assigns_increasing_seq():
    a = _run(sessions.create_session())
    b = _run(sessions.create_session())
    assert b.seq == a.seq + 1
    assert a.id != b.id


# req: session, store, defaults
def test_new_session_defaults():
    rec = _run(sessions.create_session())
    assert rec.connection_name is None
    assert rec.database is None
    assert rec.workspace == "default"
    assert rec.url == "/connect"
    assert rec.ui == {}
    assert rec.held is False


# req: session, api, patch
def test_patch_round_trips_url_and_workspace():
    rec = _run(sessions.create_session())
    assert _run(sessions.patch_session(rec.id, url="/explorer?table=events", workspace="reporting")) is not None
    again = _run(sessions.get_session_rec(rec.id))
    assert again is not None
    assert again.url == "/explorer?table=events"
    assert again.workspace == "reporting"


# req: session, store, ui
def test_patch_ui_merges_per_view_and_keeps_unknown_keys():
    rec = _run(sessions.create_session())
    _run(sessions.patch_session(rec.id, ui={"query": {"sql": "SELECT 1", "limit": 100}}))
    _run(sessions.patch_session(rec.id, ui={"query": {"limit": 50}, "explorer": {"sidebarWidth": 412}}))
    again = _run(sessions.get_session_rec(rec.id))
    assert again is not None
    # The view namespace merges; the untouched sibling key survives.
    assert again.ui["query"] == {"sql": "SELECT 1", "limit": 50}
    assert again.ui["explorer"] == {"sidebarWidth": 412}


# req: session, api, patch
def test_patch_unknown_session_returns_none():
    assert _run(sessions.patch_session("nope", url="/scripts")) is None


# req: session, api, patch
# req: session, name, label
# req: session, name, unpinned
def test_patch_returns_the_updated_record():
    """Callers read server-derived values off the result — an empty label unpins,
    and the derived label is what the switcher then shows."""
    rec = _run(sessions.create_session())
    _run(sessions.set_connection(rec.id, "reporting"))
    _run(sessions.set_database(rec.id, "events"))
    pinned = _run(sessions.patch_session(rec.id, label="nightly audit"))
    assert pinned is not None
    assert sessions.display_label(pinned) == "nightly audit"

    unpinned = _run(sessions.patch_session(rec.id, label=""))
    assert unpinned is not None
    assert unpinned.label is None
    assert sessions.display_label(unpinned) == f"Session {rec.seq}"


# req: session, name, reserved, own
def test_ordinal_label_is_rejected():
    """A pinned "Session 7" would pass for another session's derived label."""
    rec = _run(sessions.create_session())
    _run(sessions.patch_session(rec.id, label="nightly audit"))
    for typed in (f"Session {rec.seq}", " session 99 "):
        with pytest.raises(sessions.ReservedLabelError, match="reserved"):
            _run(sessions.patch_session(rec.id, label=typed, url="/elsewhere"))
    kept = _run(sessions.get_session_rec(rec.id))
    assert kept is not None and kept.label == "nightly audit" and kept.url != "/elsewhere"


# req: session, name, reserved, own
def test_own_ordinal_on_an_unnamed_session_is_a_no_op():
    """Re-sending the label it already shows, in any case, does not pin it."""
    rec = _run(sessions.create_session())
    same = _run(sessions.patch_session(rec.id, label=f"session  {rec.seq}"))
    assert same is not None and same.label is None


# req: session, name, reserved, own
def test_own_ordinal_on_an_agent_tab_is_refused():
    """A tab shows "Agent › <name>", so its ordinal would pin a label it never showed."""
    tab = _run(sessions.create_tab("sales_reporting"))
    with pytest.raises(sessions.ReservedLabelError):
        _run(sessions.patch_session(tab.id, label=f"Session {tab.seq}"))


# req: session, switch, delete, removed
def test_delete_removes_the_row_and_its_in_memory_state():
    from queryview import connect

    rec = _run(sessions.create_session())
    connect._session_conns[rec.id] = {}
    ok, _ = _run(sessions.delete_session(rec.id))
    assert ok
    assert _run(sessions.get_session_rec(rec.id)) is None
    assert rec.id not in connect._session_conns


# req: session, name, label
def test_label_is_the_ordinal_whatever_the_connection():
    rec = _run(sessions.create_session())
    rec.connection_name, rec.database = "reporting", "events"
    assert sessions.display_label(rec) == f"Session {rec.seq}"


# req: session, name, label
def test_explicit_label_wins():
    rec = _run(sessions.create_session())
    rec.label, rec.connection_name, rec.database = "nightly audit", "reporting", "events"
    assert sessions.display_label(rec) == "nightly audit"


# req: session, switch, listed, api
def test_list_returns_display_label_and_held_flag():
    rec = _run(sessions.create_session())
    rows = _run(sessions.list_sessions())
    row = next(r for r in rows if r["id"] == rec.id)
    assert row["label"] == f"Session {rec.seq}"
    assert row["pinned"] is False
    assert row["held"] is False


# --- claim protocol ---------------------------------------------------------


def _free_everything():
    """Delete every session, so a test starts from a known, unheld world."""

    async def go():
        from sqlmodel import select as _select
        from sqlmodel.ext.asyncio.session import AsyncSession as _S

        from queryview.connect import _engine_for_db, _ensure_schema

        await _ensure_schema()
        async with _S(_engine_for_db()) as s:
            for row in (await s.exec(_select(sessions.Session))).all():
                await s.delete(row)
            await s.commit()

    _run(go())


# req: session, claim, attach, new
def test_attach_without_an_id_creates_when_there_is_nothing():
    _free_everything()
    rec, created = _run(sessions.attach("tab-a", None))
    assert created is True
    assert rec.held is True


# req: session, claim, attach, own
def test_attach_with_own_id_reclaims_the_same_session():
    _free_everything()
    first, _ = _run(sessions.attach("tab-a", None))
    again, created = _run(sessions.attach("tab-a", first.id))
    assert created is False
    assert again.id == first.id


def _stale():
    return _now_ms_for_test() - sessions.SESSION_CLAIM_TTL_MS - 1


# req: session, claim, attach, named
def test_a_released_named_session_is_resumed_by_the_next_tab():
    """Close the tab, open a new one: a named session comes back."""
    _free_everything()
    first, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.patch_session(first.id, label="nightly audit"))
    _run(sessions.release("tab-a"))
    resumed, created = _run(sessions.attach("tab-b", None))
    assert created is False
    assert resumed.id == first.id


# req: session, claim, swept
def test_a_released_unnamed_session_is_scratch():
    """Unnamed sessions live only in the tab showing them: never resumed, and
    swept — in-memory connections too — a claim TTL after release."""
    from queryview import connect

    _free_everything()
    scratch, _ = _run(sessions.attach("tab-a", None))
    connect._session_conns[scratch.id] = {}
    _run(sessions.release("tab-a"))
    fresh, created = _run(sessions.attach("tab-b", None))
    assert created is True
    assert fresh.id != scratch.id
    # Within the TTL it survives: a reload's release beacon may land after
    # its re-attach, and the next heartbeat re-claims it.
    assert _run(sessions.get_session_rec(scratch.id)) is not None
    _run(sessions.touch_for_test(scratch.id, last_active_at=_stale()))
    _run(sessions.attach("tab-b", fresh.id))
    assert _run(sessions.get_session_rec(scratch.id)) is None
    assert scratch.id not in connect._session_conns


# req: session, claim, not swept
def test_a_lapsed_unnamed_claim_is_not_swept():
    """A crashed or sleeping tab never released; its session waits for it."""
    _free_everything()
    asleep, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.touch_for_test(asleep.id, claim_seen_at=_stale(), last_active_at=_stale()))
    _run(sessions.attach("tab-b", None))
    assert _run(sessions.get_session_rec(asleep.id)) is not None


# req: session, claim, attach, named
def test_attach_resumes_the_most_recent_named_session():
    _free_everything()
    older = _run(sessions.create_session())
    newer = _run(sessions.create_session())
    for rec in (older, newer):
        _run(sessions.patch_session(rec.id, label=f"named {rec.seq}"))
    now = _now_ms_for_test()
    # Two creates can land in the same millisecond, so order them explicitly.
    _run(sessions.touch_for_test(older.id, last_active_at=now - 60_000))
    _run(sessions.touch_for_test(newer.id, last_active_at=now))

    resumed, created = _run(sessions.attach("tab-c", None))

    assert created is False
    assert resumed.id == newer.id
    assert resumed.id != older.id


# req: session, claim, attach, new
def test_attach_creates_a_new_session_when_the_last_one_is_held():
    _free_everything()
    held, _ = _run(sessions.attach("tab-a", None))
    fresh, created = _run(sessions.attach("tab-b", None))
    assert created is True
    assert fresh.id != held.id


# req: session, claim, attach, copied
def test_attach_with_an_id_held_by_another_tab_does_not_hijack():
    """A duplicated tab copies sessionStorage, so it arrives with someone
    else's id; it must get its own session instead of stealing one."""
    _free_everything()
    held, _ = _run(sessions.attach("tab-a", None))
    dup, created = _run(sessions.attach("tab-b", held.id))
    assert created is True
    assert dup.id != held.id


# req: session, claim, stale
def test_a_stale_claim_is_reclaimable():
    _free_everything()
    stale, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.patch_session(stale.id, label="nightly audit"))
    _run(sessions.touch_for_test(stale.id, claim_seen_at=_stale()))
    taken, created = _run(sessions.attach("tab-b", None))
    assert created is False
    assert taken.id == stale.id


# req: session, claim, released
def test_release_frees_the_tab_claim():
    _free_everything()
    rec, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.release("tab-a"))
    after = _run(sessions.get_session_rec(rec.id))
    assert after is not None
    assert after.held is False


# req: session, claim, released
def test_select_switches_and_frees_the_previous_one():
    _free_everything()
    first, _ = _run(sessions.attach("tab-a", None))
    second = _run(sessions.create_session())
    got, _ = _run(sessions.select_session("tab-a", second.id))
    assert got is not None
    assert got.id == second.id
    previous = _run(sessions.get_session_rec(first.id))
    assert previous is not None
    assert previous.held is False


# req: session, switch, new, fresh
def test_select_none_creates_a_new_session():
    _free_everything()
    first, _ = _run(sessions.attach("tab-a", None))
    got, _ = _run(sessions.select_session("tab-a", None))
    assert got is not None
    assert got.id != first.id
    assert got.held is True


# req: session, switch, new, fresh
def test_select_none_does_not_resume_a_released_session():
    """Unlike attach, which hands a new tab the last released session with its
    saved state. The e2e fixture relies on this for per-test isolation."""
    _free_everything()
    left, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.patch_session(left.id, ui={"query": {"sql": "SELECT 1"}}))
    _run(sessions.release("tab-a"))
    got, _ = _run(sessions.select_session("tab-b", None))
    assert got is not None
    assert got.id != left.id
    assert got.ui == {}


# req: session, claim, forced
def test_select_refuses_a_session_held_by_another_tab():
    _free_everything()
    held, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.attach("tab-b", None))
    got, reason = _run(sessions.select_session("tab-b", held.id))
    assert got is None
    assert reason == "held"


# req: session, switch, delete, refused
def test_delete_refuses_while_held():
    _free_everything()
    held, _ = _run(sessions.attach("tab-a", None))
    ok, reason = _run(sessions.delete_session(held.id))
    assert ok is False
    assert reason == "held"


# req: session, claim, taken
def test_a_heartbeat_whose_session_was_taken_raises_instead_of_moving():
    """A backgrounded tab's claim can go stale and another tab take its session;
    its next heartbeat must learn that, not be handed some other session."""
    _free_everything()
    mine, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.patch_session(mine.id, label="nightly audit"))
    _run(sessions.touch_for_test(mine.id, claim_seen_at=_stale()))
    _run(sessions.attach("tab-b", None))
    with pytest.raises(sessions.SessionTaken):
        _run(sessions.attach("tab-a", mine.id, keep=True))


# req: session, claim, forced
def test_select_with_force_takes_a_held_session_over():
    _free_everything()
    held, _ = _run(sessions.attach("tab-a", None))
    _run(sessions.attach("tab-b", None))
    got, _ = _run(sessions.select_session("tab-b", held.id, force=True))
    assert got is not None
    assert got.id == held.id
    with pytest.raises(sessions.SessionTaken):
        _run(sessions.attach("tab-a", held.id, keep=True))


# req: session, store, last visited
def test_last_visited_keeps_database_and_table_per_connection():
    sid = _run(sessions.create_session()).id
    _run(sessions.set_connection(sid, "warehouse"))
    _run(sessions.set_database(sid, "sales_reporting"))
    _run(sessions.patch_session(sid, table="orders"))
    _run(sessions.set_connection(sid, "events"))
    _run(sessions.set_database(sid, "clicks"))
    lv = _row(sid).last_visited
    assert lv == {
        "warehouse": {"database": "sales_reporting", "table": "orders"},
        "events": {"database": "clicks"},
    }
    # A different database forgets the table, which belonged to the old one.
    _run(sessions.set_connection(sid, "warehouse"))
    _run(sessions.set_database(sid, "finance"))
    assert _row(sid).last_visited["warehouse"] == {"database": "finance"}
    # Deselecting clears the table.
    _run(sessions.patch_session(sid, table="ledger"))
    _run(sessions.patch_session(sid, table=""))
    assert _row(sid).last_visited["warehouse"] == {"database": "finance", "table": None}


# req: session, store, last visited, malformed
def test_last_visited_survives_a_malformed_entry():
    # A hand-edited blob reads as nothing remembered rather than failing writes.
    sid = _run(sessions.create_session()).id
    _run(sessions.set_connection(sid, "warehouse"))

    async def corrupt():
        async with sessions._open() as s:
            row = await s.get(sessions.Session, sid)
            assert row is not None
            row.last_visited = '{"warehouse": "x"}'
            s.add(row)
            await s.commit()

    _run(corrupt())
    _run(sessions.patch_session(sid, table="orders"))
    _run(sessions.set_database(sid, "finance"))
    assert _row(sid).last_visited["warehouse"] == {"database": "finance"}


# req: session, store, last visited, forgotten
def test_deleting_a_connection_forgets_where_sessions_last_were_on_it():
    sid = _run(sessions.create_session()).id
    _run(sessions.set_connection(sid, "warehouse"))
    _run(sessions.set_database(sid, "sales_reporting"))
    _run(sessions.set_connection(sid, "events"))
    _run(sessions.clear_connection("warehouse"))
    assert "warehouse" not in _row(sid).last_visited


# req: mcp, tab, named, label
def test_a_tab_is_an_unnamed_session_named_for_its_work():
    tab = _run(sessions.create_tab("orders"))
    assert (tab.tab, tab.label) == ("orders", None)
    assert sessions.display_label(tab) == "Agent › orders"
    listed = next(r for r in _run(sessions.list_sessions()) if r["id"] == tab.id)
    assert listed["label"] == "Agent › orders"
    # A pinned name wins, as on any session.
    renamed = _run(sessions.patch_session(tab.id, label="Orders tab"))
    assert renamed is not None and sessions.display_label(renamed) == "Orders tab"


# req: mcp, tab, link, swept
def test_a_tab_is_never_resumed_and_is_swept_once_its_tab_has_gone():
    _free_everything()
    tab = _run(sessions.create_tab("orders"))
    _run(sessions.touch_for_test(tab.id, last_active_at=_now_ms_for_test() + 60_000))
    got, _ = _run(sessions.attach("tab-x", None))
    assert got.id != tab.id
    assert _run(sessions.attach("tab-child", tab.id))[0].id == tab.id
    _run(sessions.release("tab-child"))
    _run(sessions.touch_for_test(tab.id, last_active_at=_now_ms_for_test() - sessions.SESSION_CLAIM_TTL_MS - 1))
    _run(sessions.attach("tab-y", None))  # any claim sweeps
    assert _run(sessions.get_session_rec(tab.id)) is None
