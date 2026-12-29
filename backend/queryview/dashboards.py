"""Dashboard store: a dashboard (HTML layout + named SQL queries) is a folder
of files, `dashboards/{slug(name)}/`, in its workspace's folder: dashboard.html,
queries.yaml and, when it declares params, meta.yaml. The folder carries the
name. See docs/specs/storage.md, "Workspace folder"."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from . import itemfiles, workspaces
from .dashboard_entries import Entry, is_federated, queries_error, upgrade
from .itemfiles import ItemError, dump_yaml, slug, unslug
from .strict import Strict, refusal
from .validation import dashboard_params_error

# meta.yaml is optional, the other two make a folder a dashboard.
DASHBOARD_FILES = itemfiles.ITEM_FILES["dashboards"]
_REQUIRED_FILES = DASHBOARD_FILES[1:]


def dashboard_reldir(name: str) -> str:
    return f"dashboards/{slug(name)}"


def dashboard_to_files(d: dict[str, Any]) -> dict[str, str]:
    """A dashboard (as returned by get_dashboard) as its files. Its name is
    not among them: the folder carries it."""
    return {
        **({"meta.yaml": dump_yaml({"params": d["params"]})} if d.get("params") else {}),
        "dashboard.html": d["html"],
        "queries.yaml": dump_yaml(d["queries"] or {}),
    }


class DashboardMeta(Strict):
    params: Any = None


def fields_error(queries: Any, params: Any) -> str | None:
    """Why these queries and params cannot be a dashboard's, or None."""
    err = queries_error(queries, params) or dashboard_params_error(params)
    if err is None:
        try:
            is_federated(queries, params)
        except ValueError as e:
            err = str(e)
    return err


def dashboard_from_files(files: dict[str, str], name: str | None = None, legacy: bool = False) -> dict[str, Any]:
    """Inverse of dashboard_to_files, named `name`: a folder's name, or None
    for an agent's folder. `legacy` reads the pre-rename keys (`sql`,
    `options_sql`): a repo's history holds them for good. ItemError when the
    files are no dashboard."""
    missing = [f for f in _REQUIRED_FILES if f not in files]
    if missing:
        raise ItemError(f"malformed dashboard file: {missing[0]} is missing")
    try:
        meta = yaml.safe_load(files.get("meta.yaml", ""))
        queries = yaml.safe_load(files["queries.yaml"])
    except yaml.YAMLError as e:
        raise ItemError(f"malformed dashboard file: {e}") from e
    meta = {} if meta is None else meta
    if not isinstance(meta, dict):
        raise ItemError("malformed dashboard file: meta.yaml must be a mapping")
    if why := refusal(DashboardMeta, meta):
        raise ItemError(f"malformed dashboard file: meta.yaml: {why}")
    params = meta.get("params")
    if legacy:
        queries, params = upgrade(queries, params)
    queries, params = queries or {}, params or []
    if err := fields_error(queries, params):
        raise ItemError(f"malformed dashboard file: {err}")
    return {"name": name, "html": files["dashboard.html"], "queries": queries, "params": params}


async def _base(workspace_id: int, write: bool = False) -> Path:
    ws = await workspaces.by_id(workspace_id)
    return workspaces.writable_items_dir(ws) if write else workspaces.items_dir(ws)


def _load(folder: Path, name: str) -> dict[str, Any] | None:
    files = itemfiles.read(folder, DASHBOARD_FILES)
    if files is None:
        return None
    d = dashboard_from_files(files, name, legacy=True)
    return {**d, "rev": itemfiles.rev_of({n: t.encode("utf-8") for n, t in files.items()}, DASHBOARD_FILES)}


async def upsert_dashboards(items: list[dict[str, Any]], *, workspace_id: int) -> None:
    """Write many dashboards, each a dict with `name`, `html`, a `queries`
    dict and an optional `params` list. ValueError for a name that differs
    from another dashboard's only by letter case."""
    parent = await _base(workspace_id, write=True) / "dashboards"
    for d in items:
        folder = slug(d["name"])
        if not itemfiles.is_folder_name(folder):
            raise ValueError("a dashboard needs a name")
        # By listing: on a disk that ignores case `is_dir` would take the twin for this name.
        if (other := itemfiles.twin(parent, folder)) is not None and folder not in itemfiles.folders(parent):
            taken = unslug(other) or other
            raise ValueError(f"dashboard {taken!r} already exists: names must differ by more than letter case")
    for d in items:
        files = dashboard_to_files({"html": d["html"], "queries": d["queries"], "params": d.get("params") or []})
        itemfiles.write(parent / slug(d["name"]), files, DASHBOARD_FILES)


async def upsert_dashboard(
    name: str,
    html: str,
    queries: dict[str, Entry],
    params: list[dict[str, Any]] | None = None,
    *,
    workspace_id: int,
) -> None:
    await upsert_dashboards(
        [{"name": name, "html": html, "queries": queries, "params": params or []}], workspace_id=workspace_id
    )


async def rename_dashboard(old: str, new: str, *, workspace_id: int) -> None:
    """Rename a dashboard; KeyError when `old` is missing, ValueError when `new` is taken."""
    parent = await _base(workspace_id) / "dashboards"
    src, dst = parent / slug(old), parent / slug(new)
    if not itemfiles.is_folder_name(slug(old)) or not itemfiles.is_item(src, DASHBOARD_FILES):
        raise KeyError(old)
    if not itemfiles.is_folder_name(slug(new)):
        raise ValueError("a dashboard needs a name")
    case_only = slug(old).lower() == slug(new).lower()
    if (dst.is_dir() and not case_only) or (not case_only and itemfiles.twin(parent, slug(new)) is not None):
        raise ValueError(f"dashboard {new!r} already exists")
    itemfiles.move(src, dst)


async def delete_dashboard(name: str, *, workspace_id: int) -> None:
    """Delete a dashboard; KeyError when it doesn't exist."""
    try:
        itemfiles.delete(await _base(workspace_id) / "dashboards", slug(name), DASHBOARD_FILES)
    except KeyError:
        raise KeyError(name) from None  # by its name, not its folder's


async def get_dashboard(name: str, workspace_id: int) -> dict[str, Any] | None:
    """A single dashboard, {name, html, queries, params, rev}, or None.
    ItemError when its files are broken."""
    if not itemfiles.is_folder_name(slug(name)):
        return None
    return _load(await _base(workspace_id) / dashboard_reldir(name), name)


async def dashboard_exists(name: str, workspace_id: int) -> bool:
    """Whether the dashboard has a folder, broken or not."""
    return itemfiles.is_folder_name(slug(name)) and (await _base(workspace_id) / dashboard_reldir(name)).is_dir()


def _names(parent: Path) -> list[tuple[str, Path]]:
    """Every dashboard folder's (name, path), ordered by name. A folder name
    QueryView does not write is listed by that name."""
    found = [(unslug(f) or f, parent / f) for f in itemfiles.items(parent, DASHBOARD_FILES)]
    return sorted(found)


async def dashboard_names(workspace_id: int) -> list[str]:
    """One workspace's dashboard names, broken ones included: nothing is parsed."""
    return [name for name, _ in _names(await _base(workspace_id) / "dashboards")]


async def list_dashboards(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's dashboards ordered by name, without the html/queries
    payload; `error` says why a broken one cannot be opened."""
    out = []
    for name, folder in _names(await _base(workspace_id) / "dashboards"):
        try:
            _load(folder, name)
            # Opened by name, so by the folder that name is written as: any other is never found.
            error = None if folder.name == slug(name) else f"rename its folder to {slug(name)!r}"
        except ItemError as e:
            error = str(e)
        out.append({"name": name, "updated_at": itemfiles.updated_at(folder, DASHBOARD_FILES), "error": error})
    return out


async def list_dashboards_full(workspace_id: int) -> list[dict[str, Any]]:
    """One workspace's dashboards ordered by name, each in get_dashboard's
    shape: the whole-workspace YAML export. ItemError for a broken one."""
    found = [_load(folder, name) for name, folder in _names(await _base(workspace_id) / "dashboards")]
    return [d for d in found if d is not None]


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
