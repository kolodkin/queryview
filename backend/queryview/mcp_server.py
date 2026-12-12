"""The MCP layer: an MCPServer (mounted by app.py at /mcp) whose tools push
scripts/dashboards to a live QueryView browser session, delegating to the
in-process remote.py hub."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from . import dashboard_entries, dashboard_queries, gitsync, hook_run, hooks, remote, sessions
from .connect import (
    _data_dir,
    _gated_session,
    _session_conn,
    add_session_connection,
    agent_connections_for,
    execute_script,
    execute_script_at,
    get_session,
    list_databases_of,
    list_tables,
    open_saved,
    parse_driver_config,
    push,
    remove_session_connection,
    run_sql_at,
)
from .connect import run_sql as connect_run_sql
from .connect import select_database as connect_select_database
from .dashboard_entries import Entry
from .dashboard_params import parse_params
from .dashboards import _dashboard_event, get_dashboard
from .drivers.base import RUN_SQL_TIMEOUT_SECONDS
from .mcp_skills import SkillsExtension
from .validation import MAX_LIMIT, dashboard_params_error

mcp = MCPServer(
    "queryview",
    description="Local, agent-controlled SQL workbench for ClickHouse, Postgres, MySQL, DuckDB and SQLite.",
    instructions=(
        "Open your own tab with a new_* tool unless given a session id; never switch the user's session. "
        "Run SQL, reads and writes, with run_script (apply writes once), then push the final SQL with "
        "run=False. Dashboards only when asked. Full workflow: the queryview skill (skill://queryview/SKILL.md)."
    ),
    extensions=[SkillsExtension()],
)


@mcp.tool()
async def run_sql(
    session_id: str, sql: str, limit: int = 1000, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Run one read-only SQL statement on the session's connection and selected
    database, or on `connection` / `database` without switching the session,
    returning the rows to the agent (a push only fills the browser).
    Use it to explore schema and data before a push. Runs as written
    (SELECT, DESCRIBE, SHOW, EXPLAIN...): page with your own LIMIT/OFFSET.
    Stops after a minute.

    Returns {"ok": True, "database", "columns", "types", "rows": [[...]],
    "truncated"} — values typed as the driver returns them (64-bit integers and
    decimals as strings), `truncated` when rows past `limit` were dropped — or
    {"ok": False, "message"} (e.g. "not connected", "select a database first").
    The user can switch `database` from the connection pill; check it before
    deciding whether to fully-qualify tables as db.table.

    Args:
        session_id: The session id shown in the QueryView popover.
        sql: The SQL statement to run.
        limit: Most rows to return (default 1000, max 10000).
        connection: Run on this connection list_connections shows instead.
        database: Run on this database (of `connection`, else the session's).
    """
    limit = max(0, min(limit, MAX_LIMIT))
    deadline = RUN_SQL_TIMEOUT_SECONDS + 10  # past the drivers' own limits: a backstop
    try:
        async with asyncio.timeout(deadline):
            if connection is None and database is None:
                r = await connect_run_sql(session_id, sql, limit + 1)
            elif isinstance(t := await _lookup_target(session_id, connection, database), str):
                r = {"ok": False, "message": t}
            else:
                r = await run_sql_at(t.driver, t.config, t.database, sql, limit + 1)
    except TimeoutError:
        return {"ok": False, "message": f"query timed out after {deadline}s"}
    if not r["ok"]:
        return {"ok": False, "message": r["message"]}
    rows = r["data"]
    return {
        "ok": True,
        "database": r["database"],
        **_columns(r["meta"]),
        "rows": rows[:limit],
        "truncated": len(rows) > limit,
    }


def _columns(meta: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The agent-facing column shape of a driver's meta (None: no result set)."""
    if meta is None:
        return {"columns": None, "types": None}
    return {"columns": [c["name"] for c in meta], "types": [c["type"] for c in meta]}


@mcp.tool()
async def run_script(
    session_id: str, sql: str, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Run a `;`-separated script on the session's connection and selected
    database, or on `connection` / `database` without switching the session,
    like the Scripts page's Run all, returning each statement's result.
    The default way to run SQL, reads and writes alike: WRITES ARE ALLOWED, so
    apply them once (run_sql is the read-only alternative). Stops at the first
    error; rows per statement are capped and the script has a timeout.

    Returns {"ok": True, "database", "results": [{sql, ok, status, message,
    columns, types, rows, truncated, elapsed_ms}]}, one entry per statement run
    (columns/types/rows null when it returned no rows), or {"ok": False,
    "message"} (e.g. "sql required", "not connected", "select a database first").

    Args:
        session_id: The session id shown in the QueryView popover.
        sql: The script; separate statements with `;`.
        connection: Run on this connection list_connections shows instead.
        database: Run on this database (of `connection`, else the session's).
    """
    if not sql.strip():
        return {"ok": False, "message": "sql required"}
    if connection is None and database is None:
        r = await execute_script(session_id, sql)
    elif isinstance(t := await _lookup_target(session_id, connection, database), str):
        r = {"ok": False, "message": t}
    else:
        r = await execute_script_at(t.driver, t.config, t.database, sql)
    if not r["ok"]:
        return {"ok": False, "message": r["message"]}
    results = [
        {**{k: v for k, v in s.items() if k not in ("meta", "data")}, **_columns(s["meta"]), "rows": s["data"]}
        for s in r["results"]
    ]
    return {"ok": True, "database": r["database"], "results": results}


@mcp.tool()
async def push_script(
    session_id: str, sql: str, run: bool = False, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Replace the text of a live session's Scripts editor; with run=True the
    browser also runs it all. Results stay in the browser (use run_script to get
    them). Fails with "blocked, user editing" while the user types, or "not
    connected" / "select a database first" when the Scripts page can't open.
    The text lands on the unnamed scratchpad; a saved script is never changed.

    Args:
        session_id: The session id shown in the QueryView popover, or a new_* tool's.
        sql: The script; separate statements with `;`.
        run: Also run it (default False: load only).
        connection: Switch your own tab to this connection first (refused on
            any other session).
        database: Switch your own tab to this database first.
    """
    if why := await _switch_own(session_id, connection, database):
        return _failed(why)
    # Otherwise the push would wait in the browser and replay (run included)
    # whenever the user next opens Scripts.
    s, err = await _gated_session(session_id)
    if s is None:
        return _failed(err["message"])  # type: ignore[index]
    ok, message = remote.push(session_id, {"type": "script", "sql": sql, "run": run})
    return _with_url(session_id, {"ok": ok, "message": message, "database": s.database})


@mcp.tool()
async def session_info(session_id: str) -> dict[str, Any]:
    """What a QueryView session is on: its connection, selected database, the
    databases it can switch to, its workspace, and the selected database's
    tables. Start here to discover schema; then run_sql on the same session.

    Never switch the user's session: query another connection or database by
    passing `connection` / `database` to run_sql, or open a tab of your own on
    it with a new_* tool. Fully-qualify tables as db.table to reach another one.

    Args:
        session_id: The session id shown in the QueryView popover.

    Returns {"ok": True, "connected", "connection", "type", "scope",
    "created_by", "locked", "database", "databases", "workspace",
    "tables": [{name, ...}]}; a disconnected session
    has "connected": False and no connection fields; "tables" is empty until a
    database is selected. A session on a locked connection, which the agent may
    not query at all, returns only {"ok", "connected", "locked": True,
    "workspace", "tables": []}. Unknown session → {"ok": False, "message"}.
    """
    rec = await sessions.get_session_rec(session_id) if session_id else None
    if rec is None:
        return {"ok": False, "message": "unknown session"}
    info: dict[str, Any] = {"ok": True, "workspace": rec.workspace, **await get_session(session_id)}
    info.pop("unlocked", None)  # the tab's business, not the agent's
    if info.get("locked"):  # hidden from the agent: only that the session is on one
        info = {"ok": True, "workspace": rec.workspace, "connected": True, "locked": True, "tables": []}
    elif info["connected"]:
        info["connection"] = info.pop("name")
        listed = await list_tables(session_id)  # not ok until a database is picked
        tables: list[dict[str, Any]] = listed.get("tables") or []
        # The browse SELECT is for the Explorer UI; the agent writes its own SQL.
        info["tables"] = [{k: v for k, v in t.items() if k != "query"} for t in tables]
    return _with_url(session_id, info)


@mcp.tool()
async def list_connections(session_id: str) -> dict[str, Any]:
    """List the connections a session can use: its session connections (memory
    only, this session only) and the saved ones, each tagged with "scope"
    ("session" | "saved"), "created_by" ("agent" | "user") and "active".
    Locked saved connections are left out, even while a tab has one unlocked.

    You may open tabs on and query any ClickHouse, Postgres or MySQL one; remove_connection only
    scope="session", created_by="agent" entries.

    Returns {"ok": True, "connections": [{name, type, scope, created_by,
    active}]} or {"ok": False, "message"} for an unknown session.
    """
    rec = await sessions.get_session_rec(session_id)
    if rec is None:
        return {"ok": False, "message": "unknown session"}
    return {
        "ok": True,
        "connections": [
            {
                "name": c["name"],
                "type": c["type"],
                "scope": c["scope"],
                "created_by": c["created_by"],
                "active": c["name"] == rec.connection_name,  # names are unique
            }
            for c in await agent_connections_for(session_id)
        ],
    }


@mcp.tool()
async def list_databases(session_id: str, connection: str | None = None) -> dict[str, Any]:
    """List the databases of every connection list_connections shows (locked
    ones are left out), fetched live from each server; only `connection`'s
    when given.

    Returns {"ok": True, "connections": [{name, type, databases}]}, where a
    connection that cannot be reached has "error" in place of "databases";
    {"ok": False, "message"} for an unknown session, or a `connection` that is
    unknown or locked.
    """
    if await sessions.get_session_rec(session_id) is None:
        return {"ok": False, "message": "unknown session"}
    conns = [c for c in await agent_connections_for(session_id) if connection in (None, c["name"])]
    if connection is not None and not conns:
        return {"ok": False, "message": f'no connection named "{connection}"'}  # locked reads as unknown
    return {"ok": True, "connections": list(await asyncio.gather(*(_databases_of(session_id, c) for c in conns)))}


async def _databases_of(session_id: str, c: dict[str, Any]) -> dict[str, Any]:
    """One list_connections entry's {name, type} plus its "databases" or "error"."""
    databases, error = await list_databases_of(session_id, c["name"])
    return {"name": c["name"], "type": c["type"]} | (
        {"error": error} if databases is None else {"databases": databases}
    )


# Network drivers only: DuckDB's and SQLite's SQL read any file the backend can.
_AGENT_DRIVERS = ("clickhouse", "postgres", "mysql")
_FILE_REFUSED = f"the agent may switch only to {', '.join(_AGENT_DRIVERS)} connections"


@mcp.tool()
async def add_connection(session_id: str, name: str, type: str, config: dict[str, Any]) -> dict[str, Any]:
    """Add a session connection of your own: kept in this session's memory
    only, never saved, gone when the session is deleted or QueryView restarts.
    Checks it connects; a push with `connection` switches your own tab to it,
    and new_connection adds one to a new tab in one call.

    Args:
        session_id: The session id shown in the QueryView popover.
        name: A name no saved or session connection uses yet.
        type: "clickhouse", "postgres" or "mysql" (DuckDB and SQLite are refused: they read local files).
        config: {host, port, username, password}, plus an optional `database` to
            list and open only that one.

    Returns {"ok": True, "name", "type", "databases"} or {"ok": False, "message"}.
    """
    if await sessions.get_session_rec(session_id) is None:
        return {"ok": False, "message": "unknown session"}
    if type not in _AGENT_DRIVERS:
        return {"ok": False, "message": f"the agent may add only {', '.join(_AGENT_DRIVERS)} connections"}
    if not name.strip():
        return {"ok": False, "message": "name required"}
    _, parsed, error = parse_driver_config({**(config if isinstance(config, dict) else {}), "type": type})
    if error or parsed is None:
        return {"ok": False, "message": error or "invalid config"}
    state, message = await add_session_connection(session_id, name.strip(), parsed, type, "agent")
    if state is None:
        return {"ok": False, "message": message}
    return {"ok": True, "name": state.name, "type": type, "databases": state.databases}


@mcp.tool()
async def remove_connection(session_id: str, name: str) -> dict[str, Any]:
    """Remove a session connection you added (disconnecting the session if it
    was active). Saved and user-added connections are refused.

    Returns {"ok": True} or {"ok": False, "message"}.
    """
    sc = _session_conn(session_id, name)
    if sc is None or sc.created_by != "agent":
        whose = "a session connection the user added" if sc is not None else "not one of your session connections"
        return {"ok": False, "message": f'"{name}" is {whose}; ask the user to remove it in QueryView'}
    return await remove_session_connection(session_id, name)


async def _open_on(sid: str, connection: str | None, database: str | None) -> str | None:
    """Open `connection` (on `database`) on agent tab `sid`, or `database` alone
    on its connection: None when done, else why not. Locked connections are
    refused, and so are DuckDB and SQLite ones the agent did not add: they read
    local files."""
    if connection is None:
        r = await connect_select_database(sid, database or "")
        return None if r["ok"] else r["message"]
    # shortcut: no switching to file drivers until DuckDB reads blob storage instead of local files
    listed = await _agent_listed(sid, connection)
    if listed is not None and _file_refused(listed):
        return _FILE_REFUSED
    r = await open_saved(sid, connection, database, by="agent")
    return None if r["ok"] else r["message"]


async def _switch_own(sid: str, connection: str | None, database: str | None) -> str | None:
    """A push's `connection` / `database`: switch the session first, only if it
    is the agent's own unpinned tab (docs/user_guide/mcp.md, "Let the agent open
    its own tabs"). None when done or nothing changes, else why not."""
    if connection is None and database is None:
        return None
    rec = await sessions.get_session_rec(sid) if sid else None
    if rec is None:
        return "unknown session"
    if connection in (None, rec.connection_name) and database in (None, rec.database):
        return None
    if rec.tab is None or rec.label is not None:
        return "only the agent's own tabs change connection"
    return await _open_on(sid, connection if connection != rec.connection_name else None, database)


async def _lookup_target(
    session_id: str, connection: str | None, database: str | None
) -> dashboard_queries.Target | str:
    """Where a run naming `connection` / `database` goes, without switching the
    session: a federated entry's lookup, so the agent's connection rules hold.
    `database` alone stays on the session's connection. A message when refused."""
    rec = await sessions.get_session_rec(session_id) if session_id else None
    if rec is None:
        return "unknown session"
    name = connection or rec.connection_name
    if name is None:
        return "not connected"
    found = await _agent_lookup(session_id)(name, database)
    return found.message if isinstance(found, dashboard_queries.LookupError_) else found


async def _agent_listed(session_id: str, name: str) -> dict[str, Any] | None:
    return next((c for c in await agent_connections_for(session_id) if c["name"] == name), None)


def _file_refused(listed: dict[str, Any]) -> bool:
    return listed["created_by"] != "agent" and listed["type"] not in _AGENT_DRIVERS


def _agent_lookup(session_id: str) -> dashboard_queries.Lookup:
    """session_lookup held to the agent's connection rules (_open_on's). A connection
    list_connections hides, a locked one included, reads as unknown: the
    agent learns nothing about it."""
    inner = dashboard_queries.session_lookup(session_id)

    async def lookup(name: str, database: str | None) -> dashboard_queries.Target | dashboard_queries.LookupError_:
        listed = await _agent_listed(session_id, name)
        if listed is None:
            return dashboard_queries.LookupError_("unknown", f'unknown connection "{name}"')
        if _file_refused(listed):
            return dashboard_queries.LookupError_("failed", _FILE_REFUSED)
        found = await inner(name, database)
        if isinstance(found, dashboard_queries.LookupError_) and found.status == "locked":
            # Locked after the listing above.
            return dashboard_queries.LookupError_("unknown", f'unknown connection "{name}"')
        return found

    return lookup


async def _named_refusal(session_id: str, queries: Mapping[str, Entry], params: object) -> str | None:
    """The first named connection the agent may not reach, as
    `"{query or param}: {why}"`, queries first; None when all are reachable."""
    named = [(n, dashboard_entries.entry_connection(e)) for n, e in queries.items()]
    named += [(p.name, (p.connection, p.database)) for p in parse_params(params) if p.options_sql and p.connection]
    lookup, seen = _agent_lookup(session_id), set()
    for who, pair in named:
        if pair is None or pair in seen:
            continue
        seen.add(pair)
        found = await lookup(*pair)
        if isinstance(found, dashboard_queries.LookupError_):
            return f"{who}: {found.message}"
    return None


@mcp.tool()
async def open_explorer(
    session_id: str, table: str | None = None, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Open the browser's Explorer page (the table navigator) on the session's
    database; with `table`, browse that table's rows (SELECT * with field and
    order-by pickers). Use push_script instead for custom SQL.

    Returns {"ok", "message", "database"}; not ok when the session can't query
    (not connected, no database, locked), the table isn't in the database, or
    the push fails (unknown session, "blocked, user editing").

    Args:
        session_id: The session id shown in the QueryView popover, or a new_* tool's.
        table: Optional table name as session_info's "tables" lists it.
        connection: Switch your own tab to this connection first (refused on
            any other session).
        database: Switch your own tab to this database first.
    """
    if why := await _switch_own(session_id, connection, database):
        return _failed(why)
    s, err = await _gated_session(session_id)
    if s is None:
        return _failed(err["message"])  # type: ignore[index]
    if table is not None:
        listed = await list_tables(session_id)
        if not listed["ok"]:
            return {"ok": False, "message": listed["message"], "database": s.database}
        # A truncated list can't prove absence; the Explorer drops an unknown table itself.
        if not listed.get("truncated") and not any(t["name"] == table for t in listed["tables"]):
            return {"ok": False, "message": f'no table "{table}" in {s.database}', "database": s.database}
    ok, message = await push(session_id, {"type": "explorer", "table": table})
    return _with_url(session_id, {"ok": ok, "message": message, "database": s.database})


async def _session_workspace_rec(session_id: str | None):
    """The workspace the given session is on, read from its row, else the
    fallback workspace. MCP is deliberately workspace-unaware: the human picks
    the workspace in the UI; the agent works in session scope."""
    from . import workspaces

    name = await sessions.workspace_of(session_id) if session_id else None
    return await (workspaces.resolve(name) if name else workspaces.fallback())


@mcp.tool()
async def list_dashboards(session_id: str | None = None) -> dict[str, Any]:
    """List the saved dashboards (names + metadata, no HTML/queries payload).

    Use this to discover dashboard names — e.g. to pick a `name` for
    git_history/git_restore with kind="dashboard", or to edit one
    with push_dashboard.

    Args:
        session_id: Optional armed-session id; scopes the list to that
            session's workspace (default workspace otherwise).

    Returns {"dashboards": [{name, updated_at}]}; updated_at is
    unix ms.
    """
    from .dashboards import list_dashboards as _list_dashboards

    ws = await _session_workspace_rec(session_id)
    return {"dashboards": await _list_dashboards(ws.id)}


@mcp.tool()
async def push_dashboard(
    session_id: str,
    html: str | None = None,
    queries: Mapping[str, Entry] | None = None,
    params: list[dict[str, Any]] | None = None,
    name: str | None = None,
    dir: str | None = None,
    connection: str | None = None,
    database: str | None = None,
) -> dict[str, Any]:
    """Push a dashboard to a live QueryView session.

    Prefer `dir` when the server runs on your machine: write the files to your
    scratchpad once, and a re-push after an edit is a short call.

    The dashboard renders immediately in the browser as a DRAFT: nothing is
    written to the store until the user's **Save** in the dashboard view. Omit `name` for a new dashboard:
    the user names it on Save. With the `name` of a saved dashboard (see
    list_dashboards) the push edits that one. Re-push to update it. Its queries
    run on the viewing session's connection and selected database, unless every
    one names a connection as `{connection, sql, database?}` (federated, see
    docs/user_guide/dashboard.md); a named connection follows the agent's
    connection rules, and one the agent may not use refuses the push.

    The browser consumes the results, not the agent: the HTML reads them from a
    `window.queries` global, a column-oriented map
    `{query_name: {column_name: [values, …]}}` — e.g.
    `window.queries.sales.revenue`. Load chart libraries from a CDN if needed.

    `params` declares selectors substituted into the queries' `{name}`
    placeholders (kinds value / identifier / dimension / text / each, `options`
    or `options_sql`, `default: none`; a query naming an `each` runs once per
    option, rows stacked); the page gets them as `window.params` and
    re-runs with `window.setParams({...})`. See docs/user_guide/dashboard.md.

    The HTML may use `<qv-select-view query="name">` (a paged results table
    over that query, with `<template column="col">` children designing cells
    via `{cell}` / `{row.<column>}`) and `<qv-param name="p">` (a selector for
    a param). A query a `<qv-select-view>` names is not in `window.queries`.
    Any element with `data-qv-query="name"` (and optional `data-qv-column`)
    shows row 1 of that column as text and follows re-runs.

    Args:
        session_id: The session id shown in the QueryView popover.
        html: The dashboard HTML document (renders in a sandboxed iframe).
        queries: Map of query name to SQL or {connection, sql, database?}.
        params: Optional selector specs (see above).
        name: Optional name of an existing saved dashboard to edit; any other
            name is refused.
        dir: Absolute path of a folder holding `dashboard.html`,
            `queries.yaml` (a map like `queries`) and optionally `meta.yaml`
            (`params`), instead of `html` and `queries`. Inline `params` win
            over meta.yaml; a `name` there is ignored.
        connection: Switch your own tab to this connection first (refused on
            any other session).
        database: Switch your own tab to this database first.

    Returns {ok, pushed, message, database}; "not connected" if
    the session has no connection and the dashboard is not federated.
    """
    if why := await _switch_own(session_id, connection, database):
        return _push_failed(why)
    rec = await sessions.get_session_rec(session_id) if session_id else None
    if rec is None:
        return _push_failed("not connected")
    if dir:
        if html is not None or queries is not None:
            return _push_failed("pass either `html` and `queries`, or `dir`")
        try:
            d = await asyncio.to_thread(_read_dashboard_dir, dir)
        except (ValueError, gitsync.GitSyncError) as e:
            return _push_failed(str(e))
        html, queries = d["html"], d["queries"]
        params = d["params"] if params is None else params
    if html is None or queries is None:
        return _push_failed("pass `html` and `queries`, or `dir`")
    perr = dashboard_entries.queries_error(queries) or dashboard_params_error(params)
    if perr is not None:
        return _push_failed(perr)
    try:
        federated = dashboard_entries.is_federated(queries, params)
    except ValueError as e:
        return _push_failed(str(e))
    if not federated and rec.connection_name is None:
        return _push_failed("not connected")
    if federated and (refusal := await _named_refusal(session_id, queries, params)):
        return _push_failed(refusal)
    if name and await get_dashboard(name, (await _session_workspace_rec(session_id)).id) is None:
        return _push_failed(_NEW_NAME.format(kind="dashboard", name=name))
    pushed, message = await push(session_id, _dashboard_event(name or "", html, dict(queries), params))
    return _with_url(
        session_id,
        {
            "ok": pushed,
            "pushed": pushed,
            "message": message,
            # A refused push on a locked connection names no database.
            "database": None
            if not pushed and (await get_session(session_id)).get("locked")
            else await sessions.database_of(session_id),
        },
    )


# How long a whole run_dashboard may take: DuckDB's page queries have no timer of their own.
RUN_DASHBOARD_TIMEOUT_SECONDS: float = RUN_SQL_TIMEOUT_SECONDS


@mcp.tool()
async def run_dashboard(
    session_id: str,
    queries: Mapping[str, Entry] | None = None,
    params: list[dict[str, Any]] | None = None,
    values: dict[str, Any] | None = None,
    dir: str | None = None,
    limit: int = 100,
    connection: str | None = None,
    database: str | None = None,
) -> dict[str, Any]:
    """Run a draft dashboard's queries on the session's connection and selected
    database, or on the connections they name (see push_dashboard), with
    `values` substituted into their `{name}` placeholders, as the page itself
    would, returning the rows to the agent. Use it to test a
    draft's queries before push_dashboard: nothing reaches the browser.

    Returns {"ok": True, "database", "results": {query: {column: [values]}},
    "meta": {query: [{name, type}]}, "params": [{name, kind, options, value}]}
    (`results` is what the page reads as `window.queries`) or {"ok": False,
    "message"}, with "params" when they resolved. A query waiting on a param
    with no choice is absent from `results`. The run stops at the first failing
    query, whose name opens the message, and after a minute. A federated run
    needs no session connection, only a known session; its reply, failed or not, adds "connections":
    [{name, database, status, queries, message?}], and "database" is null.

    Args:
        session_id: The session id shown in the QueryView popover.
        queries: Map of query name to SQL or {connection, sql, database?}.
        params: Optional selector specs, as push_dashboard takes them.
        values: Map of param name to chosen value; a param left out, or given a
            value its options do not offer, takes its default (a
            `workspace.<name>` one left out takes its stored value first).
        dir: Absolute path of a dashboard folder (see push_dashboard), instead
            of `queries`; its dashboard.html is not needed. Inline `params` win over meta.yaml.
        limit: Most rows of each query (default 100, max 1000).
        connection: Run an unfederated draft on this connection instead,
            without switching the session: every query and options_sql param
            names it, as a federated draft would.
        database: The database for `connection` (alone: the session's
            connection on this database).
    """
    if dir:
        if queries is not None:
            return {"ok": False, "message": "pass either `queries`, or `dir`"}
        try:
            d = await asyncio.to_thread(_read_dashboard_dir, dir, False)
        except (ValueError, gitsync.GitSyncError) as e:
            return {"ok": False, "message": str(e)}
        queries = d["queries"]
        params = d["params"] if params is None else params
    qerr = None if queries is None else dashboard_entries.queries_error(queries)
    if qerr is not None:
        return {"ok": False, "message": qerr}
    queries = dashboard_entries.clean_queries(queries)  # a blank one is skipped, as on the page
    if not queries:
        return {"ok": False, "message": "no runnable query in `dir`" if dir else "pass `queries`, or `dir`"}
    perr = dashboard_params_error(params)
    if perr is not None:
        return {"ok": False, "message": perr}
    limit = max(1, min(limit, dashboard_queries.DASHBOARD_ROW_CAP))
    try:
        named = dashboard_entries.is_federated(queries, params)
    except ValueError:
        named = False  # the run below refuses a mixed dashboard
    if connection is not None or database is not None:
        if not all(isinstance(v, str) for v in queries.values()):  # federated or mixed
            return {"ok": False, "message": "`connection` / `database` are for a draft whose queries name none"}
        rec = await sessions.get_session_rec(session_id) if session_id else None
        on = connection or (rec.connection_name if rec else None)
        if on is None:
            return {"ok": False, "message": "unknown session" if rec is None else "not connected"}
        queries, params = _named_on(queries, params, on, database)
        named = True
    if named and await sessions.get_session_rec(session_id) is None:
        return {"ok": False, "message": "unknown session"}
    try:
        async with asyncio.timeout(RUN_DASHBOARD_TIMEOUT_SECONDS):
            r = await dashboard_queries.run_dashboard(
                session_id,
                queries,
                params,
                dashboard_queries.clean_values(values, params),
                limit,
                _agent_lookup(session_id),
            )
    except TimeoutError:
        return {"ok": False, "message": f"dashboard run timed out after {RUN_DASHBOARD_TIMEOUT_SECONDS}s"}
    federated = {"connections": r["connections"]} if "connections" in r else {}
    if not r["ok"]:
        return {"ok": False, "message": r["message"], **dashboard_queries.resolved_part(r), **federated}
    return {
        "ok": True,
        # A federated run is on no one database, and names not a locked session's.
        "database": None if federated else await sessions.database_of(session_id),
        **{k: r[k] for k in ("results", "meta", "params")},
        **federated,
    }


def _named_on(
    queries: Mapping[str, Entry], params: list[dict[str, Any]] | None, connection: str, database: str | None
) -> tuple[dict[str, Entry], list[dict[str, Any]] | None]:
    """An unfederated draft made federated on `connection`: each query, and
    each options_sql param naming no connection, names it."""
    on: dict[str, Any] = {"connection": connection, **({"database": database} if database else {})}
    named = {k: {**on, "sql": v} if isinstance(v, str) else v for k, v in queries.items()}
    if params is None:
        return named, None  # type: ignore[return-value]
    return named, [  # type: ignore[return-value]
        {**p, **on} if isinstance(p, dict) and p.get("options_sql") and not p.get("connection") else p for p in params
    ]


@mcp.tool()
async def list_hooks(session_id: str | None = None) -> dict[str, Any]:
    """List the saved hooks (names and intervals, no script): the names
    push_hook accepts.

    Args:
        session_id: Optional armed-session id; scopes the list to that
            session's workspace (default workspace otherwise).

    Returns {"hooks": [{name, every, updated_at}]}; updated_at is unix ms.
    """
    ws = await _session_workspace_rec(session_id)
    return {"hooks": await hooks.list_hooks(ws.id)}


def _hook_from_dir(dir: str) -> dict[str, Any]:
    return hooks.hook_from_files(_read_dir(dir, hooks.HOOK_FILES, {"meta.yaml"}))


def _hook_refused(message: str) -> dict[str, Any]:
    return {"ok": False, "pushed": False, "message": message}


@mcp.tool()
async def push_hook(
    session_id: str,
    script: str | None = None,
    every: int | None = None,
    env: list[str] | None = None,
    name: str | None = None,
    dir: str | None = None,
) -> dict[str, Any]:
    """Push a hook to a live QueryView session's Hooks page (/hooks).

    A hook is a Python script QueryView runs on a schedule; what its
    `async def hook()` returns (a string) becomes the workspace parameter
    `workspace.<name>`. Inside it, `await query(connection, sql)` reads a saved
    connection and `await fetch(url)` GETs an allowed host; see
    docs/user_guide/hooks.md. Try it with run_hook first.

    The hook shows as a DRAFT: nothing is saved until the user's **Save** on
    the page. Omit `name` for a new hook: the user names it on Save. With the
    `name` of a saved hook (see list_hooks) the push edits that one, and what
    you leave out keeps its saved value.

    Args:
        session_id: The session id shown in the QueryView popover.
        script: The script, defining `async def hook()`.
        every: Seconds between runs, at least 60 (default 600).
        env: Environment variable names the script may read.
        name: Optional name of a saved hook to edit; any other is refused.
        dir: Absolute path of a folder holding `hook.py` and optionally
            `meta.yaml` (`every`, `env`), instead of `script`. Inline values
            win over meta.yaml; a `name` there is ignored.

    Returns {ok, pushed, message}.
    """
    folder: dict[str, Any] = {}
    if dir:
        if script is not None:
            return _hook_refused("pass either `script`, or `dir`")
        try:
            folder = await asyncio.to_thread(_hook_from_dir, dir)
        except ValueError as e:
            return _hook_refused(str(e))
    saved: dict[str, Any] = {"script": None, "every": 600, "env": []}
    if name:
        found = await hooks.get_hook(name, (await _session_workspace_rec(session_id)).id)
        if found is None:
            return _hook_refused(_NEW_NAME.format(kind="hook", name=name))
        saved = found

    def pick(key: str, inline: Any) -> Any:
        """Inline wins over the folder, which wins over the saved hook."""
        return next((v for v in (inline, folder.get(key), saved[key]) if v is not None), None)

    draft = {"script": pick("script", script), "every": pick("every", every), "env": pick("env", env)}
    if why := hooks.hook_body_error(draft["script"], draft["every"], draft["env"]):
        return _hook_refused(why)
    pushed, message = remote.push(session_id, {"type": "hook", "name": name or "", **draft})
    return _with_url(session_id, {"ok": pushed, "pushed": pushed, "message": message})


@mcp.tool()
async def run_hook(
    session_id: str, script: str | None = None, env: list[str] | None = None, dir: str | None = None
) -> dict[str, Any]:
    """Run a hook script once, as the Hooks page's **Run now** does, and return
    what `hook()` returned, or why it failed. Nothing is stored and nothing
    reaches the browser.

    Args:
        session_id: The session id shown in the QueryView popover.
        script: The script, defining `async def hook()`.
        env: Environment variable names the script may read.
        dir: A folder as for push_hook, instead of `script`; an inline `env`
            wins over its meta.yaml.

    Returns {ok: true, value} or {ok: false, message}.
    """
    if dir:
        if script is not None:
            return {"ok": False, "message": "pass either `script`, or `dir`"}
        try:
            folder = await asyncio.to_thread(_hook_from_dir, dir)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        script, env = folder["script"], folder["env"] if env is None else env
    env = env or []
    if why := hooks.hook_body_error(script, hooks.MIN_EVERY, env):
        return {"ok": False, "message": why}
    try:
        return {"ok": True, "value": await hook_run.run_script(script, env, hook_run.make_host())}  # type: ignore[arg-type]  # checked above
    except hook_run.HookError as e:
        return {"ok": False, "message": str(e)}


_DIR_FILE_MAX = 5_000_000  # bytes; far above any real dashboard


def _read_dashboard_dir(path: str, html: bool = True) -> dict[str, Any]:
    """A dashboard (name None when meta.yaml gives none) from a folder in the
    git-sync layout; without `html`, dashboard.html is not read."""
    files = tuple(f for f in gitsync.DASHBOARD_FILES if html or f != "dashboard.html")
    texts = _read_dir(path, files, {"meta.yaml"})
    return gitsync.dashboard_from_files({"dashboard.html": "", **texts})


def _read_dir(path: str, files: tuple[str, ...], optional: set[str]) -> dict[str, str]:
    """The texts of an agent's folder: only `files`, never through a symlink
    and never inside the data dir, so `dir` can't aim at an arbitrary file or
    another workspace's clone. An `optional` file that is absent is left out."""
    root = Path(path)
    if not root.is_absolute():
        raise ValueError("`dir` must be an absolute path")
    texts: dict[str, str] = {}
    for fname in files:
        p = root / fname
        if p.resolve().is_relative_to(_data_dir().resolve()):  # resolved: a symlink can't reach in either
            raise ValueError("`dir` may not be inside the QueryView data dir")
        if fname in optional and not os.path.lexists(p):
            continue
        # is_file also keeps a FIFO from blocking the read; errors stay vague: no filesystem oracle.
        # shortcut: checked, then read by path (a swap in between gets through), open with O_NOFOLLOW if `dir` must hold against a local racer
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > _DIR_FILE_MAX:
                raise OSError
            texts[fname] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ValueError(f"cannot read {fname} in `dir` (a UTF-8 file up to {_DIR_FILE_MAX} bytes)") from None
    return texts


# Agents edit saved entities or push unnamed drafts; only the user names one.
_NEW_NAME = 'no saved {kind} named "{name}"; omit `name` to push a draft the user names and saves'


def _failed(message: str) -> dict[str, Any]:
    return {"ok": False, "message": message, "database": None}


def _push_failed(message: str) -> dict[str, Any]:
    return {**_failed(message), "pushed": False}


# --- Agent tabs: one call opens a tab and fills it ---------------------------
# (docs/user_guide/mcp.md, "Let the agent open its own tabs")


async def _in_new_tab(
    session_name: str,
    connection: str | None,
    database: str | None,
    ctx: Context | None,
    fail: Callable[[str], dict[str, Any]],
    fill: Callable[[str], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Create an agent tab named `session_name`, open `connection` / `database`
    on it, then `fill` it. A refused connection or fill deletes the tab again."""
    name = session_name.strip()
    if not name:
        return fail("session_name required")
    if database is not None and connection is None:
        return fail("`database` needs a `connection`")
    sid = (await sessions.create_tab(name)).id
    remote.open_pending(sid)
    _tab_urls[sid] = f"{_origin(ctx)}/?session={sid}"
    r: dict[str, Any] = {"ok": False}  # a fill that raises leaves no tab either
    try:
        why = await _open_on(sid, connection, database) if connection is not None else None
        r = fail(why) if why else await fill(sid)
    finally:
        if not r["ok"]:
            remote.unregister(sid)
            _tab_urls.pop(sid, None)
            await sessions.delete_session(sid)
    return r if r["ok"] else {k: v for k, v in r.items() if k not in ("session_id", "url")}


@mcp.tool()
async def new_script(
    session_name: str,
    sql: str,
    connection: str,
    database: str | None = None,
    run: bool = False,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """push_script into a new tab of your own on `connection` / `database`, in
    one call. The tab lists as "Agent › <session_name>", arms itself on load
    and is gone once closed; a push waits for it a minute at most.

    Returns push_script's reply plus "session_id" and "url". A refused
    connection or push creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """
    return await _in_new_tab(session_name, connection, database, ctx, _failed, lambda sid: push_script(sid, sql, run))


@mcp.tool()
async def new_dashboard(
    session_name: str,
    html: str | None = None,
    queries: Mapping[str, Entry] | None = None,
    params: list[dict[str, Any]] | None = None,
    name: str | None = None,
    dir: str | None = None,
    connection: str | None = None,
    database: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """push_dashboard into a new tab of your own, in one call: on `connection` /
    `database`, or on none for a federated draft. Arguments and reply as
    push_dashboard's, plus "session_id" and "url"; a refused push creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """
    return await _in_new_tab(
        session_name,
        connection,
        database,
        ctx,
        _push_failed,
        lambda sid: push_dashboard(sid, html, queries, params, name, dir),
    )


@mcp.tool()
async def new_hook(
    session_name: str,
    script: str | None = None,
    every: int | None = None,
    env: list[str] | None = None,
    name: str | None = None,
    dir: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """push_hook into a new tab of your own, in one call. Arguments and reply as
    push_hook's, plus "session_id" and "url"; a refused push creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """
    return await _in_new_tab(
        session_name, None, None, ctx, _hook_refused, lambda sid: push_hook(sid, script, every, env, name, dir)
    )


@mcp.tool()
async def new_explorer(
    session_name: str,
    connection: str,
    database: str | None = None,
    table: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """open_explorer in a new tab of your own on `connection` / `database`, in
    one call. Reply as open_explorer's, plus "session_id" and "url"; a refusal
    creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """
    return await _in_new_tab(session_name, connection, database, ctx, _failed, lambda sid: open_explorer(sid, table))


@mcp.tool()
async def new_connection(
    session_name: str, name: str, type: str, config: dict[str, Any], ctx: Context | None = None
) -> dict[str, Any]:
    """add_connection to a new tab of your own and open it there, in one call.
    Arguments as add_connection's; reply too, plus "session_id" and "url". A
    refusal creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """

    async def fill(sid: str) -> dict[str, Any]:
        added = await add_connection(sid, name, type, config)
        if added["ok"] and (why := await _open_on(sid, name.strip(), None)):
            return {"ok": False, "message": why}
        return _with_url(sid, added)

    return await _in_new_tab(session_name, None, None, ctx, lambda m: {"ok": False, "message": m}, fill)


# The link of each tab this process opened, so every reply about it can carry
# it: the agent can re-open or hand over a tab without keeping the link itself.
_tab_urls: dict[str, str] = {}


def _with_url(session_id: str, reply: dict[str, Any]) -> dict[str, Any]:
    url = _tab_urls.get(session_id)
    return {**reply, "session_id": session_id, "url": url} if url else reply


def _origin(ctx: Context | None) -> str:
    """The scheme and host the MCP client reached us on, so the link it gets
    works from where it is."""
    request = ctx.request_context.request if ctx is not None else None
    return f"{request.url.scheme}://{request.url.netloc}" if request is not None else ""


async def _git_tool(coro) -> dict[str, Any]:
    """Await a gitsync operation, mapping its result (or GitSyncError) to the
    tool result — the one place the git-tool error contract lives."""
    try:
        return {"ok": True, **(await coro)}
    except gitsync.GitSyncError as e:
        return {"ok": False, "message": str(e)}


@mcp.tool()
async def git_history(
    kind: str,
    name: str,
    before: str | None = None,
    limit: int = 10,
    session_id: str | None = None,
) -> dict[str, Any]:
    """List an entity's backup revisions (commits touching it), newest first.

    Args:
        kind: "dashboard" (the only kind).
        name: The entity's name.
        before: A sha from a previous page; returns strictly older revisions.
        limit: Page size (default 10).
        session_id: Optional armed-session id; the operation runs in that
            session's workspace (default workspace otherwise).

    Returns {ok, revisions: [{sha, date, message}], has_more}; date is unix ms.
    Pass a sha to git_restore's `ref` to restore that revision.
    """
    ws = await _session_workspace_rec(session_id)
    return await _git_tool(gitsync.history(ws, kind, name, before, limit))


@mcp.tool()
async def git_restore(
    kind: str,
    name: str,
    ref: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Overwrite the local DB copy of one dashboard with a git revision.

    Reads the entity's files at `ref` (default: the remote branch head) and
    upserts them into the store. Git history is untouched — HEAD never moves;
    the user's next Save simply commits on top.

    Args:
        kind: "dashboard" (the only kind).
        name: The entity's name.
        ref: A sha from git_history or a branch name, read as origin/<name>
            (default: latest backup).
        session_id: Optional armed-session id; the operation runs in that
            session's workspace (default workspace otherwise).

    Returns {ok, restored, sha} or {ok: False, message}.
    """
    ws = await _session_workspace_rec(session_id)
    return await _git_tool(gitsync.restore(ws, kind, name, ref))
