"""Saved-script store: a script is a folder, `scripts/{name}/`, in its
workspace's folder, holding script.sql. Mirrors hooks.py; the layout is in
docs/specs/storage.md."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from . import itemfiles, workspaces
from .dashboard_params import _IDENT
from .hooks import _check_twin
from .itemfiles import ItemError

MAX_SQL = 100_000
# Keeps scripts/{name}/ within a filesystem name limit.
MAX_NAME = 100
# A script's folder, scripts/{name}/.
SCRIPT_FILES = itemfiles.ITEM_FILES["scripts"]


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


def script_reldir(name: str) -> str:
    return f"scripts/{name}"


async def _parent(workspace_id: int, write: bool = False) -> Path:
    ws = await workspaces.by_id(workspace_id)
    return (workspaces.writable_items_dir(ws) if write else workspaces.items_dir(ws)) / "scripts"


def _load(folder: Path, name: str) -> dict[str, Any] | None:
    """The script in `folder`, None when there is none; ItemError when its
    file breaks a script's rules."""
    texts = itemfiles.read(folder, SCRIPT_FILES)
    if texts is None:
        return None
    if "script.sql" not in texts:
        raise ItemError("script.sql is missing")
    if why := script_fields_error(name, texts["script.sql"]):
        raise ItemError(why)
    return {
        "name": name,
        "script": texts["script.sql"],
        "updated_at": itemfiles.updated_at(folder, SCRIPT_FILES),
        "rev": itemfiles.rev(folder, SCRIPT_FILES),
    }


def _listed(parent: Path) -> list[dict[str, Any]]:
    out = []
    for name in itemfiles.items(parent, SCRIPT_FILES):
        try:
            sc = _load(parent / name, name)
        except ItemError as e:
            sc = {"name": name, "updated_at": itemfiles.updated_at(parent / name, SCRIPT_FILES), "error": str(e)}
        if sc is not None:
            out.append(sc)
    return out


async def upsert_script(name: str, sql: str, *, workspace_id: int) -> None:
    """Write a script's file. ValueError for a name that differs from another
    script's only by letter case."""
    parent = await _parent(workspace_id, write=True)
    _check_twin(parent, name, "script")
    itemfiles.write(parent / name, {"script.sql": sql}, SCRIPT_FILES)


async def get_script(name: str, workspace_id: int) -> dict[str, Any] | None:
    """{name, script, updated_at, rev}, or None. ItemError when broken."""
    return _load(await _parent(workspace_id) / name, name) if itemfiles.is_folder_name(name) else None


async def list_scripts(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's scripts ordered by name, without the SQL; `error` says
    why a broken one cannot be opened."""
    return [
        {"name": sc["name"], "updated_at": sc["updated_at"], "error": sc.get("error")}
        for sc in _listed(await _parent(workspace_id))
    ]


async def all_scripts() -> list[dict[str, Any]]:
    """Every workspace's scripts, each with its `workspace_id` and `workspace`
    name; a broken one is {name, updated_at, error} with those two."""
    out = []
    for ws in await workspaces.all_recs():
        for sc in _listed(workspaces.items_dir(ws) / "scripts"):
            out.append({**sc, "workspace_id": ws.id, "workspace": ws.name})
    return out


async def rename_script(old: str, new: str, *, workspace_id: int) -> None:
    """Rename a script; KeyError when `old` is missing, ValueError when `new` is taken."""
    parent = await _parent(workspace_id)
    if not itemfiles.is_folder_name(old) or not itemfiles.is_item(parent / old, SCRIPT_FILES):
        raise KeyError(old)
    if not itemfiles.is_folder_name(new):
        raise ValueError(f"script name {new!r} is not a folder name")
    if old.lower() != new.lower() and ((parent / new).is_dir() or itemfiles.twin(parent, new) is not None):
        raise ValueError(f"script {new!r} already exists")
    itemfiles.move(parent / old, parent / new)


async def delete_script(name: str, *, workspace_id: int) -> None:
    """Delete a script; KeyError when it doesn't exist."""
    folder = await _parent(workspace_id) / name
    if not itemfiles.is_folder_name(name) or not itemfiles.is_item(folder, SCRIPT_FILES):
        raise KeyError(name)
    shutil.rmtree(folder)
