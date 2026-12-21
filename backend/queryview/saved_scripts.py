"""Saved-script store: a script's SQL, keyed by name within a workspace.
Mirrors hooks.py; the table is described in docs/architecture/storage.md."""

from __future__ import annotations

import re
from typing import Any, ClassVar

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from .connect import _engine_for_db, _ensure_schema, _now_ms
from .dashboard_params import _IDENT
from .workspaces import Workspace

MAX_SQL = 100_000
# Keeps scripts/{name}/ within a filesystem name limit.
MAX_NAME = 100
# A script's git folder, scripts/{name}/.
SCRIPT_FILES = ("script.sql",)


class SavedScript(SQLModel, table=True):
    __tablename__: ClassVar[str] = "scripts"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_scripts_ws_name"),)

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)  # unique per workspace
    workspace_id: int  # owning workspace (workspaces.id)
    sql: str
    updated_at: int  # unix ms


def script_name_error(name: object) -> str | None:
    if not isinstance(name, str) or not re.fullmatch(_IDENT, name):
        return "script name is letters, digits and _"
    if len(name) > MAX_NAME:
        return f"script name is longer than {MAX_NAME} characters"
    return None


def script_fields_error(name: object, sql: object) -> str | None:
    """Why these fields cannot be saved as a script, or None."""
    if err := script_name_error(name):
        return err
    if not isinstance(sql, str) or not sql.strip():
        return "script is required"
    if len(sql) > MAX_SQL:
        return f"script is longer than {MAX_SQL:,} characters"
    return None


def _where(name: str, workspace_id: int):
    return select(SavedScript).where(SavedScript.name == name, SavedScript.workspace_id == workspace_id)


def _payload(row: SavedScript) -> dict[str, Any]:
    return {"name": row.name, "script": row.sql, "updated_at": row.updated_at}


async def upsert_script(name: str, sql: str, *, workspace_id: int) -> None:
    """Insert or replace a script by (workspace, name)."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
        if row is None:
            row = SavedScript(name=name, workspace_id=workspace_id, sql="", updated_at=0)
        row.sql = sql
        row.updated_at = _now_ms()
        s.add(row)
        await s.commit()


async def get_script(name: str, workspace_id: int) -> dict[str, Any] | None:
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
    return _payload(row) if row is not None else None


async def list_scripts(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's scripts ordered by name, without the SQL."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(
                select(SavedScript.name, SavedScript.updated_at)
                .where(SavedScript.workspace_id == workspace_id)
                .order_by(SavedScript.name)
            )
        ).all()
    return [{"name": name, "updated_at": updated_at} for name, updated_at in rows]


async def all_scripts() -> list[dict[str, Any]]:
    """Every workspace's scripts, each with its `workspace_id` and `workspace` name."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(
                select(SavedScript, Workspace.name)
                .join(Workspace, col(Workspace.id) == col(SavedScript.workspace_id))
                .order_by(col(SavedScript.workspace_id), col(SavedScript.name))
            )
        ).all()
    return [{**_payload(r), "workspace_id": r.workspace_id, "workspace": ws} for r, ws in rows]


async def rename_script(old: str, new: str, *, workspace_id: int) -> None:
    """Rename a script; KeyError when `old` is missing, ValueError when `new` is taken."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(
                select(SavedScript).where(
                    col(SavedScript.name).in_([old, new]), SavedScript.workspace_id == workspace_id
                )
            )
        ).all()
        by_name = {r.name: r for r in rows}
        if old not in by_name:
            raise KeyError(old)
        if new in by_name:
            raise ValueError(f"script {new!r} already exists")
        row = by_name[old]
        row.name = new
        row.updated_at = _now_ms()
        s.add(row)
        await s.commit()


async def delete_script(name: str, *, workspace_id: int) -> None:
    """Delete a script; KeyError when it doesn't exist."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
        if row is None:
            raise KeyError(name)
        await s.delete(row)
        await s.commit()
