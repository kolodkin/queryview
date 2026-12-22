"""Hook store: a hook's script, interval and environment names, keyed by name
within a workspace. Mirrors dashboards.py. How a hook runs is in hook_run.py;
the table is described in docs/architecture/storage.md."""

from __future__ import annotations

import json
import re
from typing import Any, ClassVar

import yaml
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from .connect import _engine_for_db, _ensure_schema, _now_ms
from .dashboard_params import _IDENT
from .strict import Strict, refusal
from .workspaces import Workspace

MIN_EVERY = 60
MAX_SCRIPT = 20_000
# A hook's folder: an agent's draft (and, in git, hooks/{name}/).
HOOK_FILES = ("hook.py", "meta.yaml")


class Hook(SQLModel, table=True):
    __tablename__: ClassVar[str] = "hooks"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_hooks_ws_name"),)

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)  # unique per workspace; also the workspace parameter it sets
    workspace_id: int  # owning workspace (workspaces.id)
    script: str  # defines `async def hook()`
    every: int  # seconds between scheduled runs
    env: str = Field(default="[]")  # JSON text: environment variable names
    updated_at: int  # unix ms


def hook_name_error(name: object) -> str | None:
    if not isinstance(name, str) or not re.fullmatch(_IDENT, name):
        return "hook name is letters, digits and _"
    return None


def hook_fields_error(name: object, script: object, every: object, env: object) -> str | None:
    """Why these fields cannot be saved as a hook, or None."""
    return hook_name_error(name) or hook_body_error(script, every, env)


def hook_body_error(script: object, every: object, env: object) -> str | None:
    """Why a hook's script, interval and env names break its rules, or None."""
    if not isinstance(script, str) or not script.strip():
        return "script is required"
    if len(script) > MAX_SCRIPT:
        return f"script is longer than {MAX_SCRIPT:,} characters"
    # bool is an int subclass: True is not an interval.
    if not isinstance(every, int) or isinstance(every, bool) or every < MIN_EVERY:
        return f"every must be a whole number of seconds, at least {MIN_EVERY}"
    if not isinstance(env, list) or not all(isinstance(n, str) for n in env):
        return "env must be a list of variable names"
    return None


class HookMeta(Strict):
    every: Any = None
    env: Any = None


def hook_from_files(texts: dict[str, str]) -> dict[str, Any]:
    """A hook from its folder's files: `hook.py` verbatim, and from an optional
    `meta.yaml` its `every` and `env`, None where it gives none. The folder,
    not meta.yaml, names a hook."""
    try:
        meta = yaml.safe_load(texts.get("meta.yaml", "")) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"malformed meta.yaml: {e}") from None
    if not isinstance(meta, dict):
        raise ValueError("meta.yaml must be a mapping")
    if why := refusal(HookMeta, meta):
        raise ValueError(f"meta.yaml: {why}")
    return {"script": texts["hook.py"], "every": meta.get("every"), "env": meta.get("env")}


def _where(name: str, workspace_id: int):
    return select(Hook).where(Hook.name == name, Hook.workspace_id == workspace_id)


def _env(text: str) -> list[str]:
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return []
    return [n for n in value if isinstance(n, str)] if isinstance(value, list) else []


def _payload(row: Hook) -> dict[str, Any]:
    return {
        "name": row.name,
        "script": row.script,
        "every": row.every,
        "env": _env(row.env),
        "updated_at": row.updated_at,
    }


async def upsert_hook(name: str, script: str, every: int, env: list[str], *, workspace_id: int) -> None:
    """Insert or replace a hook by (workspace, name)."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
        if row is None:
            row = Hook(name=name, workspace_id=workspace_id, script="", every=MIN_EVERY, updated_at=0)
        row.script = script
        row.every = every
        row.env = json.dumps(env)
        row.updated_at = _now_ms()
        s.add(row)
        await s.commit()


async def get_hook(name: str, workspace_id: int) -> dict[str, Any] | None:
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
    return _payload(row) if row is not None else None


async def list_hooks(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's hooks ordered by name, without the script."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (await s.exec(select(Hook).where(Hook.workspace_id == workspace_id).order_by(Hook.name))).all()
    return [{"name": r.name, "every": r.every, "updated_at": r.updated_at} for r in rows]


async def all_hooks() -> list[dict[str, Any]]:
    """Every workspace's hooks, each with its `workspace_id` and `workspace` name."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(
                select(Hook, Workspace.name)
                .join(Workspace, col(Workspace.id) == col(Hook.workspace_id))
                .order_by(col(Hook.workspace_id), col(Hook.name))
            )
        ).all()
    return [{**_payload(h), "workspace_id": h.workspace_id, "workspace": ws} for h, ws in rows]


async def rename_hook(old: str, new: str, *, workspace_id: int) -> None:
    """Rename a hook; KeyError when `old` is missing, ValueError when `new` is taken."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (
            await s.exec(select(Hook).where(col(Hook.name).in_([old, new]), Hook.workspace_id == workspace_id))
        ).all()
        by_name = {r.name: r for r in rows}
        if old not in by_name:
            raise KeyError(old)
        if new in by_name:
            raise ValueError(f"hook {new!r} already exists")
        row = by_name[old]
        row.name = new
        row.updated_at = _now_ms()
        s.add(row)
        await s.commit()


async def delete_hook(name: str, *, workspace_id: int) -> None:
    """Delete a hook; KeyError when it doesn't exist."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(_where(name, workspace_id))).first()
        if row is None:
            raise KeyError(name)
        await s.delete(row)
        await s.commit()
