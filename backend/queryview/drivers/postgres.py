"""Postgres driver (asyncpg). A session's connection is held between its
requests (drivers/held.py); the picker
lists real databases and the selected one is where queries run.

Rows as a graph (docs/specs/explorer.md, "Rows as a graph"): the
`public` schema's primary and foreign keys are read from `pg_constraint`;
`around` fetches the picked row, then one SELECT per foreign key end joining
it to the rows at the other end, each read as a page row is; `linked` asks,
for a page of rows at once, which have such a row at all.

A script's last result as a graph (docs/specs/scripts.md, "A result as a
graph"): asyncpg does not say which table a column came from, so the statement
is made a temporary view, never run, and its stored query tree is read
(pgtree.py). That happens on another connection than the script's, so a name
the script may have read elsewhere gives no graph."""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

import asyncpg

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
    split_statements,
    to_csv,
    to_json_value,
    wrap_paginated,
)
from .held import Held, connections
from .pgtree import origins
from .rowgraph import (
    Catalog,
    Fk,
    Keys,
    Source,
    cached,
    ends,
    graph_rows,
    key_of,
    node_id,
    on,
    page_ids,
    parse_id,
    result_graph,
    with_keys,
)

_BOOTSTRAP_DBS = ("postgres", "template1")


@dataclass(frozen=True)
class PgConfig:
    host: str
    port: int
    username: str
    password: str
    database: str = ""  # the only database listed and opened; blank lists them all
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


def parse_pg_config(body: Any) -> tuple[PgConfig | None, str | None]:
    fields, err = parse_host_port_config(body)
    if err or fields is None:
        return None, err
    return PgConfig(**fields), None


async def _raw_connect(c: PgConfig, database: str | None, command_timeout: float | None = None):
    """Connect within the query timeout; statements get `command_timeout`, by
    default the query timeout too (a run_sql or a script may run longer)."""
    return await asyncpg.connect(
        host=c.host,
        port=c.port,
        user=c.username or None,
        password=c.password or None,
        database=database,
        timeout=query_timeout.get(),
        command_timeout=query_timeout.get() if command_timeout is None else command_timeout,
    )


async def _raw_connect_bootstrap(c: PgConfig):
    """Connect to *some* database so we can enumerate the rest."""
    candidates = ([c.username] if c.username else []) + list(_BOOTSTRAP_DBS)
    last: Exception | None = None
    for db in candidates:
        try:
            return await _raw_connect(c, db)
        except TimeoutError:  # the host is not answering: the next name would wait as long
            raise
        except Exception as e:  # noqa: BLE001
            last = e
    raise last if last is not None else RuntimeError("could not connect")


@dataclass(frozen=True)
class _PgHeld(Held):
    """A connection to one database, held per timeout and `write` (a script's)."""

    c: PgConfig
    database: str | None
    timeout: float
    write: bool
    asked: float | None = field(default=None, compare=False)  # the timeout as the caller gave it

    async def open(self) -> Any:
        return await _raw_connect(self.c, self.database, self.asked)

    async def reset(self, conn: Any) -> None:
        # An open transaction is rolled back, as closing it did; temporary
        # tables, settings, prepared statements and locks go.
        if conn.is_in_transaction():
            await conn.execute("ROLLBACK")
        # asyncpg's own caches first: its prepared statements go with DISCARD ALL,
        # and a cached plan or type would not survive a schema change either.
        await conn.reload_schema_state()
        await conn.execute("DISCARD ALL")  # refused inside a transaction, so sent alone
        # They are gone: the next call would otherwise spend a round trip closing each.
        conn._stmts_to_close.clear()

    def alive(self, conn: Any) -> bool:
        return not conn.is_closed()

    def pins(self, database: str) -> bool:
        return database == self.database  # a database with a connection open cannot be dropped


def _connect(c: PgConfig, database: str | None, command_timeout: float | None = None, write: bool = False):
    """A connection to a specific database: the session's held one, else a short-lived one."""
    timeout = query_timeout.get() if command_timeout is None else command_timeout
    return connections.use(_PgHeld(c, database, timeout, write, command_timeout))


# `COPY … TO '<file>'` / `TO PROGRAM` write a file or run a command on the server
# even in a read-only transaction, and a `DO` block can run one.
_FILE_WRITE = re.compile(r"\s*(COPY|DO)\b", re.IGNORECASE)

# json/jsonb and their arrays (`_json`, `_jsonb`), which asyncpg hands over as text.
_JSON_TYPES = {"json", "jsonb", "_json", "_jsonb"}


def _to_rows(attrs: Any, records: list[Any], decode_json: bool = True) -> QueryRows:
    """asyncpg's statement attributes and records as the shared result shape.
    CSV passes `decode_json=False` to keep json as text."""
    meta = [Column(a.name, a.type.name) for a in attrs]
    is_json = [decode_json and c.type in _JSON_TYPES for c in meta]
    return QueryRows(
        meta,
        [[to_json_value(parse_json_text(v) if j else v) for v, j in zip(r, is_json, strict=True)] for r in records],
    )


# shortcut: keys of int, text, varchar or uuid columns only; widen when a text
# form the browser can reproduce exists for other types.
_KEY_TYPES = {"int2", "int4", "int8", "text", "varchar", "uuid"}

_PK_SQL = (
    'SELECT c.relname AS "table", a.attname AS "column", '
    "format_type(a.atttypid, a.atttypmod) AS type, t.typname AS typname "
    "FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "CROSS JOIN LATERAL unnest(k.conkey) WITH ORDINALITY AS u(attnum, ord) "
    "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = u.attnum "
    "JOIN pg_type t ON t.oid = a.atttypid "
    "WHERE k.contype = 'p' AND n.nspname = 'public' ORDER BY c.relname, u.ord"
)
_FK_COLS = (
    "(SELECT array_agg(a.attname::text ORDER BY u.ord) FROM unnest(k.{key}) WITH ORDINALITY AS u(attnum, ord) "
    "JOIN pg_attribute a ON a.attrelid = k.{rel} AND a.attnum = u.attnum)"
)
_FK_SQL = (
    "SELECT k.conname AS name, c.relname AS child, p.relname AS parent, "
    f"{_FK_COLS.format(key='conkey', rel='conrelid')} AS child_cols, "
    f"{_FK_COLS.format(key='confkey', rel='confrelid')} AS parent_cols "
    "FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_class p ON p.oid = k.confrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_namespace pn ON pn.oid = p.relnamespace "
    # conparentid = 0: a partitioned table's key is stored once more per partition.
    "WHERE k.contype = 'f' AND k.conparentid = 0 AND n.nspname = 'public' AND pn.nspname = 'public' "
    "ORDER BY k.conname"
)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _rows(attrs: Any, values: list[list[Any]]) -> list[dict[str, Any]]:
    """Rows as {column: value}, converted as a page row's are."""
    rows = _to_rows(attrs, values)
    return [dict(zip((c.name for c in rows.meta), r, strict=True)) for r in rows.data]


async def _primary_keys(conn: Any) -> Keys:
    """Each public table's usable key: `{table: [(column, type), ...]}` in key order."""
    keys: Keys = {}
    unusable = set()
    for r in await conn.fetch(_PK_SQL):
        keys.setdefault(r["table"], []).append((r["column"], r["type"]))
        if r["typname"] not in _KEY_TYPES:
            unusable.add(r["table"])
    return {t: k for t, k in keys.items() if t not in unusable}


def _at(c: PgConfig, database: str | None) -> tuple[Any, ...]:
    return ("postgres", c.host, c.port, c.username, database)


async def _catalog(conn: Any, c: PgConfig, database: str | None, fresh: bool = False) -> Catalog:
    """The database's usable primary keys and its foreign keys, kept once read."""

    async def read() -> Catalog:
        return await _primary_keys(conn), [Fk(**r) for r in await conn.fetch(_FK_SQL)]

    return await cached(_at(c, database), read, fresh)


_GRAPH_TIMEOUT_MS = 2000

# The view's query tree, the name of every column of the public tables it reads,
# and the names it reads that another schema has too.
_SOURCES_SQL = (
    "WITH used AS (SELECT DISTINCT d.refobjid AS oid FROM pg_depend d JOIN pg_rewrite r ON d.objid = r.oid "
    "WHERE d.classid = 'pg_rewrite'::regclass AND d.refclassid = 'pg_class'::regclass "
    "AND r.ev_class = 'pg_temp._qv_sources'::regclass AND d.refobjid <> r.ev_class) "
    "SELECT r.ev_action::text AS tree, (SELECT json_agg(json_build_array("
    "a.attrelid::text, a.attnum, c.relname, a.attname)) "
    "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND a.attnum > 0 AND a.attrelid IN (SELECT oid FROM used))::text AS columns, "
    "(SELECT array_agg(DISTINCT c.relname::text) FROM used JOIN pg_class c ON c.oid = used.oid "
    "JOIN pg_class o ON o.relname = c.relname AND o.oid <> c.oid JOIN pg_namespace n ON n.oid = o.relnamespace "
    # Another session's temporary tables are never what a name means here.
    "WHERE o.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT LIKE 'pg\\_temp\\_%') AS twins "
    "FROM pg_rewrite r WHERE r.ev_class = 'pg_temp._qv_sources'::regclass"
)


async def _sources(conn: Any, stmt: str, columns: int) -> tuple[list[Source | None], list[str]]:
    """The table column each of `stmt`'s result columns is, and the names it reads
    that several schemas have. Leaves a view behind: roll back after."""
    # Named here: a view refuses two columns of one name, which a join often has.
    names = ", ".join(f"c{i}" for i in range(columns))
    # `fetch`, not `execute`: it sends one statement only, whatever `stmt` holds.
    await conn.fetch(f"CREATE TEMP VIEW _qv_sources ({names}) AS {stmt}")
    row = (await conn.fetch(_SOURCES_SQL))[0]
    named = {(relid, n): (table, column) for relid, n, table, column in json.loads(row["columns"] or "[]")}
    # In a thread: the tree of a long IN list is megabytes.
    found = await asyncio.to_thread(origins, row["tree"], columns)
    sources = [Source(o.use, *named[o.relid, o.attnum]) if o and (o.relid, o.attnum) in named else None for o in found]
    return sources, row["twins"] or []


# Read in the text as written, quotes and comments included: a function body or
# a quoted "pg_temp" counts, and a false match only costs a graph.
_TEMPORARY = re.compile(r"\b(temp|temporary|pg_temp\w*)\b", re.IGNORECASE)
_OPENS = re.compile(r"(BEGIN|START)\b|(COMMIT|END|ABORT|ROLLBACK)\b.*\bCHAIN\b", re.IGNORECASE | re.DOTALL)
_ENDS = re.compile(r"(COMMIT|END|ABORT|ROLLBACK|PREPARE\s+TRANSACTION)\b(?!.*\bTO\b)", re.IGNORECASE | re.DOTALL)


def _gone(before: list[str]) -> str | None:
    """Why a table the statements `before` the last one made may be gone after the run."""
    if any(_TEMPORARY.search(s) for s in before):
        return "the script uses temporary tables, which are gone after the run"
    left_open = False
    for s in before:
        code = mask_sql(s).strip()
        if _OPENS.match(code):
            left_open = True
        elif _ENDS.match(code):
            left_open = False
    return "the script left its transaction open, so its changes were undone after the run" if left_open else None


@asynccontextmanager
async def _connect_bootstrap(c: PgConfig):
    """Short-lived connection to a maintenance database, closed on exit."""
    conn = await _raw_connect_bootstrap(c)
    try:
        yield conn
    finally:
        await conn.close()


class PostgresDriver:
    type: str = "postgres"
    requires_database: bool = True
    ident_quote: str = '"'
    backslash_escapes: bool = False
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[PgConfig | None, str | None]:
        return parse_pg_config(body)

    def config_to_dict(self, config: PgConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> PgConfig:
        # Keys it no longer has (a dropped option) are ignored, not an error.
        return PgConfig(**{k: v for k, v in data.items() if k in PgConfig.__dataclass_fields__})

    async def test(self, config: PgConfig) -> dict[str, Any]:
        try:
            # A named database is the one to check: no fallback to a maintenance one.
            opened = _connect(config, config.database) if config.database else _connect_bootstrap(config)
            async with opened as conn:
                val = await conn.fetchval("SELECT 1")
                return {"ok": True, "message": f"Connected — SELECT 1 returned {val}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": error_message(e)}

    async def list_databases(
        self, config: PgConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        try:
            if config.database:  # connecting checks it is reachable
                async with _connect(config, config.database) as conn:
                    await conn.execute("SELECT 1")  # a held connection proves nothing by opening
                    return DatabasesResult([config.database], current=config.database)
            async with _connect_bootstrap(config) as conn:
                rows = await conn.fetch(
                    "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate ORDER BY datname"
                )
                return DatabasesResult([r["datname"] for r in rows])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def list_tables(
        self, config: PgConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # Tables and views (plain and materialized) of the public schema — what an unqualified name in
        # the explorer's generated SELECT resolves to under the default
        # search_path. Other schemas need explicit SQL on the query page.
        # Row counts are the planner's reltuples estimate (-1 = never analyzed
        # -> NULL, e.g. a freshly created table); size is on-disk relation size.
        try:
            async with _connect(config, database) as conn:
                rows = await conn.fetch(
                    "SELECT c.relname AS name, "
                    "CASE WHEN c.reltuples < 0 THEN NULL "
                    "ELSE c.reltuples::bigint END AS rows, "
                    "pg_total_relation_size(c.oid) AS bytes, "
                    "c.relkind IN ('v', 'm') AS view "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm') "
                    "ORDER BY c.relname"
                )
                return TablesResult(with_keys([dict(r) for r in rows], await _catalog(conn, config, database, True)))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def around(self, config: PgConfig, database: str | None, node_id: str, limit: int) -> RowsResult | Err:
        """The row `node_id` names and the rows one foreign key away, as the
        `n, r, m` rows the Explorer's Cypher returns."""
        parsed = parse_id(node_id)
        if parsed is None:
            return Err("invalid node id")
        table, values = parsed[0], parsed[1:]
        try:
            async with _connect(config, database) as conn, conn.transaction(readonly=True):
                keys, fks = await _catalog(conn, config, database)
                key = key_of(keys, [parsed])
                if isinstance(key, Err):
                    return key
                picked = " AND ".join(f"t.{_q(c)} = ${i}::text::{t}" for i, (c, t) in enumerate(key, 1))
                picked_stmt = await conn.prepare(f"SELECT t.* FROM {_q(table)} t WHERE {picked}")
                found = await picked_stmt.fetch(*values)
                if not found:
                    return Err("row not found")
                # Every end in one statement: a remote server pays a round trip per statement.
                found_ends = ends(table, keys, fks)
                branches = [
                    f"(SELECT {b} AS b, ARRAY[{', '.join(f'o.{_q(c)}::text' for c, _ in keys[other])}] AS k, "
                    f"row_to_json(o)::text AS p FROM {_q(table)} t JOIN {_q(other)} o ON {on(f, is_child, _q)} "
                    f"WHERE {picked} LIMIT ${len(key) + 1})"
                    for b, (f, other, is_child) in enumerate(found_ends)
                ]
                rows = await conn.fetch(" UNION ALL ".join(branches), *values, limit) if branches else []
                links = [
                    (*found_ends[r["b"]], list(r["k"]), to_json_value(json.loads(r["p"], parse_float=Decimal)))
                    for r in sorted(rows, key=lambda r: r["b"])[:limit]
                ]
                return graph_rows(table, values, _rows(picked_stmt.get_attributes(), [list(found[0])])[0], links)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def linked(self, config: PgConfig, database: str | None, node_ids: list[str]) -> list[str] | Err:
        """Those of `node_ids`, rows of one table, that have a row one foreign key away."""
        parsed = page_ids(node_ids)
        if isinstance(parsed, Err):
            return parsed
        if not parsed:
            return []
        table = parsed[0][0]
        try:
            async with _connect(config, database) as conn, conn.transaction(readonly=True):
                keys, fks = await _catalog(conn, config, database)
                key = key_of(keys, parsed)
                if isinstance(key, Err):
                    return key
                n = range(1, len(key) + 1)
                page = f"unnest({', '.join(f'${i}::text[]' for i in n)}) AS p({', '.join(f'c{i}' for i in n)})"
                same = " AND ".join(f"t.{_q(c)} = p.c{i}::{t}" for i, (c, t) in zip(n, key, strict=True))
                texts = ", ".join(f"t.{_q(c)}::text" for c, _ in key)
                # One branch per end: an OR of EXISTS would probe each row's ends one by one.
                branches = [
                    f"SELECT ARRAY[{texts}] AS key FROM {_q(table)} t JOIN {page} ON {same} "
                    f"WHERE EXISTS (SELECT 1 FROM {_q(other)} o WHERE {on(f, is_child, _q)})"
                    for f, other, is_child in ends(table, keys, fks)
                ]
                if not branches:
                    return []
                rows = await conn.fetch(" UNION ".join(branches), *([p[i] for p in parsed] for i in n))
                return [node_id(table, list(r["key"])) for r in rows]
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def _fetch_page(
        self,
        config: PgConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
        decode_json: bool = True,
    ) -> QueryRows:
        order_clause = build_order_by(order_by, '"')
        paginated = wrap_paginated(sql, order_clause, limit, offset, alias="_qv")
        # Read-only: a SELECT could otherwise call a function that writes.
        async with _connect(config, database) as conn, conn.transaction(readonly=True):
            stmt = await conn.prepare(paginated)
            return _to_rows(stmt.get_attributes(), await stmt.fetch(), decode_json)

    async def run_query(
        self,
        config: PgConfig,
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

    async def run_sql(self, config: PgConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        if _FILE_WRITE.match(mask_sql(sql)):
            return Err("run_query refuses COPY and DO: they can write a file on the server")
        try:
            async with (
                _connect(config, database, RUN_SQL_TIMEOUT_SECONDS) as conn,
                conn.transaction(readonly=True),  # unwrapped SQL could otherwise write
            ):
                await conn.execute(f"SET LOCAL statement_timeout = {RUN_SQL_TIMEOUT_SECONDS * 1000}")
                stmt = await conn.prepare(sql)
                records = await (await stmt.cursor()).fetch(max_rows)
                return RowsResult(_to_rows(stmt.get_attributes(), records))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def export_csv(
        self,
        config: PgConfig,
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

    async def describe_query(self, config: PgConfig, sql: str, database: str | None) -> FieldsResult | Err:
        inner = sql.rstrip().rstrip(";")
        try:
            async with _connect(config, database) as conn:
                stmt = await conn.prepare(inner)
                return FieldsResult([{"name": a.name, "type": a.type.name} for a in stmt.get_attributes()])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def execute_script(self, config: PgConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database)
        try:
            async with _connect(config, database, SCRIPT_TIMEOUT_SECONDS, write=True) as conn:

                async def run_one(stmt: str) -> StatementResult:
                    try:
                        prepared = await conn.prepare(stmt)
                        attrs = prepared.get_attributes()
                        if not attrs:
                            # No result columns: the command tag (`INSERT 0 3`) says what happened.
                            await prepared.fetch()
                            return StatementResult(stmt, True, status=prepared.get_statusmsg() or "OK")
                        # Rows come through a cursor, so only the cap crosses
                        # the wire. A cursor needs a transaction: the script's
                        # own (BEGIN) if it opened one, else one around this
                        # statement.
                        if conn.is_in_transaction():
                            records = await (await prepared.cursor()).fetch(SCRIPT_ROW_CAP + 1)
                        else:
                            async with conn.transaction():
                                records = await (await prepared.cursor()).fetch(SCRIPT_ROW_CAP + 1)
                    except Exception as e:  # noqa: BLE001
                        return StatementResult(stmt, False, message=error_message(e))
                    return StatementResult(stmt, True, rows=_to_rows(attrs, records))

                return await run_script(sql, run_one)
        except Exception as e:  # noqa: BLE001
            # The connection itself failed: report it against the whole script.
            return [StatementResult(sql, False, message=error_message(e))]

    async def script_graph(
        self, config: PgConfig, sql: str, database: str | None, columns: list[Column]
    ) -> dict[str, Any] | Err:
        """How the last rows of the script `sql`, which has run and returned
        `columns`, read as a graph; an Err says why they do not."""
        *before, last = split_statements(sql) or [""]
        gone = _gone(before)
        if gone:
            return Err(gone)
        try:
            async with _connect(config, database) as conn:
                # A view cannot be made in a read-only transaction.
                await conn.execute(f"BEGIN READ WRITE; SET LOCAL statement_timeout = {_GRAPH_TIMEOUT_MS}")
                try:
                    now = (await conn.prepare(last)).get_attributes()
                    if [(a.name, a.type.name) for a in now] != [(c.name, c.type) for c in columns]:
                        return Err("the tables changed since the run, run it again")
                    catalog = await _catalog(conn, config, database, fresh=True)
                    sources, twins = await _sources(conn, last, len(columns))
                finally:
                    await conn.execute("ROLLBACK")
        except Exception as e:  # noqa: BLE001
            # Not a statement a view can hold, a standby, no right to temporary
            # objects, an unknown tree.
            return Err(error_message(e))
        # An earlier statement may have changed the search_path, itself or in a function.
        if before and twins:
            return Err(f"several schemas have {', '.join(sorted(twins))}, run the last statement on its own")
        return result_graph(sources, catalog) or Err("no table's whole primary key is in the rows")
