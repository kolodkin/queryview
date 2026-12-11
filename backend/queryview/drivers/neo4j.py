"""Neo4j driver (the official `neo4j` package, over Bolt). A short-lived
connection per request; the picker lists the server's databases, the Explorer
lists the selected one's node labels. Queries are Cypher; nodes, relationships
and paths come back as plain JSON (docs/architecture/neo4j.md)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from typing import Any

from neo4j import READ_ACCESS, WRITE_ACCESS, AsyncGraphDatabase, Query
from neo4j.graph import Node, Path, Relationship
from neo4j.spatial import Point
from neo4j.time import Date, DateTime, Duration, Time

from .base import (
    DEFAULT_LIST_LIMIT,
    Column,
    DatabasesResult,
    Err,
    QueryRows,
    TablesResult,
    error_message,
    parse_host_port_config,
    query_timeout,
    to_json_value,
)


@dataclass(frozen=True)
class Neo4jConfig:
    host: str
    port: int
    username: str  # blank connects without a login (a server with auth off)
    password: str
    database: str = ""  # the only database listed and opened; blank lists them all


def parse_neo4j_config(body: Any) -> tuple[Neo4jConfig | None, str | None]:
    fields, err = parse_host_port_config(body)
    if err or fields is None:
        return None, err
    return Neo4jConfig(**fields), None


def to_cell(v: Any) -> Any:
    """A Bolt value as JSON: a node, relationship or path as an object the page
    can draw, dates and durations as ISO text, the rest as to_json_value."""
    if isinstance(v, Node):
        return {"id": v.element_id, "labels": sorted(v.labels), "properties": to_cell(dict(v.items()))}
    if isinstance(v, Relationship):
        return {
            "id": v.element_id,
            "type": v.type,
            "start": v.start_node.element_id,
            "end": v.end_node.element_id,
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
    return "`" + name.replace("`", "``") + "`"


def browse_query(label: str) -> str:
    """The query the Explorer browses a label with."""
    return f"MATCH (n:{_quoted(label)}) RETURN n"


@asynccontextmanager
async def _session(config: Neo4jConfig, database: str | None, write: bool = False):
    """A session on `database` (blank: the server's default), read-only unless
    `write`: the server then refuses writes and schema changes."""
    driver = AsyncGraphDatabase.driver(
        f"bolt://{config.host}:{config.port}",
        auth=(config.username, config.password) if config.username else None,
        connection_timeout=query_timeout.get(),
    )
    try:
        async with driver.session(
            database=database or None, default_access_mode=WRITE_ACCESS if write else READ_ACCESS
        ) as session:
            yield session
    finally:
        await driver.close()


async def _fetch(session: Any, cypher: str, timeout: float, limit: int | None = None) -> tuple[list[str], list[Any]]:
    """Run one query; `timeout` also ends it on the server. All rows by default."""
    result = await session.run(Query(cypher, timeout=timeout))
    return list(result.keys()), await result.fetch(limit) if limit is not None else [r async for r in result]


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
            return {"ok": False, "message": error_message(e)}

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
            return Err(error_message(e))

    async def list_tables(
        self, config: Neo4jConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # The "tables" are node labels. A label's count comes from Neo4j's count store: no scan.
        try:
            async with _session(config, database) as session:
                _, labels = await _fetch(session, "CALL db.labels()", query_timeout.get())
                tables = []
                for name in sorted(r[0] for r in labels):
                    _, count = await _fetch(session, f"MATCH (n:{_quoted(name)}) RETURN count(n)", query_timeout.get())
                    tables.append({"name": name, "rows": count[0][0], "bytes": None, "query": browse_query(name)})
                return TablesResult(tables)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))
