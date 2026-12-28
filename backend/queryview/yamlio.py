"""YAML export/import of dashboards, hooks and scripts — one at a time or a whole
workspace as a single bundle. Every exported document is self-describing via
a top-level `kind` (dashboard | hook | script | workspace), so
import dispatches on file content, never on the filename. Import validates the
whole document before writing anything, then writes the items' files. This
module also owns the entity <-> plain-mapping codec.
Docs: docs/user_guide/export_import.md."""

from __future__ import annotations

from typing import Any

import yaml

from . import workspaces
from .dashboards import fields_error, get_dashboard, list_dashboards, list_dashboards_full, upsert_dashboards
from .hooks import _check_twin, all_hooks, get_hook, hook_fields_error, upsert_hook
from .itemfiles import ItemError, dump_yaml, name_error, slug
from .saved_scripts import all_scripts, get_script, script_fields_error, upsert_script
from .strict import Strict, Text, refusal
from .workspaces import WorkspaceRec


class YamlIOError(Exception):
    """Export/import failure carrying an HTTP-ish status for the API layer:
    400 malformed document or a name too long, 404 entity not found, 409 a
    name taken."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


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
    """The upsert_dashboard shape, once the queries and params pass."""
    queries, params = queries or {}, params or []
    if (err := fields_error(queries, params)) is not None:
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
    """`_export`, with a broken item (ItemError) as a 409 naming why."""
    try:
        return await _export(kind, name, ws)
    except ItemError as e:
        raise YamlIOError(f"cannot export a broken item: {e}", status=409) from e


async def _export(kind: str, name: str, ws: WorkspaceRec) -> tuple[str, str]:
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
    mine = [h for h in await all_hooks() + await all_scripts() if h["workspace_id"] == workspace_id]
    if broken := next((x for x in mine if x.get("error")), None):
        raise ItemError(f"{broken['name']}: {broken['error']}")
    hooks = [hook_to_data(h) for h in mine if "every" in h]
    scripts = [script_to_data(sc) for sc in mine if "every" not in sc]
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
    nothing. A name new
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
    try:
        # Every name is checked before the first write: a refused file changes nothing.
        ws = await workspaces.by_id(workspace_id)
        for label, folder, entries in (("hook", "hooks", hooks), ("script", "scripts", scripts)):
            for e in entries:
                _check_twin(workspaces.items_dir(ws) / folder, e["name"], label)
        if dashboards:
            await upsert_dashboards(dashboards, workspace_id=workspace_id)
        for h in hooks:
            await upsert_hook(h["name"], h["script"], h["every"], h["env"], workspace_id=workspace_id)
        for sc in scripts:
            await upsert_script(sc["name"], sc["script"], workspace_id=workspace_id)
    except ValueError as e:  # a name differing from another only by letter case
        raise YamlIOError(str(e), status=409) from e
    # shortcut: items are written one by one, so a crash between leaves part
    # of the document; write to a temp folder and swap if that bites.
    return {"kind": kind, "dashboards": len(dashboards), "hooks": len(hooks), "scripts": len(scripts)}
