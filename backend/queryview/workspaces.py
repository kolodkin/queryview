"""Workspace domain: a named folder of dashboards, hooks and scripts, with an
optional git remote. The remote URL may embed a token, so it is encrypted at rest with
connect.py's AES-GCM helpers and never returned by list_workspaces. Docs:
docs/user_guide/workspace.md."""

from __future__ import annotations

import asyncio
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import unquote, urlsplit, urlunsplit

from sqlalchemy import column, delete, literal, table, update
from sqlalchemy import select as sa_select
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Field, SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from . import itemfiles
from .connect import _data_dir, _decrypt_str, _encrypt_str, _engine_for_db, _ensure_schema

# The name the first workspace is seeded with. It can be renamed, so nothing
# looks a workspace up by this name: "no workspace given" means fallback().
DEFAULT_WORKSPACE = "default"


class WorkspaceError(Exception):
    """Workspace failure carrying an HTTP-ish status for the API layer:
    400 invalid input, 404 unknown workspace, 409 conflict (duplicate name,
    delete of a non-empty workspace)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Workspace(SQLModel, table=True):
    __tablename__: ClassVar[str] = "workspaces"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    remote: str | None = Field(default=None)  # base64(AES-GCM(url)) — never plaintext
    branch: str = Field(default="main")
    local_path: str | None = Field(default=None)  # a folder of the user's; None: QueryView's own
    subfolder: str | None = Field(default=None)  # where in the folder the three item folders live


class WorkspaceValue(SQLModel, table=True):
    """A workspace parameter's value (docs/specs/storage.md, "Workspace values")."""

    __tablename__: ClassVar[str] = "workspace_values"

    workspace_id: int = Field(primary_key=True)  # workspaces.id
    name: str = Field(primary_key=True)  # without the `workspace.` prefix
    value: str


@dataclass
class WorkspaceRec:
    """A resolved workspace with its remote decrypted, ready for gitsync."""

    id: int
    name: str
    remote: str | None
    branch: str
    local_path: str | None = None
    subfolder: str | None = None


def _remote_of(row: Workspace) -> str | None:
    """The row's remote decrypted; None when unset, or saved under another key:
    the workspace then works as one without a remote until it is entered again."""
    if not row.remote:
        return None
    try:
        return _decrypt_str(row.remote)
    except Exception:
        return None


def _to_rec(row: Workspace) -> WorkspaceRec:
    return WorkspaceRec(
        id=row.id,  # type: ignore[arg-type]  # persisted rows always have an id
        name=row.name,
        remote=_remote_of(row),
        branch=row.branch,
        local_path=row.local_path,
        subfolder=row.subfolder,
    )


# --- The folder (docs/specs/workspace.md) -----------------------------------
# A workspace's dashboards, hooks and scripts are files under items_dir(ws).

ITEM_FOLDERS = tuple(itemfiles.ITEM_FILES)


def folder_base() -> Path:
    """Where QueryView's own workspace folders live, inside the data dir."""
    return _data_dir() / "gitsync"


def root(ws: WorkspaceRec) -> Path:
    """The workspace's folder: its local path, or QueryView's own, keyed by id
    so a rename never orphans it."""
    return Path(ws.local_path) if ws.local_path else folder_base() / str(ws.id)


def items_dir(ws: WorkspaceRec) -> Path:
    return root(ws) / ws.subfolder if ws.subfolder else root(ws)


def gone_error(ws: WorkspaceRec) -> str | None:
    """Why nothing can be written to the workspace's folder, or None: a local
    path that was moved or deleted is never created again."""
    if ws.local_path and not Path(ws.local_path).is_dir():
        return f"local path {ws.local_path!r} is gone: set the workspace's local path again"
    return None


def writable_items_dir(ws: WorkspaceRec) -> Path:
    """items_dir for a write; ValueError when the folder is gone."""
    if why := gone_error(ws):
        raise ValueError(why)
    return items_dir(ws)


def subfolder_error(value: object) -> str | None:
    """Why `value` cannot be a subfolder, or None. None itself is no subfolder."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return "subfolder must be a relative path"
    parts = value.replace("\\", "/").strip("/").split("/")  # by hand: a path class drops `.`
    if value.startswith(("/", "\\")) or ":" in value or any(p in ("", ".", "..", ".git") for p in parts):
        return "subfolder must be a relative path with no '..' and no '.git'"
    return None


def _git_top(path: Path) -> tuple[str | None, str | None]:
    """(the top of the git work tree `path` is in, None), (None, None) for a
    folder git knows nothing about, or (None, git's refusal)."""
    done = subprocess.run(  # noqa: S603 - fixed argv
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "LC_ALL": "C"},  # the message below is matched in English
    )
    if done.returncode == 0:
        return done.stdout.strip(), None
    if "not a git repository" in done.stderr:
        return None, None
    return None, done.stderr.strip() or "git refused the folder"


async def _check_folder(s: AsyncSession, row: Workspace) -> None:
    """Refuse `row`'s remote, local path and subfolder when they break the
    folder rules."""
    if row.remote and row.local_path:
        raise WorkspaceError("a workspace has a git remote or a local path, not both", status=400)
    if why := subfolder_error(row.subfolder):
        raise WorkspaceError(why, status=400)
    if row.local_path:
        path = Path(row.local_path)
        if not path.is_absolute() or not path.is_dir():
            raise WorkspaceError(f"local path {row.local_path!r} is not an existing folder", status=400)
        top, refusal = await asyncio.to_thread(_git_top, path)
        if refusal:
            raise WorkspaceError(refusal, status=400)
        if top is not None and Path(top).resolve() != path.resolve():
            raise WorkspaceError(
                f"local path {row.local_path!r} is inside the git repo {top!r}: use that and a subfolder", status=400
            )
        others = (await s.exec(select(Workspace).where(Workspace.local_path == row.local_path))).all()
        if any(o.id != row.id for o in others):
            raise WorkspaceError(f"local path {row.local_path!r} is used by another workspace", status=409)
    if row.subfolder and (row.local_path or row.id is not None):
        sub = (Path(row.local_path) if row.local_path else folder_base() / str(row.id)) / row.subfolder
        strays = sorted(p.name for p in sub.iterdir() if p.name not in ITEM_FOLDERS) if sub.is_dir() else []
        if strays:
            raise WorkspaceError(f"subfolder {row.subfolder!r} holds other files: {', '.join(strays[:3])}", status=400)


def _clean_path(value: object) -> str | None:
    """A local path as it is stored: one spelling per folder, so two workspaces
    cannot share one by a trailing `/`. None for none."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise WorkspaceError("local path must be a folder's path", status=400)
    # shortcut: a symlink to the folder still passes as another, compare resolved paths if that bites.
    return os.path.normpath(value.strip()) if value.strip() else None


async def all_recs() -> list[WorkspaceRec]:
    """Every workspace, oldest first."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (await s.exec(select(Workspace).order_by(col(Workspace.id)))).all()
    return [_to_rec(r) for r in rows]


def item_count(ws: WorkspaceRec) -> int:
    """How many dashboards, hooks and scripts the workspace's folder holds."""
    return sum(len(itemfiles.items(items_dir(ws) / kind, names)) for kind, names in itemfiles.ITEM_FILES.items())


async def by_id(workspace_id: int) -> WorkspaceRec:
    """The workspace with this id; KeyError when it is gone."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(select(Workspace).where(Workspace.id == workspace_id))).first()
    if row is None:
        raise KeyError(workspace_id)
    return _to_rec(row)


def _valid_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise WorkspaceError("workspace name is required", status=400)
    if "/" in name:
        # Names travel in /api/workspaces/{name} URL paths.
        raise WorkspaceError("workspace name must not contain '/'", status=400)
    return name


# Sessions name their workspace. This module can't import sessions (sessions ->
# connect -> here), so it reaches the table through a bare table clause.
_sessions_table = table("sessions", column("id"), column("workspace"))


def _move_sessions(old: str, new: str):
    """Point every session on workspace `old` at `new`."""
    return update(_sessions_table).where(_sessions_table.c.workspace == old).values(workspace=new)


async def fallback() -> WorkspaceRec:
    """The workspace used when none is named: the oldest one (the seeded
    workspace), whatever it is called now."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(select(Workspace).order_by(col(Workspace.id)).limit(1))).first()
    if row is None:
        raise WorkspaceError("no workspaces", status=404)
    return _to_rec(row)


async def resolve(name: str) -> WorkspaceRec:
    """The named workspace, or 404. Every workspace-scoped operation starts here."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(select(Workspace).where(Workspace.name == name))).first()
    if row is None:
        raise WorkspaceError(f"unknown workspace {name!r}", status=404)
    return _to_rec(row)


def _listed_remote(row: Workspace) -> dict[str, Any]:
    """The remote as the UI may show it: the URL without its credential."""
    remote = _remote_of(row)
    return {"configured": remote is not None, "remote": split_credential(remote)[0] if remote else None}


async def list_workspaces() -> list[dict[str, Any]]:
    """All workspaces ordered by name, each with its remote minus any embedded
    credential — the credential itself never leaves the server."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        rows = (await s.exec(select(Workspace).order_by(Workspace.name))).all()
    return [
        {
            "name": r.name,
            "branch": r.branch,
            "local_path": r.local_path,
            "subfolder": r.subfolder,
            **_listed_remote(r),
        }
        for r in rows
    ]


async def create_workspace(
    name: str,
    remote: str | None = None,
    branch: str = "main",
    local_path: str | None = None,
    subfolder: str | None = None,
) -> None:
    name = _valid_name(name)
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        dup = (await s.exec(select(Workspace).where(Workspace.name == name))).first()
        if dup is not None:
            raise WorkspaceError(f"workspace {name!r} already exists", status=409)
        row = Workspace(
            name=name,
            remote=_encrypt_str(remote) if remote else None,
            branch=branch.strip() or "main",
            local_path=_clean_path(local_path),
            subfolder=subfolder or None,
        )
        await _check_folder(s, row)
        s.add(row)
        await s.commit()


# Sentinel distinguishing "leave the remote as-is" (omitted) from "clear it"
# (an explicit None).
_UNSET: Any = object()


async def update_workspace(
    name: str,
    new_name: str | None = None,
    remote: Any = _UNSET,
    branch: str | None = None,
    local_path: Any = _UNSET,
    subfolder: Any = _UNSET,
) -> None:
    """Rename and/or reconfigure a workspace. Renaming is a one-row update:
    QueryView's own folder is keyed by workspace id, so nothing else moves."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(select(Workspace).where(Workspace.name == name))).first()
        if row is None:
            raise WorkspaceError(f"unknown workspace {name!r}", status=404)
        if new_name is not None and new_name.strip() != name:
            new_name = _valid_name(new_name)
            dup = (await s.exec(select(Workspace).where(Workspace.name == new_name))).first()
            if dup is not None:
                raise WorkspaceError(f"workspace {new_name!r} already exists", status=409)
            await s.exec(_move_sessions(row.name, new_name))
            row.name = new_name
        if remote is not _UNSET:
            row.remote = _encrypt_str(remote) if remote else None
        if branch is not None and branch.strip():
            row.branch = branch.strip()
        before = _to_rec(row)
        if local_path is not _UNSET:
            row.local_path = _clean_path(local_path)
        if subfolder is not _UNSET:
            row.subfolder = subfolder or None
        if (row.local_path, row.subfolder) != (before.local_path, before.subfolder) and (n := item_count(before)):
            # The items stay where they are: moving the folder would hide them.
            raise WorkspaceError(
                f"workspace {name!r} holds {n} item(s) in its folder: move or delete them first", status=409
            )
        if any(v is not _UNSET for v in (remote, local_path, subfolder)):
            await _check_folder(s, row)
        s.add(row)
        await s.commit()


async def delete_workspace(name: str) -> str:
    """Delete an empty workspace; 409 while its folder still holds items, or if
    it is the last one. Sessions on it move to the fallback workspace, whose
    name is returned. This only removes the row: the caller removes
    QueryView's own folder."""
    await _ensure_schema()
    async with AsyncSession(_engine_for_db()) as s:
        row = (await s.exec(select(Workspace).where(Workspace.name == name))).first()
        if row is None:
            raise WorkspaceError(f"unknown workspace {name!r}", status=404)
        count = item_count(_to_rec(row))
        if count:
            raise WorkspaceError(
                f"workspace {name!r} still contains {count} entities; delete them first",
                status=409,
            )
        others = (
            await s.exec(select(Workspace).where(Workspace.id != row.id).order_by(col(Workspace.id)).limit(1))
        ).first()
        if others is None:
            raise WorkspaceError("can't delete the last workspace", status=409)
        moved_to = others.name  # read before the commit expires it
        await s.exec(delete(Workspace).where(col(Workspace.id) == row.id))
        await s.exec(delete(WorkspaceValue).where(col(WorkspaceValue.workspace_id) == row.id))
        await s.exec(_move_sessions(name, moved_to))
        await s.commit()
        return moved_to


async def session_values(sid: str) -> tuple[str | None, dict[str, str]]:
    """Session `sid`'s workspace and that workspace's parameter values by name,
    in one read: (None, {}) for an unknown session."""
    await _ensure_schema()
    ses = _sessions_table
    stmt = (
        select(ses.c.workspace, col(WorkspaceValue.name), col(WorkspaceValue.value))
        .select_from(ses)
        .outerjoin(Workspace, col(Workspace.name) == ses.c.workspace)
        .outerjoin(WorkspaceValue, col(WorkspaceValue.workspace_id) == col(Workspace.id))
        .where(ses.c.id == sid)
    )
    async with AsyncSession(_engine_for_db()) as s:
        rows = (await s.exec(stmt)).all()
    if not rows:
        return None, {}
    return rows[0][0], {name: value for _, name, value in rows if name is not None}


async def store_value(workspace: str, name: str, value: str) -> None:
    """Set one parameter value of the workspace, replacing what was there; a
    workspace deleted meanwhile gets none. One statement, so concurrent stores
    neither collide nor outlive the workspace."""
    await _ensure_schema()
    row = sa_select(col(Workspace.id), literal(name), literal(value)).where(col(Workspace.name) == workspace)
    stmt = insert(WorkspaceValue).from_select(["workspace_id", "name", "value"], row)
    stmt = stmt.on_conflict_do_update(index_elements=["workspace_id", "name"], set_={"value": stmt.excluded.value})
    async with AsyncSession(_engine_for_db()) as s:
        await s.exec(stmt)
        await s.commit()


def split_credential(url: str) -> tuple[str, tuple[str, str] | None]:
    """Split an http(s) URL's credential from the URL, so the URL can be handed
    to git (and persisted in the clone's config) without it.

    Only http(s) userinfo is a secret: `git@host:path` and `ssh://git@host` name
    an SSH login, so those are returned untouched."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not (parts.username or parts.password):
        return url, None
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    sanitized = urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    return sanitized, (unquote(parts.username or ""), unquote(parts.password or ""))
