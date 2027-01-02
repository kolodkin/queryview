"""The driver contract (Protocol) plus dialect helpers and the shared result
contract: typed, JSON-safe rows for the UI and CSV text for download. No
backend/storage concerns here."""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import json
import math
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from typing import Any, NamedTuple, Protocol, TypeAlias, runtime_checkable

import httpx


class Column(NamedTuple):
    name: str
    type: str  # the dialect's own type name (ClickHouse `UInt64`, Postgres `text`, …)


class QueryRows(NamedTuple):
    """A query result in ClickHouse's JSONCompact shape: column metadata plus
    row-major values that are JSON-safe as-is (see `to_json_value`)."""

    meta: list[Column]
    data: list[list[Any]]


class Result:
    """Marker base for a driver method's outcome. Methods are annotated with the
    concrete union (`DatabasesResult | Err`), never this base: that is what lets
    `isinstance(r, Err)` narrow the other branch for the type checker."""


@dataclass(frozen=True)
class Err(Result):
    message: str


@dataclass(frozen=True)
class RowsResult(Result):
    rows: QueryRows
    # A cursor-paged page (docs/specs/graphql.md#cursor): the cursor that
    # fetches the next one, None on the last. False and None for every other driver.
    cursor_paged: bool = False
    next_cursor: str | None = None


@dataclass(frozen=True)
class TextResult(Result):
    text: str


@dataclass(frozen=True)
class DatabasesResult(Result):
    databases: list[str]
    # The directory a folder-mode DuckDB connection browses (docs/user_guide/explorer.md);
    # None for every other driver and for a DuckDB file.
    root: str | None = None
    truncated: bool = False  # the current folder has more subfolders than the list limit
    # The database to open on: in DuckDB folder mode the requested folder or its
    # nearest existing parent; a connection narrowed to one database, that one.
    current: str | None = None


@dataclass(frozen=True)
class TablesResult(Result):
    # Each table is {"name": str, "rows": int|None, "bytes": int|None}; rows and
    # bytes are cheap engine estimates, None when the engine doesn't track them.
    # Optional "view": True for a view (materialized ones included); absent = a table.
    # Optional "key": the primary key's column names, when rows can be graph nodes (Postgres, MySQL, SQLite).
    tables: list[dict[str, Any]]
    truncated: bool = False  # more files than the list limit (DuckDB folder mode)


@dataclass(frozen=True)
class FieldsResult(Result):
    fields: list[dict[str, str]]  # {"name", "type"}, the dialect's own type names


# Row results of a script are capped (docs/user_guide/scripts.md). A driver fetches at most
# SCRIPT_ROW_CAP + 1 rows; run_script trims to the cap and flags `truncated`.
SCRIPT_ROW_CAP = 100
# How long one script statement may run: a bulk INSERT or an ALTER is not a
# 5-second probe, and a timeout reported as a failure would leave the user
# re-running a write the server finished anyway.
SCRIPT_TIMEOUT_SECONDS = 600
# DuckDB folder mode lists at most this many folders, and files per folder;
# the Explorer's Max entries setting changes it within 1..MAX_LIST_LIMIT.
DEFAULT_LIST_LIMIT = 1000
MAX_LIST_LIMIT = 100_000
# How long an agent's read-only run_sql may run, server- and client-side.
RUN_SQL_TIMEOUT_SECONDS = 60
# How long one request to the database may take — a query page, a describe, a
# table or database list, a connect probe, and the connect of a longer run.
# The session layer sets it per request from the **Query timeout** chip
# (docs/user_guide/queryview.md); the default covers anything outside a session.
DEFAULT_QUERY_TIMEOUT_SECONDS = 30
MAX_QUERY_TIMEOUT_SECONDS = SCRIPT_TIMEOUT_SECONDS
query_timeout: ContextVar[int] = ContextVar("query_timeout", default=DEFAULT_QUERY_TIMEOUT_SECONDS)
# The cursor a cursor-paged query's page is fetched after, set per request by
# the query route; None asks for the first page. Only the GraphQL driver reads it.
page_cursor: ContextVar[str | None] = ContextVar("page_cursor", default=None)


def error_message(e: BaseException) -> str:
    """A driver failure as `ExceptionType: message`; the type alone when the
    message is empty (e.g. a bare TimeoutError)."""
    return f"{type(e).__name__}: {e}" if str(e) else type(e).__name__


class StatementResult(NamedTuple):
    """One statement of a script: its rows when it returned any, else the
    driver's status text (`OK`, Postgres's `INSERT 0 3`); `message` when it
    failed. `truncated` and `elapsed_ms` are filled in by run_script."""

    sql: str
    ok: bool
    rows: QueryRows | None = None
    truncated: bool = False
    status: str = ""
    message: str = ""
    elapsed_ms: int = 0


# A driver's own config object (ChConfig, PgConfig, DuckConfig, …). Opaque to
# everything outside the driver that produced it: the storage and session layers
# only ever round-trip it back through the same driver's methods, so they must
# NOT depend on any concrete type. Named (rather than a bare `Any`) so that
# opacity is intentional and documented at every use site. A union of the
# concrete configs would instead re-couple connect.py to every driver and defeat
# the registry indirection.
DriverConfig: TypeAlias = Any


@runtime_checkable
class Driver(Protocol):
    # Stable identifier, also the registry key, the persisted `connections.type`
    # column, and the API `type` field — one word across the whole stack.
    type: str
    # Whether queries require a database to be selected first (a non-empty
    # picker). False for file-based drivers like DuckDB that have no picker.
    requires_database: bool
    # The dialect's identifier-quote character, for SQL generated server-side
    # (select_all_sql). Same convention as the build_order_by `quote` argument.
    ident_quote: str
    # Whether backslash is an escape inside string literals and quoted
    # identifiers (ClickHouse); dashboard params escape or reject it then.
    backslash_escapes: bool
    # Whether a quote inside a string literal is written doubled (`''`), as SQL
    # does; False (Cypher) backslash-escapes it.
    doubles_quotes: bool
    # The quote around a string literal: `'` in SQL and Cypher, `"` in GraphQL.
    string_quote: str

    def parse_config(self, body: Any) -> tuple[DriverConfig | None, str | None]: ...
    def config_to_dict(self, config: DriverConfig) -> dict[str, Any]: ...
    def config_from_dict(self, data: dict[str, Any]) -> DriverConfig: ...
    async def test(self, config: DriverConfig) -> dict[str, Any]: ...
    # `limit` and `current` (the folder to list around) are DuckDB folder
    # mode's; other drivers ignore them.
    async def list_databases(
        self, config: DriverConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err: ...
    # `union`: add union_by_name to glob queries (DuckDB folder mode only;
    # other drivers ignore it).
    async def list_tables(
        self, config: DriverConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err: ...
    async def run_query(
        self,
        config: DriverConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err: ...
    # The same page as run_query, as CSVWithNames text for download.
    async def export_csv(
        self,
        config: DriverConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err: ...
    async def describe_query(self, config: DriverConfig, sql: str, database: str | None) -> FieldsResult | Err: ...
    # Run one read-only statement as written (no pagination wrapper, so
    # DESCRIBE/SHOW/EXPLAIN work), fetching at most `max_rows` rows.
    async def run_sql(
        self, config: DriverConfig, sql: str, database: str | None, max_rows: int
    ) -> RowsResult | Err: ...
    # Run a `;`-separated script as written (no pagination wrapper, writes and
    # DDL included) on one connection — see run_script for the shared policy.
    # A read-only config goes through run_read_only_script instead.
    async def execute_script(
        self,
        config: DriverConfig,
        sql: str,
        database: str | None,
    ) -> list[StatementResult]: ...


def _parse_port(raw: Any) -> int | None:
    """Coerce a raw port value to an int in [1, 65535], or None. Rejects bool
    (a bool is an int subclass) and out-of-range / non-numeric values."""
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return None
    try:
        port = int(raw)
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


def agent_file_paths() -> list[str]:
    """The `AGENT_FILE_PATHS` entries (os.pathsep-separated), read at each call
    (docs/specs/mcp.md, "Agent file paths")."""
    return [e.strip() for e in os.environ.get("AGENT_FILE_PATHS", "").split(os.pathsep) if e.strip()]


def is_inside(path: str, root: str) -> bool:
    """Whether `path` is `root` or under it, symlinks resolved."""
    return Path(path).resolve().is_relative_to(Path(root).resolve())


def in_agent_paths(path: str) -> bool:
    """Whether `path` is a file or folder inside one of `agent_file_paths()` (a
    listed folder covers itself and everything under it)."""
    if path == ":memory:":
        return False
    return any(is_inside(path, root) for root in agent_file_paths())


def parse_read_only(body: Any) -> tuple[bool, str | None]:
    """The connection-wide **Read-only** setting: (value, None), off when
    absent, or (False, message) for anything but a JSON boolean, so that a
    caller who wrote `"true"` is not handed a writable connection."""
    raw = body.get("read_only") if isinstance(body, dict) else None
    if raw is None or isinstance(raw, bool):
        return bool(raw), None
    return False, "read_only must be true or false"


def parse_host_port_config(body: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate the fields shared by network drivers (ClickHouse, Postgres):
    host/port/username/password, plus an optional `database`: the only one the
    picker lists, blank for all. Returns (fields, None) or (None, message)."""
    b = body if isinstance(body, dict) else {}
    raw_host = b.get("host")
    host = raw_host.strip() if isinstance(raw_host, str) else ""
    port = _parse_port(b.get("port"))
    username = b.get("username") if isinstance(b.get("username"), str) else ""
    password = b.get("password") if isinstance(b.get("password"), str) else ""
    raw_database = b.get("database")
    database = raw_database.strip() if isinstance(raw_database, str) else ""
    if not host:
        return None, "host required"
    if port is None:
        return None, "valid port required"
    read_only, err = parse_read_only(body)
    if err:
        return None, err
    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "database": database,
        "read_only": read_only,
    }, None


def select_all_sql(table: str, quote: str) -> str:
    """`SELECT * FROM <quoted table>` — the query the explorer browses a table
    with. The name is `quote`-quoted with embedded quotes doubled, so an odd
    table name can't escape the identifier."""
    escaped = table.replace(quote, quote + quote)
    return f"SELECT * FROM {quote}{escaped}{quote}"


def build_order_by(order_by: list[dict[str, Any]] | None, quote: str, backslash_escapes: bool = False) -> str:
    """`ORDER BY` clause from `[{"name","dir"}]`. Names are `quote`-quoted and
    directions whitelisted to ASC/DESC. A name holding the quote character (or
    a backslash, where the dialect escapes with it) can't be trusted through
    string assembly, the same rule dashboard params use: it raises ValueError,
    which the driver reports, rather than return rows unsorted. Other malformed
    entries are skipped. Empty/absent input yields no clause."""
    if not order_by:
        return ""
    parts: list[str] = []
    for col in order_by:
        if not isinstance(col, dict):
            continue
        name = col.get("name")
        if not isinstance(name, str) or not name:
            continue
        if quote in name or (backslash_escapes and "\\" in name):
            raise ValueError(f"cannot sort by column {name!r}: its name holds a quote or backslash")
        raw_dir = col.get("dir")
        direction = raw_dir.upper() if isinstance(raw_dir, str) else ""
        if direction not in ("ASC", "DESC"):
            direction = "ASC"
        parts.append(f"{quote}{name}{quote} {direction}")
    if not parts:
        return ""
    return "ORDER BY " + ", ".join(parts)


def wrap_paginated(
    sql: str,
    order_clause: str,
    limit: int,
    offset: int,
    alias: str | None = None,
) -> str:
    """Wrap a SELECT in a paginating subselect. `alias` (e.g. `_qv`) is required
    by Postgres/DuckDB for a derived table; ClickHouse passes alias=None to keep
    its historical SQL byte-for-byte identical."""
    inner = sql.rstrip().rstrip(";")
    head = f"SELECT * FROM (\n{inner}\n)"
    if alias:
        head += f" AS {alias}"
    clauses = [head]
    if order_clause:
        clauses.append(order_clause)
    clauses.append(f"LIMIT {int(limit)} OFFSET {int(offset)}")
    return " ".join(clauses)


_DOLLAR_TAG = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")
_MYSQL_CODE_COMMENT = re.compile(r"/\*!\d*")  # `/*!` and its optional version, as in `/*!50000`


def mask_sql(sql: str, dialect: str = "") -> str:
    """`sql` with every quote (single, double, backtick; a backslash escapes
    the next character in a single-quoted string, as ClickHouse and Postgres
    `E''` strings read it), `$$`/`$tag$` body and `--` or `/* */` comment
    blanked to spaces, keeping its length, so what is left is code. `dialect`
    is a driver's `type`. `"mysql"` reads it as MySQL does: `#` starts a
    comment, `--` only before whitespace, `/*!…*/` is code (its `/*!` and
    version are blanked, so `/*!50000INTO` leaves `INTO`), `$` is part of a
    name and `"…"` takes backslash escapes. `"neo4j"` reads Cypher: `//` starts
    a comment, `--` (a relationship) and `$` (a parameter) are code, and `"…"`
    takes backslash escapes. `"graphql"` reads GraphQL: strings, block strings and
    `#` comments. `"rest"` reads request lines: only a line starting with `#` is
    blanked. An unterminated quote blanks the rest. Mirrored
    by maskSql in the frontend (docs/specs/scripts.md, "One split,
    twice"); split_cases.json checks both."""
    if dialect == "rest":
        return _REST_COMMENT.sub(lambda m: " " * len(m.group()), sql)
    if dialect == "graphql":
        return _GRAPHQL_NOT_CODE.sub(lambda m: " " * len(m.group()), sql)
    mysql, cypher = dialect == "mysql", dialect == "neo4j"
    parts: list[str] = []
    last = i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" or ((mysql or cypher) and ch == '"'):
            end = _skip_quoted(sql, i)
        elif ch in ('"', "`"):
            end = sql.find(ch, i + 1)
            end = n if end < 0 else end + 1
        elif not (mysql or cypher) and (tag := _DOLLAR_TAG.match(sql, i)) is not None:
            end = sql.find(tag.group(), tag.end())
            end = n if end < 0 else end + len(tag.group())
        elif (
            sql.startswith("//", i)
            if cypher
            else (sql.startswith("--", i) and not (mysql and sql[i + 2 : i + 3].strip())) or (mysql and ch == "#")
        ):
            end = sql.find("\n", i)  # the newline itself stays code
            end = n if end < 0 else end
        elif mysql and (opener := _MYSQL_CODE_COMMENT.match(sql, i)) is not None:
            end = opener.end()
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end < 0 else end + 2
        else:
            i += 1
            continue
        parts += [sql[last:i], " " * (end - i)]
        last = i = end
    parts.append(sql[last:])
    return "".join(parts)


_GRAPHQL_NOT_CODE = re.compile(r'"""(?:\\"""|[\s\S])*?"""|"(?:\\.|[^"\\\n\r])*"|#[^\n\r]*')
_REST_COMMENT = re.compile(r"(?:\A|(?<=\n))[ \t]*#[^\n\r]*")


def split_statements(sql: str, dialect: str = "") -> list[str]:
    """Split a script on the `;` that end statements, skipping those
    `mask_sql` blanks, so a broken statement reaches the database whole and
    its own parser reports it. Blank statements are dropped."""
    ends = [m.start() for m in re.finditer(";", mask_sql(sql, dialect))]
    starts = [0] + [e + 1 for e in ends]
    return [s for s in (sql[a:b].strip() for a, b in zip(starts, ends + [len(sql)], strict=True)) if s]


def _skip_quoted(sql: str, i: int) -> int:
    """The index just past the string quoted by `sql[i]` opening at `i`, a
    backslash escaping the next character, or the end of the script when it
    never closes."""
    quote = sql[i]
    i += 1
    n = len(sql)
    while i < n:
        if sql[i] == "\\":
            i += 2
        elif sql[i] == quote:
            return i + 1
        else:
            i += 1
    return n


async def run_script(
    sql: str, run_one: Callable[[str], Awaitable[StatementResult]], dialect: str = "", cap: int = SCRIPT_ROW_CAP
) -> list[StatementResult]:
    """The script policy every driver shares: split (reading `dialect`'s
    comments and quotes, see mask_sql), run each statement in order through `run_one`, time it, cap
    its rows, and stop at the first failure. `run_one` returns the statement's
    rows (at most `cap` + 1 of them), status or error; it never raises."""
    results: list[StatementResult] = []
    for stmt in split_statements(sql, dialect):
        started = time.monotonic()
        r = await run_one(stmt)
        if r.rows is not None and len(r.rows.data) > cap:
            r = r._replace(rows=QueryRows(r.rows.meta, r.rows.data[:cap]), truncated=True)
        results.append(r._replace(elapsed_ms=int((time.monotonic() - started) * 1000)))
        if not r.ok:
            break
    return results


async def run_read_only_script(
    driver: Driver,
    config: DriverConfig,
    sql: str,
    database: str | None,
    dialect: str = "",
    cap: int = SCRIPT_ROW_CAP,
) -> list[StatementResult]:
    """A script on a **Read-only** connection: run_script's policy, each
    statement through the driver's run_sql, so on its own connection, read-only
    and with that method's refusals (docs/specs/connect.md)."""

    async def run_one(stmt: str) -> StatementResult:
        r = await driver.run_sql(config, stmt, database, cap + 1)
        if isinstance(r, Err):
            return StatementResult(stmt, False, message=r.message)
        if not r.rows.meta:  # no columns: a status, as on the write path
            return StatementResult(stmt, True, status="OK")
        return StatementResult(stmt, True, rows=r.rows)

    return await run_script(sql, run_one, dialect, cap)


# The largest integer a JS number holds exactly; beyond it values travel as strings.
_JS_SAFE_INT = 2**53 - 1


def to_json_value(v: Any) -> Any:
    """A JSON-safe value that survives the browser: ints beyond 2^53, Decimals,
    NaN/Inf, datetimes, UUIDs, and bytes become strings; containers recurse;
    JSON scalars pass through. Mirrors what ClickHouse's JSONCompact emits
    with 64-bit integers and decimals quoted, so every driver looks the same."""
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return v if -_JS_SAFE_INT <= v <= _JS_SAFE_INT else str(v)
    if isinstance(v, float):
        return str(v) if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).decode("utf-8", "replace")
    if isinstance(v, (list, tuple, set, frozenset)):
        return [to_json_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): to_json_value(x) for k, x in v.items()}
    return str(v)


def parse_json_text(v: Any) -> Any:
    """A JSON column's text (or array of texts) as structured values, like a
    ClickHouse JSON column; Decimal keeps every digit."""
    if isinstance(v, list):
        return [parse_json_text(x) for x in v]
    return json.loads(v, parse_float=Decimal) if isinstance(v, str) else v


def to_csv(columns: list[str], rows: list[Any]) -> str:
    """CSVWithNames text as ClickHouse emits it: header row, LF line ends, None
    as an empty field, no trailing newline."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if v is None else str(v) for v in row])
    return buf.getvalue().rstrip("\n")


def rows_to_columns(rows: QueryRows) -> dict[str, list[Any]]:
    """Column-oriented, insertion-ordered `{name: [values, …]}` — the dashboard
    `window.queries` shape."""
    cols: dict[str, list[Any]] = {c.name: [] for c in rows.meta}
    names = [c.name for c in rows.meta]
    for row in rows.data:
        for i, name in enumerate(names):
            cols[name].append(row[i] if i < len(row) else None)
    return cols


# One HTTP client (ClickHouse, GraphQL), so requests reuse its open connections:
# a new connection per request is a round trip each, a second on a slow link. It belongs to the loop that
# made it; a later loop (a test's asyncio.run) gets its own.
_shared: tuple[asyncio.AbstractEventLoop, httpx.AsyncClient] | None = None


def shared_client() -> httpx.AsyncClient:
    global _shared
    loop = asyncio.get_running_loop()
    if _shared is None or _shared[0] is not loop:
        # Every session shares it, so it keeps no cookies: one a proxy set for
        # one user must not ride along with another's query.
        no_cookies = CookieJar(DefaultCookiePolicy(allowed_domains=[]))
        _shared = (loop, httpx.AsyncClient(cookies=no_cookies))
    return _shared[1]


async def close_client() -> None:
    """Close the shared client, at shutdown."""
    global _shared
    if _shared is not None and _shared[0] is asyncio.get_running_loop():
        client, _shared = _shared[1], None
        await client.aclose()


async def resend_once(send: Callable[[], Awaitable[Any]], safe: bool = True) -> Any:
    """`send()`, once more when the shared client's kept-alive connection was
    closed by the server as we wrote to it. A read is `safe` to send again; a
    write may have run, so it is not."""
    try:
        return await send()
    except httpx.RemoteProtocolError:
        if not safe:
            raise
        return await send()
