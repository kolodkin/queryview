"""Neo4j-specific behavior against a fake Bolt driver (no server): graph
values as JSON, labels as tables. Registry conformance and config validation
are in test_contract."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import neo4j
from neo4j.exceptions import ServiceUnavailable
from neo4j.graph import Graph, Node, Path
from neo4j.spatial import CartesianPoint
from neo4j.time import Date, DateTime, Duration

import queryview.drivers.neo4j as module
from queryview.drivers.base import Column, DatabasesResult, Err, TablesResult
from queryview.drivers.neo4j import Neo4jConfig, Neo4jDriver, browse_query, to_cell, to_rows, type_name

CFG = Neo4jConfig("h", 7687, "u", "p")
DRIVER = Neo4jDriver()

g = Graph()
ada = Node(g, "4:x:0", 0, ["Person"], {"name": "Ada"})
ben = Node(g, "4:x:1", 1, ["Person"], {"name": "Ben"})
knows = g.relationship_type("KNOWS")(g, "5:x:7", 7, {"since": 2016})
knows._start_node, knows._end_node = ada, ben

DATABASES = "SHOW DATABASES YIELD name, type WHERE type <> 'system' RETURN name ORDER BY name"


def fake_bolt(monkeypatch, replies):
    """A fake Bolt driver. Each run is logged as (query text, access mode,
    database, timeout) and answered from `replies`: query text → (keys, rows),
    or an exception to raise. An unknown query raises KeyError."""
    log = SimpleNamespace(runs=[], auth=[], uri=[], closed=0)

    class _Result:
        def __init__(self, keys, rows):
            self._keys, self._rows = keys, list(rows)

        def keys(self):
            return self._keys

        async def fetch(self, n):
            out, self._rows = self._rows[:n], self._rows[n:]
            return out

        async def __aiter__(self):
            while self._rows:
                yield self._rows.pop(0)

    class _Session:
        def __init__(self, database, mode):
            self.database, self.mode = database, mode

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def run(self, query):
            log.runs.append((query.text, self.mode, self.database, query.timeout))
            reply = replies[query.text]
            if isinstance(reply, Exception):
                raise reply
            return _Result(*reply)

    class _Driver:
        def session(self, database=None, default_access_mode=None):
            return _Session(database, default_access_mode)

        async def close(self):
            log.closed += 1

    def driver(uri, auth=None, connection_timeout=None):
        log.uri.append(uri)
        log.auth.append(auth)
        return _Driver()

    monkeypatch.setattr(module, "AsyncGraphDatabase", SimpleNamespace(driver=driver))
    return log


# req: architecture/neo4j/values
def test_graph_values_become_plain_json():
    assert to_cell(ada) == {"id": "4:x:0", "labels": ["Person"], "properties": {"name": "Ada"}}
    assert to_cell(knows) == {
        "id": "5:x:7",
        "type": "KNOWS",
        "start": "4:x:0",
        "end": "4:x:1",
        "properties": {"since": 2016},
    }
    assert to_cell(Path(ada, knows)) == {"nodes": [to_cell(ada), to_cell(ben)], "relationships": [to_cell(knows)]}
    assert to_cell([ada, {"k": Date(2026, 1, 2)}, 2**60]) == [to_cell(ada), {"k": "2026-01-02"}, str(2**60)]


# req: architecture/neo4j/values
def test_dates_and_durations_inside_properties_become_text():
    node = Node(g, "4:x:5", 5, ["Event"], {"at": DateTime(2026, 1, 2, 3, 4, 5), "took": Duration(days=2)})
    assert to_cell(node)["properties"] == {"at": "2026-01-02T03:04:05.000000000", "took": "P2D"}


# req: architecture/neo4j/values
def test_a_point_is_text_not_a_list_of_coordinates():  # a point is a tuple underneath
    assert to_cell(CartesianPoint((1.0, 2.0))) == "CartesianPoint(1.0, 2.0)"
    assert type_name(CartesianPoint((1.0, 2.0))) == "CartesianPoint"


# req: architecture/neo4j/values
def test_labels_are_sorted_in_a_node():  # frozenset order must not leak
    assert to_cell(Node(g, "4:x:9", 9, ["B", "A"], {}))["labels"] == ["A", "B"]


# req: architecture/neo4j/values
def test_a_column_is_typed_after_its_first_non_null_value():
    rows = to_rows(["n", "x", "e"], [[None, 1, None], [ada, 2, None]])
    assert rows.meta == [Column("n", "Node"), Column("x", "Integer"), Column("e", "")]
    assert rows.data == [[None, 1, None], [to_cell(ada), 2, None]]


def test_type_names():
    values = [knows, Path(ada, knows), "s", True, 1.5, [1], {"k": 1}, Date(2026, 1, 2)]
    assert [type_name(v) for v in values] == [
        "Relationship",
        "Path",
        "String",
        "Boolean",
        "Float",
        "List",
        "Map",
        "Date",
    ]


# req: architecture/neo4j/browse
def test_browse_query_quotes_the_label():
    assert browse_query("Person") == "MATCH (n:`Person`) RETURN n"
    assert browse_query("My `odd` Label") == "MATCH (n:`My ``odd`` Label`) RETURN n"


# req: architecture/neo4j/browse
def test_list_tables_lists_labels_with_counts(monkeypatch):
    log = fake_bolt(
        monkeypatch,
        {
            "CALL db.labels()": (["label"], [["Person"], ["Company"]]),
            "MATCH (n:`Person`) RETURN count(n)": (["count(n)"], [[2]]),
            "MATCH (n:`Company`) RETURN count(n)": (["count(n)"], [[1]]),
        },
    )
    r = asyncio.run(DRIVER.list_tables(CFG, "neo4j"))
    assert r == TablesResult(
        [
            {"name": "Company", "rows": 1, "bytes": None, "query": browse_query("Company")},
            {"name": "Person", "rows": 2, "bytes": None, "query": browse_query("Person")},
        ]
    )
    assert {(mode, database) for _, mode, database, _ in log.runs} == {(neo4j.READ_ACCESS, "neo4j")}
    assert log.closed == 1  # one connection for the labels and their counts


def test_list_databases_hides_system_and_honours_a_narrowed_config(monkeypatch):
    log = fake_bolt(monkeypatch, {DATABASES: (["name"], [["neo4j"]]), "RETURN 1": (["1"], [[1]])})
    assert asyncio.run(DRIVER.list_databases(CFG)) == DatabasesResult(["neo4j"])
    narrowed = Neo4jConfig("h", 7687, "u", "p", "sales")
    assert asyncio.run(DRIVER.list_databases(narrowed)) == DatabasesResult(["sales"], current="sales")
    assert [(text, database) for text, _, database, _ in log.runs] == [(DATABASES, None), ("RETURN 1", "sales")]


def test_connects_over_bolt_with_the_login_or_without_one(monkeypatch):
    log = fake_bolt(monkeypatch, {"RETURN 1": (["1"], [[1]])})
    assert asyncio.run(DRIVER.test(CFG)) == {"ok": True, "message": "Connected — RETURN 1 returned 1"}
    asyncio.run(DRIVER.test(Neo4jConfig("h", 7687, "", "")))
    assert log.uri == ["bolt://h:7687"] * 2
    assert log.auth == [("u", "p"), None]


def test_a_failed_connect_is_an_err_not_a_raise(monkeypatch):
    down = ServiceUnavailable("Couldn't connect to h:7687")
    log = fake_bolt(monkeypatch, {DATABASES: down, "RETURN 1": down, "CALL db.labels()": down})
    message = "ServiceUnavailable: Couldn't connect to h:7687"
    assert asyncio.run(DRIVER.list_databases(CFG)) == Err(message)
    assert asyncio.run(DRIVER.list_tables(CFG, "neo4j")) == Err(message)
    assert asyncio.run(DRIVER.test(CFG)) == {"ok": False, "message": message}
    assert log.closed == 3  # the driver is closed after a failure too
