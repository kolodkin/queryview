"""Git sync: per-entity backup/restore of dashboards (and hooks, saved scripts) to each workspace's git
remote. Operations take a resolved workspaces.WorkspaceRec;
every workspace has its own clone and lock. Versions are git commits — a
user's Save, Rename or Delete makes one commit per entity, restore reads objects at a ref (git show) and
upserts the DB row; HEAD never moves. Docs: docs/user_guide/gitsync.md, docs/user_guide/workspace.md."""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import random
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from . import connect, hooks, saved_scripts
from .connect import _data_dir
from .dashboard_entries import Entry, upgrade
from .dashboards import (
    _dashboard_event,
    delete_dashboard,
    get_dashboard,
    legacy_names,
    list_dashboards,
    list_dashboards_full,
    rename_dashboard,
    set_commit_sha,
    upsert_dashboard,
)
from .strict import Strict, refusal
from .workspaces import WorkspaceRec, list_workspaces, resolve, split_credential
from .yamlio import YamlIOError, dashboard_fields, dump_yaml, name_error, slug, unslug

log = logging.getLogger("queryview.gitsync")


class GitSyncError(Exception):
    """Git-sync failure carrying an HTTP-ish status for the API layer:
    409 unconfigured or a name taken, 404 entity/ref not found, 400 a name too
    long, 502 git or parse failure."""

    def __init__(self, message: str, status: int = 502, rejected: bool = False):
        super().__init__(message)
        self.status = status
        self.rejected = rejected  # push refused because the remote moved under us


# --- Serialization ---------------------------------------------------------
# The entity <-> mapping codec (and the literal-block dumper and slug) lives
# in yamlio.py, shared with YAML export/import; this section only owns the
# repo file layout: a dashboard is a folder named after it (`slug`), holding
# dashboard.html, queries.yaml and, when it declares params, meta.yaml.


def dashboard_reldir(name: str) -> str:
    return f"dashboards/{slug(name)}"


# Order matters: sync state records the oids joined in this order as "agreed".
# meta.yaml is optional, the other two make a folder a dashboard.
DASHBOARD_FILES = ("meta.yaml", "dashboard.html", "queries.yaml")
_REQUIRED_FILES = DASHBOARD_FILES[1:]


def dashboard_to_files(d: dict[str, Any]) -> dict[str, str]:
    """A dashboard (as returned by get_dashboard) as its repo files. Its name
    is not among them: the folder carries it."""
    return {
        **({"meta.yaml": dump_yaml({"params": d["params"]})} if d.get("params") else {}),
        "dashboard.html": d["html"],
        "queries.yaml": dump_yaml(d["queries"] or {}),
    }


class DashboardMeta(Strict):
    params: Any = None


def dashboard_from_files(files: dict[str, str], name: str | None = None, legacy: bool = False) -> dict[str, Any]:
    """Inverse of dashboard_to_files, named `name`: a repo folder's name, or
    None for an agent's folder. `legacy` reads the pre-rename keys (`sql`,
    `options_sql`): the repo's history holds them for good."""
    try:
        meta = yaml.safe_load(files.get("meta.yaml", ""))
        queries = yaml.safe_load(files["queries.yaml"])
    except yaml.YAMLError as e:
        raise GitSyncError(f"malformed dashboard file: {e}") from e
    meta = {} if meta is None else meta
    if not isinstance(meta, dict):
        raise GitSyncError("malformed dashboard file: meta.yaml must be a mapping")
    if why := refusal(DashboardMeta, meta):
        raise GitSyncError(f"malformed dashboard file: meta.yaml: {why}")
    try:
        params = meta.get("params")
        if legacy:
            queries, params = upgrade(queries, params)
        return dashboard_fields(name, files["dashboard.html"], queries, params)
    except YamlIOError as e:
        raise GitSyncError(str(e)) from e


# --- Configuration ---------------------------------------------------------
# All config lives on the workspace row; there is no environment fallback.


def _require_remote(ws: WorkspaceRec) -> str:
    if not ws.remote:
        raise GitSyncError(f"workspace {ws.name!r} has no git remote configured", status=409)
    return ws.remote


def _clone_base() -> Path:
    """Where every workspace's sync clone lives, inside the data dir."""
    return _data_dir() / "gitsync"


def _workdir(ws: WorkspaceRec) -> Path:
    """This workspace's clone: {base}/{workspace id}. Keyed by id so renaming
    a workspace never orphans its clone."""
    return _clone_base() / str(ws.id)


def configured(ws: WorkspaceRec) -> bool:
    return bool(ws.remote)


def forget(workspace_id: int) -> None:
    """Drop a workspace's clone and sync state — its remote or branch changed
    (or it is gone), so both describe a repo it no longer syncs with."""
    shutil.rmtree(_clone_base() / str(workspace_id), ignore_errors=True)
    (_clone_base() / f"{workspace_id}.sync.json").unlink(missing_ok=True)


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


# --- Entities --------------------------------------------------------------
# Dashboards are the only entity; `kind` stays on the public operations so
# callers name what they sync.


def _check_kind(kind: str) -> None:
    """Validate kind here so every caller (REST, MCP, future ones) inherits it
    instead of each layer re-implementing the check."""
    if kind != "dashboard":
        raise GitSyncError(f"unknown kind {kind!r} (expected 'dashboard')", status=400)


async def _load_entity(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    d = await get_dashboard(name, ws.id)
    if d is None:
        raise GitSyncError(f"dashboard {name!r} not found", status=404)
    return d


# --- Merge-in --------------------------------------------------------------
# Every sync (attaching a remote, Commit, Restore, opening history) first
# merges the repo head into the DB: entities missing locally are imported
# (unless deleted here after we last agreed on the repo's copy), nothing local
# is ever overwritten. An entity is a *conflict* when the repo's
# copy changed since this workspace last agreed with it and differs from the
# local one; a local edit on top of an unchanged repo copy is not.
#
# State lives beside the clone, {base}/{id}.sync.json:
#   {"agreed": {entity key: repo object id}, "conflicts": [{kind, name}]}


def _state_path(ws: WorkspaceRec) -> Path:
    return _clone_base() / f"{ws.id}.sync.json"


def _load_state(ws: WorkspaceRec) -> dict[str, Any]:
    try:
        state = json.loads(_state_path(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    # A state file written when other kinds existed may still list them: nothing
    # here could resolve those, so they are not reported.
    kept = [c for c in state.get("conflicts") or [] if c.get("kind") == "dashboard"]
    return {"agreed": state.get("agreed") or {}, "conflicts": kept}


def _save_state(ws: WorkspaceRec, state: dict[str, Any]) -> None:
    path = _state_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1), encoding="utf-8")


def conflicts(ws: WorkspaceRec) -> list[dict[str, Any]]:
    """Entities the last sync kept local although the repo had another version."""
    return _load_state(ws)["conflicts"] if configured(ws) else []


def _key(name: str) -> str:
    return f"dashboard/{name}"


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
    """A dashboard's content at `ref`, in the DB row shape, named by its
    folder. `files` are those the folder holds (_repo_entities)."""
    texts = {f: await _git("show", f"{ref}:{relpath}/{f}", cwd=wd) for f in files}
    return dashboard_from_files(texts, name=unslug(relpath.rpartition("/")[2]), legacy=True)


async def _last_commit(wd: Path, ref: str, relpath: str) -> str:
    """The commit at or before `ref` that last touched `relpath`."""
    return (await _git("log", "-1", "--format=%H", ref, "--", relpath, cwd=wd)).strip()


def _empty_merge() -> dict[str, Any]:
    return {"imported": [], "conflicts": []}


# --- Hooks ------------------------------------------------------------------
# A hook is a folder too, hooks/{name}/ holding hook.py and meta.yaml (every,
# env). Its name is an identifier, so the folder needs no encoding.
# shortcut: names differing only by letter case share a folder on a
# case-insensitive disk; refuse them as dashboards do if that bites.


def hook_reldir(name: str) -> str:
    return f"hooks/{name}"


def hook_to_files(h: dict[str, Any]) -> dict[str, str]:
    return {"hook.py": h["script"], "meta.yaml": dump_yaml({"every": h["every"], "env": h["env"]})}


def _hook_key(name: str) -> str:
    return f"hook/{name}"


async def _repo_folders(wd: Path, ref: str, path: str, names: tuple[str, ...]) -> list[dict[str, Any]]:
    """The folders `top/{name}/` under `path` at `ref` (`top` its first part)
    holding every file in `names`, each with its name and an id that changes
    whenever any of them does: hooks' and scripts' folders."""
    top = path.partition("/")[0]
    files = await _tree_files(wd, ref, path)
    found = []
    for fpath in files:
        parts = fpath.split("/")
        fdir = f"{top}/{parts[1]}" if len(parts) == 3 else ""
        if parts[0] == top and parts[-1] == names[0] and all(f"{fdir}/{f}" in files for f in names):
            oid = "+".join(files[f"{fdir}/{f}"] for f in names)
            found.append({"name": parts[1], "relpath": fdir, "oid": oid})
    return found


async def _read_repo_hook(wd: Path, ref: str, e: dict[str, Any]) -> dict[str, Any] | None:
    """A repo hook in get_hook's shape, named by its folder; None when it
    breaks a hook's rules (a hand edit)."""
    texts = {f: await _git("show", f"{ref}:{e['relpath']}/{f}", cwd=wd) for f in hooks.HOOK_FILES}
    try:
        h = hooks.hook_from_files(texts)
    except ValueError:
        return None
    h = {**h, "name": e["name"], "env": [] if h["env"] is None else h["env"]}
    return None if hooks.hook_fields_error(h["name"], h["script"], h["every"], h["env"]) else h


async def _merge_hooks(ws: WorkspaceRec, wd: Path, head: str, agreed: dict[str, str]) -> list[dict[str, Any]]:
    """Import the repo's hooks the DB lacks (as _merge does dashboards);
    returns those imported.
    shortcut: a hook that differs from the repo's copy stays as it is and is
    never reported as a conflict; report it once hooks have Restore."""
    imported = []
    for e in await _repo_folders(wd, head, "hooks", hooks.HOOK_FILES):
        key, local = _hook_key(e["name"]), await hooks.get_hook(e["name"], ws.id)
        if local is None and agreed.get(key) == e["oid"]:
            continue  # deleted or renamed here since we last agreed
        repo = await _read_repo_hook(wd, head, e)
        if repo is None:
            continue
        if local is None:
            await hooks.upsert_hook(repo["name"], repo["script"], repo["every"], repo["env"], workspace_id=ws.id)
            imported.append({"kind": "hook", "name": repo["name"]})
        elif hook_to_files(local) != hook_to_files(repo):
            continue
        agreed[key] = e["oid"]
    return imported


# --- Saved scripts ------------------------------------------------------------
# A script is scripts/{name}/script.sql, kept like a hook.


def script_reldir(name: str) -> str:
    return f"scripts/{name}"


def _script_key(name: str) -> str:
    return f"script/{name}"


async def _merge_scripts(ws: WorkspaceRec, wd: Path, head: str, agreed: dict[str, str]) -> list[dict[str, Any]]:
    """Import the repo's scripts the DB lacks, as _merge_hooks does hooks.
    shortcut: a script that differs from the repo's copy stays as it is and
    is never reported as a conflict; report it once scripts have Restore."""
    imported = []
    for e in await _repo_folders(wd, head, "scripts", saved_scripts.SCRIPT_FILES):
        key, local = _script_key(e["name"]), await saved_scripts.get_script(e["name"], ws.id)
        if local is None and agreed.get(key) == e["oid"]:
            continue  # deleted or renamed here since we last agreed
        sql = await _git("show", f"{head}:{e['relpath']}/script.sql", cwd=wd)
        if saved_scripts.script_fields_error(e["name"], sql):
            continue
        if local is None:
            await saved_scripts.upsert_script(e["name"], sql, workspace_id=ws.id)
            imported.append({"kind": "script", "name": e["name"]})
        elif local["script"] != sql:
            continue
        agreed[key] = e["oid"]
    return imported


class _FolderKind(NamedTuple):
    """A kind kept as one folder per name (hooks, scripts): its label, layout and store."""

    label: str
    reldir: Callable[[str], str]
    key: Callable[[str], str]
    files: tuple[str, ...]
    get: Callable[[str, int], Awaitable[dict[str, Any] | None]]
    rename: Callable[..., Awaitable[None]]
    delete: Callable[..., Awaitable[None]]


_HOOK = _FolderKind(
    "hook", hook_reldir, _hook_key, hooks.HOOK_FILES, hooks.get_hook, hooks.rename_hook, hooks.delete_hook
)
_SCRIPT = _FolderKind(
    "script",
    script_reldir,
    _script_key,
    saved_scripts.SCRIPT_FILES,
    saved_scripts.get_script,
    saved_scripts.rename_script,
    saved_scripts.delete_script,
)


async def _agree_kind(ws: WorkspaceRec, wd: Path, ref: str, k: _FolderKind, name: str) -> None:
    state = _load_state(ws)
    for e in await _repo_folders(wd, ref, k.reldir(name), k.files):
        state["agreed"][k.key(name)] = e["oid"]
    _save_state(ws, state)


def _drop_agreed(ws: WorkspaceRec, key: str) -> None:
    state = _load_state(ws)
    state["agreed"].pop(key, None)
    _save_state(ws, state)


async def _merge(ws: WorkspaceRec, wd: Path, head: str) -> dict[str, Any]:
    """Import what the repo has and the DB lacks; record conflicts. Caller
    holds the lock and has fetched."""
    state = _load_state(ws)
    agreed: dict[str, str] = state["agreed"]
    imported: list[dict[str, Any]] = []
    found_conflicts: list[dict[str, Any]] = []
    for e in await _repo_entities(wd, head):
        try:
            repo = await _read_repo_entity(wd, head, e["relpath"], e["files"])
        except GitSyncError as err:
            log.warning("skipping %s: %s", e["relpath"], err)  # unreadable: nothing to import or compare
            continue
        name = repo["name"]
        local = await get_dashboard(name, ws.id)
        key = _key(name)
        entry = {"kind": "dashboard", "name": name}
        if local is None and agreed.get(key) == e["oid"]:
            continue  # deleted or renamed here since we last agreed: a local change
        if local is None:
            sha = await _last_commit(wd, head, e["relpath"])
            await upsert_dashboard(
                name, repo["html"], repo["queries"], repo["params"], workspace_id=ws.id, commit_sha=sha
            )
            imported.append(entry)
            agreed[key] = e["oid"]
        elif dashboard_to_files(local) == dashboard_to_files(repo):
            if local["commit_sha"] is None or agreed.get(key) != e["oid"]:
                await set_commit_sha(name, await _last_commit(wd, head, e["relpath"]), workspace_id=ws.id)
            agreed[key] = e["oid"]
        elif agreed.get(key) == e["oid"]:
            pass  # only changed here: an uncommitted local change
        else:
            found_conflicts.append(entry)
    imported += await _merge_hooks(ws, wd, head, agreed)
    imported += await _merge_scripts(ws, wd, head, agreed)
    state["conflicts"] = found_conflicts
    _save_state(ws, state)
    return {"imported": imported, "conflicts": found_conflicts}


async def _agree(ws: WorkspaceRec, wd: Path, ref: str, name: str) -> None:
    """Record that the DB now matches (or deliberately took) the repo's copy of
    one dashboard at `ref`, clearing any conflict on it."""
    state = _load_state(ws)
    found = await _repo_entities(wd, ref, dashboard_reldir(name))
    if found:
        state["agreed"][_key(name)] = found[0]["oid"]
    state["conflicts"] = [c for c in state["conflicts"] if (c["kind"], c["name"]) != ("dashboard", name)]
    _save_state(ws, state)


async def sync(ws: WorkspaceRec) -> dict[str, Any]:
    """Fetch and merge the repo into the DB (see above): the workspace panel's
    Sync, and saving a remote. Commit, Restore and history run the same merge
    after their own fetch."""
    _require_remote(ws)
    async with _lock(ws):
        wd = await _ensure_repo(ws)
        head = await _origin_head(wd, ws)
        if head is None:
            return _empty_merge()
        return await _merge(ws, wd, head)


# --- Operations ------------------------------------------------------------
# A user's Save, Rename or Delete is itself the commit when the workspace is
# synced: one commit and push, the DB changed only after the push succeeds.
# Unsynced workspaces only change the DB. Agent pushes never come through here.

_PUSH_ATTEMPTS = 8
_BACKOFF_S = 0.05  # the first retry's delay cap; it doubles per retry (≤ 6.4 s in all)

Stage = Callable[[Path, str | None], Awaitable[bool]]
After = Callable[[Path | None, bool], Awaitable[None]]


async def _retry_if_rejected(op: Callable[[], Awaitable[Any]]) -> Any:
    """Run `op`; while its push is rejected because another instance pushed
    between our fetch and push, run it again from the new head (bounded).
    Each retry first waits a random, doubling delay: instances that lost the
    same race would otherwise retry in lockstep and collide again."""
    for i in range(_PUSH_ATTEMPTS - 1):
        try:
            return await op()
        except GitSyncError as e:
            if not e.rejected:
                raise
        await asyncio.sleep(random.uniform(0, _BACKOFF_S * 2**i))
    return await op()


async def _commit_once(ws: WorkspaceRec, stage: Stage, message: str, after: After) -> dict[str, Any]:
    """Reset the clone to the remote head and merge, `stage` a change (False:
    nothing to commit), commit and push, then `after` (the DB side). A failed
    commit or push resets the clone and raises before `after` runs, so the DB
    is only changed once the remote holds the commit. Caller holds the lock."""
    wd = await _ensure_repo(ws)
    head = await _origin_head(wd, ws)
    merged = _empty_merge()
    if head:
        await _git("reset", "--hard", head, cwd=wd)
        await _git("clean", "-fdq", cwd=wd)  # strays (a killed run, a hand edit) must not join a commit
        merged = await _merge(ws, wd, head)
    sha = None
    if await stage(wd, head) and (await _git("diff", "--cached", "--name-only", cwd=wd)).strip():
        try:
            await _git("commit", "-m", message, cwd=wd)
            await _git("push", "origin", ws.branch, cwd=wd, credential=_credential(ws))
        except GitSyncError:
            if head:
                await _git("reset", "--hard", head, cwd=wd)
            else:  # empty remote: drop the clone's unpushed first commit
                shutil.rmtree(wd)
            raise
        sha = (await _git("rev-parse", "HEAD", cwd=wd)).strip()
    await after(wd, sha is not None)
    return {"committed": sha is not None, "sha": sha, **merged, "conflicts": conflicts(ws)}


async def _user_action(ws: WorkspaceRec, stage: Stage, message: str, after: After) -> dict[str, Any]:
    """One user action: only `after(None, False)` when unsynced, else one
    locked, retried commit."""
    if not configured(ws):
        await after(None, False)
        return {"committed": False, "sha": None, **_empty_merge()}
    async with _lock(ws):
        return await _retry_if_rejected(lambda: _commit_once(ws, stage, message, after))


async def _db_or_status(op: Awaitable[Any], kind: str = "dashboard") -> Any:
    """Map the DB layer's KeyError/ValueError to 404/409."""
    try:
        return await op
    except KeyError as e:
        raise GitSyncError(f"{kind} {e.args[0]!r} not found", status=404) from e
    except ValueError as e:
        raise GitSyncError(str(e), status=409) from e


def _forget(ws: WorkspaceRec, name: str, rename_to: str | None = None) -> bool:
    """Drop `name`'s agreement and its conflict, or move the conflict to
    `rename_to`. Returns whether `name` had a conflict."""
    state = _load_state(ws)
    had = any(c["name"] == name for c in state["conflicts"])
    state["agreed"].pop(_key(name), None)
    state["conflicts"] = [
        {**c, "name": rename_to} if c["name"] == name else c
        for c in state["conflicts"]
        if c["name"] != name or rename_to
    ]
    _save_state(ws, state)
    return had


async def _check_new_name(
    ws: WorkspaceRec, name: str, old: str | None = None, wd: Path | None = None, head: str | None = None
) -> None:
    """Refuse a name new to the workspace that a repo folder can't hold
    (yamlio.name_error). `old`, a name being renamed away, doesn't count.
    Synced, `stage` calls this after the merge with the clone and its head, so
    a folder new to the repo is also refused beside one differing only by
    letter case: the merge leaves some folders out of the DB (unreadable,
    deleted here, renamed elsewhere). Unsynced, `after` calls it."""
    others = [d["name"] for d in await list_dashboards(ws.id) if d["name"] != old]
    err = name_error(name, others)
    if err is not None:
        raise GitSyncError(err[1], status=err[0])
    if wd is None or head is None:
        return
    folder = slug(name)
    folders = {p.split("/")[1] for p in await _tree_files(wd, head, "dashboards")}
    twin = next((f for f in folders - {folder, slug(old or "")} if f.lower() == folder.lower()), None)
    if folder not in folders and twin is not None:
        taken = unslug(twin) or twin
        raise GitSyncError(
            f"dashboard {taken!r} already exists in git: names must differ by more than letter case", 409
        )


async def _stage_folder(wd: Path, relpath: str, files: dict[str, str]) -> None:
    """Make `relpath` in the clone hold exactly `files`, staged."""
    fdir = wd / relpath
    if fdir.exists():
        shutil.rmtree(fdir)
    fdir.mkdir(parents=True)
    for fname, content in files.items():
        (fdir / fname).write_text(content, encoding="utf-8")
    await _git("add", "-A", "--", relpath, cwd=wd)


async def save(ws: WorkspaceRec, d: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of dashboard `d` (get_dashboard's shape)."""
    name, relpath = d["name"], dashboard_reldir(d["name"])

    async def stage(wd: Path, head: str | None) -> bool:
        await _check_new_name(ws, name, wd=wd, head=head)
        await _stage_folder(wd, relpath, dashboard_to_files(d))
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        if wd is None:
            await _check_new_name(ws, name)
        # Synced, the repo now holds exactly this content: a new commit or, unchanged, an older one.
        sha = await _last_commit(wd, "HEAD", relpath) if wd is not None else None
        await upsert_dashboard(name, d["html"], d["queries"], d.get("params"), workspace_id=ws.id, commit_sha=sha)
        if wd is not None and committed:
            await _agree(ws, wd, "HEAD", name)  # the repo now holds exactly the local copy

    return await _user_action(ws, stage, f"store dashboard {name}", after)


def _has_old_keys(ddir: Path) -> bool:
    """Whether a dashboard folder in the clone still holds `sql` / `options_sql`."""
    try:
        queries = yaml.safe_load((ddir / "queries.yaml").read_text(encoding="utf-8"))
        meta_file = ddir / "meta.yaml"
        meta = yaml.safe_load(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else None
    except (OSError, yaml.YAMLError):
        return False
    old = (queries, meta.get("params") if isinstance(meta, dict) else None)
    return upgrade(*old) != old


async def upgrade_legacy(ws: WorkspaceRec) -> dict[str, str]:
    """Rewrite each dashboard still stored with `sql` / `options_sql` under the
    new keys (queryview/migrations/upgrade_query_keys.py). Synced, only one whose row holds
    the remote's latest commit of it is rewritten, all in one commit and push: an
    older or edited copy would overwrite newer work, so it keeps its keys until
    its next Save. Returns each one's outcome: rewritten, skipped, or the error."""
    legacy = await legacy_names(ws.id)
    staged: list[dict[str, Any]] = []

    async def stage(wd: Path, head: str | None) -> bool:
        staged.clear()  # a retry after a rejected push stages again
        # Every dashboard's files are compared, not only legacy rows: a row
        # may already hold the new keys while its repo files do not.
        if head is None:
            return False
        for d in await list_dashboards_full(ws.id):  # after the merge
            relpath = dashboard_reldir(d["name"])
            if d["commit_sha"] is None or await _last_commit(wd, head, relpath) != d["commit_sha"]:
                continue
            if not _has_old_keys(wd / relpath):
                continue  # nothing to rename: a hand-formatted file is left as written
            await _stage_folder(wd, relpath, dashboard_to_files(d))
            staged.append(d)
        return bool(staged)

    async def after(wd: Path | None, committed: bool) -> None:
        if wd is None:  # unsynced: only the rows
            for name in legacy:
                cur = await get_dashboard(name, ws.id)
                if cur is not None:
                    await upsert_dashboard(name, cur["html"], cur["queries"], cur["params"], workspace_id=ws.id)
                    staged.append(cur)
            return
        if not committed:
            staged.clear()
            return
        sha = (await _git("rev-parse", "HEAD", cwd=wd)).strip()
        for d in staged:
            await upsert_dashboard(d["name"], d["html"], d["queries"], d["params"], workspace_id=ws.id, commit_sha=sha)
            await _agree(ws, wd, "HEAD", d["name"])

    try:
        await _user_action(ws, stage, "dashboards: rename sql keys to query", after)
    except GitSyncError as e:
        return dict.fromkeys(legacy, str(e))
    return {**dict.fromkeys(legacy, "skipped"), **{d["name"]: "rewritten" for d in staged}}


async def upgrade_all_legacy() -> dict[str, dict[str, str]]:
    """upgrade_legacy on every workspace, by workspace name."""
    return {w["name"]: await upgrade_legacy(await resolve(w["name"])) for w in await list_workspaces()}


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
    """A user's Rename: `git mv` the folder (when the repo has it) and rename the row."""
    src, dst = dashboard_reldir(old), dashboard_reldir(new)
    moved_matches_row = False  # set by `stage`: the moved repo copy equals the row

    # Checked here, inside the lock and after the merge, because git goes first.
    async def stage(wd: Path, head: str | None) -> bool:
        nonlocal moved_matches_row
        local = await _load_entity(ws, old)
        await _check_new_name(ws, new, old, wd, head)
        if await get_dashboard(new, ws.id) is not None:
            raise GitSyncError(f"dashboard {new!r} already exists", status=409)
        if head and await _tree_files(wd, head, dst):
            raise GitSyncError(f"dashboard {new!r} already exists in git", status=409)
        found = await _repo_entities(wd, head, src) if head else []
        if not (head and found):
            return False  # never committed: nothing for git to move
        try:
            repo = await _read_repo_entity(wd, head, src, found[0]["files"])
            moved_matches_row = dashboard_to_files(local) == dashboard_to_files(repo)
        except GitSyncError:
            pass  # a hand-edited folder still moves; it does not match the row
        (wd / dst).parent.mkdir(parents=True, exist_ok=True)
        if src.lower() == dst.lower():
            # Only the case changes: a case-insensitive filesystem refuses that
            # move, so go through a name no slug has (none starts with a dot).
            src_now = "dashboards/.renaming"
            await _git("mv", src, src_now, cwd=wd)
        else:
            src_now = src
        await _git("mv", src_now, dst, cwd=wd)  # the folder is the name: nothing to rewrite
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        if wd is None:
            await _check_new_name(ws, new, old)
        holds_row = wd is not None and committed and moved_matches_row
        sha = (await _git("rev-parse", "HEAD", cwd=wd)).strip() if holds_row else None
        await _db_or_status(rename_dashboard(old, new, workspace_id=ws.id, commit_sha=sha))
        # A conflict stays one: leaving `new` unagreed makes the next merge report it again.
        if wd is not None and not _forget(ws, old, rename_to=new) and committed:
            await _agree(ws, wd, "HEAD", new)

    return await _user_action(ws, stage, f"rename dashboard {old} → {new}", after)


async def delete(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    """A user's Delete: `git rm` the folder (when the repo has it) and remove the row."""
    relpath = dashboard_reldir(name)

    async def stage(wd: Path, head: str | None) -> bool:
        await _load_entity(ws, name)
        if not (head and await _tree_files(wd, head, relpath)):
            return False
        await _git("rm", "-r", "-q", "--", relpath, cwd=wd)
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        await _db_or_status(delete_dashboard(name, workspace_id=ws.id))
        if wd is not None:
            _forget(ws, name)

    return await _user_action(ws, stage, f"delete dashboard {name}", after)


async def _load_kind(ws: WorkspaceRec, k: _FolderKind, name: str) -> None:
    if await k.get(name, ws.id) is None:
        raise GitSyncError(f"{k.label} {name!r} not found", status=404)


async def _save_folder(
    ws: WorkspaceRec, k: _FolderKind, name: str, files: dict[str, str], upsert: Callable[[], Awaitable[None]]
) -> dict[str, Any]:
    """A user's Save of `name`, a `k` whose folder holds `files`; `upsert` writes the row."""
    relpath = k.reldir(name)

    async def stage(wd: Path, head: str | None) -> bool:
        await _stage_folder(wd, relpath, files)
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        await upsert()
        if wd is not None and committed:
            await _agree_kind(ws, wd, "HEAD", k, name)

    return await _user_action(ws, stage, f"store {k.label} {name}", after)


async def _rename_folder(ws: WorkspaceRec, k: _FolderKind, old: str, new: str) -> dict[str, Any]:
    """A user's Rename of a `k`: `git mv` its folder (when the repo has it)."""
    src, dst = k.reldir(old), k.reldir(new)

    async def stage(wd: Path, head: str | None) -> bool:
        await _load_kind(ws, k, old)
        if await k.get(new, ws.id) is not None or (head and await _tree_files(wd, head, dst)):
            raise GitSyncError(f"{k.label} {new!r} already exists", status=409)
        if not (head and await _tree_files(wd, head, src)):
            return False
        await _git("mv", src, dst, cwd=wd)
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        await _db_or_status(k.rename(old, new, workspace_id=ws.id), k.label)
        if wd is not None:
            _drop_agreed(ws, k.key(old))
            if committed:
                await _agree_kind(ws, wd, "HEAD", k, new)

    return await _user_action(ws, stage, f"rename {k.label} {old} → {new}", after)


async def _delete_folder(ws: WorkspaceRec, k: _FolderKind, name: str) -> dict[str, Any]:
    """A user's Delete of a `k`: `git rm` its folder (when the repo has it)."""
    relpath = k.reldir(name)

    async def stage(wd: Path, head: str | None) -> bool:
        await _load_kind(ws, k, name)
        if not (head and await _tree_files(wd, head, relpath)):
            return False
        await _git("rm", "-r", "-q", "--", relpath, cwd=wd)
        return True

    async def after(wd: Path | None, committed: bool) -> None:
        await _db_or_status(k.delete(name, workspace_id=ws.id), k.label)
        if wd is not None:
            _drop_agreed(ws, k.key(name))

    return await _user_action(ws, stage, f"delete {k.label} {name}", after)


async def save_hook(ws: WorkspaceRec, h: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of hook `h` ({name, script, every, env}, already checked)."""
    upsert = functools.partial(hooks.upsert_hook, h["name"], h["script"], h["every"], h["env"], workspace_id=ws.id)
    return await _save_folder(ws, _HOOK, h["name"], hook_to_files(h), upsert)


async def rename_hook(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    return await _rename_folder(ws, _HOOK, old, new)


async def delete_hook(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    return await _delete_folder(ws, _HOOK, name)


async def save_script(ws: WorkspaceRec, s: dict[str, Any]) -> dict[str, Any]:
    """A user's Save of script `s` ({name, script}, already checked)."""
    upsert = functools.partial(saved_scripts.upsert_script, s["name"], s["script"], workspace_id=ws.id)
    return await _save_folder(ws, _SCRIPT, s["name"], {"script.sql": s["script"]}, upsert)


async def rename_script(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    return await _rename_folder(ws, _SCRIPT, old, new)


async def delete_script(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    return await _delete_folder(ws, _SCRIPT, name)


async def history(
    ws: WorkspaceRec,
    kind: str,
    name: str,
    before: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Commits touching the entity's path, newest first. `before=<sha>` pages
    strictly older commits. Reads objects only — never touches the working tree."""
    _check_kind(kind)
    _require_remote(ws)
    async with _lock(ws):
        wd = await _ensure_repo(ws)
        head = await _origin_head(wd, ws)
        if head is None:
            return {"revisions": [], "has_more": False}
        await _merge(ws, wd, head)
        start = head
        if before:
            try:
                await _git("rev-parse", "--verify", "--quiet", f"{before}^{{commit}}", cwd=wd)
            except GitSyncError as e:
                raise GitSyncError(f"unknown revision {before!r}", status=404) from e
            try:
                await _git("rev-parse", "--verify", "--quiet", f"{before}^", cwd=wd)
            except GitSyncError:
                # `before` is the oldest commit: <sha>^ doesn't resolve.
                return {"revisions": [], "has_more": False}
            start = f"{before}^"
        out = await _git(
            "log",
            f"--max-count={limit + 1}",
            "--format=%H%x1f%ct%x1f%s",
            start,
            "--",
            dashboard_reldir(name),
            cwd=wd,
        )
    revisions = []
    for line in out.splitlines():
        sha, ct, subject = line.split("\x1f", 2)
        revisions.append({"sha": sha, "date": int(ct) * 1000, "message": subject})
    return {"revisions": revisions[:limit], "has_more": len(revisions) > limit}


async def restore(ws: WorkspaceRec, kind: str, name: str, ref: str | None = None) -> dict[str, Any]:
    """Overwrite the local DB row with the entity's content at `ref` (default:
    the remote branch head). Reads via `git show` — HEAD never moves, history
    is never rewritten. Parses fully before writing, so the DB row is either
    untouched or fully replaced."""
    _check_kind(kind)
    _require_remote(ws)
    relpath = dashboard_reldir(name)
    async with _lock(ws):
        wd = await _ensure_repo(ws)
        head = await _origin_head(wd, ws)
        resolved = await _resolve_ref(wd, ref) if ref and ref != "HEAD" else head
        if resolved is None:
            raise GitSyncError(f"{kind} {name!r} not found in git", status=404)
        merged = await _merge(ws, wd, head) if head else _empty_merge()
        await _check_new_name(ws, name)  # a restore can bring a name back
        # Both required files or nothing: a dir missing one is a hand edit,
        # and restoring the rest would leave a truncated dashboard.
        try:
            tree = await _tree_files(wd, resolved, relpath)
        except GitSyncError:
            tree = {}
        present = [f for f in DASHBOARD_FILES if f"{relpath}/{f}" in tree]
        missing = [f for f in _REQUIRED_FILES if f not in present]
        if missing:
            what = f"is missing {missing[0]}" if tree else "not found"
            raise GitSyncError(f"dashboard {name!r} {what} at {resolved}", status=404)
        data = await _read_repo_entity(wd, resolved, relpath, present)
        sha = await _last_commit(wd, resolved, relpath)

    # DB upsert happens outside the git lock — it doesn't touch the workdir.
    await upsert_dashboard(
        data["name"],
        data["html"],
        data["queries"],
        data["params"],
        workspace_id=ws.id,
        commit_sha=sha,
    )
    # Taking a revision on purpose settles any conflict with the repo's head.
    if head:
        async with _lock(ws):
            await _agree(ws, wd, head, name)
    merged["conflicts"] = conflicts(ws)
    return {"restored": True, "sha": resolved, **merged}
