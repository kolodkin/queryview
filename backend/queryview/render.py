"""`queryview render`: a script's results, or an Explorer page, as one HTML file
that needs no server (docs/specs/render.md)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any, NamedTuple
from urllib.parse import parse_qs

from . import connect, env_connections
from .drivers import DRIVERS
from .drivers.base import (
    MAX_LIST_LIMIT,
    Driver,
    DriverConfig,
    Err,
    QueryRows,
    StatementResult,
    close_client,
    run_read_only_script,
    select_all_sql,
    split_statements,
)
from .drivers.held import connections, owner
from .drivers.rowgraph import GRAPH_META, node_id
from .render_page import Section, page

RENDER_ROW_CAP = 1000
# A GraphQL API sets its own largest page, and many refuse one over 100.
GRAPHQL_ROW_CAP = 100
# Their product is the widget's largest page, so the graph is drawn whole.
LINKED_ROWS = 50
LINKED_PER_ROW = 20


class RenderError(Exception):
    """Nothing can be rendered; the message is one line for the terminal."""


def _statement(r: StatementResult) -> Section:
    if not r.ok:
        return Section(r.sql, error=r.message or "failed")
    if r.rows is None:
        return Section(r.sql, note=r.status)
    return Section(r.sql, rows=r.rows, note=_cut(RENDER_ROW_CAP) if r.truncated else None)


def _cut(cap: int) -> str:
    return f"First {cap:,} rows: there are more."


async def script_sections(driver: Driver, config: DriverConfig, database: str | None, sql: str) -> list[Section]:
    results = await run_read_only_script(driver, config, sql, database, driver.type, cap=RENDER_ROW_CAP)
    return [_statement(r) for r in results]


class View(NamedTuple):
    """What an Explorer URL says (frontend/src/app/urlState.ts writes it)."""

    table: str
    connection: str | None
    database: str | None
    where: str
    order_by: list[dict[str, str]]
    fields: list[str]


def parse_view(text: str) -> View:
    """`text` is a whole URL or its query string."""
    address, mark, query = text.partition("?")
    if not mark or "=" in address:  # no address: a `?` here is part of a value
        query = text
    else:
        query = query.partition("#")[0]
    # Only `&` separates: a condition may hold a `;`.
    params = parse_qs(query, separator="&")

    def one(key: str) -> str | None:
        return params.get(key, [None])[0]

    table = one("table")
    if table is None:
        raise RenderError("--explorer names no table: give the Explorer's URL, or table=<name>")
    order_by = []
    for raw in params.get("order", []):
        name, _, direction = raw.rpartition(":")
        if not name or direction.lower() not in ("asc", "desc"):
            raise RenderError(f"order={raw}: expected <column>:asc or <column>:desc")
        order_by.append({"name": name, "dir": direction.upper()})
    return View(table, one("connection"), one("db"), one("where") or "", order_by, params.get("field", []))


def with_where(query: str, condition: str, conn_type: str) -> str:
    """The browse query with the condition in it, as the Explorer's Where box
    puts it there (frontend/src/app/browseWhere.ts)."""
    if not condition:
        return query
    clause = f" WHERE ({condition})"
    if conn_type != "neo4j":
        return query + clause
    head, _, tail = query.rpartition(" RETURN ")
    return f"{head}{clause} RETURN {tail}"


async def explorer_sections(driver: Driver, config: DriverConfig, database: str | None, view: View) -> list[Section]:
    if driver.type == "rest":
        raise RenderError("--explorer does not work on a REST connection: render a script instead")
    graphql = driver.type == "graphql"
    if view.where and graphql:
        raise RenderError("where does not work on a GraphQL connection")
    listed = await driver.list_tables(config, database, False, MAX_LIST_LIMIT)
    if isinstance(listed, Err):
        raise RenderError(" ".join(listed.message.split()))
    table = next((t for t in listed.tables if t["name"] == view.table), None)
    if table is None:
        raise RenderError(f'no table "{view.table}"')
    query = table.get("query") or select_all_sql(view.table, driver.ident_quote)
    cap = GRAPHQL_ROW_CAP if graphql else RENDER_ROW_CAP
    sql = with_where(query, view.where, driver.type)
    r = await driver.run_query(config, sql, database, cap if graphql else cap + 1, 0, view.order_by)
    if isinstance(r, Err):
        return [Section(view.table, error=r.message)]
    names = [c.name for c in r.rows.meta]
    # An empty result can be without columns; SQLite sorts by an unknown one in silence.
    for name in [*view.fields, *(o["name"] for o in view.order_by)] if names else []:
        if name not in names:
            raise RenderError(f'no column "{name}" in "{view.table}"')
    data = r.rows.data[:cap]
    shown = [i for i, name in enumerate(names) if not view.fields or name in view.fields]
    grid = QueryRows([r.rows.meta[i] for i in shown], [[row[i] for i in shown] for row in data])
    note = _cut(cap) if len(r.rows.data) > cap else None
    # No row past the cap is asked for, and an API can cut its page shorter.
    if graphql and (len(data) == cap or r.next_cursor is not None):
        note = f"First {len(data):,} rows: there may be more."
    sections = [Section(view.table, rows=grid, note=note)]
    around = getattr(driver, "around", None)
    if table.get("key") and around is not None and data:
        at = [names.index(k) for k in table["key"]]
        keys = [[row[i] for i in at] for row in data[:LINKED_ROWS]]
        # SQLite allows NULL in a primary key, and such a row cannot be looked up.
        ids = [node_id(view.table, [str(v) for v in key]) for key in keys if None not in key]
        sections.append(await _linked(around, config, database, ids))
    return sections


async def _linked(around: Any, config: DriverConfig, database: str | None, ids: list[str]) -> Section:
    rows: list[Any] = []
    for id in ids:
        r = await around(config, database, id, LINKED_PER_ROW)
        if isinstance(r, Err):
            return Section("Linked rows", error=r.message)
        rows += r.rows.data
    return Section("Linked rows", rows=QueryRows(GRAPH_META, rows), limit=LINKED_ROWS * LINKED_PER_ROW)


async def _sections(args: argparse.Namespace, view: View | None) -> list[Section]:
    owner.set("render")  # the statements and lookups share held connections, as a session's do
    await env_connections.register(os.environ)
    try:
        target = await connect.saved_target(args.connection, args.database)
        if len(target) == 2:
            raise RenderError(target[1])
        conn_type, config, database = target
        if view is not None:
            return await explorer_sections(DRIVERS[conn_type], config, database, view)
        return await script_sections(DRIVERS[conn_type], config, database, args.script)
    finally:
        await close_client()
        await connections.close_all()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="queryview render",
        description="Run a script or an Explorer page read-only and write the results to one HTML file that opens without a server. "
        "The file holds the query results in plain text.",
    )
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--script", metavar="SQL", help="the statements to run, separated by `;`")
    what.add_argument(
        "--explorer", metavar="URL", help="an Explorer page's URL, or its part after `?`: table=<name>&..."
    )
    parser.add_argument("--connection", help="a saved or QV_CONNECTION_ connection, by name")
    parser.add_argument("--database", help="the database to run on (default: the connection's)")
    parser.add_argument(
        "--out", required=True, metavar="FILE", help="the HTML file to write; an existing one is replaced"
    )
    args = parser.parse_args(argv)
    if args.script is not None:
        if not split_statements(args.script):
            parser.error("--script holds no statement")
        if not args.connection:
            parser.error("--script needs --connection")
    try:
        view = parse_view(args.explorer) if args.explorer is not None else None
        if view is not None:
            args.connection = args.connection or view.connection
            args.database = args.database or view.database
            if not args.connection:
                raise RenderError("no connection: give --connection, or connection=<name> in --explorer")
        sections = asyncio.run(_sections(args, view))
    except (RenderError, env_connections.EnvConnectionError) as e:
        print(e, file=sys.stderr)
        return 1
    try:
        html = page(f"{view.table if view else args.connection} - QueryView", sections)
    except FileNotFoundError:
        print("the frontend is not built: run `npm run build` in the source checkout", file=sys.stderr)
        return 1
    # "replace": an argument that was not UTF-8 reaches a heading as lone surrogates.
    content = html.encode("utf-8", "replace")
    try:
        with open(args.out, "wb") as f:
            f.write(content)
    except OSError as e:
        print(f"cannot write {args.out}: {e.strerror}", file=sys.stderr)
        return 1
    print(f"Wrote {args.out} ({len(content) // 1024:,} KB). It holds query results in plain text.")
    return 1 if any(s.error is not None for s in sections) else 0
