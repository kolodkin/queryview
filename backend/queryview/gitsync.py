"""Git for a workspace's folder (docs/specs/gitsync.md). A workspace's
dashboards, hooks and scripts are files in its folder; the stores read and
write them. This module is what git adds when the folder is a repo. The
viewer server reads a remote's branch head through the tree readers here."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

import yaml

from . import connect, hooks, itemfiles, saved_scripts, workspaces, yamlio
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


async def _git(
    *args: str,
    cwd: Path | None = None,
    credential: tuple[str, str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> str:
    """Run one git command, never interactively: stdin is closed and any prompt
    (terminal, SSH passphrase, unknown host) becomes a failure rather than a
    blocked request. A credential, when passed, arrives via the environment."""
    env = {**os.environ, **(extra_env or {})}
    env["GIT_TERMINAL_PROMPT"] = "0"
    # A status must not hold index.lock: a save, or the user's own git, would fail on it.
    env["GIT_OPTIONAL_LOCKS"] = "0"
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
    # --prune: after the remote changed, the old one's branches no longer stand for it.
    await _git("fetch", "--prune", "origin", cwd=wd, credential=_credential(ws))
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


async def _repo_entities(wd: Path, ref: str, prefix: str = "") -> list[dict[str, Any]]:
    """The dashboards in the tree at `ref`, under the folder `prefix` (ending
    in `/`) when given, each with the files it has and an id that changes
    whenever any of them does. Anything else in the repo is ignored."""
    files = await _tree_files(wd, ref)
    found = []
    for fpath in files:
        parts = fpath.removeprefix(prefix).split("/")
        if fpath.startswith(prefix) and len(parts) == 3 and parts[0] == "dashboards" and parts[2] == "queries.yaml":
            ddir = f"{prefix}dashboards/{parts[1]}"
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


# --- The folder as a repo ----------------------------------------------------


async def is_repo(ws: WorkspaceRec) -> bool:
    """Whether the workspace's folder is the top of a git work tree."""
    root = workspaces.root(ws)
    if not (root / ".git").exists():
        return False
    try:
        top = (await _git("rev-parse", "--show-toplevel", cwd=root)).strip()
    except GitSyncError:
        return False
    return Path(top).resolve() == root.resolve()


async def _git_dir(root: Path) -> Path:
    return Path((await _git("rev-parse", "--absolute-git-dir", cwd=root)).strip())


async def busy_error(ws: WorkspaceRec) -> str | None:
    """Why nothing can be committed in the folder now (a merge or rebase is
    open), or None. None for a plain folder."""
    if not await is_repo(ws):
        return None
    root = workspaces.root(ws)
    git_dir = await _git_dir(root)
    if (git_dir / "MERGE_HEAD").exists():
        return f"a git merge is open in {root}: resolve or cancel it first"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return f"a git rebase is open in {root}: finish it first"
    return None


def _rel(ws: WorkspaceRec, reldir: str) -> str:
    """An item's folder as git sees it: under the workspace's subfolder."""
    return f"{ws.subfolder.strip('/')}/{reldir}" if ws.subfolder else reldir


_KINDS = {"dashboards": "dashboard", "hooks": "hook", "scripts": "script"}


def _items(ws: WorkspaceRec, paths: list[str]) -> list[dict[str, str]]:
    """The items the repo paths belong to, each once, ordered by kind and name."""
    prefix = _rel(ws, "")
    found = set()
    for path in paths:
        parts = path.removeprefix(prefix).split("/")
        if path.startswith(prefix) and len(parts) >= 3 and parts[0] in _KINDS:
            name = (unslug(parts[1]) or parts[1]) if parts[0] == "dashboards" else parts[1]
            found.add((_KINDS[parts[0]], name))
    return [{"kind": kind, "name": name} for kind, name in sorted(found)]


def _item_dirs(ws: WorkspaceRec) -> list[str]:
    return [_rel(ws, kind) for kind in _KINDS]


async def _changed_paths(ws: WorkspaceRec, *paths: str) -> list[str]:
    """The paths under `paths` that differ from HEAD, untracked ones included."""
    out = await _git(
        "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", *paths, cwd=workspaces.root(ws)
    )
    return [entry[3:] for entry in out.split("\0") if entry]


async def status(ws: WorkspaceRec) -> dict[str, Any]:
    """What git says of the workspace's folder (docs/specs/gitsync.md, "Status")."""
    root = workspaces.root(ws)
    out: dict[str, Any] = {
        "repo": await is_repo(ws),
        "remote": bool(ws.remote),
        "path": str(root),
        "ahead": 0,
        "merging": False,
        "conflicts": [],
        "changed": [],
        "error": workspaces.gone_error(ws),
    }
    if not out["repo"]:
        return out
    out["merging"] = (await _git_dir(root) / "MERGE_HEAD").exists()
    out["ahead"] = await _ahead(ws, root)
    unmerged = (await _git("diff", "--name-only", "--diff-filter=U", "-z", cwd=root)).split("\0")
    out["conflicts"] = _items(ws, [p for p in unmerged if p])
    out["changed"] = [i for i in _items(ws, await _changed_paths(ws, *_item_dirs(ws))) if i not in out["conflicts"]]
    return out


async def _identity(root: Path) -> dict[str, str]:
    """The environment that signs a commit as queryview when the repo names
    nobody: nothing is written to its config."""
    try:
        if (await _git("config", "user.email", cwd=root)).strip():
            return {}
    except GitSyncError:
        pass
    who = {"NAME": "queryview", "EMAIL": "queryview@localhost"}
    return {f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER") for k, v in who.items()}


_LOCK_WAIT = 2.0  # seconds a commit waits for git's index lock


async def _commit(ws: WorkspaceRec, message: str, *reldirs: str) -> dict[str, Any]:
    """Commit the item folders `reldirs`, and nothing else: what the user
    staged stays staged, their other edits stay edits. Nothing changed, or a
    plain folder, makes no commit. A commit git refuses (a hook, signing) is a
    409 with git's message; the files stay as written."""
    if not await is_repo(ws):
        return dict(_NOT_COMMITTED)
    root, paths = workspaces.root(ws), [_rel(ws, d) for d in reldirs]
    if not await _changed_paths(ws, *paths):
        return dict(_NOT_COMMITTED)
    known = [p for p in paths if (root / p).exists() or await _git("ls-files", "--", p, cwd=root)]
    identity, give_up = await _identity(root), time.monotonic() + _LOCK_WAIT
    while True:
        try:
            await _git("add", "-A", "--", *known, cwd=root)
            await _git("commit", "-q", "--only", "-m", message, "--", *known, cwd=root, extra_env=identity)
            break
        except GitSyncError as e:
            # The user's own git holds the index for an instant: wait it out.
            if "index.lock" not in str(e) or time.monotonic() >= give_up:
                raise GitSyncError(str(e), status=409) from e
            await asyncio.sleep(0.1)
    return {"committed": True, "sha": (await _git("rev-parse", "HEAD", cwd=root)).strip()}


# --- Operations ------------------------------------------------------------
# A user's Save, Rename or Delete changes the item's files and, in a repo,
# commits them. Nothing here fetches or pushes.

_NOT_COMMITTED: dict[str, Any] = {"committed": False, "sha": None}
ANY_REV = "*"  # a save that does not say which version it edited


async def _store(op: Awaitable[Any], kind: str = "dashboard") -> Any:
    """Map the store's KeyError/ValueError to 404/409."""
    try:
        return await op
    except KeyError as e:
        raise GitSyncError(f"{kind} {e.args[0]!r} not found", status=404) from e
    except ValueError as e:
        raise GitSyncError(str(e), status=409) from e


async def _ready(ws: WorkspaceRec) -> None:
    """Refuse a change while the folder is mid-merge or mid-rebase."""
    if why := await busy_error(ws):
        raise GitSyncError(why, status=409)


async def import_text(ws: WorkspaceRec, text: str) -> dict[str, Any]:
    """yamlio.import_text as a change to the folder: one at a time, and none
    while a merge is open. The files are written, not committed."""
    async with _lock(ws):
        await _ready(ws)
        return await yamlio.import_text(text, ws.id)


def _rev(ws: WorkspaceRec, reldir: str, files: tuple[str, ...]) -> str | None:
    return itemfiles.rev(workspaces.items_dir(ws) / reldir, files)


def _check_rev(ws: WorkspaceRec, reldir: str, files: tuple[str, ...], rev: str | None) -> None:
    """Refuse a save of an item whose files changed since the tab loaded them
    (`rev`: what it loaded, None for a new item)."""
    if rev != ANY_REV and rev != _rev(ws, reldir, files):
        raise GitSyncError("changed on disk, reload", status=409)


async def _check_new_name(ws: WorkspaceRec, name: str, old: str | None = None) -> None:
    """Refuse a name new to the workspace that a folder can't hold
    (itemfiles.name_error). `old`, a name being renamed away, doesn't count."""
    others = [d["name"] for d in await list_dashboards(ws.id) if d["name"] != old]
    err = name_error(name, others)
    if err is not None:
        raise GitSyncError(err[1], status=err[0])


async def save(ws: WorkspaceRec, d: dict[str, Any], rev: str | None = ANY_REV) -> dict[str, Any]:
    """A user's Save of dashboard `d` (get_dashboard's shape)."""
    reldir = dashboard_reldir(d["name"])
    async with _lock(ws):
        await _ready(ws)
        _check_rev(ws, reldir, DASHBOARD_FILES, rev)
        await _check_new_name(ws, d["name"])
        await _store(upsert_dashboard(d["name"], d["html"], d["queries"], d.get("params"), workspace_id=ws.id))
        return {**await _commit(ws, f"store dashboard {d['name']}", reldir), "rev": _rev(ws, reldir, DASHBOARD_FILES)}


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
    rev: str | None = ANY_REV,
) -> tuple[bool, dict[str, Any], str]:
    """The user's Save, then (with `session_id`) a push to that live browser
    session. Returns (pushed, save's result, message). The push is best-effort: an
    unknown/inactive session leaves it saved with pushed=False."""
    saved = await save(ws, {"name": name, "html": html, "queries": queries, "params": params or []}, rev)
    if session_id:
        ok, message = await connect.push(session_id, _dashboard_event(name, html, queries, params))
        return ok, saved, message
    return False, saved, "persisted"


async def rename(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    """A user's Rename of a dashboard: its folder moves, in one commit."""
    async with _lock(ws):
        await _ready(ws)
        if await dashboard_exists(old, ws.id):
            await _check_new_name(ws, new, old)
        await _store(rename_dashboard(old, new, workspace_id=ws.id))
        return await _commit(ws, f"rename dashboard {old} → {new}", dashboard_reldir(old), dashboard_reldir(new))


async def delete(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    """A user's Delete of a dashboard: its folder goes, in one commit."""
    async with _lock(ws):
        await _ready(ws)
        await _store(delete_dashboard(name, workspace_id=ws.id))
        return await _commit(ws, f"delete dashboard {name}", dashboard_reldir(name))


async def save_hook(ws: WorkspaceRec, h: dict[str, Any], rev: str | None = ANY_REV) -> dict[str, Any]:
    """A user's Save of hook `h` ({name, script, every, env}, already checked)."""
    reldir = hooks.hook_reldir(h["name"])
    async with _lock(ws):
        await _ready(ws)
        _check_rev(ws, reldir, hooks.HOOK_FILES, rev)
        await _store(hooks.upsert_hook(h["name"], h["script"], h["every"], h["env"], workspace_id=ws.id), "hook")
        return {**await _commit(ws, f"store hook {h['name']}", reldir), "rev": _rev(ws, reldir, hooks.HOOK_FILES)}


async def rename_hook(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    async with _lock(ws):
        await _ready(ws)
        await _store(hooks.rename_hook(old, new, workspace_id=ws.id), "hook")
        return await _commit(ws, f"rename hook {old} → {new}", hooks.hook_reldir(old), hooks.hook_reldir(new))


async def delete_hook(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    async with _lock(ws):
        await _ready(ws)
        await _store(hooks.delete_hook(name, workspace_id=ws.id), "hook")
        return await _commit(ws, f"delete hook {name}", hooks.hook_reldir(name))


async def save_script(ws: WorkspaceRec, s: dict[str, Any], rev: str | None = ANY_REV) -> dict[str, Any]:
    """A user's Save of script `s` ({name, script}, already checked)."""
    reldir = saved_scripts.script_reldir(s["name"])
    async with _lock(ws):
        await _ready(ws)
        _check_rev(ws, reldir, saved_scripts.SCRIPT_FILES, rev)
        await _store(saved_scripts.upsert_script(s["name"], s["script"], workspace_id=ws.id), "script")
        commit = await _commit(ws, f"store script {s['name']}", reldir)
        return {**commit, "rev": _rev(ws, reldir, saved_scripts.SCRIPT_FILES)}


async def rename_script(ws: WorkspaceRec, old: str, new: str) -> dict[str, Any]:
    async with _lock(ws):
        await _ready(ws)
        await _store(saved_scripts.rename_script(old, new, workspace_id=ws.id), "script")
        reldir = saved_scripts.script_reldir
        return await _commit(ws, f"rename script {old} → {new}", reldir(old), reldir(new))


async def delete_script(ws: WorkspaceRec, name: str) -> dict[str, Any]:
    async with _lock(ws):
        await _ready(ws)
        await _store(saved_scripts.delete_script(name, workspace_id=ws.id), "script")
        return await _commit(ws, f"delete script {name}", saved_scripts.script_reldir(name))


# --- Sync --------------------------------------------------------------------
# Fetch, merge the remote's branch, push: the whole folder, in QueryView's own
# folder only. A merge that conflicts is left open for the user or their
# agent; nothing here resets, cleans or switches a branch.


def _named(items: list[dict[str, str]]) -> str:
    return ", ".join(f"{i['kind']} {i['name']}" for i in items)


async def _head(root: Path) -> str | None:
    try:
        return (await _git("rev-parse", "--verify", "--quiet", "HEAD", cwd=root)).strip()
    except GitSyncError:
        return None


async def _ahead(ws: WorkspaceRec, root: Path) -> int:
    """How many commits a Sync would push."""
    if not ws.remote or ws.local_path or not await _head(root):
        return 0
    try:
        await _git("rev-parse", "--verify", "--quiet", f"origin/{ws.branch}", cwd=root)
        span = f"origin/{ws.branch}..HEAD"
    except GitSyncError:
        span = "HEAD"  # nothing fetched yet: every commit waits
    return int((await _git("rev-list", "--count", span, cwd=root)).strip())


async def _sync(ws: WorkspaceRec, attach: bool) -> dict[str, Any]:
    if ws.local_path:
        raise GitSyncError(f"{ws.local_path} is a folder of yours: pull and push it with git there", status=409)
    remote, cred = split_credential(_require_remote(ws))
    root = workspaces.root(ws)
    async with _lock(ws):
        if not await is_repo(ws):
            attach = True
            root.mkdir(parents=True, exist_ok=True)
            await _git("init", "-q", "-b", ws.branch, str(root))
        try:
            origin = (await _git("remote", "get-url", "origin", cwd=root)).strip()
        except GitSyncError:
            origin = None
        if origin != remote:
            await _git("remote", "set-url" if origin else "add", "origin", remote, cwd=root)
        await _ready(ws)
        if attach:
            await _commit(ws, "import workspace", *_KINDS)
        elif changed := _items(ws, await _changed_paths(ws, *_item_dirs(ws))):
            raise GitSyncError(f"uncommitted changes in {_named(changed)}: save or discard them first", status=409)
        theirs, before, merged = await _origin_head(root, ws), await _head(root), False
        if theirs:
            # Only entering a remote joins two histories that share no commit:
            # a sync refuses one, so a wrong repo is not merged in and pushed to.
            join = ("--allow-unrelated-histories",) if attach else ()
            try:
                await _git("merge", "-q", "--no-edit", *join, theirs, cwd=root, extra_env=await _identity(root))
            except GitSyncError as e:
                if "unrelated histories" in str(e):
                    raise GitSyncError(
                        f"the remote's {ws.branch} shares no history with this workspace: "
                        "enter the remote again to join them",
                        status=409,
                    ) from e
                if not (await _git_dir(root) / "MERGE_HEAD").exists():
                    raise GitSyncError(str(e), status=409) from e  # git refused to start the merge
                return {"merged": False, "pushed": False, "conflicts": (await status(ws))["conflicts"]}
            merged = await _head(root) != before
        pushed = False
        if await _ahead(ws, root):
            await _git("push", "-q", "origin", f"HEAD:refs/heads/{ws.branch}", cwd=root, credential=cred)
            await _git("fetch", "-q", "origin", cwd=root, credential=cred)  # origin/<branch> now names what was pushed
            pushed = True
        return {"merged": merged, "pushed": pushed, "conflicts": []}


async def sync(ws: WorkspaceRec) -> dict[str, Any]:
    """The workspace panel's Sync (docs/specs/gitsync.md, "Sync")."""
    return await _sync(ws, attach=False)


async def attach_remote(ws: WorkspaceRec) -> dict[str, Any]:
    """A remote was set or changed: make the folder a repo if it is none,
    commit what it holds, then sync."""
    return await _sync(ws, attach=True)


async def cancel_sync(ws: WorkspaceRec) -> None:
    """Abort the open merge: the files are as before the Sync."""
    root = workspaces.root(ws)
    if ws.local_path:  # QueryView never syncs it, so a merge open there is the user's own
        raise GitSyncError(f"the merge in {ws.local_path} is yours: finish or abort it with git there", status=409)
    async with _lock(ws):
        if not await is_repo(ws) or not (await _git_dir(root) / "MERGE_HEAD").exists():
            raise GitSyncError("no sync is open", status=409)
        await _git("merge", "--abort", cwd=root)


# --- History and restore (dashboards) ----------------------------------------
# Both read the folder's own repo at what is checked out: nothing is fetched.


def _check_kind(kind: str) -> None:
    if kind != "dashboard":
        raise GitSyncError(f"unknown kind {kind!r}: history and restore are for dashboards", status=400)


async def _require_repo(ws: WorkspaceRec) -> Path:
    if not await is_repo(ws):
        raise GitSyncError(f"{workspaces.root(ws)} is not a git repo: it has no history", status=409)
    return workspaces.root(ws)


async def _commit_of(root: Path, ref: str) -> str | None:
    try:
        return (await _git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=root)).strip()
    except GitSyncError:
        return None


async def history(ws: WorkspaceRec, kind: str, name: str, before: str | None = None, limit: int = 10) -> dict[str, Any]:
    """The commits touching the dashboard's folder, newest first. `before=<sha>`
    pages strictly older ones."""
    _check_kind(kind)
    root = await _require_repo(ws)
    start = "HEAD"
    if before:
        if not await _commit_of(root, before):
            raise GitSyncError(f"unknown revision {before!r}", status=404)
        start = f"{before}^"
    if not await _commit_of(root, start):  # no commit yet, or `before` is the oldest
        return {"revisions": [], "has_more": False}
    out = await _git(
        "log",
        f"--max-count={limit + 1}",
        "--format=%H%x1f%ct%x1f%s",
        start,
        "--",
        _rel(ws, dashboard_reldir(name)),
        cwd=root,
    )
    revisions = []
    for line in out.splitlines():
        sha, ct, subject = line.split("\x1f", 2)
        revisions.append({"sha": sha, "date": int(ct) * 1000, "message": subject})
    return {"revisions": revisions[:limit], "has_more": len(revisions) > limit}


async def restore(ws: WorkspaceRec, kind: str, name: str, ref: str | None = None) -> dict[str, Any]:
    """Overwrite the dashboard's files with those at `ref` (default: HEAD). No
    commit is made and HEAD never moves: a later Save commits the result.
    Parsed fully before anything is written."""
    _check_kind(kind)
    root = await _require_repo(ws)
    relpath = _rel(ws, dashboard_reldir(name))
    async with _lock(ws):
        await _ready(ws)
        sha = await _commit_of(root, ref or "HEAD")
        tree = await _tree_files(root, sha, relpath) if sha else {}
        present = [f for f in DASHBOARD_FILES if f"{relpath}/{f}" in tree]
        # Both required files or nothing: a folder missing one is a hand edit,
        # and restoring the rest would leave a truncated dashboard.
        if not sha or (missing := [f for f in _REQUIRED_FILES if f not in present]):
            what = f"is missing {missing[0]}" if tree else "not found"
            raise GitSyncError(f"dashboard {name!r} {what} at {ref or 'HEAD'}", status=404)
        data = await _read_repo_entity(root, sha, relpath, present)
        await _check_new_name(ws, name)  # a restore can bring a name back
        await _store(upsert_dashboard(name, data["html"], data["queries"], data["params"], workspace_id=ws.id))
    return {"restored": True, "sha": sha}
