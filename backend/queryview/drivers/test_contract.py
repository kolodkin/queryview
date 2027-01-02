"""Driver contract, parameterized across every registered driver. Adding a
driver to the registry (with a SAMPLES entry) automatically extends these
checks. Driver-specific behavior (dialect SQL, real-DB queries) lives in the
per-driver test modules."""

# req: query, drivers, contract

from __future__ import annotations

import asyncio
import inspect
import typing
from dataclasses import dataclass, replace
from typing import Any

import pytest

from queryview.drivers import DRIVERS, Driver
from queryview.drivers.base import (
    DatabasesResult,
    Err,
    FieldsResult,
    QueryRows,
    RowsResult,
    TablesResult,
    TextResult,
)
from queryview.drivers.clickhouse import ChConfig
from queryview.drivers.duckdb import DuckConfig
from queryview.drivers.graphql import GraphqlConfig
from queryview.drivers.mysql import MySqlConfig
from queryview.drivers.neo4j import Neo4jConfig
from queryview.drivers.postgres import PgConfig
from queryview.drivers.rest import RestConfig
from queryview.drivers.sqlite import SqliteConfig


@dataclass
class DriverSample:
    config: Any  # a representative config object
    valid_body: dict  # a request body that parses to `config`
    requires_database: bool


# One sample per driver `type`. A network driver is identified by a `host` field
# in its valid body (so host/port validation checks auto-apply to it).
SAMPLES: dict[str, DriverSample] = {
    "clickhouse": DriverSample(
        ChConfig("h", 8123, "u", "p"),
        {"host": "h", "port": "8123", "username": "u", "password": "p"},
        requires_database=True,
    ),
    "postgres": DriverSample(
        PgConfig("h", 5432, "u", "p"),
        {"host": "h", "port": "5432", "username": "u", "password": "p"},
        requires_database=True,
    ),
    "mysql": DriverSample(
        MySqlConfig("h", 3306, "u", "p"),
        {"host": "h", "port": "3306", "username": "u", "password": "p"},
        requires_database=True,
    ),
    "neo4j": DriverSample(
        Neo4jConfig("h", 7687, "u", "p"),
        {"host": "h", "port": "7687", "username": "u", "password": "p"},
        requires_database=True,
    ),
    "graphql": DriverSample(
        GraphqlConfig("http://h/graphql"),
        {"url": "http://h/graphql"},
        requires_database=False,
    ),
    "rest": DriverSample(
        RestConfig(base_url="http://h", endpoints="/a"),
        {"base_url": "http://h", "endpoints": "/a"},
        requires_database=False,
    ),
    "duckdb": DriverSample(
        DuckConfig("/tmp/x.duckdb"),
        {"path": "/tmp/x.duckdb"},
        requires_database=False,
    ),
    "sqlite": DriverSample(
        SqliteConfig("/tmp/x.sqlite"),
        {"path": "/tmp/x.sqlite"},
        requires_database=False,
    ),
}

ALL = sorted(DRIVERS)
NETWORK = sorted(t for t, s in SAMPLES.items() if "host" in s.valid_body)


def test_samples_cover_every_registered_driver():
    assert set(SAMPLES) == set(DRIVERS), "add a SAMPLES entry for each driver"


@pytest.mark.parametrize("type_", ALL)
def test_protocol_type_and_requires_database(type_):
    d = DRIVERS[type_]
    assert isinstance(d, Driver)
    assert d.type == type_
    assert d.requires_database is SAMPLES[type_].requires_database
    assert isinstance(d.doubles_quotes, bool)
    assert d.string_quote == ('"' if type_ == "graphql" else "'")


@pytest.mark.parametrize("type_", ALL)
def test_parse_valid_body_and_config_round_trip(type_):
    d = DRIVERS[type_]
    sample = SAMPLES[type_]
    parsed, err = d.parse_config(sample.valid_body)
    assert err is None and parsed == sample.config
    assert d.config_from_dict(d.config_to_dict(sample.config)) == sample.config


# req: connect, add, checked
@pytest.mark.parametrize("type_", NETWORK)
def test_network_driver_rejects_missing_host_and_bad_port(type_):
    d = DRIVERS[type_]
    assert d.parse_config({"port": 5432})[0] is None  # missing host
    assert d.parse_config({"host": "h", "port": 0})[0] is None  # port too low
    assert d.parse_config({"host": "h", "port": 99999})[0] is None  # too high
    assert d.parse_config({"host": "h", "port": "x"})[0] is None  # non-numeric


RESULT_OF = {
    "list_databases": DatabasesResult,
    "list_tables": TablesResult,
    "run_query": RowsResult,
    "export_csv": TextResult,
    "describe_query": FieldsResult,
}


@pytest.mark.parametrize("method", sorted(RESULT_OF))
@pytest.mark.parametrize("type_", ALL)
def test_query_methods_are_annotated_named_result_or_err(type_, method):
    # One shape per method across every driver: callers narrow with isinstance(r, Err).
    fn = getattr(type(DRIVERS[type_]), method)
    hints = typing.get_type_hints(fn)
    assert set(typing.get_args(hints["return"])) == {RESULT_OF[method], Err}, hints["return"]


@pytest.mark.parametrize("type_", ALL)
def test_list_tables_accepts_union_flag(type_):
    # The Explorer's union-by-name flag reaches every driver; only DuckDB's
    # folder mode acts on it.
    assert "union" in inspect.signature(DRIVERS[type_].list_tables).parameters
    # ...and the Explorer's Max entries, which caps DuckDB folder mode's lists.
    assert "limit" in inspect.signature(DRIVERS[type_].list_tables).parameters
    assert "limit" in inspect.signature(DRIVERS[type_].list_databases).parameters
    assert "current" in inspect.signature(DRIVERS[type_].list_databases).parameters


# req: query, order, refused
# req: query, graphql, order, refused
@pytest.mark.parametrize("method", ["run_query", "export_csv"])
@pytest.mark.parametrize("type_", ALL)
def test_sorting_by_a_name_with_the_quote_character_is_an_error(type_, method):
    """Not a silent skip: the rows would come back unsorted under a sorted header."""
    d = DRIVERS[type_]
    order_by = [{"name": f"a{d.ident_quote}b", "dir": "ASC"}]
    r = asyncio.run(getattr(d, method)(SAMPLES[type_].config, "SELECT 1", None, 10, 0, order_by))
    assert isinstance(r, Err) and "cannot sort by" in r.message, r


# req: connect, read only, config
# req: connect, read only, not boolean
@pytest.mark.parametrize("name", ALL)
def test_read_only_takes_only_a_boolean_and_round_trips(name):
    d, sample = DRIVERS[name], SAMPLES[name]
    assert sample.config.read_only is False
    for raw in ("true", 1):  # not handed a writable connection by a slip
        assert d.parse_config({**sample.valid_body, "read_only": raw}) == (None, "read_only must be true or false")
    off, _ = d.parse_config({**sample.valid_body, "read_only": None})
    assert off is not None and off.read_only is False
    on, _ = d.parse_config({**sample.valid_body, "read_only": True})
    assert on is not None and on.read_only is True
    assert d.config_from_dict(d.config_to_dict(on)) == on
    stored = d.config_to_dict(sample.config)
    del stored["read_only"]  # a connection saved before the setting existed
    assert d.config_from_dict(stored).read_only is False


# req: connect, read only, run sql
@pytest.mark.parametrize("name", ALL)
def test_execute_script_on_a_read_only_config_uses_run_sql(name, monkeypatch):
    d, sample = DRIVERS[name], SAMPLES[name]
    seen = []

    async def fake_run_sql(config, sql, database, max_rows):
        seen.append((sql, config.read_only))
        return RowsResult(QueryRows([], []))

    monkeypatch.setattr(d, "run_sql", fake_run_sql)
    # No server and no file behind the sample: the write path would fail.
    out = asyncio.run(d.execute_script(replace(sample.config, read_only=True), "SELECT 1; SELECT 2", None))
    assert seen == [("SELECT 1", True), ("SELECT 2", True)] and [r.ok for r in out] == [True, True]
