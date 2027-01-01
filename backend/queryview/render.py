"""`queryview render`: a script's results as one HTML file that needs no
server (docs/specs/render.md)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from . import connect, env_connections
from .drivers import DRIVERS
from .drivers.base import Driver, DriverConfig, StatementResult, close_client, run_read_only_script, split_statements
from .drivers.held import connections
from .render_page import Section, page

RENDER_ROW_CAP = 1000
_TRUNCATED = f"First {RENDER_ROW_CAP:,} rows: there are more."


class RenderError(Exception):
    """Nothing can be rendered; the message is one line for the terminal."""


def _statement(r: StatementResult) -> Section:
    if not r.ok:
        return Section(r.sql, error=r.message or "failed")
    if r.rows is None:
        return Section(r.sql, note=r.status)
    return Section(r.sql, rows=r.rows, note=_TRUNCATED if r.truncated else None)


async def script_sections(driver: Driver, config: DriverConfig, database: str | None, sql: str) -> list[Section]:
    results = await run_read_only_script(driver, config, sql, database, driver.type, cap=RENDER_ROW_CAP)
    return [_statement(r) for r in results]


async def _sections(args: argparse.Namespace) -> list[Section]:
    await connect._ensure_schema()
    await env_connections.register(os.environ)
    try:
        target = await connect.saved_target(args.connection, args.database)
        if len(target) == 2:
            raise RenderError(target[1])
        conn_type, config, database = target
        return await script_sections(DRIVERS[conn_type], config, database, args.script)
    finally:
        await close_client()
        await connections.close_all()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="queryview render",
        description="Run a script read-only and write its results to one HTML file that opens without a server. "
        "The file holds the query results in plain text.",
    )
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--script", metavar="SQL", help="the statements to run, separated by `;`")
    parser.add_argument("--connection", required=True, help="a saved or QV_CONNECTION_ connection, by name")
    parser.add_argument("--database", help="the database to run on (default: the connection's)")
    parser.add_argument(
        "--out", required=True, metavar="FILE", help="the HTML file to write; an existing one is replaced"
    )
    args = parser.parse_args(argv)
    if args.script is not None and not split_statements(args.script):
        parser.error("--script holds no statement")
    try:
        sections = asyncio.run(_sections(args))
    except (RenderError, env_connections.EnvConnectionError) as e:
        print(e, file=sys.stderr)
        return 1
    try:
        html = page(f"{args.connection} - QueryView", sections)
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
