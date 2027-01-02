"""MySQL driver (aiomysql). A session's connection is held between its
requests (drivers/held.py); the
picker lists the server's databases and the selected one is where queries run.

Rows as a graph (docs/specs/explorer.md, "Rows as a graph"): keys come from
`information_schema`; `around` runs one SELECT for the picked row and one per
foreign key end, each `o.*` so the columns keep their order; key values go in
as hex literals, so no server setting changes how they are read."""

from __future__ import annotations

import asyncio
import re
import struct
from dataclasses import asdict, dataclass, field
from typing import Any

import aiomysql
from pymysql.constants import COMMAND, FIELD_TYPE
from pymysql.converters import conversions
from pymysql.err import MySQLError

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
    RowsResult,
    StatementResult,
    TablesResult,
    TextResult,
    build_order_by,
    error_message,
    mask_sql,
    parse_host_port_config,
    parse_json_text,
    query_timeout,
    run_read_only_script,
    run_script,
    to_csv,
    to_json_value,
    wrap_paginated,
)
from .held import Held, connections
from .rowgraph import Catalog, Fk, Keys, cached, ends, graph_rows, key_of, node_id, on, page_ids, parse_id, with_keys


@dataclass(frozen=True)
class MySqlConfig:
    host: str
    port: int
    username: str
    password: str
    database: str = ""  # the only database listed and opened; blank lists them all
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


def parse_mysql_config(body: Any) -> tuple[MySqlConfig | None, str | None]:
    fields, err = parse_host_port_config(body)
    if err or fields is None:
        return None, err
    return MySqlConfig(**fields), None


# The protocol's type codes as SQL type names; the wire doesn't tell e.g. TEXT from BLOB.
_TYPE_NAMES = {
    FIELD_TYPE.DECIMAL: "decimal",
    FIELD_TYPE.NEWDECIMAL: "decimal",
    FIELD_TYPE.TINY: "tinyint",
    FIELD_TYPE.SHORT: "smallint",
    FIELD_TYPE.INT24: "mediumint",
    FIELD_TYPE.LONG: "int",
    FIELD_TYPE.LONGLONG: "bigint",
    FIELD_TYPE.FLOAT: "float",
    FIELD_TYPE.DOUBLE: "double",
    FIELD_TYPE.NULL: "null",
    FIELD_TYPE.TIMESTAMP: "timestamp",
    FIELD_TYPE.DATE: "date",
    FIELD_TYPE.NEWDATE: "date",
    FIELD_TYPE.TIME: "time",
    FIELD_TYPE.DATETIME: "datetime",
    FIELD_TYPE.YEAR: "year",
    FIELD_TYPE.BIT: "bit",
    FIELD_TYPE.JSON: "json",
    FIELD_TYPE.ENUM: "enum",
    FIELD_TYPE.SET: "set",
    FIELD_TYPE.TINY_BLOB: "blob",
    FIELD_TYPE.MEDIUM_BLOB: "blob",
    FIELD_TYPE.LONG_BLOB: "blob",
    FIELD_TYPE.BLOB: "blob",
    FIELD_TYPE.VARCHAR: "varchar",
    FIELD_TYPE.VAR_STRING: "varchar",
    FIELD_TYPE.STRING: "char",
    FIELD_TYPE.GEOMETRY: "geometry",
}


def _columns(description: Any) -> list[Column]:
    return [Column(d[0], _TYPE_NAMES.get(d[1], str(d[1]))) for d in description]


def _to_rows(description: Any, records: Any, decode_json: bool = True) -> QueryRows:
    """Cursor description and rows as the shared result shape. JSON columns are
    decoded like Postgres json, unless CSV asks to keep the text."""
    meta = _columns(description)
    is_json = [decode_json and c.type == "json" for c in meta]
    return QueryRows(
        meta,
        [[to_json_value(parse_json_text(v) if j else v) for v, j in zip(r, is_json, strict=True)] for r in records],
    )


# TIME as the server's text (`25:00:00`), not a timedelta; BIT as its integer value.
_CONV = {**conversions, FIELD_TYPE.TIME: str, FIELD_TYPE.BIT: lambda b: int.from_bytes(b, "big")}
_MULTI_STATEMENTS_OFF = struct.pack("<H", 1)


async def _raw_connect(c: MySqlConfig, database: str | None, timeout: float | None = None):
    """Connect within the query timeout. A SELECT gets `timeout` (by default
    the query timeout too) server-side as well: `max_execution_time` ends it
    on the server when the client gives up on it."""
    timeout = query_timeout.get() if timeout is None else timeout
    conn = await aiomysql.connect(
        host=c.host,
        port=c.port,
        user=c.username or None,
        password=c.password,
        db=database,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=query_timeout.get(),
        conv=_CONV,
    )
    try:
        await _setup(conn, timeout)
    except BaseException:
        conn.close()
        raise
    return conn


async def _setup(conn: Any, timeout: float) -> None:
    # aiomysql always negotiates multi-statements; one call must run one statement,
    # or `SET SESSION TRANSACTION READ WRITE; DELETE ...` escapes run_sql's read-only session.
    await conn._execute_command(COMMAND.COM_SET_OPTION, _MULTI_STATEMENTS_OFF)
    await conn._read_packet()
    # Not init_command, which adds a COMMIT round trip.
    await conn.query(f"SET SESSION max_execution_time = {int(timeout * 1000)}")


_COM_RESET_CONNECTION = 0x1F  # not among pymysql's COMMAND constants


@dataclass(frozen=True)
class _MyHeld(Held):
    """A connection on one database, held per timeout and `write` (a script's)."""

    c: MySqlConfig
    database: str | None
    timeout: float
    write: bool
    asked: float | None = field(default=None, compare=False)  # the timeout as the caller gave it

    async def open(self) -> Any:
        return await _raw_connect(self.c, self.database, self.asked)

    async def close(self, conn: Any) -> None:
        conn.close()  # drops the socket rather than draining an unread result

    async def reset(self, conn: Any) -> None:
        # The server rolls back an open transaction and drops temporary tables
        # and session settings, as closing it did; the charset it also drops
        # and a database a script's USE left are set again.
        if conn._result is not None and conn._result.unbuffered_active:
            raise RuntimeError("unread result")  # closed instead of drained
        if not self.database:  # nothing to set it back to after a script's USE
            raise RuntimeError("no database")
        await conn._execute_command(_COM_RESET_CONNECTION, b"")
        await conn._read_ok_packet()
        await conn.autocommit(True)
        await conn.set_charset("utf8mb4")
        await conn.select_db(self.database)
        await _setup(conn, self.timeout)

    def alive(self, conn: Any) -> bool:
        # The server's FIN reaches the reader while the connection sits idle.
        return not conn.closed and not conn._reader.at_eof()


def _connect(c: MySqlConfig, database: str | None, timeout: float | None = None, write: bool = False):
    """A connection: the session's held one, else a short-lived one."""
    return connections.use(_MyHeld(c, database, query_timeout.get() if timeout is None else timeout, write, timeout))


_INTERRUPTED = 1317
# Only a read is cut short at the cap; a CALL's procedure, say, may still have work to do.
_KILLABLE = re.compile(r"\s*(SELECT|WITH|TABLE|VALUES|SHOW|EXPLAIN|DESCRIBE|DESC)\b", re.IGNORECASE)


async def _kill_query(c: MySqlConfig, thread_id: int) -> None:
    """End the statement running on connection `thread_id` (a login may kill
    its own) from a second connection."""
    async with _connect(c, None) as killer:
        await _fetch(killer, f"KILL QUERY {int(thread_id)}", None, query_timeout.get())


async def _fetch(
    conn: Any,
    sql: str,
    max_rows: int | None,
    timeout: float,
    drain: bool = False,
    stop: MySqlConfig | None = None,
) -> tuple[Any, list[Any], int]:
    """Run `sql` and fetch up to `max_rows` rows (all when None) within `timeout`:
    (description or None, rows, affected row count). `drain` reads past the
    unfetched rest so the connection can run another statement; with `stop`,
    the config it connected with, the server is first told to end it (KILL
    QUERY), so the rest is not sent."""

    async def go():
        # Unbuffered when capped, so only the rows fetched cross the wire.
        cur = await conn.cursor(aiomysql.Cursor if max_rows is None else aiomysql.SSCursor)
        await cur.execute(sql)
        if cur.description is None:
            return None, [], cur.rowcount
        rows = await (cur.fetchall() if max_rows is None else cur.fetchmany(max_rows))
        if drain:
            # More may follow: stop sending them, unless a transaction may rely on the
            # rest (a `FOR UPDATE` locks only the rows it reaches).
            if stop is not None and len(rows) == max_rows and not conn.get_transaction_status():
                try:
                    await _kill_query(stop, conn.thread_id())
                except Exception:  # noqa: BLE001 - no second connection: read the rest instead
                    pass
            try:
                await cur.close()  # reads what is already on the way
            except MySQLError as e:
                if e.args[0] != _INTERRUPTED:
                    raise
        return cur.description, list(rows), cur.rowcount

    return await asyncio.wait_for(go(), timeout)


_DUP_FIELDNAME = 1060
# `SELECT … INTO OUTFILE` / `INTO DUMPFILE` write a file on the server, read-only or not.
_FILE_WRITE = re.compile(r"\bINTO\s+(OUTFILE|DUMPFILE)\b", re.IGNORECASE)
# A session (not transaction) setting also refuses DDL and survives a COMMIT.
_READ_ONLY = "SET SESSION TRANSACTION READ ONLY"


async def _fetch_wrapped(conn: Any, sql: str, order_clause: str, limit: int, offset: int) -> tuple[Any, list[Any]]:
    """One page of `sql` through the paginating wrapper. A derived table needs
    unique column names, so `SELECT a.id, b.id …` runs as written instead,
    fetching through the page and dropping the rows before it."""
    # Read-only: a SELECT could otherwise call a function that writes.
    await _fetch(conn, _READ_ONLY, None, query_timeout.get())
    try:
        description, rows, _ = await _fetch(
            conn,
            wrap_paginated(sql, order_clause, limit, offset, alias="_qv"),
            None,
            query_timeout.get(),
        )
        return description, rows
    except MySQLError as e:
        if e.args[0] != _DUP_FIELDNAME or order_clause:  # a column sort needs the wrapper
            raise
    # shortcut: reads every row before the page; alias the columns for deep pages.
    description, rows, _ = await _fetch(conn, sql.rstrip().rstrip(";"), offset + limit, query_timeout.get())
    return description, rows[offset:]


# shortcut: keys of integer, char or varchar columns only, whose text the browser
# can rebuild; widen with a type whose page text matches CAST(... AS CHAR).
_KEY_TYPES = {"tinyint", "smallint", "mediumint", "int", "bigint", "char", "varchar"}
_PK_SQL = (
    "SELECT k.TABLE_NAME, k.COLUMN_NAME, c.DATA_TYPE, c.COLUMN_TYPE FROM information_schema.KEY_COLUMN_USAGE k "
    "JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA = k.TABLE_SCHEMA AND c.TABLE_NAME = k.TABLE_NAME "
    "AND c.COLUMN_NAME = k.COLUMN_NAME "
    "WHERE k.TABLE_SCHEMA = DATABASE() AND k.CONSTRAINT_NAME = 'PRIMARY' ORDER BY k.TABLE_NAME, k.ORDINAL_POSITION"
)
_FK_SQL = (
    "SELECT CONSTRAINT_NAME, TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
    "FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = DATABASE() "
    "AND REFERENCED_TABLE_SCHEMA = DATABASE() AND REFERENCED_TABLE_NAME IS NOT NULL "
    "ORDER BY CONSTRAINT_NAME, ORDINAL_POSITION"
)


def _q(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _value(text: str, kind: str) -> str:
    """A key value as SQL: hex, so neither quotes nor backslash settings matter.
    The `_utf8mb4` introducer makes it a literal, which takes the column's own
    collation; CONVERT(... USING) would clash with a non-default one."""
    lit = f"_utf8mb4 X'{text.encode().hex()}'"
    return f"CAST({lit} AS {kind})" if kind else lit


def _same(cols: list[tuple[str, str]], values: list[str]) -> str:
    return " AND ".join(f"t.{_q(c)} = {_value(v, k)}" for (c, k), v in zip(cols, values, strict=True))


async def _read_catalog(conn: Any) -> Catalog:
    """Usable primary keys as {table: [(column, cast kind)]}, and foreign keys."""
    _, pk_rows, _ = await _fetch(conn, _PK_SQL, None, query_timeout.get())
    keys: Keys = {}
    unusable = set()
    for table, column, data_type, column_type in pk_rows:
        kind = "" if data_type in ("char", "varchar") else "UNSIGNED" if "unsigned" in column_type else "SIGNED"
        keys.setdefault(table, []).append((column, kind))
        if data_type not in _KEY_TYPES:
            unusable.add(table)
    _, fk_rows, _ = await _fetch(conn, _FK_SQL, None, query_timeout.get())
    grouped: dict[str, Fk] = {}
    for name, child, col, parent, pcol in fk_rows:
        f = grouped.setdefault(name, Fk(name, child, [], parent, []))
        f.child_cols.append(col)
        f.parent_cols.append(pcol)
    return {t: k for t, k in keys.items() if t not in unusable}, list(grouped.values())


async def _catalog(conn: Any, c: MySqlConfig, database: str | None, fresh: bool = False) -> Catalog:
    return await cached(("mysql", c.host, c.port, c.username, database), lambda: _read_catalog(conn), fresh)


def _rows(description: Any, records: Any) -> list[dict[str, Any]]:
    """Rows as {column: value}, converted as a page row's are."""
    rows = _to_rows(description, records)
    return [dict(zip((c.name for c in rows.meta), r, strict=True)) for r in rows.data]


class MySqlDriver:
    type: str = "mysql"
    requires_database: bool = True
    ident_quote: str = "`"
    backslash_escapes: bool = True  # MySQL reads `\` as an escape in string literals by default
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[MySqlConfig | None, str | None]:
        return parse_mysql_config(body)

    def config_to_dict(self, config: MySqlConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> MySqlConfig:
        # Keys it no longer has (a dropped option) are ignored, not an error.
        return MySqlConfig(**{k: v for k, v in data.items() if k in MySqlConfig.__dataclass_fields__})

    async def test(self, config: MySqlConfig) -> dict[str, Any]:
        try:
            async with _connect(config, config.database or None) as conn:
                _, rows, _ = await _fetch(conn, "SELECT 1", None, query_timeout.get())
                return {"ok": True, "message": f"Connected — SELECT 1 returned {rows[0][0]}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": error_message(e)}

    async def list_databases(
        self, config: MySqlConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        try:
            if config.database:  # connecting checks it is reachable
                async with _connect(config, config.database) as conn:
                    # A held connection proves nothing by opening.
                    await _fetch(conn, "SELECT 1", None, query_timeout.get())
                    return DatabasesResult([config.database], current=config.database)
            async with _connect(config, None) as conn:
                _, rows, _ = await _fetch(conn, "SHOW DATABASES", None, query_timeout.get())
                return DatabasesResult([r[0] for r in rows])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def list_tables(
        self, config: MySqlConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # TABLE_ROWS is the engine's estimate (NULL for views); size is data + indexes.
        try:
            async with _connect(config, database) as conn:
                _, rows, _ = await _fetch(
                    conn,
                    "SELECT TABLE_NAME, TABLE_ROWS, DATA_LENGTH + INDEX_LENGTH, TABLE_TYPE IN ('VIEW', 'SYSTEM VIEW') "
                    "FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME",
                    None,
                    query_timeout.get(),
                )
                tables = [{"name": n, "rows": r, "bytes": b, "view": bool(v)} for n, r, b, v in rows]
                return TablesResult(with_keys(tables, await _catalog(conn, config, database, True)))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def around(self, config: MySqlConfig, database: str | None, node_id: str, limit: int) -> RowsResult | Err:
        """The row `node_id` names and the rows one foreign key away, as the
        `n, r, m` rows the Explorer's Cypher returns."""
        parsed = parse_id(node_id)
        if parsed is None:
            return Err("invalid node id")
        table, values = parsed[0], parsed[1:]
        try:
            async with _connect(config, database) as conn:
                keys, fks = await _catalog(conn, config, database)
                key = key_of(keys, [parsed])
                if isinstance(key, Err):
                    return key
                await _fetch(conn, _READ_ONLY, None, query_timeout.get())
                picked = _same(key, values)
                description, found, _ = await _fetch(
                    conn, f"SELECT t.* FROM {_q(table)} t WHERE {picked}", None, query_timeout.get()
                )
                if not found:
                    return Err("row not found")
                row = _rows(description, found[:1])[0]
                # The cast reads leading digits only and wraps or clamps the rest: "2abc" would find row 2.
                for (c, kind), v in zip(key, values, strict=True):
                    if kind and not (re.fullmatch(r"[+-]?[0-9]+", v) and int(v) == int(row[c])):
                        return Err("row not found")
                links = []
                for f, other, is_child in ends(table, keys, fks):
                    if len(links) >= limit:
                        break
                    width = len(keys[other])
                    texts = ", ".join(f"CAST(o.{_q(c)} AS CHAR) AS _qv_k{n}" for n, (c, _) in enumerate(keys[other]))
                    desc, rows, _ = await _fetch(
                        conn,
                        f"SELECT {texts}, o.* FROM {_q(table)} t JOIN {_q(other)} o ON {on(f, is_child, _q)} "
                        f"WHERE {picked} LIMIT {int(limit - len(links))}",
                        None,
                        query_timeout.get(),
                    )
                    props = _rows(desc[width:], [r[width:] for r in rows])
                    links += [
                        (f, other, is_child, [str(v) for v in r[:width]], p) for r, p in zip(rows, props, strict=True)
                    ]
                return graph_rows(table, values, row, links)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def linked(self, config: MySqlConfig, database: str | None, node_ids: list[str]) -> list[str] | Err:
        """Those of `node_ids`, rows of one table, that have a row one foreign key away."""
        parsed = page_ids(node_ids)
        if isinstance(parsed, Err):
            return parsed
        if not parsed:
            return []
        table = parsed[0][0]
        try:
            async with _connect(config, database) as conn:
                keys, fks = await _catalog(conn, config, database)
                key = key_of(keys, parsed)
                if isinstance(key, Err):
                    return key
                cols = ", ".join(f"t.{_q(c)}" for c, _ in key)
                tuples = ", ".join(
                    "ROW(" + ", ".join(_value(v, k) for (_, k), v in zip(key, p[1:], strict=True)) + ")" for p in parsed
                )
                texts = ", ".join(f"CAST(t.{_q(c)} AS CHAR)" for c, _ in key)
                # One branch per end: an OR of EXISTS would probe each row's ends one by one.
                branches = [
                    f"SELECT {texts} FROM {_q(table)} t WHERE ({cols}) IN (SELECT * FROM _qv_page) "
                    f"AND EXISTS (SELECT 1 FROM {_q(other)} o WHERE {on(f, is_child, _q)})"
                    for f, other, is_child in ends(table, keys, fks)
                ]
                if not branches:
                    return []
                await _fetch(conn, _READ_ONLY, None, query_timeout.get())
                # The page is written once, not once per end.
                sql = f"WITH _qv_page AS (SELECT * FROM (VALUES {tuples}) v) " + " UNION ".join(branches)
                _, rows, _ = await _fetch(conn, sql, None, query_timeout.get())
                return [node_id(table, [str(v) for v in r]) for r in rows]
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def _fetch_page(
        self,
        config: MySqlConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
        decode_json: bool = True,
    ) -> QueryRows:
        order_clause = build_order_by(order_by, "`", backslash_escapes=True)  # refused before connecting
        async with _connect(config, database) as conn:
            description, rows = await _fetch_wrapped(conn, sql, order_clause, limit, offset)
            return _to_rows(description, rows, decode_json)

    async def run_query(
        self,
        config: MySqlConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return RowsResult(await self._fetch_page(config, sql, database, limit, offset, order_by))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def run_sql(self, config: MySqlConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        if _FILE_WRITE.search(mask_sql(sql, "mysql")):
            return Err("run_query refuses INTO OUTFILE and INTO DUMPFILE: they write a file on the server")
        try:
            async with _connect(config, database, RUN_SQL_TIMEOUT_SECONDS) as conn:
                # Unwrapped SQL could otherwise write.
                await _fetch(conn, _READ_ONLY, None, RUN_SQL_TIMEOUT_SECONDS)
                description, rows, _ = await _fetch(conn, sql, max_rows, RUN_SQL_TIMEOUT_SECONDS)
                return RowsResult(_to_rows(description or (), rows))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def export_csv(
        self,
        config: MySqlConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        try:
            rows = await self._fetch_page(config, sql, database, limit, offset, order_by, decode_json=False)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))
        return TextResult(to_csv([c.name for c in rows.meta], rows.data))

    async def describe_query(self, config: MySqlConfig, sql: str, database: str | None) -> FieldsResult | Err:
        # No describe-only call in the protocol: a LIMIT 0 page returns just the columns.
        try:
            async with _connect(config, database) as conn:
                description, _ = await _fetch_wrapped(conn, sql, "", 0, 0)
                return FieldsResult([{"name": c.name, "type": c.type} for c in _columns(description)])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def execute_script(self, config: MySqlConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database, "mysql")
        try:
            async with _connect(config, database, SCRIPT_TIMEOUT_SECONDS, write=True) as conn:

                async def run_one(stmt: str) -> StatementResult:
                    try:
                        description, rows, affected = await _fetch(
                            conn,
                            stmt,
                            SCRIPT_ROW_CAP + 1,
                            SCRIPT_TIMEOUT_SECONDS,
                            drain=True,
                            stop=config if _KILLABLE.match(mask_sql(stmt, "mysql")) else None,
                        )
                        if description is None:
                            return StatementResult(stmt, True, status=f"OK, {max(affected, 0)} rows affected")
                    except Exception as e:  # noqa: BLE001
                        return StatementResult(stmt, False, message=error_message(e))
                    return StatementResult(stmt, True, rows=_to_rows(description, rows))

                return await run_script(sql, run_one, dialect="mysql")
        except Exception as e:  # noqa: BLE001
            # The connection itself failed: report it against the whole script.
            return [StatementResult(sql, False, message=error_message(e))]
