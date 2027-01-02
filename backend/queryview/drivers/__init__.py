"""Driver registry: maps a connection `type` to the Driver that executes it."""

from __future__ import annotations

from .base import Driver
from .clickhouse import ClickHouseDriver
from .duckdb import DuckDBDriver
from .graphql import GraphqlDriver
from .mysql import MySqlDriver
from .neo4j import Neo4jDriver
from .postgres import PostgresDriver
from .rest import RestDriver
from .sqlite import SqliteDriver

DRIVERS: dict[str, Driver] = {
    d.type: d
    for d in (
        ClickHouseDriver(),
        PostgresDriver(),
        MySqlDriver(),
        Neo4jDriver(),
        GraphqlDriver(),
        RestDriver(),
        DuckDBDriver(),
        SqliteDriver(),
    )
}
