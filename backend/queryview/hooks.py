"""Hook store: a hook is a folder, `hooks/{name}/`, in its workspace's folder,
holding hook.py and meta.yaml (every, env). Mirrors dashboards.py. How a hook
runs is in hook_run.py; the layout is in docs/specs/storage.md."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from . import itemfiles, workspaces
from .dashboard_params import _IDENT
from .itemfiles import ItemError, dump_yaml
from .strict import Strict, refusal

MIN_EVERY = 60
MAX_SCRIPT = 20_000
# A hook's folder: an agent's draft, and hooks/{name}/ in the workspace's folder.
HOOK_FILES = itemfiles.ITEM_FILES["hooks"]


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


def hook_reldir(name: str) -> str:
    return f"hooks/{name}"


def hook_to_files(h: dict[str, Any]) -> dict[str, str]:
    return {"hook.py": h["script"], "meta.yaml": dump_yaml({"every": h["every"], "env": h["env"]})}


async def _parent(workspace_id: int, write: bool = False) -> Path:
    ws = await workspaces.by_id(workspace_id)
    return (workspaces.writable_items_dir(ws) if write else workspaces.items_dir(ws)) / "hooks"


def _load(folder: Path, name: str) -> dict[str, Any] | None:
    """The hook in `folder`, None when there is none; ItemError when its
    files break a hook's rules."""
    texts = itemfiles.read(folder, HOOK_FILES)
    if texts is None:
        return None
    if "hook.py" not in texts:
        raise ItemError("hook.py is missing")
    try:
        h = hook_from_files(texts)
    except ValueError as e:
        raise ItemError(str(e)) from e
    h = {"name": name, "script": h["script"], "every": h["every"], "env": [] if h["env"] is None else h["env"]}
    if why := hook_fields_error(name, h["script"], h["every"], h["env"]):
        raise ItemError(why)
    return {**h, "updated_at": itemfiles.updated_at(folder, HOOK_FILES), "rev": itemfiles.rev(folder, HOOK_FILES)}


def _listed(parent: Path) -> list[dict[str, Any]]:
    """Every hook folder under `parent`, by name: _load's shape, or
    {name, updated_at, error} for a broken one."""
    out = []
    for name in itemfiles.items(parent, HOOK_FILES):
        try:
            h = _load(parent / name, name)
        except ItemError as e:
            h = {"name": name, "updated_at": itemfiles.updated_at(parent / name, HOOK_FILES), "error": str(e)}
        if h is not None:
            out.append(h)
    return out


def _check_twin(parent: Path, name: str, label: str) -> None:
    if not itemfiles.is_folder_name(name):
        raise ValueError(f"{label} name {name!r} is not a folder name")
    # By listing: on a disk that ignores case `is_dir` would take the twin for this name.
    if name not in itemfiles.folders(parent) and (other := itemfiles.twin(parent, name)) is not None:
        raise ValueError(f"{label} {other!r} already exists: names must differ by more than letter case")


async def upsert_hook(name: str, script: str, every: int, env: list[str], *, workspace_id: int) -> None:
    """Write a hook's files. ValueError for a name that differs from another
    hook's only by letter case."""
    parent = await _parent(workspace_id, write=True)
    _check_twin(parent, name, "hook")
    itemfiles.write(parent / name, hook_to_files({"script": script, "every": every, "env": env}), HOOK_FILES)


async def get_hook(name: str, workspace_id: int) -> dict[str, Any] | None:
    """{name, script, every, env, updated_at, rev}, or None. ItemError when broken."""
    return _load(await _parent(workspace_id) / name, name) if itemfiles.is_folder_name(name) else None


async def list_hooks(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's hooks ordered by name, without the script; `error`
    says why a broken one cannot run, and it has no `every`."""
    return [
        {"name": h["name"], "every": h.get("every"), "updated_at": h["updated_at"], "error": h.get("error")}
        for h in _listed(await _parent(workspace_id))
    ]


async def all_hooks() -> list[dict[str, Any]]:
    """Every workspace's hooks, each with its `workspace_id` and `workspace`
    name; a broken one is {name, updated_at, error} with those two."""
    out = []
    for ws in await workspaces.all_recs():
        for h in _listed(workspaces.items_dir(ws) / "hooks"):
            out.append({**h, "workspace_id": ws.id, "workspace": ws.name})
    return out


async def rename_hook(old: str, new: str, *, workspace_id: int) -> None:
    """Rename a hook; KeyError when `old` is missing, ValueError when `new` is taken."""
    parent = await _parent(workspace_id)
    if not itemfiles.is_folder_name(old) or not itemfiles.is_item(parent / old, HOOK_FILES):
        raise KeyError(old)
    if not itemfiles.is_folder_name(new):
        raise ValueError(f"hook name {new!r} is not a folder name")
    if old.lower() != new.lower() and ((parent / new).is_dir() or itemfiles.twin(parent, new) is not None):
        raise ValueError(f"hook {new!r} already exists")
    itemfiles.move(parent / old, parent / new)


async def delete_hook(name: str, *, workspace_id: int) -> None:
    """Delete a hook; KeyError when it doesn't exist."""
    folder = await _parent(workspace_id) / name
    if not itemfiles.is_folder_name(name) or not itemfiles.is_item(folder, HOOK_FILES):
        raise KeyError(name)
    shutil.rmtree(folder)
