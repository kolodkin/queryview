"""ClickHouse driver: the HTTP-interface client and a Driver implementation."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import asdict, dataclass
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any, ClassVar, Self, TypeVar

import httpx

from .base import (
    DEFAULT_LIST_LIMIT,
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    SCRIPT_TIMEOUT_SECONDS,
    Column,
    DatabasesResult,
    Err,
    FieldsResult,
    QueryRows,
    Result,
    RowsResult,
    StatementResult,
    TablesResult,
    TextResult,
    build_order_by,
    error_message,
    parse_host_port_config,
    query_timeout,
    run_read_only_script,
    run_script,
    wrap_paginated,
)


@dataclass(frozen=True)
class ChConfig:
    host: str
    port: int
    username: str
    password: str
    database: str = ""  # the only database listed and opened; blank lists them all
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


# JSONCompact output settings: values a JS number would mangle are quoted by
# ClickHouse itself, and named tuples arrive as objects so the UI can label
# their fields.
JSON_COMPACT_SETTINGS = {
    "output_format_json_quote_64bit_integers": "1",
    "output_format_json_quote_decimals": "1",
    "output_format_json_quote_denormals": "1",
    "output_format_json_named_tuples_as_objects": "1",
}

# Script statements: JSONCompact unless the statement names its own FORMAT, and
# the server stops filling the result past the row cap instead of failing. The
# check runs between blocks, so up to a block (max_block_size, ~65k rows) can
# still arrive; run_script trims it. Subqueries are not affected.
SCRIPT_SETTINGS = {
    **JSON_COMPACT_SETTINGS,
    "default_format": "JSONCompact",
    "max_result_rows": str(SCRIPT_ROW_CAP + 1),
    "result_overflow_mode": "break",
}


class ChResult(Result):
    """A result the ClickHouse client can produce: the FORMAT clause to ask the
    server for, and how to decode the body it returns."""

    clause: ClassVar[str | None] = None  # None: the server's default (TabSeparated)
    settings: ClassVar[dict[str, str]] = {}  # output settings the decoder relies on

    @classmethod
    def from_text(cls, text: str) -> Self | Err:
        raise NotImplementedError


class ChText(TextResult, ChResult):
    @classmethod
    def from_text(cls, text: str) -> Self | Err:
        return cls(text)


class ChCsv(ChText):
    clause = "CSVWithNames"


class ChRows(RowsResult, ChResult):
    clause = "JSONCompact"
    settings = JSON_COMPACT_SETTINGS

    @classmethod
    def from_text(cls, text: str) -> Self | Err:
        """Decode a JSONCompact body: values arrive decoded (NULL as None, 64-bit
        integers as strings, a pretty-printed type keeps its newlines). Every row
        must have one cell per `meta` column, so callers can index by position."""
        try:
            doc = json.loads(text)
            meta = [Column(str(m["name"]), str(m["type"])) for m in doc["meta"]]
            data = doc["data"]
            if not isinstance(data, list) or any(not isinstance(row, list) or len(row) != len(meta) for row in data):
                raise ValueError("rows don't match meta")
        except (ValueError, KeyError, TypeError) as err:
            return Err(f"unexpected JSON from ClickHouse: {err}")
        return cls(QueryRows(meta, data))


R = TypeVar("R", bound=ChResult)

# One client, so queries reuse its open connections: a new connection per query
# is a round trip each, a second on a slow link. It belongs to the loop that
# made it; a later loop (a test's asyncio.run) gets its own.
_shared: tuple[asyncio.AbstractEventLoop, httpx.AsyncClient] | None = None


def _client() -> httpx.AsyncClient:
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


async def ch_fetch(
    c: ChConfig,
    query: str,
    clause: str | None = None,
    database: str | None = None,
    settings: dict[str, str] | None = None,
    write: bool = False,
    timeout: httpx.Timeout | None = None,
) -> str | Err:
    """Run a query against the ClickHouse HTTP interface (Basic auth, the query timeout
    unless `timeout` says otherwise) and return the body as text. `clause` appends a `FORMAT` clause; `database`
    scopes the query; `settings` are passed as URL parameters. Queries go as a
    GET, which ClickHouse treats as read-only — that is what keeps every other
    path from writing; `write` sends the query as a POST body instead."""
    url = f"http://{c.host}:{c.port}/"
    q = f"{query}\nFORMAT {clause}" if clause else query
    # Every query gets a query_id, named in errors to trace it in system.query_log, and
    # a read is dropped server-side when we hang up (e.g. on a client timeout).
    query_id = uuid.uuid4().hex
    params = {"query_id": query_id, **(settings or {})}
    if not write:
        params["cancel_http_readonly_queries_on_client_close"] = "1"
    if database:
        params["database"] = database
    auth = (c.username, c.password)

    request = _client().build_request(
        "POST" if write else "GET",
        url,
        params=params if write else {"query": q, **params},
        content=q.encode() if write else None,
        timeout=timeout or query_timeout.get(),
    )
    try:
        try:
            res = await _client().send(request, auth=auth)
        except httpx.RemoteProtocolError:
            # A kept-alive connection the server closed as we wrote to it. A
            # read is safe to send again; a write may have run, so it is not.
            if write:
                raise
            res = await _client().send(request, auth=auth)
    except httpx.TimeoutException:
        return Err(f"connection timed out (query_id {query_id})")
    except httpx.HTTPError as err:
        return Err(f"{error_message(err)} (query_id {query_id})")
    text = res.text.strip()
    if not res.is_success:
        return Err(f"ClickHouse responded {res.status_code}: {text[:200]} (query_id {query_id})")
    return text


async def ch_query(
    c: ChConfig,
    query: str,
    kind: type[R],
    database: str | None = None,
    settings: dict[str, str] | None = None,
    timeout: httpx.Timeout | None = None,
) -> R | Err:
    """Run `query` asking for `kind`'s format and decode the body into it."""
    text = await ch_fetch(c, query, kind.clause, database, {**kind.settings, **(settings or {})}, timeout=timeout)
    if isinstance(text, Err):
        return text
    return kind.from_text(text)


async def ch_rows(c: ChConfig, query: str, min_cols: int, database: str | None = None) -> QueryRows | Err:
    """`ch_query` for a metadata query whose rows the caller indexes by position:
    the result has at least `min_cols` columns, or it is an Err."""
    r = await ch_query(c, query, ChRows, database=database)
    if isinstance(r, Err):
        return r
    if len(r.rows.meta) < min_cols:
        return Err(f"unexpected JSON from ClickHouse: expected at least {min_cols} columns, got {len(r.rows.meta)}")
    return r.rows


def parse_ch_config(body: Any) -> tuple[ChConfig | None, str | None]:
    """Validate a ClickHouse config from a request body. Returns (config, None) or
    (None, message)."""
    fields, err = parse_host_port_config(body)
    if err or fields is None:
        return None, err
    return ChConfig(**fields), None


class ClickHouseDriver:
    type: str = "clickhouse"
    requires_database: bool = True
    ident_quote: str = "`"
    backslash_escapes: bool = True
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[ChConfig | None, str | None]:
        return parse_ch_config(body)

    def config_to_dict(self, config: ChConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> ChConfig:
        # Keys it no longer has (a dropped option) are ignored, not an error.
        return ChConfig(**{k: v for k, v in data.items() if k in ChConfig.__dataclass_fields__})

    async def test(self, config: ChConfig) -> dict[str, Any]:
        r = await ch_query(config, "SELECT 1", ChText, database=config.database)
        if isinstance(r, Err):
            return {"ok": False, "message": r.message}
        return {"ok": True, "message": f"Connected — SELECT 1 returned {r.text}"}

    async def list_databases(
        self, config: ChConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        if config.database:  # still checks the server and the database answer
            r = await ch_rows(config, "SELECT 1", 1, database=config.database)
            return r if isinstance(r, Err) else DatabasesResult([config.database], current=config.database)
        r = await ch_rows(config, "SHOW DATABASES", 1)
        if isinstance(r, Err):
            return r
        return DatabasesResult([row[0] for row in r.data])

    async def list_tables(
        self, config: ChConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # Same set SHOW TABLES yields, plus the engine's stored row/byte counts
        # (NULL for views and engines that don't track them), and whether it is a view.
        r = await ch_rows(
            config,
            "SELECT name, total_rows, total_bytes, engine IN ('View', 'MaterializedView', 'LiveView', 'WindowView') "
            "FROM system.tables "
            "WHERE database = currentDatabase() ORDER BY name",
            4,
            database=database,
        )
        if isinstance(r, Err):
            return r
        return TablesResult(
            [
                {
                    "name": row[0],
                    "rows": None if row[1] is None else int(row[1]),
                    "bytes": None if row[2] is None else int(row[2]),
                    "view": bool(row[3]),
                }
                for row in r.data
            ]
        )

    async def run_query(
        self,
        config: ChConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            order_clause = build_order_by(order_by, "`", backslash_escapes=True)
        except ValueError as e:
            return Err(error_message(e))
        paginated = wrap_paginated(sql, order_clause, limit, offset, alias=None)
        return await ch_query(config, paginated, ChRows, database=database)

    async def run_sql(self, config: ChConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        # Stop past max_rows (between blocks, so the caller trims) and at the time limit.
        settings = {
            "max_result_rows": str(max_rows),
            "result_overflow_mode": "break",
            "max_execution_time": str(RUN_SQL_TIMEOUT_SECONDS),
        }
        connect = query_timeout.get()
        timeout = httpx.Timeout(connect, read=RUN_SQL_TIMEOUT_SECONDS + connect)
        return await ch_query(config, sql, ChRows, database, settings, timeout=timeout)

    async def export_csv(
        self,
        config: ChConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        try:
            order_clause = build_order_by(order_by, "`", backslash_escapes=True)
        except ValueError as e:
            return Err(error_message(e))
        paginated = wrap_paginated(sql, order_clause, limit, offset, alias=None)
        return await ch_query(config, paginated, ChCsv, database=database)

    async def describe_query(self, config: ChConfig, sql: str, database: str | None) -> FieldsResult | Err:
        inner = sql.rstrip().rstrip(";")
        r = await ch_rows(config, f"DESCRIBE (\n{inner}\n)", 2, database=database)
        if isinstance(r, Err):
            return r
        return FieldsResult([{"name": row[0], "type": row[1]} for row in r.data])

    async def execute_script(self, config: ChConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database)
        # One server session, so SET and temporary tables carry from statement
        # to statement; a statement may run far longer than a read-only probe
        # before it is given up on.
        settings = {**SCRIPT_SETTINGS, "session_id": uuid.uuid4().hex, "session_timeout": str(SCRIPT_TIMEOUT_SECONDS)}
        timeout = httpx.Timeout(query_timeout.get(), read=SCRIPT_TIMEOUT_SECONDS)

        async def run_one(stmt: str) -> StatementResult:
            text = await ch_fetch(config, stmt, database=database, settings=settings, write=True, timeout=timeout)
            if isinstance(text, Err):
                return StatementResult(stmt, False, message=text.message)
            if not text:  # DDL/DML: nothing comes back
                return StatementResult(stmt, True, status="OK")
            rows = ChRows.from_text(text)
            if isinstance(rows, Err):
                # The statement chose its own FORMAT: show its text as-is.
                return StatementResult(stmt, True, status=text)
            return StatementResult(stmt, True, rows=rows.rows)

        return await run_script(sql, run_one)
