"""The MCP layer: an MCPServer (mounted by app.py at /mcp) whose tools push
scripts/dashboards to a live QueryView browser session, delegating to the
in-process remote.py hub."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Context, MCPServer

from . import dashboard_entries, dashboard_queries, gitsync, hook_run, hooks, remote, sessions
from .connect import (
    AGENT_CONNS,
    LOCKED,
    _data_dir,
    _gated_session,
    _lock_hash_of,
    _resolve,
    _session_conn,
    _SessionState,
    _unlocked_session,
    add_session_connection,
    agent_connections_for,
    around,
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
from .dashboard_entries import Entry
from .dashboard_params import Param, parse_params, substitute
from .dashboards import DASHBOARD_FILES, _dashboard_event, dashboard_exists, dashboard_from_files
from .drivers import DRIVERS
from .drivers.base import RUN_SQL_TIMEOUT_SECONDS, DriverConfig, agent_file_paths, in_agent_paths, is_inside
from .drivers.rowgraph import node_id
from .errors import StatusError
from .itemfiles import ItemError
from .mcp_skills import SkillsExtension
from .render import with_where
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
async def run_query(
    session_id: str, query: str, limit: int = 1000, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Run one read-only SQL statement on the session's connection and selected
    database, or on `connection` / `database` without switching the session,
    returning the rows to the agent (a push only fills the browser).
    Use it to explore schema and data before a push. Runs as written
    (SELECT, DESCRIBE, SHOW, EXPLAIN...): page with your own LIMIT/OFFSET.
    Stops after a minute. On a GraphQL connection the statement is a GraphQL query (mutations are refused). On a REST connection it is a request line,
    `GET /orders?status=open&limit=$limit&offset=$offset` (QueryView fills `$limit`, `$offset`, `$page`). On a Neo4j connection the statement is Cypher
    (page with SKIP/LIMIT); nodes and relationships come back as objects.

    Returns {"ok": True, "database", "columns", "types", "rows": [[...]],
    "truncated"} — values typed as the driver returns them (64-bit integers and
    decimals as strings), `truncated` when rows past `limit` were dropped — or
    {"ok": False, "message"} (e.g. "not connected", "select a database first").
    The user can switch `database` from the connection pill; check it before
    deciding whether to fully-qualify tables as db.table.

    Args:
        session_id: The session id shown in the QueryView popover.
        query: The statement to run: SQL, or Cypher on Neo4j.
        limit: Most rows to return (default 1000, max 10000).
        connection: Run on this connection list_connections shows instead.
        database: Run on this database (of `connection`, else the session's).
    """
    limit = max(0, min(limit, MAX_LIMIT))
    deadline = RUN_SQL_TIMEOUT_SECONDS + 10  # past the drivers' own limits: a backstop
    try:
        async with asyncio.timeout(deadline):
            t = await _target(session_id, connection, database)
            r = t if isinstance(t, dict) else await run_sql_at(t.driver, t.config, t.database, query, limit + 1)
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
    session_id: str, script: str, connection: str | None = None, database: str | None = None
) -> dict[str, Any]:
    """Run a `;`-separated script on the session's connection and selected
    database, or on `connection` / `database` without switching the session,
    like the Scripts page's Run all, returning each statement's result.
    The default way to run SQL, reads and writes alike: WRITES ARE ALLOWED, so
    apply them once (run_query is the read-only alternative). On a connection
    marked read-only each statement runs as run_query's instead, on its own
    connection: writes are refused and SET or BEGIN do not carry. Stops at the first
    error; rows per statement are capped and the script has a timeout.

    Returns {"ok": True, "database", "results": [{statement, ok, status, message,
    columns, types, rows, truncated, elapsed_ms}]}, one entry per statement run
    (columns/types/rows null when it returned no rows), or {"ok": False,
    "message"} (e.g. "script required", "not connected", "select a database first").

    Args:
        session_id: The session id shown in the QueryView popover.
        script: The script; separate statements with `;`.
        connection: Run on this connection list_connections shows instead.
        database: Run on this database (of `connection`, else the session's).
    """
    if not script.strip():
        return {"ok": False, "message": "script required"}
    t = await _target(session_id, connection, database)
    r = t if isinstance(t, dict) else await execute_script_at(t.driver, t.config, t.database, script)
    if not r["ok"]:
        return {"ok": False, "message": r["message"]}
    results = [
        {**{k: v for k, v in s.items() if k not in ("meta", "data")}, **_columns(s["meta"]), "rows": s["data"]}
        for s in r["results"]
    ]
    return {"ok": True, "database": r["database"], "results": results}


@mcp.tool()
async def push_script(session_id: str, script: str, run: bool = False) -> dict[str, Any]:
    """Replace the text of a live session's Scripts editor; with run=True the
    browser also runs it all. Results stay in the browser (use run_script to get
    them). Fails with "blocked, user editing" while the user types, or "not
    connected" / "select a database first" when the Scripts page can't open.
    The text lands on the unnamed scratchpad; a saved script is never changed.

    Args:
        session_id: The session id shown in the QueryView popover, or a new_* tool's.
        script: The script; separate statements with `;`.
        run: Also run it (default False: load only).
    """
    # Otherwise the push would wait in the browser and replay (run included)
    # whenever the user next opens Scripts.
    s, err = await _agent_session(session_id)
    if s is None:
        return _failed(err["message"])  # type: ignore[index]
    ok, message = remote.push(session_id, {"type": "script", "script": script, "run": run})
    return _with_url(session_id, {"ok": ok, "message": message, "database": s.database})


@mcp.tool()
async def session_info(session_id: str) -> dict[str, Any]:
    """What a QueryView session is on: its connection, selected database, the
    databases it can switch to, its workspace, and the selected database's
    tables. Start here to discover schema; then run_query on the same session.

    Never switch the user's session: query another connection or database by
    passing `connection` / `database` to run_query, or open a tab of your own on
    it with a new_* tool. Fully-qualify tables as db.table to reach another one.

    Args:
        session_id: The session id shown in the QueryView popover.

    Returns {"ok": True, "connected", "connection", "type", "scope",
    "created_by", "locked", "read_only", "reachable", "database", "databases", "workspace",
    "tables": [{name, ...}] (on REST [{name, query, params}])}; one with "reachable": False (see list_connections)
    refuses every query and push, and names no database or table; a disconnected session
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
        info["read_only"] = await _read_only(session_id, info["connection"])
        found = await _resolve(session_id, info["connection"])
        info["reachable"] = not _out_of_reach(info["type"], found)
        if not info["reachable"]:  # its schema stays with the user, as list_databases keeps it
            kept = ("ok", "workspace", "connected", "connection", "type", "scope", "created_by", "locked", "read_only")
            info = {k: info[k] for k in kept} | {"reachable": False, "database": None, "databases": [], "tables": []}
            return _with_url(session_id, info)
        listed = await list_tables(session_id)  # not ok until a database is picked
        tables: list[dict[str, Any]] = listed.get("tables") or []
        # The browse SELECT is for the Explorer UI; the agent writes its own SQL.
        info["tables"] = [
            {"name": t["name"], "query": t["query"], "params": [p["name"] for p in t["params"]]}
            if "params" in t
            else {k: v for k, v in t.items() if k != "query"}
            for t in tables
        ]
    return _with_url(session_id, info)


@mcp.tool()
async def list_connections(session_id: str) -> dict[str, Any]:
    """List the connections a session can use: its session connections (memory
    only; the user's are this session's only, yours every session's) and the saved ones, each tagged with "scope"
    ("session" | "saved"), "created_by" ("agent" | "user" | "env", the last
    one set by the operator's environment and not removable) and "active".
    Locked saved connections are left out, even while a tab has one unlocked.

    You may open tabs on and query each one with "reachable": true. A DuckDB or
    SQLite one is reachable only inside "file_paths", the operator's
    AGENT_FILE_PATHS (empty: none is), where you may also add one; tell the
    user so when they ask for one that isn't. On a "read_only": true one,
    run_script refuses writes. remove_connection only
    scope="session", created_by="agent" entries.

    Returns {"ok": True, "file_paths", "connections": [{name, type, scope,
    created_by, active, reachable, read_only}]} or {"ok": False, "message"} for an unknown session.
    """
    rec = await sessions.get_session_rec(session_id)
    if rec is None:
        return {"ok": False, "message": "unknown session"}

    async def entry(c: dict[str, Any]) -> dict[str, Any]:
        found = await _resolve(session_id, c["name"])  # once for both flags
        return {
            "name": c["name"],
            "type": c["type"],
            "scope": c["scope"],
            "created_by": c["created_by"],
            "active": c["name"] == rec.connection_name,  # names are unique
            "reachable": not _out_of_reach(c["type"], found),
            "read_only": found is not None and found[1].read_only,
        }

    conns = await agent_connections_for(session_id)
    return {"ok": True, "file_paths": agent_file_paths(), "connections": list(await asyncio.gather(*map(entry, conns)))}


@mcp.tool()
async def list_databases(session_id: str, connection: str | None = None) -> dict[str, Any]:
    """List the databases of every connection list_connections shows (locked
    ones are left out), fetched live from each server; only `connection`'s
    when given.

    Returns {"ok": True, "connections": [{name, type, reachable, databases}]},
    "reachable" as list_connections gives it; an unreachable one is listed
    without "databases" (never opened), and a server that cannot be reached
    has "error" in place of them;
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
    """One list_connections entry's {name, type, reachable} plus its "databases"
    or "error"; an unreachable one is not opened."""
    entry = {"name": c["name"], "type": c["type"], "reachable": not await _file_refused(session_id, c)}
    if not entry["reachable"]:
        return entry
    databases, error = await list_databases_of(session_id, c["name"])
    return entry | ({"error": error} if databases is None else {"databases": databases})


# Always reachable; DuckDB and SQLite read local files, so only via _agent_file.
_AGENT_DRIVERS = ("clickhouse", "postgres", "mysql", "neo4j", "graphql", "rest")
_FILE_DRIVERS = ("duckdb", "sqlite")
_FILE_KINDS = (
    f"{', '.join(_AGENT_DRIVERS)} connections, or DuckDB files and folders and SQLite files inside AGENT_FILE_PATHS"
)
_READ_ONLY_ONLY = "a connection the agent adds is read-only; to write, use one of the user's without Read-only"
_FILE_REFUSED = f"the agent may use only {_FILE_KINDS}"


@mcp.tool()
async def add_connection(name: str, type: str, config: dict[str, Any]) -> dict[str, Any]:
    """Add a connection of your own: kept in memory only, never saved, gone
    when you remove it or QueryView restarts. Checks it connects. It belongs to
    no session: name it as `connection` in a new_* tool to open a tab on it, or
    in a run on any session. It is read-only: run_script refuses writes on it.
    To write, use a connection of the user's that is not read-only.

    Args:
        name: A name no saved or session connection uses yet.
        type: "clickhouse", "postgres", "mysql", "neo4j", "graphql" or "rest"; "duckdb" or "sqlite" only for a
            file, or for "duckdb" a folder, that would be reachable (see list_connections). A
            folder's SQL reads its data, text and Markdown files by full path:
            SELECT content FROM read_text('/data/notes/STATUS.md').
        config: {path} for DuckDB and SQLite, else {host, port, username, password}, plus an optional `database` to
            list and open only that one. For "graphql": {url}, plus `header` and `password`
            (that header's value), or `token_url`, `client_id` and `password` (the client secret)
            with optional `scope` and `audience`. For "rest": {schema_url}, the API's OpenAPI
            document, or {base_url, endpoints}, one path a line as in
            "/orders?page=$page&per_page=$limit"; the secret fields as for "graphql".

    Returns {"ok": True, "name", "type", "databases"} or {"ok": False, "message"}.
    """
    if not name.strip():
        return {"ok": False, "message": "name required"}
    given = config if isinstance(config, dict) else {}
    _, parsed, error = parse_driver_config({"read_only": True, **given, "type": type})
    if error or parsed is None:
        return {"ok": False, "message": error or "invalid config"}
    if not parsed.read_only:
        return {"ok": False, "message": _READ_ONLY_ONLY}
    if type in _FILE_DRIVERS and not _agent_file(parsed.path):
        return {"ok": False, "message": f"the agent may add only {_FILE_KINDS}"}
    state, message = await add_session_connection(AGENT_CONNS, name.strip(), parsed, type, "agent")
    if state is None:
        return {"ok": False, "message": message}
    return {"ok": True, "name": state.name, "type": type, "databases": state.databases}


@mcp.tool()
async def remove_connection(name: str) -> dict[str, Any]:
    """Remove a connection you added (disconnecting every session on it).
    Saved and user-added connections are refused.

    Returns {"ok": True} or {"ok": False, "message"}.
    """
    if _session_conn(AGENT_CONNS, name) is None:
        return {
            "ok": False,
            "message": f'"{name}" is not a connection you added; ask the user to remove it in QueryView',
        }
    return await remove_session_connection(AGENT_CONNS, name)


async def _open_on(sid: str, connection: str, database: str | None) -> str | None:
    """Open `connection` (on `database`) on agent tab `sid`: None when done,
    else why not. Locked and unreachable connections are refused."""
    listed = await _agent_listed(sid, connection)
    if listed is not None and await _file_refused(sid, listed):
        return _FILE_REFUSED
    if await _lock_hash_of(connection) is not None:  # the agent never holds an unlock token
        return LOCKED["message"]
    r = await open_saved(sid, connection, database)
    return None if r["ok"] else r["message"]


async def _agent_session(session_id: str) -> tuple[_SessionState | None, dict[str, Any] | None]:
    """`_gated_session` held to the agent's files: arming a session on a file
    outside them hands the agent nothing."""
    s, err = await _gated_session(session_id)
    if s is not None and _out_of_reach(s.type, (s.type, s.config)):
        return None, {"ok": False, "message": _FILE_REFUSED}
    return s, err


async def _target(
    session_id: str, connection: str | None, database: str | None
) -> dashboard_queries.Target | dict[str, Any]:
    """Where a run goes: the session's connection and database, or one naming
    `connection` / `database` without switching the session (a federated
    entry's lookup, so the agent's connection rules hold; `database` alone stays
    on the session's connection). A failed reply when refused."""
    if connection is None and database is None:
        s, err = await _agent_session(session_id)
        return err if s is None else dashboard_queries.Target(DRIVERS[s.type], s.config, s.database)  # type: ignore[return-value]
    rec = await sessions.get_session_rec(session_id) if session_id else None
    if rec is None:
        return {"ok": False, "message": "unknown session"}
    name = connection or rec.connection_name
    if name is None:
        return {"ok": False, "message": "not connected"}
    found = await _agent_lookup(session_id)(name, database)
    return {"ok": False, "message": found.message} if isinstance(found, dashboard_queries.LookupError_) else found


async def _agent_listed(session_id: str, name: str) -> dict[str, Any] | None:
    return next((c for c in await agent_connections_for(session_id) if c["name"] == name), None)


def _agent_file(path: str) -> bool:
    """Inside AGENT_FILE_PATHS and apart from QueryView's own data dir, whose
    db.sqlite holds the saved connections and their locks: not in it, nor a
    folder that holds it."""
    own = str(_data_dir())
    return in_agent_paths(path) and not is_inside(path, own) and not is_inside(own, path)


def _out_of_reach(type: str, found: tuple[str, Any] | None) -> bool:
    """A DuckDB or SQLite connection (`found` as _resolve gives it) outside the
    agent's files, checked at every use, the agent's own too: its path may have
    changed since it was added."""
    if type in _AGENT_DRIVERS:
        return False
    return found is None or not _agent_file(found[1].path)


async def _file_refused(session_id: str, listed: dict[str, Any]) -> bool:
    return listed["type"] not in _AGENT_DRIVERS and _out_of_reach(
        listed["type"], await _resolve(session_id, listed["name"])
    )


def _hook_refusal(type: str, config: DriverConfig) -> str | None:
    """The agent's file rule, for a query() in a hook script it runs."""
    return _FILE_REFUSED if _out_of_reach(type, (type, config)) else None


async def _read_only(session_id: str, name: str) -> bool:
    found = await _resolve(session_id, name)
    return found is not None and found[1].read_only


def _agent_lookup(session_id: str) -> dashboard_queries.Lookup:
    """session_lookup held to the agent's connection rules (_open_on's). A connection
    list_connections hides, a locked one included, reads as unknown: the
    agent learns nothing about it."""
    inner = dashboard_queries.session_lookup(session_id)

    async def lookup(name: str, database: str | None) -> dashboard_queries.Target | dashboard_queries.LookupError_:
        listed = await _agent_listed(session_id, name)
        if listed is None:
            return dashboard_queries.LookupError_("unknown", f'unknown connection "{name}"')
        if await _file_refused(session_id, listed):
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
    named += [(p.name, (p.connection, p.database)) for p in parse_params(params) if p.options_query and p.connection]
    lookup, seen = _agent_lookup(session_id), set()
    for who, pair in named:
        if pair is None or pair in seen:
            continue
        seen.add(pair)
        found = await lookup(*pair)
        if isinstance(found, dashboard_queries.LookupError_):
            return f"{who}: {found.message}"
    return None


View = Literal["table", "graph", "both"]
Row = str | int | list[str | int]


async def _row_node(session_id: str, s: _SessionState, table: dict[str, Any], row: Row) -> tuple[str | None, str]:
    """The graph node id of `row` in `table`, as the page builds it, or (None, why not)."""
    name, key = table["name"], table.get("key")
    values = [str(v) for v in (row if isinstance(row, list) else [row])]
    shown = ", ".join(values)
    if key is None:  # a Neo4j label: `row` is the node's own id
        if len(values) != 1:
            return None, "`row` is one node id on a Neo4j label"
        driver = DRIVERS[s.type]
        is_row = substitute(
            "elementId(n) = {id}", [Param("id", "text")], {"id": values[0]}, dashboard_queries.dialect_of(driver)
        )
        r = await run_sql_at(driver, s.config, s.database, with_where(table["query"], is_row, s.type), 1)
        if r["ok"] and not r["data"]:
            return None, f'no node "{shown}" in {name}'
        return (values[0], "") if r["ok"] else (None, r["message"])
    if len(values) != len(key):
        return None, f"`row` needs a value for each primary key column of {name}: {', '.join(key)}"
    r = await around(session_id, node_id(name, values), 0)
    if not r["ok"]:
        return None, f'no row "{shown}" in {name}' if r["message"] == "row not found" else r["message"]
    return r["data"][0][0]["id"], ""


@mcp.tool()
async def open_explorer(
    session_id: str,
    table: str | None = None,
    view: View | None = None,
    row: Row | None = None,
) -> dict[str, Any]:
    """Open the browser's Explorer page (the table navigator) on the session's
    database; with `table`, browse that table's rows (SELECT * with field and
    order-by pickers), or draw a row and the rows its foreign keys link as a
    graph. Use push_script instead for custom SQL.

    Returns {"ok", "message", "database"}; not ok when the session can't query
    (not connected, no database, locked), the table isn't in the database or has
    no graph view, the row doesn't exist, or the push fails (unknown session,
    "blocked, user editing").

    Args:
        session_id: The session id shown in the QueryView popover, or a new_* tool's.
        table: Optional table name as session_info's "tables" lists it.
        view: "table", "graph" or "both" (side by side). Default: "table"; on a
            Neo4j label "both". A graph needs a Neo4j label, or a table with a
            "key" in session_info's "tables": a primary key, and a foreign key
            to or from it.
        row: The row to draw first: its primary key value, a list of them in
            "key" order for a composite key, or a Neo4j node's id.
    """
    graph = view in ("graph", "both") or row is not None
    node = None
    s, err = await _agent_session(session_id)
    if s is None:
        return _failed(err["message"])  # type: ignore[index]
    if graph and table is None:
        return {"ok": False, "message": "`view` and `row` need a `table`", "database": s.database}
    if table is not None:
        listed = await list_tables(session_id)
        if not listed["ok"]:
            return {"ok": False, "message": listed["message"], "database": s.database}
        entry = next((t for t in listed["tables"] if t["name"] == table), None)
        # A truncated list can't prove absence; the Explorer drops an unknown table itself.
        if entry is None and not listed.get("truncated"):
            return {"ok": False, "message": f'no table "{table}" in {s.database}', "database": s.database}
        if graph and (entry is None or not (entry.get("key") or s.type == "neo4j")):
            why = f'"{table}" has no graph view: it needs a primary key, and a foreign key to or from it'
            return {"ok": False, "message": why, "database": s.database}
        if entry is not None and row is not None:
            node, why = await _row_node(session_id, s, entry, row)
            if node is None:
                return {"ok": False, "message": why, "database": s.database}
    event = {"type": "explorer", "table": table, "view": view, "row": node}
    ok, message = await push(session_id, event)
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
    git_history with kind="dashboard", or to edit one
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
) -> dict[str, Any]:
    """Push a dashboard to a live QueryView session.

    Prefer `dir` when the server runs on your machine: write the files to your
    scratchpad once, and a re-push after an edit is a short call.

    The dashboard renders immediately in the browser as a DRAFT: nothing is
    written to the store until the user's **Save** in the dashboard view. Omit `name` for a new dashboard:
    the user names it on Save. With the `name` of a saved dashboard (see
    list_dashboards) the push edits that one. Re-push to update it. Its queries
    run on the viewing session's connection and selected database, unless every
    one names a connection as `{connection, query, database?}` (federated, see
    docs/user_guide/dashboard_authoring.md); a named connection follows the agent's
    connection rules, and one the agent may not use refuses the push.

    The browser consumes the results, not the agent: the HTML reads them from a
    `window.queries` global, a column-oriented map
    `{query_name: {column_name: [values, …]}}` — e.g.
    `window.queries.sales.revenue`. Load chart libraries from a CDN if needed.

    `params` declares selectors substituted into the queries' `{name}`
    placeholders (kinds value / identifier / dimension / text / each, `options`
    or `options_query`, `default: none`; a query naming an `each` runs once per
    option, rows stacked; a `value` with `search: true` suggests as the user
    types, its `options_query` reading `{search_text}`); the page gets them as `window.params` and
    re-runs with `window.setParams({...})`. See docs/user_guide/dashboard_authoring.md.

    The HTML may use `<qv-select-view query="name">` (a paged results table
    over that query, with `<template column="col">` children designing cells
    via `{cell}` / `{row.<column>}`) and `<qv-param name="p">` (a selector for
    a param). A query a `<qv-select-view>` names is not in `window.queries`.
    Any element with `data-qv-query="name"` (and optional `data-qv-column`)
    shows row 1 of that column as text and follows re-runs.
    `<qv-coverage value total>` (or `query` / `value-column` / `total-column`)
    draws a coverage bar with its percentage.

    Args:
        session_id: The session id shown in the QueryView popover.
        html: The dashboard HTML document (renders in a sandboxed iframe).
        queries: Map of query name to SQL or {connection, query, database?, on_error?, when?}.
        params: Optional selector specs (see above).
        name: Optional name of an existing saved dashboard to edit; any other
            name is refused.
        dir: Absolute path of a folder holding `dashboard.html`,
            `queries.yaml` (a map like `queries`) and optionally `meta.yaml`
            (`params`), instead of `html` and `queries`. Inline `params` win
            over meta.yaml.

    Returns {ok, pushed, message, database}; "not connected" if
    the session has no connection and the dashboard is not federated.
    """
    rec = await sessions.get_session_rec(session_id) if session_id else None
    if rec is None:
        return _push_failed("not connected")
    if dir:
        if html is not None or queries is not None:
            return _push_failed("pass either `html` and `queries`, or `dir`")
        try:
            d = await asyncio.to_thread(_read_dashboard_dir, dir)
        except ValueError as e:
            return _push_failed(str(e))
        html, queries = d["html"], d["queries"]
        params = d["params"] if params is None else params
    if html is None or queries is None:
        return _push_failed("pass `html` and `queries`, or `dir`")
    perr = dashboard_entries.queries_error(queries, params) or dashboard_params_error(params)
    if perr is not None:
        return _push_failed(perr)
    try:
        federated = dashboard_entries.is_federated(queries, params)
    except ValueError as e:
        return _push_failed(str(e))
    if not federated and rec.connection_name is None:
        return _push_failed("not connected")
    if not federated:
        s, _ = await _unlocked_session(session_id)  # a locked one is refused by the push below
        if s is not None and _out_of_reach(s.type, (s.type, s.config)):
            return _push_failed(_FILE_REFUSED)
    if federated and (refusal := await _named_refusal(session_id, queries, params)):
        return _push_failed(refusal)
    if name and not await dashboard_exists(name, (await _session_workspace_rec(session_id)).id):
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
    [{name, database, status, queries, message?}] and "query_status": {query:
    {status, message?}}, and "database" is null. A federated entry may carry
    `on_error: "report"` (it fails alone, absent from `results`) and `when:
    {param, has_line}` (skipped unless a line of that param's value is the text).

    Args:
        session_id: The session id shown in the QueryView popover.
        queries: Map of query name to SQL or {connection, query, database?, on_error?, when?}.
        params: Optional selector specs, as push_dashboard takes them.
        values: Map of param name to chosen value; a param left out, or given a
            value its options do not offer, takes its default (a
            `workspace.<name>` one left out takes its stored value first).
        dir: Absolute path of a dashboard folder (see push_dashboard), instead
            of `queries`; its dashboard.html is not needed. Inline `params` win over meta.yaml.
        limit: Most rows of each query (default 100, max 1000).
        connection: Run an unfederated draft on this connection instead,
            without switching the session.
        database: The database for `connection` (alone: the session's
            connection on this database).
    """
    if dir:
        if queries is not None:
            return {"ok": False, "message": "pass either `queries`, or `dir`"}
        try:
            d = await asyncio.to_thread(_read_dashboard_dir, dir, False)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        queries = d["queries"]
        params = d["params"] if params is None else params
    qerr = None if queries is None else dashboard_entries.queries_error(queries, params)
    if qerr is not None:
        return {"ok": False, "message": qerr}
    queries = dashboard_entries.clean_queries(queries, params)  # a blank one is skipped, as on the page
    if not queries:
        return {"ok": False, "message": "no runnable query in `dir`" if dir else "pass `queries`, or `dir`"}
    perr = dashboard_params_error(params)
    if perr is not None:
        return {"ok": False, "message": perr}
    limit = max(1, min(limit, dashboard_queries.DASHBOARD_ROW_CAP))
    try:
        named = dashboard_entries.is_federated(queries, params)
    except ValueError:
        named = None  # mixed: the run below refuses it
    on = None
    picked = connection is not None or database is not None
    if picked and named is not False:
        return {"ok": False, "message": "`connection` / `database` are for a draft whose queries name none"}
    if named is False:
        on = await _target(session_id, connection, database)
        if isinstance(on, dict):
            return {"ok": False, "message": on["message"]}
    elif named and await sessions.get_session_rec(session_id) is None:
        return {"ok": False, "message": "unknown session"}
    cleaned = dashboard_queries.clean_values(values, params)
    if named is False and not picked:  # a run on the session takes its workspace's stored values
        cleaned = await dashboard_queries.with_workspace_values(session_id, params, cleaned, False)
    try:
        async with asyncio.timeout(RUN_DASHBOARD_TIMEOUT_SECONDS):
            if on is not None:
                r = await dashboard_queries.run_dashboard_on(on, None, queries, params, cleaned, limit)
            else:
                r = await dashboard_queries.run_dashboard(
                    session_id, queries, params, cleaned, limit, _agent_lookup(session_id)
                )
    except TimeoutError:
        return {"ok": False, "message": f"dashboard run timed out after {RUN_DASHBOARD_TIMEOUT_SECONDS}s"}
    resolved = dashboard_queries.resolved_part(r)
    if not r["ok"]:
        return {"ok": False, "message": r["message"], **resolved}
    return {
        "ok": True,
        # A federated run is on no one database, and names not a locked session's.
        "database": on.database if on else None if "connections" in r else await sessions.database_of(session_id),
        "results": r["results"],
        "meta": r["meta"],
        **resolved,
    }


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
    `workspace.<name>`. Inside it, `await query(connection, query)` reads a saved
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
            win over meta.yaml.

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
        try:
            found = await hooks.get_hook(name, (await _session_workspace_rec(session_id)).id)
        except ItemError as e:
            return _hook_refused(f"hook {name!r} is broken: {e}")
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
    reaches the browser. Unlike Run now, its query() is refused on a DuckDB or
    SQLite file that is not reachable (see list_connections).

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
        host = hook_run.make_host(refusal=_hook_refusal)
        return {"ok": True, "value": await hook_run.run_script(script, env, host)}  # type: ignore[arg-type]  # checked above
    except hook_run.HookError as e:
        return {"ok": False, "message": str(e)}


_DIR_FILE_MAX = 5_000_000  # bytes; far above any real dashboard


def _read_dashboard_dir(path: str, html: bool = True) -> dict[str, Any]:
    """A dashboard, unnamed, from a folder laid out as a workspace's
    dashboard folder; without `html`, dashboard.html is not read."""
    files = tuple(f for f in DASHBOARD_FILES if html or f != "dashboard.html")
    texts = _read_dir(path, files, {"meta.yaml"})
    return dashboard_from_files({"dashboard.html": "", **texts})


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
        if is_inside(str(p), str(_data_dir())):  # resolved: a symlink can't reach in either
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
    script: str,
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
    return await _in_new_tab(
        session_name, connection, database, ctx, _failed, lambda sid: push_script(sid, script, run)
    )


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
    view: View | None = None,
    row: Row | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """open_explorer in a new tab of your own on `connection` / `database`, in
    one call. Arguments and reply as open_explorer's, plus "session_id" and "url"; a refusal
    creates no tab.
    Open its `url` in the user's browser (`open` on macOS, `xdg-open` on Linux) or give them the link.
    """
    return await _in_new_tab(
        session_name,
        connection,
        database,
        ctx,
        _failed,
        lambda sid: open_explorer(sid, table, view, row),
    )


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


@mcp.tool()
async def git_history(
    kind: str,
    name: str,
    before: str | None = None,
    limit: int = 10,
    session_id: str | None = None,
) -> dict[str, Any]:
    """List a dashboard's revisions (the commits touching it), newest first.

    Works when the workspace's folder is a git repo.

    Args:
        kind: "dashboard" (the only kind).
        name: The entity's name.
        before: A sha from a previous page; returns strictly older revisions.
        limit: Page size (default 10).
        session_id: Optional armed-session id; the operation runs in that
            session's workspace (default workspace otherwise).

    Returns {ok, revisions: [{sha, date, message}], has_more}; date is unix ms.
    Read-only: the user restores a revision themselves, on the dashboard page.
    """
    ws = await _session_workspace_rec(session_id)
    try:
        return {"ok": True, **(await gitsync.history(ws, kind, name, before, limit))}
    except StatusError as e:
        return {"ok": False, "message": str(e)}
