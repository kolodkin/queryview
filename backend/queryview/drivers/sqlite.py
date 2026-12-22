"""SQLite driver (aiosqlite). Short-lived connections per request, like
Postgres; the config is a file path and there is no database picker.

Rows as a graph (docs/architecture/api.md, "Rows as a graph"): keys come from
`pragma_table_info` and `pragma_foreign_key_list`; key values are bound as
text, which a column's own affinity turns back into its type."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import aiosqlite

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
    in_agent_paths,
    parse_read_only,
    query_timeout,
    run_read_only_script,
    run_script,
    to_csv,
    to_json_value,
    wrap_paginated,
)
from .rowgraph import Catalog, Fk, Keys, cached, ends, graph_rows, key_of, node_id, on, page_ids, parse_id, with_keys


@dataclass(frozen=True)
class SqliteConfig:
    path: str
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


def parse_sqlite_config(body: Any) -> tuple[SqliteConfig | None, str | None]:
    b = body if isinstance(body, dict) else {}
    raw = b.get("path")
    path = raw.strip() if isinstance(raw, str) else ""
    if not path:
        return None, "path required"
    if path == ":memory:":  # each request opens a fresh connection, so it would always be empty
        return None, "in-memory SQLite isn't supported; give a file path"
    read_only, err = parse_read_only(body)
    if err:
        return None, err
    return SqliteConfig(path=path, read_only=read_only), None


class _NoAttach(sqlite3.Connection):
    """Refuses ATTACH and VACUUM INTO, which write files even under mode=ro."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)


@asynccontextmanager
async def _connect(c: SqliteConfig, timeout: float | None = None, read_only: bool = True):
    """Short-lived autocommit connection (a script's own BEGIN/COMMIT work),
    closed on exit. It never creates the file: reads open it read-only, the
    script run read-write, refusing ATTACH too on a file inside the agent's
    paths. Work still running `timeout` seconds (the query timeout by default)
    after the open is aborted: the progress handler is SQLite's only statement
    timeout."""
    uri = f"{Path(c.path).absolute().as_uri()}?mode={'ro' if read_only else 'rw'}"
    factory = _NoAttach if read_only or in_agent_paths(c.path) else sqlite3.Connection
    conn = aiosqlite.connect(uri, uri=True, isolation_level=None, factory=factory)
    try:
        await conn
    except BaseException:
        # A failed open stops aiosqlite's thread without waiting; wait here, or
        # it may answer a loop the caller has closed (asyncio.run) and die.
        if thread := getattr(conn, "_thread", None):  # private: a renamed one must not hide the open error
            await asyncio.to_thread(thread.join, 5)
        raise
    try:
        deadline = time.monotonic() + (query_timeout.get() if timeout is None else timeout)
        await conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        yield conn
    finally:
        await conn.close()


# Python's sqlite3 reports no result column types. A column without a declared
# type (an expression, or any script statement) is named by its first non-null
# value's storage class instead.
_CLASS_OF = {int: "INTEGER", float: "REAL", str: "TEXT", bytes: "BLOB"}


def _to_rows(cur: aiosqlite.Cursor, fetched: Iterable[Any], declared: Sequence[str] = ()) -> QueryRows:
    records = list(fetched)
    names = [d[0] for d in cur.description or ()]
    meta = []
    for i, name in enumerate(names):
        decl = declared[i] if i < len(declared) else ""  # a concurrent ALTER can add a column
        first = next((r[i] for r in records if r[i] is not None), None)
        meta.append(Column(name, decl or _CLASS_OF.get(type(first), "")))
    return QueryRows(meta, [[to_json_value(v) for v in r] for r in records])


async def _declared_types(conn: aiosqlite.Connection, select: str) -> list[str]:
    """Each result column's declared type ("" for an expression), read from a
    temp view of `select`, so it works on an empty result. [] when the view
    fails; a bad query then reports its error from its own run."""
    try:
        await conn.execute(f"CREATE TEMP VIEW _qv_types AS {select}")
        try:
            async with conn.execute("PRAGMA temp.table_info(_qv_types)") as cur:
                return [r[2] for r in await cur.fetchall()]
        finally:
            await conn.execute("DROP VIEW temp._qv_types")  # else it shadows a same-named table
    except sqlite3.Error:
        return []


# Virtual tables are skipped: a pragma on one fails when its module isn't loaded.
_REAL = "m.type = 'table' AND m.sql NOT LIKE 'CREATE VIRTUAL%'"
_PK_SQL = (
    "SELECT m.name, p.name, p.type FROM sqlite_master m JOIN pragma_table_info(m.name) p "
    f"WHERE {_REAL} AND p.pk > 0 ORDER BY m.name, p.pk"
)
_FK_SQL = (
    'SELECT m.name, f.id, f."table", f."from", f."to" FROM sqlite_master m '
    f"JOIN pragma_foreign_key_list(m.name) f WHERE {_REAL} ORDER BY m.name, f.id, f.seq"
)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _usable(declared: str) -> bool:
    """A key column of INTEGER or TEXT affinity, by SQLite's own rules: its
    value's text is what the page shows."""
    t = declared.upper()
    return "INT" in t or any(w in t for w in ("CHAR", "CLOB", "TEXT"))


async def _read_catalog(conn: aiosqlite.Connection) -> Catalog:
    async with conn.execute(_PK_SQL) as cur:
        pk_rows = await cur.fetchall()
    every: dict[str, list[tuple[str, str]]] = {}
    for table, column, declared in pk_rows:
        every.setdefault(table, []).append((column, declared))
    keys: Keys = {t: k for t, k in every.items() if all(_usable(d) for _, d in k)}
    # SQLite matches table names case-blind; a key's parent is named as written.
    named = {t.lower(): t for t in every}
    async with conn.execute(_FK_SQL) as cur:
        fk_rows = await cur.fetchall()
    grouped: dict[tuple[str, int], Fk] = {}
    for child, fid, parent, col, pcol in fk_rows:
        parent = named.get(parent.lower()) or parent
        f = grouped.setdefault((child, fid), Fk("", child, [], parent, []))
        f.child_cols.append(col)
        f.parent_cols.append(pcol)
    fks = []
    for f in grouped.values():
        # A key with no columns named references the parent's primary key.
        parent_cols = f.parent_cols if all(f.parent_cols) else [c for c, _ in every.get(f.parent, [])]
        if len(parent_cols) != len(f.child_cols):
            continue
        # SQLite keeps no constraint names: name it as Postgres would by default.
        fks.append(f._replace(name=f"{f.child}_{'_'.join(f.child_cols)}_fkey", parent_cols=parent_cols))
    return keys, fks


async def _catalog(conn: aiosqlite.Connection, c: SqliteConfig, fresh: bool = False) -> Catalog:
    return await cached(("sqlite", str(Path(c.path).absolute())), lambda: _read_catalog(conn), fresh)


def _props(cur: aiosqlite.Cursor, row: Sequence[Any], skip: int = 0) -> dict[str, Any]:
    return {d[0]: to_json_value(v) for d, v in zip((cur.description or ())[skip:], row[skip:], strict=True)}


class SqliteDriver:
    type: str = "sqlite"
    requires_database: bool = False
    ident_quote: str = '"'
    backslash_escapes: bool = False
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[SqliteConfig | None, str | None]:
        return parse_sqlite_config(body)

    def config_to_dict(self, config: SqliteConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> SqliteConfig:
        return SqliteConfig(**data)

    async def test(self, config: SqliteConfig) -> dict[str, Any]:
        try:
            # Reading the catalog, unlike SELECT 1, fails on a file that isn't SQLite.
            async with _connect(config) as conn, conn.execute("SELECT count(*) FROM sqlite_master") as cur:
                row = await cur.fetchone()
                return {"ok": True, "message": f"Connected — {row[0] if row else 0} schema objects"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": error_message(e)}

    async def list_databases(
        self, config: SqliteConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        # No picker: queries run directly against the file.
        return DatabasesResult([])

    async def list_tables(
        self, config: SqliteConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # Tables and views from the catalog; SQLite keeps no row or size estimates.
        try:
            async with (
                _connect(config) as conn,
                conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
                    "AND substr(name, 1, 7) <> 'sqlite_' ORDER BY name"
                ) as cur,
            ):
                tables = [{"name": r[0], "rows": None, "bytes": None} for r in await cur.fetchall()]
                return TablesResult(with_keys(tables, await _catalog(conn, config, True)))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def around(self, config: SqliteConfig, database: str | None, node_id: str, limit: int) -> RowsResult | Err:
        """The row `node_id` names and the rows one foreign key away, as the
        `n, r, m` rows the Explorer's Cypher returns."""
        parsed = parse_id(node_id)
        if parsed is None:
            return Err("invalid node id")
        table, values = parsed[0], parsed[1:]
        try:
            async with _connect(config) as conn:
                keys, fks = await _catalog(conn, config)
                key = key_of(keys, [parsed])
                if isinstance(key, Err):
                    return key
                picked = " AND ".join(f"t.{_q(c)} = ?" for c, _ in key)
                async with conn.execute(f"SELECT t.* FROM {_q(table)} t WHERE {picked}", values) as cur:
                    found = await cur.fetchone()
                    if found is None:
                        return Err("row not found")
                    row = _props(cur, found)
                links = []
                for f, other, is_child in ends(table, keys, fks):
                    if len(links) >= limit:
                        break
                    width = len(keys[other])
                    texts = ", ".join(f"CAST(o.{_q(c)} AS TEXT)" for c, _ in keys[other])
                    sql = (
                        f"SELECT {texts}, o.* FROM {_q(table)} t JOIN {_q(other)} o ON {on(f, is_child, _q)} "
                        f"WHERE {picked} LIMIT ?"
                    )
                    async with conn.execute(sql, [*values, limit - len(links)]) as cur:
                        for r in await cur.fetchall():
                            links.append((f, other, is_child, list(r[:width]), _props(cur, r, width)))
                return graph_rows(table, values, row, links)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def linked(self, config: SqliteConfig, database: str | None, node_ids: list[str]) -> list[str] | Err:
        """Those of `node_ids`, rows of one table, that have a row one foreign key away."""
        parsed = page_ids(node_ids)
        if isinstance(parsed, Err):
            return parsed
        if not parsed:
            return []
        table = parsed[0][0]
        try:
            async with _connect(config) as conn:
                keys, fks = await _catalog(conn, config)
                key = key_of(keys, parsed)
                if isinstance(key, Err):
                    return key
                cols = ", ".join(f"t.{_q(c)}" for c, _ in key)
                rows = ", ".join(["(" + ", ".join("?" * len(key)) + ")"] * len(parsed))
                texts = ", ".join(f"CAST(t.{_q(c)} AS TEXT)" for c, _ in key)
                # One branch per end: an OR of EXISTS would probe each row's ends one by one.
                branches = [
                    f"SELECT {texts} FROM {_q(table)} t WHERE ({cols}) IN (SELECT * FROM _qv_page) "
                    f"AND EXISTS (SELECT 1 FROM {_q(other)} o WHERE {on(f, is_child, _q)})"
                    for f, other, is_child in ends(table, keys, fks)
                ]
                if not branches:
                    return []
                # The page is bound once: SQLite allows 32766 variables, not one page per end.
                sql = f"WITH _qv_page AS (VALUES {rows}) " + " UNION ".join(branches)
                async with conn.execute(sql, [v for p in parsed for v in p[1:]]) as cur:
                    return [node_id(table, list(r)) for r in await cur.fetchall()]
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def _fetch_page(
        self,
        config: SqliteConfig,
        sql: str,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
        typed: bool = True,
    ) -> QueryRows:
        order_clause = build_order_by(order_by, '"')
        paginated = wrap_paginated(sql, order_clause, limit, offset, alias="_qv")
        async with _connect(config) as conn:
            declared = await _declared_types(conn, paginated) if typed else ()
            async with conn.execute(paginated) as cur:
                return _to_rows(cur, await cur.fetchall(), declared)

    async def run_query(
        self,
        config: SqliteConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return RowsResult(await self._fetch_page(config, sql, limit, offset, order_by))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def run_sql(self, config: SqliteConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        # The read-only, no-ATTACH open is what keeps unwrapped SQL from writing.
        try:
            async with _connect(config, RUN_SQL_TIMEOUT_SECONDS) as conn, conn.execute(sql) as cur:
                return RowsResult(_to_rows(cur, await cur.fetchmany(max_rows)))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def export_csv(
        self,
        config: SqliteConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        try:
            rows = await self._fetch_page(config, sql, limit, offset, order_by, typed=False)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))
        return TextResult(to_csv([c.name for c in rows.meta], rows.data))

    async def describe_query(self, config: SqliteConfig, sql: str, database: str | None) -> FieldsResult | Err:
        # Declared types come from the view; one row types any expression column.
        try:
            rows = await self._fetch_page(config, sql, 1, 0, None)
            return FieldsResult([{"name": c.name, "type": c.type} for c in rows.meta])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def execute_script(self, config: SqliteConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database)
        try:
            async with _connect(config, SCRIPT_TIMEOUT_SECONDS, read_only=False) as conn:

                async def run_one(stmt: str) -> StatementResult:
                    try:
                        async with conn.execute(stmt) as cur:
                            if cur.description is None:
                                return StatementResult(stmt, True, status="OK")
                            return StatementResult(
                                stmt, True, rows=_to_rows(cur, await cur.fetchmany(SCRIPT_ROW_CAP + 1))
                            )
                    except Exception as e:  # noqa: BLE001
                        return StatementResult(stmt, False, message=error_message(e))

                return await run_script(sql, run_one)
        except Exception as e:  # noqa: BLE001
            # The open itself failed: report it against the whole script.
            return [StatementResult(sql, False, message=error_message(e))]
