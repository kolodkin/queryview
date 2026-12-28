"""Git for a workspace's folder (docs/specs/gitsync.md). A workspace's
dashboards, hooks and scripts are files in its folder; the stores read and
write them. This module is what git adds when the folder is a repo. The
viewer server reads a remote's branch head through the tree readers here."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

import yaml

from . import connect, hooks, saved_scripts, workspaces
from .dashboard_entries import Entry, upgrade
from .dashboards import (
    _REQUIRED_FILES,
    DASHBOARD_FILES,
    _dashboard_event,
    dashboard_exists,
    dashboard_from_files,
    dashboard_reldir,
    delete_dashboard,
    get_dashboard,
    list_dashboards,
    rename_dashboard,
    upsert_dashboard,
)
from .itemfiles import ItemError, name_error, unslug
from .workspaces import WorkspaceRec, split_credential

log = logging.getLogger("queryview.gitsync")


class GitSyncError(Exception):
    """Git-sync failure carrying an HTTP-ish status for the API layer:
    409 unconfigured or a name taken, 404 entity/ref not found, 400 a name too
    long, 502 git or parse failure."""

    def __init__(self, message: str, status: int = 502, rejected: bool = False):
        super().__init__(message)
        self.status = status
        self.rejected = rejected  # push refused because the remote moved under us


# --- Configuration ---------------------------------------------------------
# All config lives on the workspace row; there is no environment fallback.


def _require_remote(ws: WorkspaceRec) -> str:
    if not ws.remote:
        raise GitSyncError(f"workspace {ws.name!r} has no git remote configured", status=409)
    return ws.remote


def _workdir(ws: WorkspaceRec) -> Path:
    return workspaces.root(ws)


def configured(ws: WorkspaceRec) -> bool:
    return bool(ws.remote)


def conflicts(ws: WorkspaceRec) -> list[dict[str, Any]]:
    return []


def forget(workspace_id: int) -> None:
    """Remove QueryView's own folder of a workspace that is gone."""
    shutil.rmtree(workspaces.folder_base() / str(workspace_id), ignore_errors=True)


# --- Git plumbing ----------------------------------------------------------

# One git operation at a time per workspace; each workdir is shared mutable
# state, but different workspaces' clones are independent, so their syncs
# don't serialize each other. The lock is per (event loop, workspace):
# asyncio.Lock binds to the loop that first acquires it, and tests run each
# operation under a fresh asyncio.run loop; production has a single loop.
_locks: dict[tuple[int, int], asyncio.Lock] = {}


def _lock(ws: WorkspaceRec) -> asyncio.Lock:
    key = (id(asyncio.get_running_loop()), ws.id)
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


# Seconds before a git invocation is killed; only network calls come close.
_GIT_TIMEOUT_S = 120

# Feeds the credential back per invocation from the child's environment, so it
# reaches neither the repo's config nor our argv. Git calls a helper with "get",
# "store" or "erase"; answering only "get" avoids writing it anywhere.
_CREDENTIAL_HELPER = (
    '!f() { test "$1" = get && printf "username=%s\\npassword=%s\\n" "$QV_GIT_USERNAME" "$QV_GIT_PASSWORD"; }; f'
)


def _credential(ws: WorkspaceRec) -> tuple[str, str] | None:
    """This workspace's git credential, if its remote embeds one."""
    return split_credential(_require_remote(ws))[1]


async def _git(*args: str, cwd: Path | None = None, credential: tuple[str, str] | None = None) -> str:
    """Run one git command, never interactively: stdin is closed and any prompt
    (terminal, SSH passphrase, unknown host) becomes a failure rather than a
    blocked request. A credential, when passed, arrives via the environment."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_SSH_COMMAND"] = f"{os.environ.get('GIT_SSH_COMMAND', 'ssh')} -o BatchMode=yes"
    if credential is not None:
        env["QV_GIT_USERNAME"], env["QV_GIT_PASSWORD"] = credential
        # Config through the environment, not `-c` flags, so argv stays exactly
        # what the caller passed. The empty first value clears any helper
        # inherited from system/global config, leaving ours the only one asked.
        env["GIT_CONFIG_COUNT"] = "2"
        env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"] = "credential.helper", ""
        env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"] = "credential.helper", _CREDENTIAL_HELPER
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as e:
        # No `git` on PATH: a deployment problem, not a repo problem — say so
        # instead of surfacing a bare FileNotFoundError as a 500.
        raise GitSyncError("git is not installed on the server") from e
    try:
        out, err = await asyncio.wait_for(proc.communicate(), _GIT_TIMEOUT_S)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise GitSyncError(f"git {args[0]} timed out after {_GIT_TIMEOUT_S}s") from e
    if proc.returncode != 0:
        tail = err.decode("utf-8", "replace").strip()[-500:]
        # The remote moved under us: a non-fast-forward, or (a push racing
        # ours on the server) the remote failing to lock the branch.
        rejected = args[0] == "push" and (b"! [rejected]" in err or b"cannot lock ref" in err)
        raise GitSyncError(f"git {args[0]} failed: {tail}", rejected=rejected)
    return out.decode("utf-8", "replace")


async def _ensure_repo(ws: WorkspaceRec) -> Path:
    """The workspace's sync clone, cloning (or, for an empty remote, init +
    remote add) on first use. Idempotent."""
    branch, wd = ws.branch, _workdir(ws)
    if (wd / ".git").exists():
        return wd
    wd.parent.mkdir(parents=True, exist_ok=True)
    # The clone records its remote in .git/config, so only the credential-free
    # URL goes to git as an argument; the credential travels out of band.
    remote, cred = split_credential(_require_remote(ws))
    try:
        await _git("clone", "--branch", branch, remote, str(wd), credential=cred)
    except GitSyncError as clone_err:
        # Clone can fail either because the branch genuinely doesn't exist yet
        # on an empty remote (the only case we should paper over with a local
        # init) or because the remote itself is unreachable/misconfigured. Ask
        # the remote directly to tell the two apart.
        try:
            heads = await _git("ls-remote", "--heads", remote, branch, credential=cred)
        except GitSyncError as probe_err:
            raise GitSyncError(f"git remote unreachable: {probe_err}") from probe_err
        if heads.strip():
            raise clone_err
        # Empty remote (branch doesn't exist yet): start locally, attach remote.
        if wd.exists():
            shutil.rmtree(wd)  # clean up any partial clone before init
        await _git("init", "-b", branch, str(wd))
        await _git("remote", "add", "origin", remote, cwd=wd)
    await _git("config", "user.name", "queryview", cwd=wd)
    await _git("config", "user.email", "queryview@localhost", cwd=wd)
    return wd


async def _origin_head(wd: Path, ws: WorkspaceRec) -> str | None:
    """Fetch, then the remote branch ref if it exists (None on an empty remote).
    Network/auth failures raise."""
    await _git("fetch", "origin", cwd=wd, credential=_credential(ws))
    ref = f"origin/{ws.branch}"
    try:
        await _git("rev-parse", "--verify", ref, cwd=wd)
    except GitSyncError:
        return None
    return ref


async def _resolve_ref(wd: Path, ref: str) -> str:
    """A user-supplied ref for `git show`. A branch name is read as the
    fetched `origin/<name>`: the local branch only moves on store, so it can
    be behind. Shas and anything else pass through unchanged."""
    try:
        await _git("rev-parse", "--verify", "--quiet", f"origin/{ref}^{{commit}}", cwd=wd)
    except GitSyncError:
        return ref
    return f"origin/{ref}"


# --- Reading a tree (the viewer server) --------------------------------------


async def _tree_files(wd: Path, ref: str, *paths: str) -> dict[str, str]:
    """{path: blob oid} for every file in the tree at `ref` (under `paths` if given)."""
    out = await _git("ls-tree", "-r", ref, *(["--", *paths] if paths else []), cwd=wd)
    files: dict[str, str] = {}
    for line in out.splitlines():
        meta, _, fpath = line.partition("\t")
        files[fpath] = meta.split()[2]
    return files


async def _repo_entities(wd: Path, ref: str, *paths: str) -> list[dict[str, Any]]:
    """The dashboards in the tree at `ref` (under `paths` if given), each with
    the files it has and an id that changes whenever any of them does.
    Anything else in the repo is ignored."""
    files = await _tree_files(wd, ref, *paths)
    found = []
    for fpath in files:
        parts = fpath.split("/")
        if len(parts) == 3 and parts[0] == "dashboards" and parts[2] == "queries.yaml":
            ddir = f"dashboards/{parts[1]}"
            present = [f for f in DASHBOARD_FILES if f"{ddir}/{f}" in files]
            if not set(_REQUIRED_FILES) <= set(present):
                continue  # incomplete: a hand edit
            if unslug(parts[1]) is None:
                log.warning("skipping %s: not a folder name QueryView writes", ddir)
                continue
            oid = "+".join(files.get(f"{ddir}/{f}", "") for f in DASHBOARD_FILES)
            found.append({"relpath": ddir, "oid": oid, "files": present})
    return found


async def _read_repo_entity(wd: Path, ref: str, relpath: str, files: list[str]) -> dict[str, Any]:
    """A dashboard's content at `ref`, in get_dashboard's shape, named by its
    folder. `files` are those the folder holds (_repo_entities)."""
    texts = {f: await _git("show", f"{ref}:{relpath}/{f}", cwd=wd) for f in files}
    try:
        return dashboard_from_files(texts, name=unslug(relpath.rpartition("/")[2]), legacy=True)
    except ItemError as e:
        raise GitSyncError(str(e)) from e


# --- Operations ------------------------------------------------------------
# A user's Save, Rename or Delete changes the item's files.

_NOT_COMMITTED: dict[str, Any] = {"committed": False, "sha": None}
_NOT_AVAILABLE = "not available"


async def _store(op: Awaitable[Any], kind: str = "dashboard") -> Any:
    """Map the store's KeyError/ValueError to 404/409."""
    try:
        return await op
    except KeyError as e:
        raise GitSyncError(f"{kind} {e.args[0]!r} not found", status=404) from e
    except ValueError as e:
        raise GitSyncError(str(e), status=409) from e


async def _check_new_name(ws: WorkspaceRec, name: str, old: str | None = None) -> None:
    """Refuse a name new to the workspace that a folder can't hold
    (itemfiles.name_error). `old`, a name being renamed away, doesn't count."""
    others = [d["name"] for d in await list_dashboards(ws.id) if d["name"] != old]
    err = name_error(name, others)
    if err is not None:
        raise GitSyncError(err[1], status=err[0])


async def save(ws: WorkspaceRec, d: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of dashboard `d` (get_dashboard's shape)."""
    await _check_new_name(ws, d["name"])
    await _store(upsert_dashboard(d["name"], d["html"], d["queries"], d.get("params"), workspace_id=ws.id))
    return dict(_NOT_COMMITTED)


def _has_old_keys(ddir: Path) -> bool:
    """Whether a dashboard folder still holds `sql` / `options_sql`."""
    try:
        queries = yaml.safe_load((ddir / "queries.yaml").read_text(encoding="utf-8"))
        meta_file = ddir / "meta.yaml"
        meta = yaml.safe_load(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else None
    except (OSError, yaml.YAMLError):
        return False
    old = (queries, meta.get("params") if isinstance(meta, dict) else None)
    return upgrade(*old) != old


async def upgrade_legacy(ws: WorkspaceRec) -> dict[str, str]:
    """Rewrite each dashboard whose files still hold `sql` / `options_sql`
    under the new keys (queryview/migrations/upgrade_query_keys.py), without a
    commit: the next Save commits them. Returns each one's outcome: rewritten,
    or the error."""
    out: dict[str, str] = {}
    for listed in await list_dashboards(ws.id):
        name = listed["name"]
        if not _has_old_keys(workspaces.items_dir(ws) / dashboard_reldir(name)):
            continue
        try:
            d = await get_dashboard(name, ws.id)
        except ItemError as e:
            out[name] = str(e)
            continue
        if d is not None:
            await upsert_dashboard(name, d["html"], d["queries"], d["params"], workspace_id=ws.id)
            out[name] = "rewritten"
    return out


async def upgrade_all_legacy() -> dict[str, dict[str, str]]:
    """upgrade_legacy on every workspace, by workspace name."""
    return {ws.name: await upgrade_legacy(ws) for ws in await workspaces.all_recs()}


async def save_and_push(
    ws: WorkspaceRec,
    name: str,
    html: str,
    queries: dict[str, Entry],
    session_id: str | None,
    params: list[dict[str, Any]] | None = None,
) -> tuple[bool, bool, str]:
    """The user's Save, then (with `session_id`) a push to that live browser
    session. Returns (pushed, committed, message). The push is best-effort: an
    unknown/inactive session leaves it saved with pushed=False."""
    saved = await save(ws, {"name": name, "html": html, "queries": queries, "params": params or []})
    if session_id:
        ok, message = await connect.push(session_id, _dashboard_event(name, html, queries, params))
        return ok, saved["committed"], message
    return False, saved["committed"], "persisted"


async def rename(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    """A user's Rename of a dashboard: its folder moves."""
    if await dashboard_exists(old, ws.id):
        await _check_new_name(ws, new, old)
    await _store(rename_dashboard(old, new, workspace_id=ws.id))
    return dict(_NOT_COMMITTED)


async def delete(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    """A user's Delete of a dashboard: its folder goes."""
    await _store(delete_dashboard(name, workspace_id=ws.id))
    return dict(_NOT_COMMITTED)


async def save_hook(ws: WorkspaceRec, h: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of hook `h` ({name, script, every, env}, already checked)."""
    await _store(hooks.upsert_hook(h["name"], h["script"], h["every"], h["env"], workspace_id=ws.id), "hook")
    return dict(_NOT_COMMITTED)


async def rename_hook(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    await _store(hooks.rename_hook(old, new, workspace_id=ws.id), "hook")
    return dict(_NOT_COMMITTED)


async def delete_hook(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    await _store(hooks.delete_hook(name, workspace_id=ws.id), "hook")
    return dict(_NOT_COMMITTED)


async def save_script(ws: WorkspaceRec, s: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of script `s` ({name, script}, already checked)."""
    await _store(saved_scripts.upsert_script(s["name"], s["script"], workspace_id=ws.id), "script")
    return dict(_NOT_COMMITTED)


async def rename_script(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    await _store(saved_scripts.rename_script(old, new, workspace_id=ws.id), "script")
    return dict(_NOT_COMMITTED)


async def delete_script(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    await _store(saved_scripts.delete_script(name, workspace_id=ws.id), "script")
    return dict(_NOT_COMMITTED)


async def sync(ws: WorkspaceRec) -> dict[str, Any]:
    raise GitSyncError(_NOT_AVAILABLE, status=409)


async def history(ws: WorkspaceRec, kind: str, name: str, before: str | None = None, limit: int = 10) -> dict[str, Any]:
    raise GitSyncError(_NOT_AVAILABLE, status=409)


async def restore(ws: WorkspaceRec, kind: str, name: str, ref: str | None = None) -> dict[str, Any]:
    raise GitSyncError(_NOT_AVAILABLE, status=409)
