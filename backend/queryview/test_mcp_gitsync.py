"""The git MCP tools: registration and delegation to gitsync (errors come
back as {ok: False} rather than raising, matching the other tools)."""

from __future__ import annotations

import asyncio

from queryview import gitsync, remote, sessions
from queryview.dashboards import DASHBOARD
from queryview.mcp_server import git_history, git_restore, mcp
from queryview.workspaces import create_workspace, delete_workspace, resolve


def _run(coro):
    return asyncio.run(coro)


# req: gitsync, agent, tools
def test_git_tools_are_registered():
    names = {t.name for t in _run(mcp.list_tools())}
    assert {"git_history", "git_restore"} <= names
    assert not {"git_store", "git_sync", "git_commit"} & names  # only a user's Save commits


# req: gitsync, agent, refused
def test_git_tools_report_a_plain_folder(clone_base):
    for r in (_run(git_restore("dashboard", "x")), _run(git_history("dashboard", "x"))):
        assert r["ok"] is False and "not a git repo" in r["message"]
    assert _run(git_history("hook", "x"))["ok"] is False


# req: gitsync, agent, workspace
def test_git_tools_work_in_the_sessions_workspace(local_repo):
    _run(create_workspace("mcp-lp", local_path=str(local_repo)))
    ws = _run(resolve("mcp-lp"))
    board = {"name": "sess dash", "html": "<p>v1</p>", "queries": {"q": "SELECT 1"}, "params": []}
    first = _run(gitsync.save(ws, DASHBOARD, board))["sha"]
    _run(gitsync.save(ws, DASHBOARD, {**board, "html": "<p>v2</p>"}))
    rec = _run(sessions.create_session())
    _run(sessions.patch_session(rec.id, workspace="mcp-lp"))
    rid = remote.register(rec.id)
    try:
        r = _run(git_history("dashboard", "sess dash", session_id=rid))
        assert r["ok"] is True and [v["sha"] for v in r["revisions"]][-1] == first
        assert _run(git_restore("dashboard", "sess dash", first, session_id=rid)) == {
            "ok": True,
            "restored": True,
            "sha": first,
        }
        assert (local_repo / "dashboards" / "sess dash" / "dashboard.html").read_text() == "<p>v1</p>"
        assert _run(git_history("dashboard", "sess dash"))["ok"] is False  # the default workspace: no repo
    finally:
        remote.unregister(rid)
        _run(gitsync.delete(ws, DASHBOARD, "sess dash"))
        _run(delete_workspace("mcp-lp"))
