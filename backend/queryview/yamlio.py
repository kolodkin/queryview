"""YAML export/import of dashboards, hooks and scripts — one at a time or a whole
workspace as a single bundle. Every exported document is self-describing via
a top-level `kind` (dashboard | hook | script | workspace), so
import dispatches on file content, never on the filename. Import validates the
whole document before writing anything, then upserts (same overwrite semantics
as gitsync restore). This module also owns the entity <-> plain-mapping codec
and the YAML dumper that gitsync's per-entity repo files build on.
Docs: docs/user_guide/export_import.md."""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

import yaml

from .dashboard_entries import is_federated, queries_error
from .dashboards import get_dashboard, list_dashboards, list_dashboards_full, upsert_dashboards
from .hooks import all_hooks, get_hook, hook_fields_error, upsert_hook
from .saved_scripts import all_scripts, get_script, script_fields_error, upsert_script
from .strict import Strict, Text, refusal
from .validation import dashboard_params_error
from .workspaces import WorkspaceRec


class YamlIOError(Exception):
    """Export/import failure carrying an HTTP-ish status for the API layer:
    400 malformed document or a name too long, 404 entity not found, 409 a
    name taken."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --- Dumper (also used by gitsync's per-entity files) -----------------------


def _repr_str(dumper: yaml.SafeDumper, data: str):
    # Multiline strings (SQL, HTML) as literal blocks for readable
    # files and diffs.
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(str, _repr_str)


def dump_yaml(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True)


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._ -")


def slug(name: str) -> str:
    """Filesystem-safe name: percent-encode (UTF-8) anything outside
    [A-Za-z0-9._ -] plus a leading dot. Used for export download filenames,
    whose readers trust the file content and never the name, and for gitsync
    repo folders, where the folder is the dashboard's name (`unslug`)."""
    out: list[str] = []
    for i, ch in enumerate(name):
        if ch in _SAFE and not (ch == "." and i == 0):
            out.append(ch)
        else:
            out.append("".join(f"%{b:02X}" for b in ch.encode("utf-8")))
    return "".join(out)


def unslug(folder: str) -> str | None:
    """The name `slug` writes as `folder`, or None for any other spelling, so
    two folders never decode to one name, and for a blank name."""
    name = unquote(folder)
    return name if name.strip() and slug(name) == folder else None


_MAX_FOLDER_BYTES = 255  # one path component, on every common filesystem


def name_error(name: str, others: list[str]) -> tuple[int, str] | None:
    """Why a dashboard named `name` can't join `others`, as (HTTP status,
    message); None when it can, or is already one of them. A name must fit a
    repo folder and stay apart from the others on a case-insensitive disk."""
    folder = slug(name)
    if name in others:
        return None
    if len(folder) > _MAX_FOLDER_BYTES:
        return 400, f"dashboard name is too long: {len(folder)} bytes encoded, at most {_MAX_FOLDER_BYTES}"
    twin = next((o for o in others if slug(o).lower() == folder.lower()), None)
    if twin is not None:
        return 409, f"dashboard {twin!r} already exists: names must differ by more than letter case"
    return None


# --- Entity <-> mapping codec (shared with gitsync) -------------------------


class DashboardDoc(Strict):
    kind: Any = None
    name: Text
    html: Text
    queries: Any = None
    params: Any = None


class HookDoc(Strict):
    kind: Any = None
    name: Any = None
    script: Any = None
    every: Any = None
    env: Any = None


class ScriptDoc(Strict):
    renamed = {"sql": "script"}

    kind: Any = None
    name: Any = None
    script: Any = None


class WorkspaceDoc(Strict):
    kind: Any = None
    dashboards: Any = None
    hooks: Any = None
    scripts: Any = None
    queries: Any = None  # refused by its own message when it holds any


def _check(model: type[Strict], data: Any, where: str) -> None:
    """Raise unless `data` is a mapping holding only the model's keys."""
    if not isinstance(data, dict):
        raise YamlIOError(f"malformed {where}: expected a mapping")
    if why := refusal(model, data):
        raise YamlIOError(f"malformed {where}: {why}")


def dashboard_to_data(d: dict[str, Any]) -> dict[str, Any]:
    """One dashboard (get_dashboard shape) as its exported mapping. Keys are
    listed explicitly to pin the document format independently of what the
    store accessors happen to return."""
    return {
        "name": d["name"],
        "html": d["html"],
        "queries": d["queries"] or {},
        # Only when declared, so a params-free dashboard exports as before.
        **({"params": d["params"]} if d.get("params") else {}),
    }


def dashboard_fields(
    name: str | None, html: str, queries: Any, params: Any, where: str = "dashboard file"
) -> dict[str, Any]:
    """The upsert_dashboard shape, once the queries and params pass. gitsync
    calls it with a folder's files: the folder names the dashboard, an agent's
    draft has no name (None), and the HTML file may be empty."""
    queries, params = queries or {}, params or []
    err = queries_error(queries, params) or dashboard_params_error(params)
    if err is None:
        try:
            is_federated(queries, params)
        except ValueError as e:
            err = str(e)
    if err is not None:
        raise YamlIOError(f"malformed {where}: {err}")
    return {"name": name, "html": html, "queries": queries, "params": params}


def dashboard_from_data(data: Any, where: str = "dashboard file") -> dict[str, Any]:
    """Validate a dashboard mapping back to the upsert_dashboard shape."""
    _check(DashboardDoc, data, where)
    return dashboard_fields(data["name"], data["html"], data.get("queries"), data.get("params"), where)


def hook_to_data(h: dict[str, Any]) -> dict[str, Any]:
    return {"name": h["name"], "script": h["script"], "every": h["every"], "env": h["env"]}


def hook_from_data(data: Any, where: str) -> dict[str, Any]:
    """Validate a hook mapping (`env` defaults to none) to upsert_hook's fields."""
    _check(HookDoc, data, where)
    h = {
        "name": data.get("name"),
        "script": data.get("script"),
        "every": data.get("every"),
        "env": data.get("env") or [],
    }
    if err := hook_fields_error(h["name"], h["script"], h["every"], h["env"]):
        raise YamlIOError(f"malformed {where}: {err}")
    return h


def script_to_data(sc: dict[str, Any]) -> dict[str, Any]:
    return {"name": sc["name"], "script": sc["script"]}


def script_from_data(data: Any, where: str) -> dict[str, Any]:
    """Validate a script mapping to upsert_script's fields."""
    _check(ScriptDoc, data, where)
    sc = {"name": data.get("name"), "script": data.get("script")}
    if err := script_fields_error(sc["name"], sc["script"]):
        raise YamlIOError(f"malformed {where}: {err}")
    return sc


# --- Import documents -------------------------------------------------------


# Saved queries were removed; refuse their documents rather than drop them silently.
_NO_QUERIES = "saved queries are no longer supported"


def parse_document(text: str) -> tuple[str, Any]:
    """Parse + validate an import document. Returns (kind, payload): for
    kind 'dashboard', 'hook' or 'script' the payload is one parsed entry; for
    'workspace' {'dashboards': [...], 'hooks': [...], 'scripts': [...]} lists of them."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise YamlIOError(f"malformed YAML: {e}") from e
    if not isinstance(data, dict):
        raise YamlIOError("malformed document: expected a YAML mapping")
    kind = data.get("kind")
    if kind == "query":
        raise YamlIOError(_NO_QUERIES)
    if kind == "dashboard":
        return "dashboard", dashboard_from_data(data, "dashboard document")
    if kind == "hook":
        return "hook", hook_from_data(data, "hook document")
    if kind == "script":
        return "script", script_from_data(data, "script document")
    if kind == "workspace":
        if data.get("queries"):
            raise YamlIOError(f"{_NO_QUERIES}: remove `queries` from the workspace document")
        _check(WorkspaceDoc, data, "workspace document")
        raw_dashboards = data.get("dashboards") or []
        raw_hooks = data.get("hooks") or []
        raw_scripts = data.get("scripts") or []
        if not all(isinstance(x, list) for x in (raw_dashboards, raw_hooks, raw_scripts)):
            raise YamlIOError("malformed workspace document: dashboards, hooks and scripts must be lists")
        return "workspace", {
            "dashboards": [dashboard_from_data(d, f"workspace dashboards[{i}]") for i, d in enumerate(raw_dashboards)],
            "hooks": [hook_from_data(h, f"workspace hooks[{i}]") for i, h in enumerate(raw_hooks)],
            "scripts": [script_from_data(sc, f"workspace scripts[{i}]") for i, sc in enumerate(raw_scripts)],
        }
    raise YamlIOError("malformed document: kind must be 'dashboard', 'hook', 'script' or 'workspace'")


# --- Services ---------------------------------------------------------------


async def export(kind: str, name: str, ws: WorkspaceRec) -> tuple[str, str]:
    """Export dispatch shared by every caller (REST today, MCP/CLI tomorrow):
    validates kind/name, loads the document, and owns the `{slug}.{kind}.yaml`
    download-filename convention. Returns (filename, text)."""
    if kind == "query":
        raise YamlIOError(_NO_QUERIES)
    if kind not in ("dashboard", "hook", "script", "workspace") or (kind != "workspace" and not name):
        raise YamlIOError("kind ('dashboard'|'hook'|'script'|'workspace') and (but for a workspace) name are required")
    if kind == "dashboard":
        return f"{slug(name)}.dashboard.yaml", await export_dashboard(name, ws.id)
    if kind == "hook":
        h = await get_hook(name, ws.id)
        if h is None:
            raise YamlIOError(f"hook {name!r} not found", status=404)
        return f"{name}.hook.yaml", dump_yaml({"kind": "hook", **hook_to_data(h)})
    if kind == "script":
        sc = await get_script(name, ws.id)
        if sc is None:
            raise YamlIOError(f"script {name!r} not found", status=404)
        return f"{name}.script.yaml", dump_yaml({"kind": "script", **script_to_data(sc)})
    return f"{slug(ws.name)}.workspace.yaml", await export_workspace(ws.id)


async def export_dashboard(name: str, workspace_id: int) -> str:
    d = await get_dashboard(name, workspace_id)
    if d is None:
        raise YamlIOError(f"dashboard {name!r} not found", status=404)
    return dump_yaml({"kind": "dashboard", **dashboard_to_data(d)})


async def export_workspace(workspace_id: int) -> str:
    """The whole workspace (every dashboard and, when it has any, its hooks and scripts)
    as one bundle. Empty workspaces export a valid, importable empty bundle."""
    dashboards = await list_dashboards_full(workspace_id)
    hooks = [hook_to_data(h) for h in await all_hooks() if h["workspace_id"] == workspace_id]
    scripts = [script_to_data(sc) for sc in await all_scripts() if sc["workspace_id"] == workspace_id]
    return dump_yaml(
        {
            "kind": "workspace",
            "dashboards": [dashboard_to_data(d) for d in dashboards],
            **({"hooks": hooks} if hooks else {}),
            **({"scripts": scripts} if scripts else {}),
        }
    )


async def import_text(text: str, workspace_id: int) -> dict[str, Any]:
    """Import a document into a workspace, upserting by name. The whole
    document is validated before the first write, so a malformed file changes
    nothing; the dashboards then write in a single transaction. A name new
    to the workspace must pass `name_error`, against the entries before it
    too. Hooks and scripts of the same name are overwritten. Returns
    {'kind', 'dashboards', 'hooks', 'scripts'}, the last three counts."""
    kind, payload = parse_document(text)
    dashboards = payload["dashboards"] if kind == "workspace" else [payload] if kind == "dashboard" else []
    hooks = payload["hooks"] if kind == "workspace" else [payload] if kind == "hook" else []
    scripts = payload["scripts"] if kind == "workspace" else [payload] if kind == "script" else []
    names = [d["name"] for d in await list_dashboards(workspace_id)]
    for d in dashboards:
        err = name_error(d["name"], names)
        if err is not None:
            raise YamlIOError(err[1], status=err[0])
        names.append(d["name"])
    if dashboards:
        await upsert_dashboards(dashboards, workspace_id=workspace_id)
    # shortcut: hooks and scripts are written one by one after the dashboards' transaction, so
    # a crash between leaves part of the file; share one transaction if that bites.
    for h in hooks:
        await upsert_hook(h["name"], h["script"], h["every"], h["env"], workspace_id=workspace_id)
    for sc in scripts:
        await upsert_script(sc["name"], sc["script"], workspace_id=workspace_id)
    return {"kind": kind, "dashboards": len(dashboards), "hooks": len(hooks), "scripts": len(scripts)}
