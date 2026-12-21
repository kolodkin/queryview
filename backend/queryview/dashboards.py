"""Dashboard store: dashboards (HTML layout + named SQL queries) keyed by name
within a workspace. Reuses connect.py's SQLite engine, mirroring queries.py.
Also hosts the shared upsert-and-push helper that both the REST endpoint and
the MCP tool call."""

from __future__ import annotations

import json
from typing import Any, ClassVar

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from .connect import _engine_for_db, _ensure_schema, _now_ms
from .dashboard_entries import Entry, upgrade


class Dashboard(SQLModel, table=True):
    __tablename__: ClassVar[str] = "dashboards"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_dashboards_ws_name"),)

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)  # unique per workspace, not globally
    workspace_id: int  # owning workspace (workspaces.id)
    html: str  # agent-authored HTML document
    queries: str  # JSON text: {query_name: SQL}
    params: str = Field(default="[]")  # JSON text: selector specs (docs/user_guide/dashboard_authoring.md)
    updated_at: int  # unix ms
    commit_sha: str | None = None  # git commit whose content this row holds; None when unsynced or edited since


async def upsert_dashboards(items: list[dict[str, Any]], *, workspace_id: int) -> None:
    """Upsert many dashboards — each a dict with `name`, `html`, a `queries`
    dict, an optional `params` list and an optional `commit_sha` — in one
    transaction, keyed by (workspace, name). `queries` and `params` are
    serialized to JSON text. A write without `commit_sha` clears it."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        for d in items:
            row = (
                await s.exec(
                    select(Dashboard).where(Dashboard.name == d["name"], Dashboard.workspace_id == workspace_id)
                )
            ).first()
            if row is None:
                row = Dashboard(name=d["name"], workspace_id=workspace_id, html="", queries="", updated_at=0)
            row.html = d["html"]
            row.queries = json.dumps(d["queries"])
            row.params = json.dumps(d.get("params") or [])
            row.commit_sha = d.get("commit_sha")
            row.updated_at = _now_ms()
            s.add(row)
        await s.commit()


async def upsert_dashboard(
    name: str,
    html: str,
    queries: dict[str, Entry],
    params: list[dict[str, Any]] | None = None,
    *,
    workspace_id: int,
    commit_sha: str | None = None,
) -> None:
    """Upsert a dashboard by (workspace, name); `queries`/`params` are serialized to JSON text."""
    await upsert_dashboards(
        [{"name": name, "html": html, "queries": queries, "params": params or [], "commit_sha": commit_sha}],
        workspace_id=workspace_id,
    )


async def set_commit_sha(name: str, commit_sha: str | None, *, workspace_id: int) -> None:
    """Record the git commit a dashboard's unchanged content matches (no-op when missing)."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (
            await s.exec(select(Dashboard).where(Dashboard.name == name, Dashboard.workspace_id == workspace_id))
        ).first()
        if row is not None:
            row.commit_sha = commit_sha
            s.add(row)
            await s.commit()


async def rename_dashboard(old: str, new: str, *, workspace_id: int, commit_sha: str | None = None) -> None:
    """Rename a dashboard; KeyError when `old` is missing, ValueError when `new` is taken."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(
                select(Dashboard).where(col(Dashboard.name).in_([old, new]), Dashboard.workspace_id == workspace_id)
            )
        ).all()
        by_name = {r.name: r for r in rows}
        if old not in by_name:
            raise KeyError(old)
        if new in by_name:
            raise ValueError(f"dashboard {new!r} already exists")
        row = by_name[old]
        row.name = new
        row.commit_sha = commit_sha
        row.updated_at = _now_ms()
        s.add(row)
        await s.commit()


async def delete_dashboard(name: str, *, workspace_id: int) -> None:
    """Delete a dashboard; KeyError when it doesn't exist."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (
            await s.exec(select(Dashboard).where(Dashboard.name == name, Dashboard.workspace_id == workspace_id))
        ).first()
        if row is None:
            raise KeyError(name)
        await s.delete(row)
        await s.commit()


def _payload(row: Dashboard) -> dict[str, Any]:
    """A row's full payload with `queries`/`params` parsed back (leniently —
    unparsable stored text degrades to empty)."""
    queries, params = upgrade(_loads(row.queries, {}), _loads(row.params, []))
    return {"name": row.name, "html": row.html, "queries": queries, "params": params, "commit_sha": row.commit_sha}


async def legacy_names(workspace_id: int) -> list[str]:
    """The dashboards whose stored JSON still holds a key from before the `query` rename."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (await s.exec(select(Dashboard).where(Dashboard.workspace_id == workspace_id))).all()
    old = [(_loads(r.queries, {}), _loads(r.params, [])) for r in rows]
    return [r.name for r, o in zip(rows, old, strict=True) if upgrade(*o) != o]


def _loads(text: str, empty: Any) -> Any:
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return empty
    return value if isinstance(value, type(empty)) else empty


async def get_dashboard(name: str, workspace_id: int) -> dict[str, Any] | None:
    """A single dashboard with its `queries` parsed back to a dict, or None."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (
            await s.exec(select(Dashboard).where(Dashboard.name == name, Dashboard.workspace_id == workspace_id))
        ).first()
    return _payload(row) if row is not None else None


async def list_dashboards(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's dashboards ordered by name, without the html/queries payload."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(select(Dashboard).where(Dashboard.workspace_id == workspace_id).order_by(Dashboard.name))
        ).all()
    return [{"name": r.name, "updated_at": r.updated_at, "commit_sha": r.commit_sha} for r in rows]


async def list_dashboards_full(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's dashboards ordered by name, with the full payload in
    get_dashboard's shape (`queries` parsed to a dict). Used by the
    whole-workspace YAML export."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(select(Dashboard).where(Dashboard.workspace_id == workspace_id).order_by(Dashboard.name))
        ).all()
    return [_payload(r) for r in rows]


def _dashboard_event(
    name: str, html: str, queries: dict[str, Entry], params: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The SSE payload the browser renders for a pushed dashboard."""
    return {
        "type": "dashboard",
        "name": name,
        "html": html,
        "queries": queries,
        "params": params or [],
    }
