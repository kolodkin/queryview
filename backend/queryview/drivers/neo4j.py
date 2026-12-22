"""Neo4j driver (the official `neo4j` package, over Bolt). One pooled `neo4j`
driver per login, a session per request; the picker lists the server's databases, the Explorer
lists the selected one's node labels. Queries are Cypher; nodes, relationships
and paths come back as plain JSON (docs/architecture/neo4j.md)."""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from typing import Any, LiteralString, cast

from neo4j import READ_ACCESS, WRITE_ACCESS, AsyncDriver, AsyncGraphDatabase, Query
from neo4j.exceptions import Neo4jError
from neo4j.graph import Node, Path, Relationship
from neo4j.spatial import Point
from neo4j.time import Date, DateTime, Duration, Time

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
    query_timeout,
    run_read_only_script,
    run_script,
    to_csv,
    to_json_value,
)


@dataclass(frozen=True)
class Neo4jConfig:
    host: str
    port: int
    username: str  # blank connects without a login (a server with auth off)
    password: str
    database: str = ""  # the only database listed and opened; blank lists them all
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


# Labels counted per query: one round trip each, small enough to plan quickly.
_COUNT_BATCH = 500


def parse_neo4j_config(body: Any) -> tuple[Neo4jConfig | None, str | None]:
    fields, err = parse_host_port_config(body)
    if err or fields is None:
        return None, err
    return Neo4jConfig(**fields), None


def _message(e: BaseException) -> str:
    """A failure as `Type: message`. A server error gives its plain message:
    str() of one is the driver's `{neo4j_code: …} {message: …} {gql_status: …}`."""
    if isinstance(e, Neo4jError) and e.message:
        return f"{type(e).__name__}: {e.message}"
    return error_message(e)


def to_cell(v: Any) -> Any:
    """A Bolt value as JSON: a node, relationship or path as an object the page
    can draw, dates and durations as ISO text, the rest as to_json_value."""
    if isinstance(v, Node):
        return {"id": v.element_id, "labels": sorted(v.labels), "properties": to_cell(dict(v.items()))}
    if isinstance(v, Relationship):
        return {
            "id": v.element_id,
            "type": v.type,
            # A relationship read from a result always has both ends.
            "start": v.start_node.element_id,  # pyright: ignore[reportOptionalMemberAccess]
            "end": v.end_node.element_id,  # pyright: ignore[reportOptionalMemberAccess]
            "properties": to_cell(dict(v.items())),
        }
    if isinstance(v, Path):
        return {"nodes": [to_cell(n) for n in v.nodes], "relationships": [to_cell(r) for r in v.relationships]}
    if isinstance(v, (Date, Time, DateTime, Duration)):
        return v.iso_format()
    if isinstance(v, Point):
        return str(v)
    # After Duration and Point: both are tuples underneath.
    if isinstance(v, (list, tuple)):
        return [to_cell(x) for x in v]
    if isinstance(v, dict):
        return {str(k): to_cell(x) for k, x in v.items()}
    return to_json_value(v)


_TYPE_NAMES = {str: "String", bool: "Boolean", int: "Integer", float: "Float", list: "List", dict: "Map"}


def type_name(v: Any) -> str:
    """Cypher's name for a value's type; the class name for a temporal or
    spatial value; blank for null."""
    if v is None:
        return ""
    for cls, name in ((Node, "Node"), (Relationship, "Relationship"), (Path, "Path")):
        if isinstance(v, cls):
            return name
    return _TYPE_NAMES.get(type(v), type(v).__name__)


def to_rows(keys: list[str], records: list[Any]) -> QueryRows:
    """Records as the shared result shape. Cypher columns are untyped, so each
    is named after its first non-null value in the page."""
    rows = [list(r) for r in records]
    types = [next((type_name(r[i]) for r in rows if r[i] is not None), "") for i in range(len(keys))]
    return QueryRows(
        [Column(k, t) for k, t in zip(keys, types, strict=True)],
        [[to_cell(v) for v in r] for r in rows],
    )


def _quoted(name: str) -> str:
    # Neo4j decodes a backslash-u escape before it reads the name, so a name
    # holding the escape of a backtick would end itself: the backslash is
    # written as its own escape, which is not read twice.
    return "`" + name.replace("\\", "\\u005c").replace("`", "``") + "`"


def browse_query(label: str) -> str:
    """The query the Explorer browses a label with."""
    return f"MATCH (n:{_quoted(label)}) RETURN n"


def sorted_query(cypher: str, keys: list[str], order: str, limit: int, offset: int) -> str:
    """`cypher` as a subquery, sorted by the `ORDER BY` clause `order` and paged
    by the server. The columns are named one by one: `RETURN *` would return
    them in alphabetical order."""
    columns = ", ".join(_quoted(k) for k in keys)
    # A `CYPHER 5 …` prefix must open the whole query, and a final `;` (before
    # any comment) cannot sit inside the subquery.
    prefix = _CYPHER_PREFIX.match(cypher)
    head, body = (cypher[: prefix.end()], cypher[prefix.end() :]) if prefix else ("", cypher)
    code = mask_sql(body, "neo4j").rstrip()
    if code.endswith(";"):
        body = body[: len(code) - 1] + body[len(code) :]
    return f"{head}CALL () {{\n{body.strip()}\n}} RETURN {columns} {order} SKIP {offset} LIMIT {limit}"


# `CYPHER`, then a version and `option=value` pairs: the query's options.
_CYPHER_PREFIX = re.compile(r"\s*CYPHER(?:\s+(?:\d+|\w+\s*=\s*\w+))*\s+", re.IGNORECASE)


# Read access mode refuses writes and schema changes, but not this command,
# which ends other users' transactions. It can follow SHOW TRANSACTIONS or a
# `CYPHER 5` prefix, so it is looked for anywhere outside quotes and comments.
_TERMINATE = re.compile(r"\bTERMINATE\s+TRANSACTIONS?\b", re.IGNORECASE)
# Nor these procedures, which end other users' connections. A procedure's name
# can be quoted and spaced, so the word is looked for anywhere at all.
_KILL = re.compile(r"killConnection", re.IGNORECASE)
# A backslash-u escape, which Neo4j reads as its character before anything
# else. A backslash that is itself escaped starts none.
_UNICODE_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\u([0-9a-fA-F]{4})")


def _refusal(cypher: str) -> Err | None:
    cypher = _UNICODE_ESCAPE.sub(lambda m: m[1] + chr(int(m[2], 16)), cypher)
    if _TERMINATE.search(mask_sql(cypher, "neo4j")):
        return Err("a query cannot run TERMINATE: it ends other transactions")
    if _KILL.search(cypher):
        return Err("a query cannot run killConnection: it ends other connections")
    return None


_SKIP_BATCH = 1000

# The driver's update counters, as a script statement's status text when it is 1.
_COUNTERS = {
    "nodes_created": "node created",
    "nodes_deleted": "node deleted",
    "relationships_created": "relationship created",
    "relationships_deleted": "relationship deleted",
    "properties_set": "property set",
    "labels_added": "label added",
    "labels_removed": "label removed",
    "indexes_added": "index added",
    "indexes_removed": "index removed",
    "constraints_added": "constraint added",
    "constraints_removed": "constraint removed",
    "system_updates": "system update",
}


def status_text(counters: Any) -> str:
    """What a statement without rows changed: `2 nodes created, 1 property set`; `OK` for nothing."""
    counts = [(getattr(counters, field, 0), field, one) for field, one in _COUNTERS.items()]
    return ", ".join(f"{n} {one if n == 1 else field.replace('_', ' ')}" for n, field, one in counts if n) or "OK"


# The drivers of the running loop, by host, port and login: a driver is
# bound to the loop that made it.
_Login = tuple[str, int, str, str]
_drivers: tuple[asyncio.AbstractEventLoop, dict[_Login, AsyncDriver]] | None = None


def _driver(config: Neo4jConfig) -> AsyncDriver:
    """The login's driver, made on first use (docs/architecture/neo4j.md).
    shortcut: an edited connection's old driver idles until shutdown; evict it
    if logins churn."""
    global _drivers
    loop = asyncio.get_running_loop()
    if _drivers is None or _drivers[0] is not loop:
        _drivers = (loop, {})
    login = (config.host, config.port, config.username, config.password)
    if login not in _drivers[1]:
        _drivers[1][login] = AsyncGraphDatabase.driver(
            f"bolt://{config.host}:{config.port}",
            auth=(config.username, config.password) if config.username else None,
            connection_timeout=query_timeout.get(),
        )
    return _drivers[1][login]


async def close_drivers() -> None:
    """Close every driver, at shutdown."""
    global _drivers
    if _drivers is not None and _drivers[0] is asyncio.get_running_loop():
        drivers, _drivers = _drivers[1].values(), None
        await asyncio.gather(*(d.close() for d in drivers), return_exceptions=True)


@asynccontextmanager
async def _session(config: Neo4jConfig, database: str | None, write: bool = False):
    """A session on `database` (blank: the server's default), read-only unless
    `write`: the server then refuses writes and schema changes."""
    async with _driver(config).session(
        database=database or None, default_access_mode=WRITE_ACCESS if write else READ_ACCESS
    ) as session:
        yield session


def _query(text: str, timeout: float) -> Query:
    # The text is the user's own query: never a literal, which the driver's
    # LiteralString hint is there to encourage.
    return Query(cast(LiteralString, text), timeout=timeout)


async def _fetch(session: Any, cypher: str, timeout: float, limit: int | None = None) -> tuple[list[str], list[Any]]:
    """Run one query; `timeout` also ends it on the server. All rows by default."""
    result = await session.run(_query(cypher, timeout))
    return list(result.keys()), await result.fetch(limit) if limit is not None else [r async for r in result]


async def _explain(session: Any, cypher: str, timeout: float) -> list[str]:
    """A query's column names, from its plan: the query does not run."""
    result = await session.run(_query(f"EXPLAIN {cypher}", timeout))
    await result.consume()
    return list(result.keys())


class Neo4jDriver:
    type: str = "neo4j"
    requires_database: bool = True
    ident_quote: str = "`"
    backslash_escapes: bool = True
    doubles_quotes: bool = False  # Cypher escapes a quote in a string with a backslash

    def parse_config(self, body: Any) -> tuple[Neo4jConfig | None, str | None]:
        return parse_neo4j_config(body)

    def config_to_dict(self, config: Neo4jConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> Neo4jConfig:
        # Keys it no longer has (a dropped option) are ignored, not an error.
        return Neo4jConfig(**{k: v for k, v in data.items() if k in Neo4jConfig.__dataclass_fields__})

    async def test(self, config: Neo4jConfig) -> dict[str, Any]:
        try:
            async with _session(config, config.database) as session:
                _, rows = await _fetch(session, "RETURN 1", query_timeout.get())
                return {"ok": True, "message": f"Connected — RETURN 1 returned {rows[0][0]}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": _message(e)}

    async def list_databases(
        self, config: Neo4jConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        try:
            if config.database:  # a query on it checks it is reachable
                async with _session(config, config.database) as session:
                    await _fetch(session, "RETURN 1", query_timeout.get())
                    return DatabasesResult([config.database], current=config.database)
            async with _session(config, None) as session:
                _, rows = await _fetch(
                    session,
                    "SHOW DATABASES YIELD name, type WHERE type <> 'system' RETURN name ORDER BY name",
                    query_timeout.get(),
                )
                return DatabasesResult([r[0] for r in rows])
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def list_tables(
        self, config: Neo4jConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # The "tables" are node labels. A label's count comes from Neo4j's count store: no scan.
        # The counts go in batches of UNION ALL queries, not one round trip per label.
        try:
            async with _session(config, database) as session:
                _, labels = await _fetch(session, "CALL db.labels()", query_timeout.get())
                names = sorted(r[0] for r in labels)
                counts: dict[int, int] = {}
                for start in range(0, len(names), _COUNT_BATCH):
                    cypher = " UNION ALL ".join(
                        f"MATCH (n:{_quoted(name)}) RETURN {i} AS i, count(n) AS c"
                        for i, name in enumerate(names[start : start + _COUNT_BATCH], start)
                    )
                    _, rows = await _fetch(session, cypher, query_timeout.get())
                    counts.update((i, c) for i, c in rows)
                return TablesResult(
                    [
                        {"name": name, "rows": counts.get(i), "bytes": None, "query": browse_query(name)}
                        for i, name in enumerate(names)
                    ]
                )
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def _fetch_page(
        self,
        config: Neo4jConfig,
        cypher: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> QueryRows:
        """One page. Unsorted, the query runs as written and the stream is read
        only as far as the page's last row. Sorted, the server pages it, in a
        subquery: that needs every column aliased, so it is not the default."""
        order = build_order_by(order_by, "`", backslash_escapes=True)  # refused before connecting
        async with _session(config, database) as session:
            timeout = query_timeout.get()
            if order:
                keys = await _explain(session, cypher, timeout)
                cypher, offset = sorted_query(cypher, keys, order, limit, offset), 0
            result = await session.run(_query(cypher, timeout))
            while offset > 0:  # dropped a batch at a time: a deep page holds no more
                batch = min(offset, _SKIP_BATCH)
                offset -= batch
                if len(await result.fetch(batch)) < batch:
                    break
            records = await result.fetch(limit)
            await result.consume()  # the rest is discarded on the server, not read
            return to_rows(list(result.keys()), records)

    async def run_query(
        self,
        config: Neo4jConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return _refusal(sql) or RowsResult(await self._fetch_page(config, sql, database, limit, offset, order_by))
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def run_sql(self, config: Neo4jConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        try:
            if refusal := _refusal(sql):
                return refusal
            async with _session(config, database) as session:
                return RowsResult(to_rows(*await _fetch(session, sql, RUN_SQL_TIMEOUT_SECONDS, max_rows)))
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def export_csv(
        self,
        config: Neo4jConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        try:
            if refusal := _refusal(sql):
                return refusal
            rows = await self._fetch_page(config, sql, database, limit, offset, order_by)
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))
        # A node, list or map is written as its JSON text.
        cells = [
            [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in r] for r in rows.data
        ]
        return TextResult(to_csv([c.name for c in rows.meta], cells))

    async def describe_query(self, config: Neo4jConfig, sql: str, database: str | None) -> FieldsResult | Err:
        # Cypher columns have names but no declared types.
        try:
            if refusal := _refusal(sql):
                return refusal
            async with _session(config, database) as session:
                keys = await _explain(session, sql, query_timeout.get())
                return FieldsResult([{"name": k, "type": ""} for k in keys])
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def execute_script(self, config: Neo4jConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database, "neo4j")
        try:
            async with _session(config, database, write=True) as session:

                async def run_one(stmt: str) -> StatementResult:
                    try:
                        result = await session.run(_query(stmt, SCRIPT_TIMEOUT_SECONDS))
                        keys = list(result.keys())
                        records = await result.fetch(SCRIPT_ROW_CAP + 1) if keys else []
                        summary = await result.consume()
                    except Exception as e:  # noqa: BLE001
                        return StatementResult(stmt, False, message=_message(e))
                    if keys:
                        return StatementResult(stmt, True, rows=to_rows(keys, records))
                    return StatementResult(stmt, True, status=status_text(summary.counters))

                return await run_script(sql, run_one, dialect="neo4j")
        except Exception as e:  # noqa: BLE001
            # The session itself failed: report it against the whole script.
            return [StatementResult(sql, False, message=_message(e))]
