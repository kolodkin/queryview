"""Session domain: a browser tab's persisted UI state — route and URL, active
connection and database, workspace, and per-view settings. One row per session;
a session is claimed by at most one tab at a time (see `attach`). No HTTP
concerns here. Docs: docs/user_guide/session.md."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, ClassVar

from sqlalchemy import column, table
from sqlalchemy.orm import load_only
from sqlmodel import Field, SQLModel, col, delete, func, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from .connect import _engine_for_db, _ensure_schema, _now_ms, forget_session
from .errors import StatusError

# A claim older than this is stale: the tab closed, crashed or slept, and the
# session is free for the next tab that asks. Past a minute because browsers
# throttle a hidden tab's timers to about one run a minute; a closing tab
# releases at once by beacon, so only a crashed one waits this out.
SESSION_CLAIM_TTL_MS = 90_000

DEFAULT_URL = "/connect"

# A pinned "Session 7" would pass for another session's derived label.
_ORDINAL_LABEL = re.compile(r"session\s*(\d+)", re.IGNORECASE)


class ReservedLabelError(StatusError):
    """A label patch_session refuses: it would read as an ordinal one."""


# Session writes run one at a time, so a reload's `attach` sees the pagehide
# beacon's patch committed. See docs/specs/session.md, "How it is stored".
_writes = asyncio.Lock()


def _open() -> AsyncSession:
    """A session whose rows stay readable after commit. Every value written here
    is assigned in Python — nothing is server-generated — so expiring on commit
    only bought a redundant re-SELECT per write."""
    return AsyncSession(_engine_for_db(), expire_on_commit=False)


class Session(SQLModel, table=True):
    __tablename__: ClassVar[str] = "sessions"

    id: str = Field(primary_key=True)
    seq: int  # stable ordinal behind the "Session 3" fallback label
    label: str | None = Field(default=None)  # set = user-pinned name
    connection_name: str | None = Field(default=None)  # NULL = disconnected
    database: str | None = Field(default=None)
    workspace: str = Field(default="default")
    url: str = Field(default=DEFAULT_URL)  # path + search
    ui: str = Field(default="{}")  # JSON, namespaced by view
    # JSON {connection: {database, table}}: where the session last was on each
    # connection, so reopening one goes straight back (docs/user_guide/session.md).
    last_visited: str = Field(default="{}")
    claimed_by: str | None = Field(default=None, index=True)  # tab token
    claim_seen_at: int | None = Field(default=None)  # unix ms
    last_active_at: int = Field(index=True)  # unix ms
    # Set on a tab session (docs/user_guide/session.md#tabs): what the agent opened it for.
    tab: str | None = Field(default=None)


@dataclass
class SessionRec:
    id: str
    seq: int
    label: str | None
    connection_name: str | None
    database: str | None
    workspace: str
    url: str
    ui: dict[str, Any]
    held: bool
    last_visited: dict[str, Any]
    last_active_at: int
    tab: str | None = None


def _is_held(row: Session, now: int) -> bool:
    """A claim counts only while its heartbeat is fresh."""
    if not row.claimed_by or row.claim_seen_at is None:
        return False
    return (now - row.claim_seen_at) < SESSION_CLAIM_TTL_MS


def _json_dict(text: str) -> dict[str, Any]:
    """A stored JSON object; a hand-edited blob reads as "nothing remembered"
    rather than breaking the page, the same way the old localStorage store did."""
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _visited_entry(visited: dict[str, Any], name: str) -> dict[str, Any]:
    """One connection's last-visited entry; a malformed one reads as empty."""
    entry = visited.get(name)
    return entry if isinstance(entry, dict) else {}


def _to_rec(row: Session, now: int | None = None) -> SessionRec:
    now = _now_ms() if now is None else now
    ui = _json_dict(row.ui)
    return SessionRec(
        id=row.id,
        seq=row.seq,
        label=row.label,
        connection_name=row.connection_name,
        database=row.database,
        workspace=row.workspace,
        url=row.url,
        ui=ui,
        held=_is_held(row, now),
        last_active_at=row.last_active_at,
        last_visited=_json_dict(row.last_visited),
        tab=row.tab,
    )


def _label(label: str | None, seq: int, tab: str | None = None) -> str:
    """A pinned name, else "Agent › <name>" for a tab, else the stable ordinal.
    Connection and database are shown beside the name rather than folded into
    it, so a session's name does not change under you when you switch
    databases."""
    if label:
        return label
    if tab:
        return f"Agent › {tab}"
    return f"Session {seq}"


def display_label(rec: SessionRec) -> str:
    return _label(rec.label, rec.seq, rec.tab)


def _merge_ui(current: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Merge one level deep, per view namespace, so a view can patch one setting
    without clobbering its siblings or another view's block."""
    merged = dict(current)
    for view, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(view), dict):
            merged[view] = {**merged[view], **value}
        else:
            merged[view] = value
    return merged


def _last_named_query():
    """The session a new tab resumes if no tab holds it: the most recently
    active named one. An unnamed session lives only in the tab that holds it."""
    return select(Session).where(col(Session.label).is_not(None)).order_by(col(Session.last_active_at).desc()).limit(1)


async def _new_row(s: AsyncSession, now: int) -> Session:
    """A fresh row in the caller's transaction, so a create-and-claim is one pass."""
    next_seq = (await s.exec(select(func.coalesce(func.max(Session.seq), 0)))).one() + 1
    # The fallback workspace (the oldest), not one named "default": that one
    # can be renamed. A bare table clause: importing workspaces would be a cycle.
    ws = table("workspaces", column("id"), column("name"))
    first_ws = (await s.exec(select(ws.c.name).order_by(ws.c.id).limit(1))).first()
    row = Session(id=uuid.uuid4().hex, seq=next_seq, last_active_at=now, workspace=first_ws or "default")
    s.add(row)
    return row


async def create_session() -> SessionRec:
    """A fresh, unclaimed session at the default route."""
    await _ensure_schema()
    now = _now_ms()
    async with _open() as s:
        row = await _new_row(s, now)
        await s.commit()
        return _to_rec(row, now)


async def get_session_rec(sid: str) -> SessionRec | None:
    await _ensure_schema()
    async with _open() as s:
        row = await s.get(Session, sid)
        return _to_rec(row) if row else None


async def create_tab(name: str) -> SessionRec:
    """A fresh, unclaimed tab session named for what the agent opened it for
    (docs/user_guide/session.md#tabs)."""
    await _ensure_schema()
    now = _now_ms()
    async with _open() as s:
        row = await _new_row(s, now)
        row.tab = name
        await s.commit()
        return _to_rec(row, now)


async def list_sessions() -> list[dict[str, Any]]:
    """Every session, most recently active first — the dropdown's rows. Reads
    only the columns a row needs, so opening the dropdown does not pull (and
    JSON-parse) every session's saved SQL."""
    await _ensure_schema()
    now = _now_ms()
    async with _open() as s:
        rows = (
            await s.exec(
                select(Session)
                .options(
                    load_only(
                        Session.seq,  # type: ignore[arg-type]
                        Session.label,  # type: ignore[arg-type]
                        Session.connection_name,  # type: ignore[arg-type]
                        Session.database,  # type: ignore[arg-type]
                        Session.claimed_by,  # type: ignore[arg-type]
                        Session.claim_seen_at,  # type: ignore[arg-type]
                        Session.tab,  # type: ignore[arg-type]
                    )
                )
                .order_by(col(Session.last_active_at).desc())
            )
        ).all()
    out = []
    for r in rows:
        held = bool(r.claimed_by and r.claim_seen_at is not None and (now - r.claim_seen_at) < SESSION_CLAIM_TTL_MS)
        out.append(
            {
                "id": r.id,
                "label": _label(r.label, r.seq, r.tab),
                "pinned": r.label is not None,
                "connection": r.connection_name,
                "database": r.database,
                "held": held,
                "deletable": not held,
            }
        )
    return out


async def patch_session(
    sid: str,
    *,
    url: str | None = None,
    ui: dict[str, Any] | None = None,
    label: str | None = None,
    workspace: str | None = None,
    table: str | None = None,
) -> SessionRec | None:
    """Apply the fields given; `ui` merges, the rest replace. `table` is the
    Explorer's selection, kept in last_visited for the session's connection
    (empty = none). The updated record comes back so callers see
    server-derived values (the label an empty `label` unpins). None if the
    session is unknown; ReservedLabelError, with nothing written, for a
    `Session <n>` label other than the session's own unpinned one (a no-op)."""
    await _ensure_schema()
    async with _writes, _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return None
        if url is not None:
            row.url = url
        if workspace is not None:
            row.workspace = workspace
        if label is not None:
            label = label.strip()
            ordinal = _ORDINAL_LABEL.fullmatch(label)
            if ordinal is None:
                # An empty label unpins, falling back to the derived one.
                row.label = label or None
            elif row.label is not None or row.tab or int(ordinal[1]) != row.seq:
                raise ReservedLabelError(f'"{label}" is reserved for unnamed sessions')
        if ui is not None:
            row.ui = json.dumps(_merge_ui(_to_rec(row).ui, ui))
        if table is not None and row.connection_name:
            visited = _json_dict(row.last_visited)
            entry = _visited_entry(visited, row.connection_name) or {"database": row.database}
            visited[row.connection_name] = {**entry, "table": table or None}
            row.last_visited = json.dumps(visited)
        row.last_active_at = _now_ms()
        s.add(row)
        await s.commit()
        return _to_rec(row)


async def delete_session(sid: str) -> tuple[bool, str]:
    """Remove a session. Refused while a live tab holds it. The second element
    is a reason code ("unknown" / "held"), not prose: the route maps it to a
    status, so rewording a message cannot change an HTTP code."""
    await _ensure_schema()
    now = _now_ms()
    async with _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return False, "unknown"
        if _is_held(row, now):
            return False, "held"
        await s.delete(row)
        await s.commit()
        forget_session(sid)
        return True, ""


# --- Claims (one tab holds a session at a time) ---------------------------


def _free(tab: str):
    """Release what `tab` holds."""
    return update(Session).where(col(Session.claimed_by) == tab).values(claimed_by=None, claim_seen_at=None)


async def _sweep(s: AsyncSession, now: int) -> None:
    """Delete unnamed sessions idle and unclaimed for a claim TTL — scratch, kept
    only while a tab shows them (docs/user_guide/session.md) — and forget their in-memory
    connections. A lapsed claim (a crashed or sleeping tab) is left: it may wake."""
    gone = delete(Session).where(
        col(Session.label).is_(None),
        col(Session.claimed_by).is_(None),
        col(Session.last_active_at) < now - SESSION_CLAIM_TTL_MS,
    )
    for sid in (await s.exec(gone.returning(col(Session.id)))).scalars().all():
        forget_session(sid)


async def _claim(s: AsyncSession, row: Session, tab: str, now: int) -> None:
    """Take the session for `tab`, free whatever else that tab held, and sweep
    dead scratch sessions. Single statements rather than scans: this runs on
    every heartbeat, and the rows a scan would hydrate carry the saved SQL."""
    await s.exec(_free(tab).where(col(Session.id) != row.id))
    row.claimed_by = tab
    row.claim_seen_at = now
    row.last_active_at = now
    s.add(row)
    await s.flush()  # the claim is in SQL before the sweep looks for unclaimed rows
    await _sweep(s, now)


# The page load behind each tab's claim, as its attach named it. In memory: a
# restart only brings back the old rule, where any release from the tab frees.
# shortcut: a tab that never releases keeps its entry until a restart, move it to a column on the claim if that grows.
_pages: dict[str, str] = {}


class SessionTaken(Exception):
    """A heartbeat found its session claimed by another live tab."""


async def attach(
    tab: str, session_id: str | None, force_new: bool = False, keep: bool = False, page: str = ""
) -> tuple[SessionRec, bool]:
    """Resolve and claim the session this tab should show: the id it already has,
    else the most recently active named session if no tab holds it, else a fresh
    one. A held one is not passed over for an older one.

    Decided in one server-side pass so concurrent tabs can't race. The first
    case falls through when another live tab holds that id — a duplicated tab
    carries a copy of sessionStorage and must not hijack the original. With
    `keep` (a running tab's heartbeat) it raises SessionTaken instead, so the
    tab is told rather than silently moved to another session. `page` names
    the page load attaching, for `release` to tell an older one by.
    """
    await _ensure_schema()
    now = _now_ms()
    async with _writes, _open() as s:
        if page and not keep:  # a heartbeat may be the old page's, landing late
            _pages[tab] = page
        row = None if force_new else await s.get(Session, session_id) if session_id else None
        if row is not None and (not _is_held(row, now) or row.claimed_by == tab):
            await _claim(s, row, tab, now)
            await s.commit()
            return _to_rec(row, now), False
        if keep and row is not None:
            raise SessionTaken

        free = None if force_new else (await s.exec(_last_named_query())).first()
        if free is not None and not _is_held(free, now):
            await _claim(s, free, tab, now)
            await s.commit()
            return _to_rec(free, now), False

        row = await _new_row(s, now)
        await _claim(s, row, tab, now)
        await s.commit()
        return _to_rec(row, now), True


async def select_session(tab: str, sid: str | None, force: bool = False) -> tuple[SessionRec | None, str]:
    """Switch this tab to a specific session, or to a brand-new one when `sid`
    is None. Refuses a session another live tab holds — two tabs on one session
    would overwrite each other's state — unless `force` takes it over; the
    other tab's next heartbeat then finds it taken."""
    if sid is None:
        rec, _ = await attach(tab, None, force_new=True)
        return rec, ""
    await _ensure_schema()
    now = _now_ms()
    async with _writes, _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return None, "unknown"
        if not force and _is_held(row, now) and row.claimed_by != tab:
            return None, "held"
        await _claim(s, row, tab, now)
        await s.commit()
        return _to_rec(row, now), ""


async def release(tab: str, page: str = "") -> None:
    """Drop whatever this tab holds (the pagehide beacon). Idempotent; the TTL
    covers the tab that never got to send it. Nothing is dropped for a `page`
    the tab has since reloaded: its beacon can land after the new page's attach."""
    await _ensure_schema()
    async with _writes, _open() as s:
        if page and _pages.get(tab, page) != page:
            return
        _pages.pop(tab, None)
        await s.exec(_free(tab))
        await s.commit()


async def touch_for_test(
    sid: str,
    *,
    claim_seen_at: int | None = None,
    last_active_at: int | None = None,
) -> None:
    """Move a session's timestamps from a test. The claim-TTL and most-recent
    branches are otherwise only reachable by waiting, or by hoping two rows
    land in different milliseconds."""
    await _ensure_schema()
    async with _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return
        if claim_seen_at is not None:
            row.claim_seen_at = claim_seen_at
        if last_active_at is not None:
            row.last_active_at = last_active_at
        s.add(row)
        await s.commit()


async def set_connection(sid: str, connection_name: str | None) -> None:
    """Record which connection a session is on, clearing its database — both
    connecting and disconnecting reset the picker. A None name is the durable
    disconnected state; there is no separate 'disconnected' set."""
    await _ensure_schema()
    async with _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return
        row.connection_name = connection_name
        row.database = None
        row.last_active_at = _now_ms()
        s.add(row)
        await s.commit()


async def clear_connection(connection_name: str) -> None:
    """Disconnect every session on a connection that was deleted, and forget
    where any session last was on it: a new connection may reuse the name."""
    await _ensure_schema()
    async with _writes, _open() as s:
        rows = await s.exec(select(Session))
        for row in rows.all():
            visited = _json_dict(row.last_visited)
            if row.connection_name != connection_name and connection_name not in visited:
                continue
            if row.connection_name == connection_name:
                row.connection_name = None
                row.database = None
            visited.pop(connection_name, None)
            row.last_visited = json.dumps(visited)
            s.add(row)
        await s.commit()


async def set_database(sid: str, database: str | None) -> None:
    """The session's database, also kept as its connection's last visited one;
    a change forgets the table, which belonged to the old database."""
    await _ensure_schema()
    # Under the write lock: patch_session rewrites last_visited too, and an
    # unlocked read-modify-write here could drop its table or this database.
    async with _writes, _open() as s:
        row = await s.get(Session, sid)
        if row is None:
            return
        row.database = database
        if row.connection_name and database is not None:
            visited = _json_dict(row.last_visited)
            if _visited_entry(visited, row.connection_name).get("database") != database:
                visited[row.connection_name] = {"database": database}
                row.last_visited = json.dumps(visited)
        row.last_active_at = _now_ms()
        s.add(row)
        await s.commit()


async def _scope_of(sid: str) -> tuple[str | None, str | None]:
    """A session's (database, workspace). Column-scoped: every MCP tool call
    lands here, and the full row carries the ui blob."""
    await _ensure_schema()
    async with _open() as s:
        row = (await s.exec(select(Session.database, Session.workspace).where(Session.id == sid))).first()
    if row is None:
        return None, None
    database, workspace = row
    return database, workspace


async def database_of(sid: str) -> str | None:
    return (await _scope_of(sid))[0]


async def workspace_of(sid: str) -> str | None:
    return (await _scope_of(sid))[1]
