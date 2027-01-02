"""Shared fixtures for backend (non-e2e) tests.

Redirects the data directory to a per-session tempdir so tests don't touch the
real one, and resets the lazy module-level engine/schema state in
`queryview.connect` before tests run."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from queryview import workspaces
from queryview.app import create_app
from queryview.drivers import graphql_mock, rest_mock

# The one app the API tests share, as one process serves one.
app = create_app()


@pytest.fixture
def clone_base(tmp_path, monkeypatch) -> Path:
    """Redirect every workspace's sync clone into this test's tmpdir, so clones
    never land in the session data dir and can't leak between tests."""
    base = tmp_path / "clones"
    monkeypatch.setattr(workspaces, "folder_base", lambda: base)
    return base


@pytest.fixture
def git_env(tmp_path, clone_base):
    """A local bare repo as the default workspace's git-sync remote + a fresh
    per-workspace clone base dir. Resets the default workspace to 'no remote'
    on teardown so unconfigured-state tests stay valid."""
    import asyncio

    from queryview.workspaces import DEFAULT_WORKSPACE, update_workspace

    remote = tmp_path / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(remote)],
        check=True,
        capture_output=True,
    )
    asyncio.run(update_workspace(DEFAULT_WORKSPACE, remote=str(remote)))
    yield remote
    asyncio.run(update_workspace(DEFAULT_WORKSPACE, remote=None))


@pytest.fixture
def wipe_workspace_entities():
    """A callable that deletes every item a workspace's folder holds — teardown
    for import tests that must leave a non-default workspace empty so
    delete_workspace accepts it."""

    def _wipe(workspace_id: int) -> None:
        ws = asyncio.run(workspaces.by_id(workspace_id))
        for kind in workspaces.ITEM_FOLDERS:
            shutil.rmtree(workspaces.items_dir(ws) / kind, ignore_errors=True)

    return _wipe


@pytest.fixture(autouse=True)
def _own_folders(clone_base):
    """Every test's workspace folders are in its own tmpdir."""


@pytest.fixture
def default_ws_id() -> int:
    """The seeded default workspace's id, for store-level calls in tests."""
    import asyncio

    from queryview.workspaces import DEFAULT_WORKSPACE, resolve

    return asyncio.run(resolve(DEFAULT_WORKSPACE)).id


@pytest.fixture(scope="session", autouse=True)
def _isolated_db(tmp_path_factory: pytest.TempPathFactory):
    tmp: Path = tmp_path_factory.mktemp("qv_backend_tests")
    os.environ["DATA_DIR"] = str(tmp)
    # The agent's own DuckDB files go here (test_mcp_connections._agent_duck_config).
    os.environ["AGENT_FILE_PATHS"] = str(tmp_path_factory.mktemp("agent_files"))

    # Reset the lazy globals so the next DB touch picks up the new paths.
    import queryview.connect as _c

    # No pool: tests call asyncio.run per step, and a pooled engine's wait queue
    # binds to the first loop that has to wait, failing every later one.
    _c._engine = create_async_engine(f"sqlite+aiosqlite:///{_c._db_path()}", poolclass=NullPool)  # type: ignore[attr-defined]
    _c._schema_ready = False  # type: ignore[attr-defined]
    _c._key = None  # type: ignore[attr-defined]
    yield


@pytest.fixture(scope="module")
def _gql_server() -> Iterator[str]:
    # Per module, not per session: see graphql_mock.running.
    with graphql_mock.running() as port:
        yield f"http://127.0.0.1:{port}"


@pytest.fixture
def gql(_gql_server: str) -> str:
    """Base URL of the live mock GraphQL server, its data reset for this test."""
    graphql_mock.reset()
    return _gql_server


@pytest.fixture(scope="module")
def _rest_server() -> Iterator[str]:
    with rest_mock.running() as port:
        yield f"http://127.0.0.1:{port}"


@pytest.fixture
def rest(_rest_server: str) -> str:
    """Root URL of the live mock REST API (its endpoints are under `/v1`), nothing recorded yet."""
    rest_mock.reset()
    return _rest_server


def _git_in(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def local_repo(tmp_path) -> Path:
    """A git repo of the user's: one commit, a staged file and an unstaged
    edit, which no QueryView operation may touch."""
    repo = tmp_path / "project"
    (repo / "notes").mkdir(parents=True)
    (repo / "README.md").write_text("project\n")
    _git_in(repo, "init", "-b", "main")
    _git_in(repo, "config", "user.email", "dev@example.internal")
    _git_in(repo, "config", "user.name", "dev")
    _git_in(repo, "add", "README.md")
    _git_in(repo, "commit", "-m", "start")
    (repo / "notes" / "staged.txt").write_text("staged\n")
    _git_in(repo, "add", "notes/staged.txt")
    (repo / "README.md").write_text("project, edited\n")
    return repo
