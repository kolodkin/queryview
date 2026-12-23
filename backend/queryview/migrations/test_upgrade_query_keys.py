"""The one-off upgrade's command: prints each dashboard's outcome."""

from __future__ import annotations

import asyncio

from queryview.dashboard_entries import Entry
from queryview.dashboards import delete_dashboard, upsert_dashboard
from queryview.migrations import upgrade_query_keys
from queryview.workspaces import DEFAULT_WORKSPACE


def test_main_prints_each_outcome(default_ws_id, capsys):
    old: dict[str, Entry] = {"q": {"connection": "warehouse", "sql": "SELECT 1"}}
    asyncio.run(upsert_dashboard("uqk_old", "<p>1</p>", old, workspace_id=default_ws_id))
    upgrade_query_keys.main()
    assert f"{DEFAULT_WORKSPACE}: uqk_old: rewritten" in capsys.readouterr().out
    asyncio.run(delete_dashboard("uqk_old", workspace_id=default_ws_id))
