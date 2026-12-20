"""Postgres driver (asyncpg). Short-lived connections per request; the picker
lists real databases and the selected one is where queries run.

Rows as a graph (docs/architecture/api.md, "Rows as a graph (Postgres)"): the
`public` schema's primary and foreign keys are read from `pg_constraint`;
`around` fetches the picked row, then one `UNION ALL` of a SELECT per foreign
key touching its table, each joining the row to the one at the other end;
`linked` asks, for a page of rows at once, which have such a row at all."""

from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from typing import Any, NamedTuple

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
    to_csv,
    to_json_value,
    wrap_paginated,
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


@asynccontextmanager
async def _connect(c: PgConfig, database: str | None, command_timeout: float | None = None):
    """Short-lived connection to a specific database, closed on exit."""
    conn = await _raw_connect(c, database, command_timeout)
    try:
        yield conn
    finally:
        await conn.close()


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
_GRAPH_META = [Column("n", "Node"), Column("r", "Relationship"), Column("m", "Node")]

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


class _Fk(NamedTuple):
    name: str
    child: str
    child_cols: list[str]
    parent: str
    parent_cols: list[str]


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _node_id(table: str, key: list[str]) -> str:
    # Compact, as the browser's JSON.stringify writes it.
    return json.dumps([table, *key], separators=(",", ":"), ensure_ascii=False)


def _parse_id(node_id: Any) -> list[str] | None:
    """A node id's `[table, key value, ...]`, None when it is not one."""
    try:
        parsed = json.loads(node_id)
    except (TypeError, ValueError):
        return None
    ok = isinstance(parsed, list) and len(parsed) >= 2 and all(isinstance(v, str) for v in parsed)
    return parsed if ok else None


def _ends(table: str, keys: dict[str, Any], fks: list[_Fk]) -> list[tuple[_Fk, str, bool]]:
    """One entry per foreign key end `table` sits at: (key, other table, the row is the child)."""
    ends = [(f, f.parent, True) for f in fks if f.child == table and f.parent in keys]
    return ends + [(f, f.child, False) for f in fks if f.parent == table and f.child in keys]


def _on(f: _Fk, is_child: bool) -> str:
    """The join of row `t` to the row `o` at the other end of `f`."""
    mine, theirs = (f.child_cols, f.parent_cols) if is_child else (f.parent_cols, f.child_cols)
    return " AND ".join(f"o.{_q(b)} = t.{_q(a)}" for a, b in zip(mine, theirs, strict=True))


async def _primary_keys(conn: Any) -> dict[str, list[tuple[str, str]]]:
    """Each public table's usable key: `{table: [(column, type), ...]}` in key order."""
    keys: dict[str, list[tuple[str, str]]] = {}
    unusable = set()
    for r in await conn.fetch(_PK_SQL):
        keys.setdefault(r["table"], []).append((r["column"], r["type"]))
        if r["typname"] not in _KEY_TYPES:
            unusable.add(r["table"])
    return {t: k for t, k in keys.items() if t not in unusable}


# The keys of each (host, port, user, database) read so far; see
# docs/architecture/api.md, "Why the keys are cached".
_catalogs: dict[tuple[str, int, str, str | None], tuple[dict[str, list[tuple[str, str]]], list[_Fk]]] = {}


async def _catalog(
    conn: Any, c: PgConfig, database: str | None, fresh: bool = False
) -> tuple[dict[str, list[tuple[str, str]]], list[_Fk]]:
    """The database's usable primary keys and its foreign keys, read once and
    then served from `_catalogs`; `fresh` reads them again."""
    at = (c.host, c.port, c.username, database)
    if fresh or at not in _catalogs:
        _catalogs[at] = (await _primary_keys(conn), [_Fk(**r) for r in await conn.fetch(_FK_SQL)])
    return _catalogs[at]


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
                async with _connect(config, config.database):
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
                keys, fks = await _catalog(conn, config, database, fresh=True)
                # A graph only for a table a foreign key links to another keyed table.
                keys = {t: k for t, k in keys.items() if _ends(t, keys, fks)}
                return TablesResult(
                    [{**r, **({"key": [c for c, _ in keys[r["name"]]]} if r["name"] in keys else {})} for r in rows]
                )
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def around(self, config: PgConfig, database: str | None, node_id: str, limit: int) -> RowsResult | Err:
        """The row `node_id` names and the rows one foreign key away, as the
        `n, r, m` rows the Explorer's Cypher returns."""
        parsed = _parse_id(node_id)
        if parsed is None:
            return Err("invalid node id")
        table, values = parsed[0], parsed[1:]
        try:
            async with _connect(config, database) as conn, conn.transaction(readonly=True):
                keys, fks = await _catalog(conn, config, database)
                key = keys.get(table)
                if key is None or len(key) != len(values):
                    return Err("no such table or key")
                picked = " AND ".join(f"t.{_q(c)} = ${i}::text::{t}" for i, (c, t) in enumerate(key, 1))
                found = await conn.fetchrow(f"SELECT to_json(t) AS row FROM {_q(table)} t WHERE {picked}", *values)
                if found is None:
                    return Err("row not found")
                here = _node_id(table, values)
                n = {"id": here, "labels": [table], "properties": to_json_value(parse_json_text(found["row"]))}
                ends = _ends(table, keys, fks)
                selects = []
                for i, (f, other, is_child) in enumerate(ends):
                    other_key = ", ".join(f"o.{_q(c)}::text" for c, _ in keys[other])
                    selects.append(
                        f'SELECT {i} AS i, to_json(o) AS "row", ARRAY[{other_key}] AS key '
                        f"FROM {_q(table)} t JOIN {_q(other)} o ON {_on(f, is_child)} WHERE {picked}"
                    )
                links = (
                    await conn.fetch(" UNION ALL ".join(selects) + f" LIMIT ${len(key) + 1}", *values, limit)
                    if selects
                    else []
                )
                data = []
                for link in links:
                    f, other, is_child = ends[link["i"]]
                    there = _node_id(other, list(link["key"]))
                    start, end = (here, there) if is_child else (there, here)
                    r = {
                        "id": f"[{json.dumps(f.name, ensure_ascii=False)},{start},{end}]",
                        "type": f.name,
                        "start": start,
                        "end": end,
                        "properties": {},
                    }
                    m = {"id": there, "labels": [other], "properties": to_json_value(parse_json_text(link["row"]))}
                    data.append([n, r, m])
                return RowsResult(QueryRows(_GRAPH_META, data or [[n, None, None]]))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def linked(self, config: PgConfig, database: str | None, node_ids: list[str]) -> list[str] | Err:
        """Those of `node_ids`, rows of one table, that have a row one foreign key away."""
        parsed = [_parse_id(i) for i in node_ids]
        if any(p is None for p in parsed) or len({p[0] for p in parsed if p}) > 1:
            return Err("invalid node id")
        if not parsed:
            return []
        table = parsed[0][0]
        try:
            async with _connect(config, database) as conn, conn.transaction(readonly=True):
                keys, fks = await _catalog(conn, config, database)
                key = keys.get(table)
                if key is None or any(len(p) != len(key) + 1 for p in parsed):
                    return Err("no such table or key")
                ends = _ends(table, keys, fks)
                if not ends:
                    return []
                n = range(1, len(key) + 1)
                page = f"unnest({', '.join(f'${i}::text[]' for i in n)}) AS p({', '.join(f'c{i}' for i in n)})"
                same = " AND ".join(f"t.{_q(c)} = p.c{i}::{t}" for i, (c, t) in zip(n, key, strict=True))
                exists = " OR ".join(
                    f"EXISTS (SELECT 1 FROM {_q(other)} o WHERE {_on(f, is_child)})" for f, other, is_child in ends
                )
                rows = await conn.fetch(
                    f"SELECT ARRAY[{', '.join(f't.{_q(c)}::text' for c, _ in key)}] AS key "
                    f"FROM {_q(table)} t JOIN {page} ON {same} WHERE {exists}",
                    *([p[i] for p in parsed] for i in n),
                )
                return [_node_id(table, list(r["key"])) for r in rows]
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
            return Err("run_sql refuses COPY and DO: they can write a file on the server")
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
            async with _connect(config, database, SCRIPT_TIMEOUT_SECONDS) as conn:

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
