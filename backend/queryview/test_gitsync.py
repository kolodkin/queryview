"""Git sync: serializer round-trips (dashboards <-> repo files) and, in later
tests, store/history/restore against a local bare repo (no network)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from queryview import gitsync, hooks, saved_scripts, workspaces
from queryview.dashboard_entries import Entry
from queryview.dashboards import delete_dashboard, get_dashboard, legacy_names, upsert_dashboard
from queryview.gitsync import (
    _REQUIRED_FILES,
    GitSyncError,
    dashboard_from_files,
    dashboard_reldir,
    dashboard_to_files,
)


def _run(coro):
    return asyncio.run(coro)


# req: gitsync, layout, folder name, encoded
def test_relpaths():
    assert dashboard_reldir("sales/eu") == "dashboards/sales%2Feu"


# req: gitsync, layout, files
def test_dashboard_files_round_trip():
    d = {
        "name": "sales",
        "html": "<html>\n<body>hi — ünicode</body>\n</html>",
        "queries": {"revenue": "SELECT 1", "multi": "SELECT a\nFROM b"},
        "params": [],
    }
    files = dashboard_to_files(d)
    assert set(files) == {"dashboard.html", "queries.yaml"}  # the folder holds the name
    assert files["dashboard.html"] == d["html"]  # verbatim
    assert dashboard_from_files(files) == {**d, "name": None}


# req: gitsync, layout, broken folder, malformed
def test_dashboard_from_files_rejects_malformed_meta():
    with pytest.raises(GitSyncError):
        dashboard_from_files({"meta.yaml": "params: [", "dashboard.html": "", "queries.yaml": ""})


# The git_env fixture (bare repo + redirected clone base) lives in conftest.py.


def _default_ws_id() -> int:
    from queryview.workspaces import DEFAULT_WORKSPACE, resolve

    return _run(resolve(DEFAULT_WORKSPACE)).id


def _default_ws():
    """The default workspace, re-resolved so per-test remote changes are seen."""
    from queryview.workspaces import DEFAULT_WORKSPACE, resolve

    return _run(resolve(DEFAULT_WORKSPACE))


def _remote_log(remote) -> str:
    return subprocess.run(
        ["git", "log", "--format=%H %s", "main"],
        cwd=remote,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _save(name: str, html: str, ws_id: int | None = None) -> None:
    from queryview.dashboards import upsert_dashboard

    _run(upsert_dashboard(name, html, {"q": "SELECT 1"}, workspace_id=ws_id or _default_ws_id()))


async def _astore(ws, name: str) -> dict:
    """Commit the saved row the way a user's Save does."""
    d = await get_dashboard(name, ws.id)
    assert d is not None
    return await gitsync.save(ws, d)


def _html(name: str, ws_id: int | None = None) -> str | None:
    from queryview.dashboards import get_dashboard

    d = _run(get_dashboard(name, ws_id or _default_ws_id()))
    return d["html"] if d else None


# req: gitsync, restore, api
@pytest.mark.parametrize("kind", ["dashbord", "query"])
def test_unknown_kind_is_400(kind):
    """Dashboards are the only kind; the removed 'query' kind is refused too."""
    for op in (gitsync.history, gitsync.restore):
        with pytest.raises(GitSyncError) as e:
            _run(op(_default_ws(), kind, "x"))
        assert e.value.status == 400
        assert "kind" in str(e.value)


# req: gitsync, commit, dashboard, own folder
def test_store_commits_and_pushes(git_env):
    _save("gs top", "<html>1</html>")
    r = _run(_astore(_default_ws(), "gs top"))
    assert r["committed"] is True and r["sha"]
    log = _remote_log(git_env)
    assert r["sha"] in log
    assert "store dashboard gs top" in log


# req: gitsync, commit, dashboard, unchanged
def test_store_no_change_makes_no_commit(git_env):
    _save("gs same", "<html>2</html>")
    r1 = _run(_astore(_default_ws(), "gs same"))
    r2 = _run(_astore(_default_ws(), "gs same"))
    assert r1["committed"] is True
    assert (r2["committed"], r2["sha"]) == (False, None)
    assert _remote_log(git_env).count("\n") == 1  # exactly one commit


# req: gitsync, commit, dashboard, own folder
# req: gitsync, layout, files
def test_store_dashboard_touches_only_its_dir(git_env):
    from queryview.dashboards import upsert_dashboard

    _run(upsert_dashboard("gs dash", "<html>v1</html>", {"q": "SELECT 1"}, workspace_id=_default_ws_id()))
    r = _run(_astore(_default_ws(), "gs dash"))
    assert r["committed"] is True
    out = subprocess.run(
        ["git", "show", "--name-only", "--format=", r["sha"]],
        cwd=git_env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    files = [line for line in out.splitlines() if line.strip()]
    assert files and all(f.startswith("dashboards/gs dash/") for f in files)
    assert set(files) == {"dashboards/gs dash/dashboard.html", "dashboards/gs dash/queries.yaml"}


# req: gitsync, commit, failed, rolled back
def test_store_unreachable_remote_raises_without_init(tmp_path, clone_base):
    from queryview.workspaces import DEFAULT_WORKSPACE, update_workspace

    _run(update_workspace(DEFAULT_WORKSPACE, remote=str(tmp_path / "does-not-exist.git")))
    try:
        _save("gs unreachable", "<html>1</html>")
        ws = _default_ws()
        with pytest.raises(GitSyncError) as e:
            _run(_astore(ws, "gs unreachable"))
        assert e.value.status == 502
        # No spurious local repo in this workspace's clone dir.
        assert not (clone_base / str(ws.id) / ".git").exists()
    finally:
        _run(update_workspace(DEFAULT_WORKSPACE, remote=None))


def _clone_head() -> str:
    wd = gitsync._clone_base() / str(_default_ws_id())
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=wd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _store_versions(name: str, htmls: list[str]) -> list[str]:
    """Save+store the dashboard once per HTML; returns the commit shas in order."""
    shas = []
    for html in htmls:
        _save(name, html)
        shas.append(_run(_astore(_default_ws(), name))["sha"])
    return shas


# req: gitsync, restore, list, own
def test_history_pages_newest_first(git_env):
    shas = _store_versions("gs hist", ["<p>1</p>", "<p>2</p>", "<p>3</p>"])
    page1 = _run(gitsync.history(_default_ws(), "dashboard", "gs hist", limit=2))
    assert [r["sha"] for r in page1["revisions"]] == [shas[2], shas[1]]
    assert page1["has_more"] is True
    assert all(isinstance(r["date"], int) and r["message"] for r in page1["revisions"])
    page2 = _run(gitsync.history(_default_ws(), "dashboard", "gs hist", before=shas[1], limit=2))
    assert [r["sha"] for r in page2["revisions"]] == [shas[0]]
    assert page2["has_more"] is False
    # Paging past the oldest commit yields an empty page, not an error.
    page3 = _run(gitsync.history(_default_ws(), "dashboard", "gs hist", before=shas[0], limit=2))
    assert page3 == {"revisions": [], "has_more": False}


# req: gitsync, restore, list, unknown
def test_history_garbage_before_is_404(git_env):
    _store_versions("gs badbefore", ["<p>1</p>"])
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.history(_default_ws(), "dashboard", "gs badbefore", before="not-a-sha"))
    assert e.value.status == 404


# req: gitsync, restore, list, own
def test_history_only_sees_own_entity(git_env):
    _store_versions("gs mine", ["<p>1</p>"])
    _store_versions("gs other", ["<p>9</p>"])
    h = _run(gitsync.history(_default_ws(), "dashboard", "gs mine"))
    assert len(h["revisions"]) == 1


# req: gitsync, restore, pick, head
def test_restore_old_version_overwrites_db_without_moving_head(git_env):
    shas = _store_versions("gs restore", ["<p>1</p>", "<p>2</p>"])
    head_before = _clone_head()
    r = _run(gitsync.restore(_default_ws(), "dashboard", "gs restore", ref=shas[0]))
    assert r["restored"] is True
    assert _html("gs restore") == "<p>1</p>"
    assert _clone_head() == head_before  # HEAD never moves


# req: gitsync, restore, pick, head
def test_restore_default_ref_is_remote_head(git_env):
    _store_versions("gs latest", ["<p>1</p>", "<p>2</p>"])
    _save("gs latest", "<p>999</p>")  # local drift
    _run(gitsync.restore(_default_ws(), "dashboard", "gs latest"))
    assert _html("gs latest") == "<p>2</p>"


# req: gitsync, restore, pick, head
def test_restore_dashboard_round_trip(git_env):
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs rdash", "<html>v1</html>", {"q": "SELECT 1"}, workspace_id=_default_ws_id()))
    sha = _run(_astore(_default_ws(), "gs rdash"))["sha"]
    _run(upsert_dashboard("gs rdash", "<html>v2</html>", {"q": "SELECT 2"}, workspace_id=_default_ws_id()))
    _run(gitsync.restore(_default_ws(), "dashboard", "gs rdash"))
    d = _run(get_dashboard("gs rdash", _default_ws_id()))
    assert d == {
        "name": "gs rdash",
        "html": "<html>v1</html>",
        "queries": {"q": "SELECT 1"},
        "params": [],
        "commit_sha": sha,
    }


def _sha(name: str, ws_id: int | None = None) -> str | None:
    d = _run(get_dashboard(name, ws_id or _default_ws_id()))
    assert d is not None
    return d["commit_sha"]


# req: gitsync, status, commit sha
# req: gitsync, status, commit sha, set
def test_commit_sha_follows_the_content_the_row_holds(git_env):
    """Save, a no-op Save, Restore and a plain edit each leave the row's commit_sha right."""
    shas = _store_versions("gs sha", ["<p>1</p>", "<p>2</p>"])
    assert _sha("gs sha") == shas[1]
    _store_versions("gs sha other", ["<p>x</p>"])  # an unrelated commit doesn't move it
    assert _run(_astore(_default_ws(), "gs sha"))["committed"] is False
    assert _sha("gs sha") == shas[1]
    _run(gitsync.restore(_default_ws(), "dashboard", "gs sha", ref=shas[0]))
    assert _sha("gs sha") == shas[0]
    _save("gs sha", "<p>local</p>")  # edited outside git: no commit holds it
    assert _sha("gs sha") is None


# req: gitsync, status, commit sha, set
def test_commit_sha_of_an_imported_or_renamed_dashboard(other_instance):
    _save("gs sha in", "<p>1</p>", other_instance.id)
    sha = _run(_astore(other_instance, "gs sha in"))["sha"]
    _run(gitsync.sync(_default_ws()))
    assert _sha("gs sha in") == sha
    r = _run(gitsync.rename(_default_ws(), "gs sha in", "gs sha moved"))
    assert r["committed"] and _sha("gs sha moved") == r["sha"]


# req: gitsync, status, commit sha, set
def test_renaming_a_locally_changed_dashboard_keeps_it_not_in_git(git_env):
    """The rename commit moves the repo's copy, not the row's changed content."""
    _store_versions("gs sha drift", ["<p>1</p>"])
    _save("gs sha drift", "<p>local</p>")
    r = _run(gitsync.rename(_default_ws(), "gs sha drift", "gs sha drift2"))
    assert r["committed"] and _sha("gs sha drift2") is None


# req: gitsync, restore, pick, missing
def test_restore_missing_at_ref_is_404(git_env):
    _store_versions("gs exists", ["<p>1</p>"])
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(_default_ws(), "dashboard", "never stored"))
    assert e.value.status == 404


def _bare(tmp_path, name):
    remote = tmp_path / name
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(remote)],
        check=True,
        capture_output=True,
    )
    return remote


# req: gitsync, remote, own, isolated
# req: gitsync, remote, none, refused
def test_store_is_isolated_per_workspace(tmp_path, clone_base):
    """A commit in workspace A lands only in A's remote; B's stays empty; a
    workspace without a remote is 409."""
    from queryview.workspaces import create_workspace, resolve

    ra, rb = _bare(tmp_path, "a.git"), _bare(tmp_path, "b.git")
    _run(create_workspace("t5-a", remote=str(ra)))
    _run(create_workspace("t5-b", remote=str(rb)))
    _run(create_workspace("t5-none"))
    wa, wb = _run(resolve("t5-a")), _run(resolve("t5-b"))

    _save("iso", "<p>1</p>", wa.id)
    r = _run(_astore(wa, "iso"))
    assert r["committed"] is True
    assert "store dashboard iso" in _remote_log(ra)
    # B's remote has no commits at all (git log fails on an empty bare repo).
    p = subprocess.run(["git", "log", "--format=%H", "main"], cwd=rb, capture_output=True, text=True)
    assert p.returncode != 0

    # And B's history for the same entity name is empty, not A's history.
    _save("iso", "<p>2</p>", wb.id)
    h = _run(gitsync.history(wb, "dashboard", "iso"))
    assert h["revisions"] == []

    wn = _run(resolve("t5-none"))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.history(wn, "dashboard", "iso"))
    assert e.value.status == 409
    assert "no git remote" in str(e.value)


# req: gitsync, remote, no git
def test_git_missing_binary_is_gitsync_error(tmp_path, monkeypatch):
    # An empty PATH means no `git` executable: report it as a GitSyncError
    # (502, like any other git failure) rather than leaking FileNotFoundError.
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync._git("--version"))
    assert e.value.status == 502
    assert "git is not installed" in str(e.value)


# --- Credentials and non-interactive behaviour -----------------------------


# req: gitsync, remote, credential
def test_split_credential_separates_http_userinfo():
    url = "https://x-access-token:ghp_tok@github.com/acme/repo.git"
    assert workspaces.split_credential(url) == (
        "https://github.com/acme/repo.git",
        ("x-access-token", "ghp_tok"),
    )


# req: gitsync, remote, credential
def test_split_credential_handles_a_bare_token_and_a_port():
    sanitized, cred = workspaces.split_credential("https://ghp_tok@git.example.internal:8443/a/b.git")
    assert sanitized == "https://git.example.internal:8443/a/b.git"
    assert cred == ("ghp_tok", "")


# req: gitsync, remote, credential
def test_split_credential_percent_decodes():
    _, cred = workspaces.split_credential("https://user:p%40ss%2Fword@example.internal/r.git")
    assert cred == ("user", "p@ss/word")


# req: gitsync, remote, credential
def test_split_credential_leaves_ssh_and_plain_urls_alone():
    """`git@host` is an SSH login, not a secret — stripping it breaks the URL."""
    for url in (
        "git@github.com:acme/repo.git",
        "ssh://git@github.com/acme/repo.git",
        "https://github.com/acme/repo.git",
        "/srv/mirrors/repo.git",
    ):
        assert workspaces.split_credential(url) == (url, None)


# req: gitsync, remote, credential, clone
def test_credential_never_reaches_the_clone_config(monkeypatch, clone_base):
    """The URL git records must be the sanitized one, so a backup of the data
    dir carries no working credential."""
    calls: list[tuple[str, ...]] = []

    async def fake_git(*args, cwd=None, credential=None):
        calls.append(args)
        if args[0] == "clone":
            raise GitSyncError("branch not found")  # as on a not-yet-created branch
        return ""  # ls-remote: no heads -> empty remote -> init + `remote add`

    monkeypatch.setattr(gitsync, "_git", fake_git)
    ws = gitsync.WorkspaceRec(id=99, name="w", branch="main", remote="https://tok@example.internal/a/b.git")

    _run(gitsync._ensure_repo(ws))

    urls = [a[-1] for a in calls if a[:3] == ("remote", "add", "origin")]
    assert urls == ["https://example.internal/a/b.git"]
    assert not any("tok" in part for call in calls for part in call)


# req: gitsync, remote, credential, clone
def test_credential_helper_answers_git_from_the_environment():
    """Wiring check against real git: the helper must return what we put in the
    child's environment, for a host it has never seen."""
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=example.internal\n\n",
        env={
            **os.environ,
            "QV_GIT_USERNAME": "x-access-token",
            "QV_GIT_PASSWORD": "s3cr3t",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": gitsync._CREDENTIAL_HELPER,
        },
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "username=x-access-token" in out
    assert "password=s3cr3t" in out


# req: gitsync, remote, never asks
def test_git_runs_with_a_closed_stdin():
    """Nothing git asks for can be answered, so stdin must be /dev/null rather
    than the server's — otherwise a prompt blocks the request."""
    empty_blob = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    assert _run(gitsync._git("hash-object", "--stdin")).strip() == empty_blob


# req: gitsync, remote, timeout
def test_git_times_out_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(gitsync, "_GIT_TIMEOUT_S", 0.2)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync._git("-c", "alias.zzz=!sleep 5", "zzz"))
    assert "timed out" in str(e.value)
    assert e.value.status == 502


# --- Merge-in --------------------------------------------------------------


@pytest.fixture
def other_instance(git_env, wipe_workspace_entities):
    """A second workspace on the same remote, standing in for another
    QueryView that commits to the repo."""
    from queryview.workspaces import create_workspace, delete_workspace, resolve

    _run(create_workspace("gs other", str(git_env), "main"))
    ws = _run(resolve("gs other"))
    yield ws
    wipe_workspace_entities(ws.id)
    _run(delete_workspace("gs other"))
    gitsync.forget(ws.id)


# req: gitsync, commit, raced, retried
def test_store_retries_once_when_another_instance_pushes_first(other_instance, monkeypatch, git_env):
    _save("gs racer", "<p>1</p>", other_instance.id)
    _save("gs mine", "<p>2</p>")
    real_git, pushes = gitsync._git, []

    async def racing_git(*args, cwd=None, credential=None):
        if args[0] == "push":
            pushes.append(cwd)
            if len(pushes) == 1:  # between our fetch and push, the other instance lands a commit
                await _astore(other_instance, "gs racer")
        return await real_git(*args, cwd=cwd, credential=credential)

    monkeypatch.setattr(gitsync, "_git", racing_git)
    r = _run(_astore(_default_ws(), "gs mine"))

    assert r["committed"] is True
    assert {"kind": "dashboard", "name": "gs racer"} in r["imported"]
    assert len(pushes) == 3  # ours (rejected), theirs, ours again
    log = _remote_log(git_env)
    assert "store dashboard gs racer" in log and "store dashboard gs mine" in log


# req: gitsync, sync, imported, reply
def test_sync_imports_what_the_repo_has(other_instance):
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs incoming", "<html>x</html>", {"q": "SELECT 1"}, workspace_id=other_instance.id))
    _run(_astore(other_instance, "gs incoming"))

    r = _run(gitsync.sync(_default_ws()))

    assert {"kind": "dashboard", "name": "gs incoming"} in r["imported"]
    dash = _run(get_dashboard("gs incoming", _default_ws_id()))
    assert dash is not None and dash["html"] == "<html>x</html>" and dash["queries"] == {"q": "SELECT 1"}
    assert r["conflicts"] == []
    assert set(r) == {"imported", "conflicts"}


# req: gitsync, sync, imported, folders
def test_sync_ignores_a_leftover_queries_dir(git_env, tmp_path):
    """Files from the removed saved-queries layout are neither imported nor an error."""

    def add_query_file(wd: Path) -> None:
        (wd / "queries" / "clickhouse").mkdir(parents=True)
        (wd / "queries" / "clickhouse" / "top errors.yaml").write_text("query_name: top errors\nquery: SELECT 1\n")

    _store_versions("gs beside queries", ["<p>1</p>"])
    _hand_edit(git_env, tmp_path, add_query_file)

    assert _run(gitsync.sync(_default_ws())) == {"imported": [], "conflicts": []}


# req: gitsync, conflict, kept, stored
# req: gitsync, conflict, settled, either way
def test_sync_never_overwrites_and_reports_the_conflict(other_instance):
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs clash", "<html>mine</html>", {}, workspace_id=_default_ws_id()))
    _run(upsert_dashboard("gs clash", "<html>theirs</html>", {}, workspace_id=other_instance.id))
    _run(_astore(other_instance, "gs clash"))

    r = _run(gitsync.sync(_default_ws()))

    clash = {"kind": "dashboard", "name": "gs clash"}
    assert clash in r["conflicts"]
    assert clash in gitsync.conflicts(_default_ws())  # persists for the UI
    local = _run(get_dashboard("gs clash", _default_ws_id()))
    assert local is not None and local["html"] == "<html>mine</html>"

    # Committing the local copy settles it.
    _run(_astore(_default_ws(), "gs clash"))
    assert clash not in gitsync.conflicts(_default_ws())


# req: gitsync, conflict, settled, either way
def test_restoring_settles_a_conflict(other_instance):
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs clash2", "<html>mine</html>", {}, workspace_id=_default_ws_id()))
    _run(upsert_dashboard("gs clash2", "<html>theirs</html>", {}, workspace_id=other_instance.id))
    _run(_astore(other_instance, "gs clash2"))
    _run(gitsync.sync(_default_ws()))

    _run(gitsync.restore(_default_ws(), "dashboard", "gs clash2"))

    local = _run(get_dashboard("gs clash2", _default_ws_id()))
    assert local is not None and local["html"] == "<html>theirs</html>"
    assert all(c["name"] != "gs clash2" for c in gitsync.conflicts(_default_ws()))


# req: gitsync, sync, local edit, agreed
def test_a_local_edit_on_an_unchanged_repo_copy_is_not_a_conflict(git_env):
    from queryview.dashboards import upsert_dashboard

    _run(upsert_dashboard("gs edited", "<html>v1</html>", {}, workspace_id=_default_ws_id()))
    _run(_astore(_default_ws(), "gs edited"))
    _run(upsert_dashboard("gs edited", "<html>v2, not committed</html>", {}, workspace_id=_default_ws_id()))

    r = _run(gitsync.sync(_default_ws()))

    assert all(c["name"] != "gs edited" for c in r["conflicts"])


# req: gitsync, layout, files
# req: storage, files, strict, folder
@pytest.mark.parametrize(
    "meta, said", [("name: other\n", "meta.yaml: unknown key 'name'"), ("- x\n", "meta.yaml must be a mapping")]
)
def test_a_meta_yaml_holds_params_only(meta, said):
    files = {"meta.yaml": meta, "dashboard.html": "<p/>", "queries.yaml": "{}"}
    with pytest.raises(GitSyncError) as e:
        dashboard_from_files(files)
    assert str(e.value) == f"malformed dashboard file: {said}"
    d = dashboard_from_files({**files, "meta.yaml": ""})
    assert d == {"name": None, "html": "<p/>", "queries": {}, "params": []}
    assert "meta.yaml" not in dashboard_to_files(d)


# req: gitsync, layout, files
def test_dashboard_params_round_trip_through_meta_yaml():
    params = [
        {"name": "table", "kind": "identifier", "default": "none", "options_query": "SELECT name FROM system.tables"},
        {"name": "by_region", "kind": "dimension"},
    ]
    d = {"name": "p", "html": "<p/>", "queries": {"q": "SELECT {by_region} FROM {table}"}, "params": params}
    files = dashboard_to_files(d)
    assert files["meta.yaml"].startswith("params:")  # nothing else, the name included
    assert dashboard_from_files(files) == {**d, "name": None}
    # A params-free dashboard has no meta.yaml at all.
    assert "meta.yaml" not in dashboard_to_files({**d, "params": []})


# req: gitsync, layout, broken folder, malformed
def test_malformed_dashboard_params_are_rejected():
    files = {"meta.yaml": "name: p\nparams:\n- name: x\n  kind: nope\n", "dashboard.html": "", "queries.yaml": ""}
    with pytest.raises(GitSyncError):
        dashboard_from_files(files)


# req: gitsync, sync, removed here, agreed
def test_a_dashboard_removed_here_is_not_imported_back(git_env):
    """Gone locally while the repo's copy is the one we last agreed on: a local
    change, so a sync leaves it gone."""
    from sqlalchemy import text

    import queryview.connect as c

    _store_versions("gs gone", ["<p>1</p>"])

    async def remove():
        async with c._engine_for_db().begin() as conn:
            await conn.execute(text("DELETE FROM dashboards WHERE name = 'gs gone'"))

    _run(remove())

    r = _run(gitsync.sync(_default_ws()))

    assert all(e["name"] != "gs gone" for e in r["imported"] + r["conflicts"])
    assert _html("gs gone") is None


# req: gitsync, restore, pick, head
def test_restore_by_branch_name_reads_remote_not_stale_local(git_env, tmp_path):
    """A branch *name* resolves against origin/: the local branch only moves
    on store, so after an outside push it is behind the fetched remote."""
    _store_versions("gs byname", ["<p>1</p>"])
    _hand_edit(
        git_env,
        tmp_path,
        lambda wd: (wd / dashboard_reldir("gs byname") / "dashboard.html").write_text("<p>2</p>", encoding="utf-8"),
    )
    _run(gitsync.restore(_default_ws(), "dashboard", "gs byname", ref="main"))
    assert _html("gs byname") == "<p>2</p>"


def _hand_edit(remote, tmp_path, edit: Callable[[Path], object]) -> None:
    """Apply `edit` to a fresh clone's workdir and push it to the remote's
    main, as a change made outside QueryView."""
    wd = Path(tempfile.mkdtemp(prefix="hand-edit-", dir=tmp_path))
    subprocess.run(["git", "clone", "-q", str(remote), str(wd)], check=True, capture_output=True)
    edit(wd)
    for cmd in (
        ["git", "add", "-A"],
        ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qm", "outside"],
        ["git", "push", "-q", "origin", "main"],
    ):
        subprocess.run(cmd, cwd=wd, check=True, capture_output=True)


def _remove_from_remote(remote, tmp_path, relpath: str) -> None:
    _hand_edit(remote, tmp_path, lambda wd: (wd / relpath).unlink())


# req: gitsync, layout, broken folder, missing
def test_restore_of_a_dashboard_missing_a_file_is_404(git_env, tmp_path):
    """A dashboard dir is readable only with both required files: a hand-edited
    repo missing one must not restore the rest over the local dashboard."""
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs partial", "<html>v1</html>", {"q": "SELECT 1"}, workspace_id=_default_ws_id()))
    _run(_astore(_default_ws(), "gs partial"))
    _remove_from_remote(git_env, tmp_path, f"{dashboard_reldir('gs partial')}/queries.yaml")
    _run(upsert_dashboard("gs partial", "<html>v2</html>", {"q": "SELECT 2"}, workspace_id=_default_ws_id()))

    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(_default_ws(), "dashboard", "gs partial"))

    assert e.value.status == 404
    assert "queries.yaml" in str(e.value)
    d = _run(get_dashboard("gs partial", _default_ws_id()))
    assert d is not None and d["html"] == "<html>v2</html>" and d["queries"] == {"q": "SELECT 2"}


# req: gitsync, layout, broken folder, missing
def test_sync_skips_a_dashboard_missing_a_file(git_env, other_instance, tmp_path):
    from queryview.dashboards import get_dashboard, upsert_dashboard

    _run(upsert_dashboard("gs halfdash", "<html>x</html>", {"q": "SELECT 1"}, workspace_id=other_instance.id))
    _run(_astore(other_instance, "gs halfdash"))
    _remove_from_remote(git_env, tmp_path, f"{dashboard_reldir('gs halfdash')}/dashboard.html")

    r = _run(gitsync.sync(_default_ws()))

    assert r["imported"] == [] and r["conflicts"] == []
    assert _run(get_dashboard("gs halfdash", _default_ws_id())) is None


# req: gitsync, layout, files
# req: gitsync, restore, pick, missing
def test_restore_reads_a_dashboard_without_meta_yaml(git_env, tmp_path):
    from queryview.dashboards import upsert_dashboard

    params = [{"name": "by_region", "kind": "dimension"}]
    _run(upsert_dashboard("gs nometa", "<html/>", {"q": "SELECT 1"}, params, workspace_id=_default_ws_id()))
    _run(_astore(_default_ws(), "gs nometa"))
    _remove_from_remote(git_env, tmp_path, f"{dashboard_reldir('gs nometa')}/meta.yaml")

    _run(gitsync.restore(_default_ws(), "dashboard", "gs nometa"))

    d = _run(get_dashboard("gs nometa", _default_ws_id()))
    assert d is not None and d["params"] == [] and d["html"] == "<html/>"
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(_default_ws(), "dashboard", "gs never stored"))
    assert e.value.status == 404 and str(e.value) == "dashboard 'gs never stored' not found at origin/main"
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(_default_ws(), "dashboard", "gs nometa", ref="no-such-ref"))
    assert e.value.status == 404 and str(e.value) == "dashboard 'gs nometa' not found at no-such-ref"


# req: gitsync, conflict, kept, old kind
def test_conflicts_of_a_kind_that_no_longer_exists_are_not_reported(git_env):
    """A state file from before only dashboards synced may list other kinds;
    nothing could settle those, so they must not show under the warning."""
    ws = _default_ws()
    gitsync._save_state(
        ws,
        {
            "agreed": {},
            "conflicts": [
                {"kind": "query", "name": "old report", "conn_type": "clickhouse"},
                {"kind": "dashboard", "name": "sales overview"},
            ],
        },
    )
    assert gitsync.conflicts(ws) == [{"kind": "dashboard", "name": "sales overview"}]


# --- User actions: Save / Rename / Delete commit in one step ----------------


def _refuse_pushes(remote) -> None:
    hook = Path(remote) / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


def _clone_matches_origin() -> bool:
    wd = gitsync._workdir(_default_ws())

    def rev(ref: str) -> str:
        return subprocess.run(["git", "rev-parse", ref], cwd=wd, capture_output=True, text=True).stdout

    return rev("HEAD") == rev("origin/main")


def _repo_files(remote) -> list[str]:
    return subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "main"], cwd=remote, capture_output=True, text=True
    ).stdout.splitlines()


def _dash(name: str, html: str) -> dict:
    return {"name": name, "html": html, "queries": {"q": "SELECT 1"}, "params": []}


# req: gitsync, commit, dashboard, own folder
def test_save_commits_current_content(git_env):
    r = _run(gitsync.save(_default_ws(), _dash("ua save", "<p>v1</p>")))
    assert r["committed"] is True
    assert "store dashboard ua save" in _remote_log(git_env)
    assert _html("ua save") == "<p>v1</p>"


# req: gitsync, remote, none, row alone
def test_save_unconfigured_only_writes_db():
    r = _run(gitsync.save(_default_ws(), _dash("ua local", "<p>l</p>")))
    assert r["committed"] is False
    assert _html("ua local") == "<p>l</p>"


# req: gitsync, commit, failed, rolled back
def test_save_push_refused_leaves_db_and_clone(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua refused", "<p>old</p>")))
    _refuse_pushes(git_env)
    with pytest.raises(GitSyncError):
        _run(gitsync.save(_default_ws(), _dash("ua refused", "<p>new</p>")))
    assert _html("ua refused") == "<p>old</p>"
    assert _clone_matches_origin()


# req: gitsync, commit, rename, moved
def test_rename_moves_folder_in_one_commit(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua sales", "<p>s</p>")))
    before = _remote_log(git_env).count("\n")
    r = _run(gitsync.rename(_default_ws(), "ua sales", "ua sales 2026"))
    log = _remote_log(git_env)
    assert r["committed"] is True and log.count("\n") == before + 1
    assert "rename dashboard ua sales → ua sales 2026" in log
    files = _repo_files(git_env)
    assert f"{dashboard_reldir('ua sales 2026')}/queries.yaml" in files
    assert not any(f.startswith(dashboard_reldir("ua sales") + "/") for f in files)
    moved = subprocess.run(
        ["git", "show", "--name-status", "-M", "--format=", "main"], cwd=git_env, capture_output=True, text=True
    ).stdout.split("\n")
    assert all(line.startswith("R100\t") for line in moved if line)  # nothing rewritten
    assert _html("ua sales") is None and _html("ua sales 2026") == "<p>s</p>"


# req: gitsync, commit, rename, moved
def test_rename_changing_only_the_case(git_env):
    """A case-insensitive filesystem (macOS, Windows) refuses that `git mv` outright."""
    _run(gitsync.save(_default_ws(), _dash("ua coverage", "<p>c</p>")))
    r = _run(gitsync.rename(_default_ws(), "ua coverage", "UA Coverage"))
    assert r["committed"] is True
    files = _repo_files(git_env)
    assert f"{dashboard_reldir('UA Coverage')}/queries.yaml" in files
    assert f"{dashboard_reldir('ua coverage')}/queries.yaml" not in files
    assert _html("ua coverage") is None and _html("UA Coverage") == "<p>c</p>"


# req: gitsync, commit, rename, moved
def test_case_only_rename_leaves_a_dashboard_named_like_its_temp_folder(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua reach", "<p>c</p>")))
    _run(gitsync.save(_default_ws(), _dash("ua reach.renaming", "<p>other</p>")))
    _run(gitsync.rename(_default_ws(), "ua reach", "UA Reach"))
    assert sorted(_repo_files(git_env)) == sorted(
        f"{dashboard_reldir(name)}/{f}" for name in ("UA Reach", "ua reach.renaming") for f in _REQUIRED_FILES
    )
    shown = subprocess.run(
        ["git", "show", f"main:{dashboard_reldir('UA Reach')}/dashboard.html"],
        cwd=git_env,
        capture_output=True,
        text=True,
    ).stdout
    assert "<p>c</p>" in shown


# req: gitsync, commit, rename, not in repo
def test_rename_never_committed_makes_no_commit(git_env):
    _save("ua draft", "<p>d</p>")
    r = _run(gitsync.rename(_default_ws(), "ua draft", "ua draft 2"))
    assert r["committed"] is False
    assert _repo_files(git_env) == []
    assert _html("ua draft 2") == "<p>d</p>"


# req: gitsync, commit, rename, taken
def test_rename_to_taken_name_is_409(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua a", "<p>a</p>")))
    _save("ua b", "<p>b</p>")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.rename(_default_ws(), "ua a", "ua b"))
    assert e.value.status == 409
    # A folder the repo holds without a local row (a hand edit) clashes too.
    _run(gitsync.save(_default_ws(), _dash("ua c", "<p>c</p>")))
    _run(delete_dashboard("ua c", workspace_id=_default_ws_id()))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.rename(_default_ws(), "ua a", "ua c"))
    assert e.value.status == 409
    assert _html("ua a") == "<p>a</p>" and _html("ua b") == "<p>b</p>"


# req: gitsync, commit, rename, taken
def test_rename_missing_is_404(git_env):
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.rename(_default_ws(), "ua none", "ua none 2"))
    assert e.value.status == 404


# req: gitsync, commit, failed, rolled back
def test_rename_push_refused_rolls_back(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua rb", "<p>r</p>")))
    _refuse_pushes(git_env)
    with pytest.raises(GitSyncError):
        _run(gitsync.rename(_default_ws(), "ua rb", "ua rb 2"))
    assert _html("ua rb") == "<p>r</p>" and _html("ua rb 2") is None
    assert _clone_matches_origin()


# req: gitsync, commit, rename, conflict
def test_rename_moves_conflict(other_instance):
    _run(gitsync.save(_default_ws(), _dash("ua clash", "<p>mine</p>")))
    _run(gitsync.sync(other_instance))
    _run(upsert_dashboard("ua clash", "<p>theirs</p>", {"q": "SELECT 1"}, workspace_id=other_instance.id))
    _run(_astore(other_instance, "ua clash"))
    _save("ua clash", "<p>mine 2</p>")
    assert {"kind": "dashboard", "name": "ua clash"} in _run(gitsync.sync(_default_ws()))["conflicts"]

    _run(gitsync.rename(_default_ws(), "ua clash", "ua clash 2"))
    names = [c["name"] for c in gitsync.conflicts(_default_ws())]
    assert names == ["ua clash 2"]
    assert [c["name"] for c in _run(gitsync.sync(_default_ws()))["conflicts"]] == ["ua clash 2"]


# req: gitsync, commit, delete, gone
def test_delete_removes_folder_in_one_commit(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua gone", "<p>g</p>")))
    r = _run(gitsync.delete(_default_ws(), "ua gone"))
    assert r["committed"] is True
    assert "delete dashboard ua gone" in _remote_log(git_env)
    assert not any(f.startswith(dashboard_reldir("ua gone") + "/") for f in _repo_files(git_env))
    assert _html("ua gone") is None
    _run(gitsync.sync(_default_ws()))
    assert _html("ua gone") is None


# req: gitsync, commit, failed, rolled back
def test_delete_push_refused_keeps_row(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua keep", "<p>k</p>")))
    _refuse_pushes(git_env)
    with pytest.raises(GitSyncError):
        _run(gitsync.delete(_default_ws(), "ua keep"))
    assert _html("ua keep") == "<p>k</p>"
    assert _clone_matches_origin()


# req: gitsync, commit, delete, gone
def test_delete_missing_is_404(git_env):
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.delete(_default_ws(), "ua none"))
    assert e.value.status == 404


# req: gitsync, remote, none, row alone
def test_delete_unconfigured_only_touches_db():
    _save("ua local del", "<p>x</p>")
    assert _run(gitsync.delete(_default_ws(), "ua local del"))["committed"] is False
    assert _html("ua local del") is None


# req: gitsync, commit, raced, retried
def test_save_retries_when_the_remote_cannot_lock_the_ref(git_env):
    """A concurrent push can also surface as the remote failing to lock the
    branch ('[remote rejected] … failed to update ref'): that is the same race."""
    marker = Path(git_env) / "refused-once"
    hook = Path(git_env) / "hooks" / "pre-receive"
    hook.write_text(
        f"#!/bin/sh\n[ -e '{marker}' ] && exit 0\ntouch '{marker}'\n"
        "echo \"error: cannot lock ref 'refs/heads/main': is at 1 but expected 2\" >&2\nexit 1\n"
    )
    hook.chmod(0o755)
    r = _run(gitsync.save(_default_ws(), _dash("ua lock", "<p>l</p>")))
    assert r["committed"] is True
    assert "store dashboard ua lock" in _remote_log(git_env)


# req: gitsync, commit, raced, retried
def test_save_outlasts_several_racing_pushes(git_env, monkeypatch):
    """Many instances pushing to one branch: each retry waits a random,
    growing delay so the losers of one round do not all collide again."""
    count = Path(git_env) / "refusals"
    hook = Path(git_env) / "hooks" / "pre-receive"
    hook.write_text(
        f"#!/bin/sh\nn=$(cat '{count}' 2>/dev/null || echo 0)\n[ \"$n\" -ge 6 ] && exit 0\n"
        f"echo $((n+1)) > '{count}'\necho \"error: cannot lock ref 'refs/heads/main'\" >&2\nexit 1\n"
    )
    hook.chmod(0o755)
    waits: list[float] = []

    async def no_sleep(s):
        waits.append(s)

    monkeypatch.setattr(gitsync.asyncio, "sleep", no_sleep)
    assert _run(gitsync.save(_default_ws(), _dash("ua busy", "<p>b</p>")))["committed"] is True
    assert len(waits) == 6
    assert all(0 <= w <= gitsync._BACKOFF_S * 2**i for i, w in enumerate(waits))


# req: gitsync, commit, dashboard, own folder
def test_unchanged_save_ignores_a_stray_file_in_the_clone(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua stray", "<p>s</p>")))
    (gitsync._workdir(_default_ws()) / "stray.txt").write_text("left by a killed process")
    r = _run(gitsync.save(_default_ws(), _dash("ua stray", "<p>s</p>")))
    assert r["committed"] is False
    assert "stray.txt" not in _repo_files(git_env)


# req: gitsync, commit, rename, moved
def test_rename_ignores_a_stray_target_dir_in_the_clone(git_env):
    _run(gitsync.save(_default_ws(), _dash("ua src", "<p>s</p>")))
    stray = gitsync._workdir(_default_ws()) / dashboard_reldir("ua dst")
    stray.mkdir(parents=True)
    (stray / "leftover.txt").write_text("x")
    _run(gitsync.rename(_default_ws(), "ua src", "ua dst"))
    files = [f for f in _repo_files(git_env) if f.startswith(dashboard_reldir("ua dst") + "/")]
    assert sorted(f.rsplit("/", 1)[1] for f in files) == sorted(_REQUIRED_FILES)


def _legacy(wd: Path, folder: str, meta: str) -> None:
    """A dashboard folder as written by hand or by a QueryView that kept the name in meta.yaml."""
    d = wd / "dashboards" / folder
    d.mkdir(parents=True)
    (d / "meta.yaml").write_text(meta, encoding="utf-8")
    (d / "dashboard.html").write_text("<p>l</p>", encoding="utf-8")
    (d / "queries.yaml").write_text("{}\n", encoding="utf-8")


# req: gitsync, layout, folder name, encoded
def test_the_folder_names_the_dashboard(git_env, tmp_path):
    _run(gitsync.save(_default_ws(), _dash("fn seed", "<p>s</p>")))  # an empty remote has no main
    _hand_edit(git_env, tmp_path, lambda wd: _legacy(wd, "fn folder", "{}\n"))
    r = _run(gitsync.sync(_default_ws()))
    assert r["imported"] == [{"kind": "dashboard", "name": "fn folder"}]
    assert _html("fn folder") == "<p>l</p>"


# req: gitsync, layout, folder name, encoded
def test_a_folder_slug_would_not_write_is_skipped(git_env, tmp_path, caplog):
    _run(gitsync.save(_default_ws(), _dash("fn seed", "<p>s</p>")))
    _hand_edit(git_env, tmp_path, lambda wd: _legacy(wd, "fn%41", "name: fnA\n"))
    assert _run(gitsync.sync(_default_ws()))["imported"] == []
    assert _html("fnA") is None
    assert "dashboards/fn%41" in caplog.text  # said, not silent


# req: storage, files, strict, folder
def test_a_folder_whose_meta_yaml_has_an_unknown_key_is_not_imported(git_env, tmp_path):
    _run(gitsync.save(_default_ws(), _dash("fn seed", "<p>s</p>")))
    _hand_edit(git_env, tmp_path, lambda wd: _legacy(wd, "fn num", "name: 2024\n"))
    assert _run(gitsync.sync(_default_ws()))["imported"] == []
    assert _html("fn num") is None


# req: gitsync, layout, broken folder, renamed
def test_a_dashboard_whose_repo_folder_is_refused_still_renames(git_env, tmp_path):
    _run(gitsync.save(_default_ws(), _dash("fn held", "<p>h</p>")))
    meta = Path("dashboards") / "fn held" / "meta.yaml"
    _hand_edit(git_env, tmp_path, lambda wd: (wd / meta).write_text("theme: dark\n", encoding="utf-8"))
    _run(gitsync.rename(_default_ws(), "fn held", "fn moved"))
    assert _html("fn moved") == "<p>h</p>" and _html("fn held") is None


# req: gitsync, layout, files
def test_a_params_free_dashboard_has_no_meta_yaml(git_env):
    _run(gitsync.save(_default_ws(), _dash("fn plain", "<p>p</p>")))
    assert f"{dashboard_reldir('fn plain')}/meta.yaml" not in _repo_files(git_env)


# req: gitsync, commit, rename, moved
def test_renaming_an_older_folder_reads_under_the_new_name(other_instance, git_env, tmp_path):
    _run(gitsync.save(_default_ws(), _dash("fn seed", "<p>s</p>")))
    _hand_edit(git_env, tmp_path, lambda wd: _legacy(wd, "fn old", "{}\n"))
    _run(gitsync.sync(_default_ws()))
    _run(gitsync.rename(_default_ws(), "fn old", "fn new"))
    imported = _run(gitsync.sync(other_instance))["imported"]
    assert {"kind": "dashboard", "name": "fn new"} in imported
    assert {"kind": "dashboard", "name": "fn old"} not in imported


# req: gitsync, layout, case twin, checked
# req: gitsync, layout, too long, checked
def test_save_refuses_a_case_twin_and_an_overlong_name(git_env):
    _run(gitsync.save(_default_ws(), _dash("nc Sales", "<p>a</p>")))
    before = _remote_log(git_env)
    for name, status in [("nc sales", 409), ("n" * 256, 400)]:
        with pytest.raises(GitSyncError) as e:
            _run(gitsync.save(_default_ws(), _dash(name, "<p>b</p>")))
        assert e.value.status == status and _html(name) is None
    assert _remote_log(git_env) == before


# req: gitsync, layout, case twin, checked
def test_save_without_a_remote_refuses_them_too():
    _run(gitsync.save(_default_ws(), _dash("nc Local", "<p>a</p>")))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(_default_ws(), _dash("nc local", "<p>b</p>")))
    assert e.value.status == 409 and _html("nc local") is None


# req: gitsync, layout, case twin, existing
def test_an_existing_twin_can_still_be_saved():
    _save("nc Pair", "<p>1</p>")
    _save("nc pair", "<p>2</p>")
    try:
        _run(gitsync.save(_default_ws(), _dash("nc pair", "<p>3</p>")))
        assert _html("nc pair") == "<p>3</p>"
    finally:  # a twin pair would stop later tests importing this workspace's export elsewhere
        _run(delete_dashboard("nc pair", workspace_id=_default_ws_id()))


# req: gitsync, layout, case twin, checked
# req: gitsync, layout, too long, checked
def test_rename_refuses_a_twin_of_another_dashboard(git_env):
    _run(gitsync.save(_default_ws(), _dash("nc One", "<p>1</p>")))
    _run(gitsync.save(_default_ws(), _dash("nc two", "<p>2</p>")))
    for new, status in [("nc one", 409), ("n" * 256, 400)]:
        with pytest.raises(GitSyncError) as e:
            _run(gitsync.rename(_default_ws(), "nc two", new))
        assert e.value.status == status
    assert _html("nc two") == "<p>2</p>"


# req: gitsync, layout, case twin, checked
def test_rename_without_a_remote_refuses_a_twin():
    _save("nc Solo", "<p>1</p>")
    _save("nc duo", "<p>2</p>")
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.rename(_default_ws(), "nc duo", "nc solo"))
    assert e.value.status == 409 and _html("nc duo") == "<p>2</p>"


# req: gitsync, layout, case twin, checked
def test_a_twin_another_instance_pushed_is_seen(other_instance, git_env):
    _run(gitsync.save(other_instance, _dash("nc Remote", "<p>r</p>")))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(_default_ws(), _dash("nc remote", "<p>l</p>")))
    assert e.value.status == 409 and _html("nc remote") is None


# req: gitsync, layout, case twin, checked
def test_a_save_cannot_add_a_twin_of_a_folder_the_repo_holds(other_instance, git_env):
    """A case-only rename elsewhere leaves this instance its old row: saving
    that row must not put a second folder beside the renamed one."""
    _run(gitsync.save(_default_ws(), _dash("ft sales", "<p>s</p>")))
    _run(gitsync.sync(other_instance))
    _run(gitsync.rename(_default_ws(), "ft sales", "FT Sales"))
    before = _remote_log(git_env)
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.save(other_instance, _dash("ft sales", "<p>edited</p>")))
    assert e.value.status == 409 and "FT Sales" in str(e.value)
    assert _remote_log(git_env) == before
    assert f"{dashboard_reldir('ft sales')}/queries.yaml" not in _repo_files(git_env)


# req: gitsync, layout, case twin, existing
def test_twin_folders_the_repo_already_holds_can_both_be_saved(git_env, tmp_path):
    _run(gitsync.save(_default_ws(), _dash("ft seed", "<p>s</p>")))
    _hand_edit(git_env, tmp_path, lambda wd: [_legacy(wd, f, "{}\n") for f in ("ft Pair", "ft pair")])
    try:
        _run(gitsync.sync(_default_ws()))
        assert _run(gitsync.save(_default_ws(), _dash("ft pair", "<p>new</p>")))["committed"] is True
    finally:
        for name in ("ft Pair", "ft pair"):
            _run(delete_dashboard(name, workspace_id=_default_ws_id()))


# req: gitsync, restore, pick, twin
def test_restore_refuses_a_twin_of_a_saved_dashboard(git_env):
    old = _run(gitsync.save(_default_ws(), _dash("ft Back", "<p>1</p>")))["sha"]
    _run(gitsync.delete(_default_ws(), "ft Back"))
    _run(gitsync.save(_default_ws(), _dash("ft back", "<p>2</p>")))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.restore(_default_ws(), "dashboard", "ft Back", ref=old))
    assert e.value.status == 409 and _html("ft Back") is None


# --- Hooks: hooks/{name}/hook.py and meta.yaml ---------------------------------

HOOK = "async def hook():\n    return 'a'\n"


def _hook(name: str, script: str = HOOK, every: int = 600, env: list[str] | None = None) -> dict:
    return {"name": name, "script": script, "every": every, "env": env or []}


def _remote_text(remote, path: str) -> str:
    return subprocess.run(["git", "show", f"main:{path}"], cwd=remote, capture_output=True, text=True).stdout


def _local_hook(name: str, ws_id: int | None = None) -> dict | None:
    return _run(hooks.get_hook(name, ws_id or _default_ws_id()))


# req: gitsync, hooks, commit, folder
def test_save_hook_commits_its_folder(git_env):
    r = _run(gitsync.save_hook(_default_ws(), _hook("gh_save", env=["A"])))
    assert r["committed"] is True
    assert "store hook gh_save" in _remote_log(git_env)
    assert _remote_text(git_env, "hooks/gh_save/hook.py") == HOOK
    assert yaml.safe_load(_remote_text(git_env, "hooks/gh_save/meta.yaml")) == {"every": 600, "env": ["A"]}
    assert (_local_hook("gh_save") or {}).get("env") == ["A"]


# req: gitsync, remote, none, row alone
def test_save_hook_unconfigured_only_writes_db():
    r = _run(gitsync.save_hook(_default_ws(), _hook("gh_local")))
    assert r["committed"] is False and _local_hook("gh_local") is not None


# req: gitsync, hooks, commit, folder
def test_rename_hook_moves_its_folder(git_env):
    _run(gitsync.save_hook(_default_ws(), _hook("gh_old")))
    assert _run(gitsync.rename_hook(_default_ws(), "gh_old", "gh_new"))["committed"] is True
    files = _repo_files(git_env)
    assert "hooks/gh_new/hook.py" in files and "hooks/gh_old/hook.py" not in files
    assert _local_hook("gh_old") is None and _local_hook("gh_new") is not None


# req: gitsync, hooks, commit, folder
def test_rename_hook_onto_existing(git_env):
    _run(gitsync.save_hook(_default_ws(), _hook("gh_a")))
    _run(gitsync.save_hook(_default_ws(), _hook("gh_b")))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.rename_hook(_default_ws(), "gh_a", "gh_b"))
    assert e.value.status == 409 and "hooks/gh_a/hook.py" in _repo_files(git_env)


# req: gitsync, hooks, commit, folder
def test_delete_hook_removes_its_folder(git_env):
    _run(gitsync.save_hook(_default_ws(), _hook("gh_del")))
    assert _run(gitsync.delete_hook(_default_ws(), "gh_del"))["committed"] is True
    assert not any(f.startswith("hooks/gh_del/") for f in _repo_files(git_env))
    with pytest.raises(GitSyncError) as e:
        _run(gitsync.delete_hook(_default_ws(), "gh_del"))
    assert e.value.status == 404


# req: gitsync, hooks, sync, checked
def test_merge_imports_hook(other_instance):
    _run(gitsync.save_hook(other_instance, _hook("gh_in", every=120)))
    r = _run(gitsync.sync(_default_ws()))
    assert {"kind": "hook", "name": "gh_in"} in r["imported"]
    got = _local_hook("gh_in") or {}
    assert (got.get("script"), got.get("every")) == (HOOK, 120)


# req: gitsync, hooks, sync, checked
def test_merge_keeps_local_hook(other_instance):
    _run(gitsync.save_hook(_default_ws(), _hook("gh_keep")))
    _run(gitsync.save_hook(other_instance, _hook("gh_keep", every=900)))
    r = _run(gitsync.sync(_default_ws()))
    assert (_local_hook("gh_keep") or {}).get("every") == 600
    assert all(e["name"] != "gh_keep" for e in r["imported"] + r["conflicts"])


# req: gitsync, hooks, sync, checked
def test_merge_skips_hook_deleted_here(git_env):
    _run(gitsync.save_hook(_default_ws(), _hook("gh_gone")))
    _run(hooks.delete_hook("gh_gone", workspace_id=_default_ws_id()))  # outside git, as an unsynced Delete
    _run(gitsync.sync(_default_ws()))
    assert _local_hook("gh_gone") is None


# req: gitsync, hooks, sync, checked
def test_merge_skips_invalid_hook(git_env, tmp_path):
    def add(wd: Path) -> None:
        for name, meta in (("gh_bad", "every: 5\n"), ("gh_half", None)):
            (wd / "hooks" / name).mkdir(parents=True)
            (wd / "hooks" / name / "hook.py").write_text(HOOK, encoding="utf-8")
            if meta:
                (wd / "hooks" / name / "meta.yaml").write_text(meta, encoding="utf-8")

    _hand_edit(git_env, tmp_path, add)
    r = _run(gitsync.sync(_default_ws()))
    assert r["imported"] == [] and _local_hook("gh_bad") is None and _local_hook("gh_half") is None


# --- Saved scripts: scripts/{name}/script.sql ----------------------------------


def _local_sql(name: str) -> str | None:
    s = _run(saved_scripts.get_script(name, _default_ws_id()))
    return s["script"] if s else None


# req: scripts, save, api
# req: gitsync, scripts, commit, folder
def test_script_save_rename_delete_commit(git_env, default_ws_id):
    ws = _default_ws()
    assert _run(gitsync.save_script(ws, {"name": "load", "script": "SELECT 1"}))["committed"] is True
    assert _remote_text(git_env, "scripts/load/script.sql") == "SELECT 1"
    assert _remote_log(git_env).splitlines()[0].endswith(" store script load")
    assert _run(gitsync.rename_script(ws, "load", "load2"))["committed"] is True
    files = _repo_files(git_env)
    assert "scripts/load2/script.sql" in files and not any(f.startswith("scripts/load/") for f in files)
    assert _remote_log(git_env).splitlines()[0].endswith(" rename script load → load2")
    assert _local_sql("load") is None and _local_sql("load2") == "SELECT 1"
    assert _run(gitsync.delete_script(ws, "load2"))["committed"] is True
    assert not any(f.startswith("scripts/") for f in _repo_files(git_env))
    assert _remote_log(git_env).splitlines()[0].endswith(" delete script load2")
    assert _local_sql("load2") is None


# req: scripts, save, api
# req: gitsync, scripts, sync, checked
def test_sync_imports_missing_script_only(git_env, default_ws_id, tmp_path):
    _run(gitsync.save_script(_default_ws(), {"name": "kept", "script": "SELECT 'local'"}))

    def add(wd: Path) -> None:
        for name, sql in (
            ("staging_orders", "SELECT 2"),
            ("kept", "SELECT 'repo'"),
            ("a b", "SELECT 3"),
            ("blank", " "),
        ):
            (wd / "scripts" / name).mkdir(parents=True, exist_ok=True)
            (wd / "scripts" / name / "script.sql").write_text(sql, encoding="utf-8")

    _hand_edit(git_env, tmp_path, add)
    r = _run(gitsync.sync(_default_ws()))
    assert r["imported"] == [{"kind": "script", "name": "staging_orders"}] and r["conflicts"] == []
    assert _local_sql("staging_orders") == "SELECT 2"
    assert _local_sql("kept") == "SELECT 'local'"
    assert _local_sql("a b") is None and _local_sql("blank") is None


# req: scripts, save, api
# req: gitsync, commit, failed, rolled back
def test_save_refused_by_remote_stores_nothing(git_env, default_ws_id):
    _run(gitsync.save_script(_default_ws(), {"name": "load", "script": "SELECT 1"}))
    _refuse_pushes(git_env)
    with pytest.raises(GitSyncError):
        _run(gitsync.save_script(_default_ws(), {"name": "load", "script": "SELECT 2"}))
    assert _local_sql("load") == "SELECT 1"


# --- Upgrading dashboards stored with `sql` keys ------------------------------

_LEGACY_QUERIES: dict[str, Entry] = {"q": {"connection": "warehouse", "sql": "SELECT 1"}}
_LEGACY_PARAMS = [{"name": "region", "options_sql": "SELECT r", "connection": "warehouse"}]


def _store_legacy(ws, name: str, html: str = "<p>1</p>") -> None:
    """A dashboard as an older QueryView saved it: old keys in the row and the repo."""
    _run(gitsync.save(ws, {"name": name, "html": html, "queries": _LEGACY_QUERIES, "params": _LEGACY_PARAMS}))


def _remote_file(remote, name: str, file: str) -> str:
    path = f"{dashboard_reldir(name)}/{file}"
    return subprocess.run(
        ["git", "show", f"main:{path}"], cwd=remote, check=True, capture_output=True, text=True
    ).stdout


# req: storage, upgrade, script, repo
def test_upgrade_rewrites_and_pushes_a_current_dashboard(git_env):
    _store_legacy(_default_ws(), "gs legacy")
    _store_legacy(_default_ws(), "gs legacy two")
    before = _remote_log(git_env).count("\n")
    out = _run(gitsync.upgrade_legacy(_default_ws()))
    assert out["gs legacy"] == out["gs legacy two"] == "rewritten"
    log = _remote_log(git_env)
    assert "dashboards: rename sql keys to query" in log and log.count("\n") == before + 1  # one commit for both
    assert yaml.safe_load(_remote_file(git_env, "gs legacy", "queries.yaml")) == {
        "q": {"connection": "warehouse", "query": "SELECT 1"}
    }
    assert "options_query" in _remote_file(git_env, "gs legacy", "meta.yaml")
    d = _run(get_dashboard("gs legacy", _default_ws_id()))
    assert d is not None and d["commit_sha"] == _remote_log(git_env).split()[0]
    assert "gs legacy" not in _run(gitsync.upgrade_legacy(_default_ws()))  # nothing left to rewrite


# req: storage, upgrade, script, skipped
def test_upgrade_skips_a_locally_edited_dashboard(git_env):
    _store_legacy(_default_ws(), "gs legacy edited")
    before = _remote_log(git_env)
    _run(
        upsert_dashboard(
            "gs legacy edited", "<p>local</p>", _LEGACY_QUERIES, _LEGACY_PARAMS, workspace_id=_default_ws_id()
        )
    )
    assert _run(gitsync.upgrade_legacy(_default_ws()))["gs legacy edited"] == "skipped"
    assert _remote_log(git_env) == before
    assert _html("gs legacy edited") == "<p>local</p>"


# req: storage, upgrade, script, skipped
def test_upgrade_skips_a_dashboard_the_remote_moved_past(other_instance, git_env):
    _store_legacy(_default_ws(), "gs legacy moved")
    _run(gitsync.sync(other_instance))
    _store_legacy(other_instance, "gs legacy moved", "<p>newer</p>")  # another instance, still on old keys
    assert _run(gitsync.upgrade_legacy(_default_ws()))["gs legacy moved"] == "skipped"
    assert _remote_file(git_env, "gs legacy moved", "dashboard.html") == "<p>newer</p>"
    assert "sql: SELECT 1" in _remote_file(git_env, "gs legacy moved", "queries.yaml")


# req: storage, upgrade, script, repo
def test_upgrade_rewrites_the_repo_copy_of_a_dashboard_imported_with_new_keys(other_instance, git_env):
    _store_legacy(other_instance, "gs legacy imported")  # an older QueryView wrote the repo
    _run(gitsync.sync(_default_ws()))  # this one imports it: the row already has the new keys
    assert "gs legacy imported" not in _run(legacy_names(_default_ws_id()))
    assert _run(gitsync.upgrade_legacy(_default_ws()))["gs legacy imported"] == "rewritten"
    assert "query: SELECT 1" in _remote_file(git_env, "gs legacy imported", "queries.yaml")


# req: storage, upgrade, script, untouched
def test_upgrade_leaves_a_dashboard_without_old_keys_as_written(git_env):
    _save("gs current keys", "<p>1</p>")
    _run(_astore(_default_ws(), "gs current keys"))
    before = _remote_log(git_env)
    assert "gs current keys" not in _run(gitsync.upgrade_legacy(_default_ws()))
    assert _remote_log(git_env) == before


# req: storage, upgrade, script, row
def test_upgrade_without_a_remote_rewrites_the_row():
    ws = _default_ws()
    _run(upsert_dashboard("gs legacy local", "<p>1</p>", _LEGACY_QUERIES, _LEGACY_PARAMS, workspace_id=ws.id))
    assert _run(gitsync.upgrade_legacy(ws))["gs legacy local"] == "rewritten"
    assert "gs legacy local" not in _run(legacy_names(ws.id))
    _run(delete_dashboard("gs legacy local", workspace_id=ws.id))


# req: storage, upgrade, old keys, repo
# req: storage, upgrade, old keys, refused
def test_a_repo_folder_reads_the_old_keys_and_an_agents_folder_refuses_them():
    files = {"dashboard.html": "", "queries.yaml": "q:\n  connection: warehouse\n  sql: SELECT 1\n"}
    read = dashboard_from_files(files, legacy=True)
    assert read["queries"] == {"q": {"connection": "warehouse", "query": "SELECT 1"}}
    with pytest.raises(GitSyncError) as e:
        dashboard_from_files(files)
    assert str(e.value) == "malformed dashboard file: query 'q': sql is now query"
